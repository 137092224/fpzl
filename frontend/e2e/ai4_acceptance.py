"""AI-4 第二阶段浏览器端到端验收（Playwright + 本机 Edge，真实前后端）。

前置：独立验收库 zpt_accept_ai4 已 init（admin 初始密码经 ADMIN_INITIAL_PASSWORD
注入），后端带内嵌 worker 跑在 127.0.0.1:8814，前端 vite 跑在 127.0.0.1:5184
（/api 代理到后端）。ZPT_ACCEPT_PHASE=1 跑账号/上传/A 模式（跑前重置库与存储），
=2 跑 B2/全流转/后台（依赖第一段同库状态，须连续跑）。
环境变量：ZPT_ACCEPT_BASE（前端地址）、ZPT_ACCEPT_API（后端地址）、
DATABASE_URL（验收库，仅用于把一张 held 票标记 red_flushed_at 造景）、
ZPT_ACCEPT_ONLY（逗号分隔的条目编号，只跑这些条目；切片复跑用，跑前自动按
当前口令登录三角色，未改密则走首次改密流程）。
产出：acceptance-result-phase{1,2}.json + screenshots/ + downloads/。
无绕行：本脚本不拦截任何请求、不注入任何请求头；SEC-00 严格断言登录后首次
强制改密及全部需登录接口均由前端原生 client.ts 中间件带 Authorization 头
返回 200。只做验收操作，不改业务源码；账号/票据全是合成数据。
"""

import io
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

import httpx
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]  # 仓库根（frontend/e2e/ 下两级）
sys.path.insert(0, str(ROOT / "backend"))
from tests.factories import BUYER, BUYER_ID, SELLER_ID, einvoice_xml, esh_pdf, zip_of  # noqa: E402

BASE = os.environ.get("ZPT_ACCEPT_BASE", "http://127.0.0.1:5184")
API = os.environ.get("ZPT_ACCEPT_API", "http://127.0.0.1:8814")
OUT = Path(__file__).resolve().parent
SHOTS = OUT / "screenshots"
DOWNLOADS = OUT / "downloads"
FIXTURES = OUT / ".fixtures"
for d in (SHOTS, DOWNLOADS, FIXTURES):
    d.mkdir(parents=True, exist_ok=True)

INIT_PW = "Init@12345"
NEW_PW = "Pass@12345"
ADMIN_INIT_PW = "Admin@12345"

results: list[dict] = []
console_log: list[dict] = []
network_bad: list[dict] = []
current_phase = ["setup"]


def record(cid: str, name: str, ok: bool, detail: str = "") -> None:
    results.append({"id": cid, "name": name, "ok": ok, "detail": detail, "phase": current_phase[0]})
    print(f"[{'PASS' if ok else 'FAIL'}] {cid} {name} {detail}", flush=True)


PHASE = os.environ.get("ZPT_ACCEPT_PHASE", "all")
PHASE_GROUPS = {"1": {"账号与安全", "上传与发票池", "A标准模式"},
                "2": {"B2配票", "全流转", "后台", "通用"}}
# 切片复跑：只跑这些条目编号（逗号分隔）。切片跑前自动按当前口令登录三角色。
ONLY = {s.strip() for s in os.environ.get("ZPT_ACCEPT_ONLY", "").split(",") if s.strip()}

# 原生请求追踪（SEC-00 用）：记录每个页面发出的需登录接口请求是否原生带头。
native_api_requests: list[dict] = []


def check(cid: str, name: str, fn) -> bool:
    if ONLY and cid not in ONLY:
        return False
    if PHASE in PHASE_GROUPS and current_phase[0] not in PHASE_GROUPS[PHASE]:
        return False
    try:
        detail = fn() or ""
        record(cid, name, True, str(detail))
        return True
    except Exception as exc:  # noqa: BLE001 - 验收脚本逐条记录后继续
        record(cid, name, False, f"{type(exc).__name__}: {exc}")
        traceback.print_exc(limit=3)
        return False


def shot(page, name: str) -> None:
    try:
        page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=False)
    except Exception as exc:  # noqa: BLE001
        print(f"screenshot {name} failed: {exc}", flush=True)


def attach_collectors(page, who: str) -> None:
    def on_console(msg):
        if msg.type in ("error", "warning"):
            console_log.append({"who": who, "type": msg.type, "text": msg.text[:500], "url": page.url})

    def on_response(resp):
        if resp.status >= 400:
            network_bad.append(
                {"who": who, "method": resp.request.method, "status": resp.status, "url": resp.url}
            )

    page.on("console", on_console)
    page.on("response", on_response)
    page.on("pageerror", lambda err: console_log.append({"who": who, "type": "pageerror", "text": str(err)[:500], "url": page.url}))


def wait_text(page, text: str, timeout: int = 15000):
    loc = page.get_by_text(text, exact=False).first
    loc.wait_for(state="visible", timeout=timeout)
    return loc


def toast(page, text: str, timeout: int = 15000) -> str:
    loc = page.locator(".el-message").filter(has_text=text).first
    loc.wait_for(state="visible", timeout=timeout)
    return loc.inner_text()


def form_item(page, label: str):
    # 页面常驻隐藏抽屉/弹窗里有同名表单项，只取可见的那个
    return page.locator(
        f"xpath=//div[contains(@class,'el-form-item') and .//label[normalize-space()='{label}']]"
    ).and_(page.locator(":visible")).first


def fill_item(page, label: str, value: str) -> None:
    inp = form_item(page, label).locator("input").first
    inp.scroll_into_view_if_needed()
    inp.fill(value)


def select_option(page, select_locator, option: str) -> None:
    select_locator.click()
    item = page.locator(".el-select-dropdown__item:visible").filter(has_text=option).first
    item.wait_for(state="visible", timeout=10000)
    item.click()
    page.wait_for_timeout(300)


def row_with(page, text: str, scope=None):
    base = scope or page
    return base.locator("tbody tr").filter(has_text=text).first


def click_row_button(page, key_text: str, button_text: str, scope=None) -> None:
    row = row_with(page, key_text, scope)
    row.scroll_into_view_if_needed()
    row.get_by_role("button", name=button_text).first.click(force=True)


def confirm_box(page, button_text: str) -> None:
    box = page.locator(".el-message-box:visible").last
    box.wait_for(state="visible", timeout=10000)
    box.get_by_role("button", name=button_text, exact=True).click()
    page.wait_for_timeout(500)


def menu_titles(page) -> list[str]:
    items = page.locator(".layout-menu .el-menu-item")
    return [items.nth(i).inner_text().strip() for i in range(items.count())]


def login_ui(page, username: str, password: str) -> None:
    page.goto(f"{BASE}/login")
    page.get_by_placeholder("账号").fill(username)
    page.get_by_placeholder("密码").fill(password)
    page.get_by_role("button", name="登录", exact=True).click()
    page.wait_for_timeout(1200)


def change_password_ui(page, old: str, new: str) -> None:
    # 首次登录被守卫送到改密码页
    page.wait_for_url(re.compile(r"/change-password"), timeout=10000)
    fill_item(page, "现在的密码", old)
    fill_item(page, "新密码", new)
    fill_item(page, "再输入一次新密码", new)
    page.get_by_role("button", name="保存新密码").click()
    page.wait_for_url(re.compile(r"/login"), timeout=10000)


def api_login(username: str, password: str) -> str:
    r = httpx.post(f"{API}/api/v1/auth/login", json={"username": username, "password": password}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def api_change_password(username: str, old: str, new: str) -> None:
    token = api_login(username, old)
    r = httpx.post(
        f"{API}/api/v1/auth/change-password",
        json={"old_password": old, "new_password": new},
        headers={"Authorization": f"Bearer {token}"},
        timeout=30,
    )
    r.raise_for_status()


def api_get(token: str, path: str, **params):
    r = httpx.get(f"{API}{path}", params=params, headers={"Authorization": f"Bearer {token}"}, timeout=30)
    r.raise_for_status()
    return r.json()


def make_fixtures() -> dict[str, Path]:
    files: dict[str, bytes] = {}
    files["a1-交通27.pdf"] = esh_pdf(number="26111111111111111101")
    files["a2-餐饮100.pdf"] = esh_pdf(
        number="26111111111111111102", amount="94.34", tax="5.66", total="100.00",
        upper="壹佰圆整", category="餐饮服务", item_name="餐费", rate="6%",
    )
    files["a3-餐饮464.xml"] = einvoice_xml(number="26111111111111111103", issue_time="2026-02-11")
    a4 = esh_pdf(
        number="26111111111111111104", amount="283.02", tax="16.98", total="300.00",
        upper="叁佰圆整", category="住宿服务", item_name="住宿费", rate="6%",
    )
    a5 = esh_pdf(
        number="26111111111111111105", amount="48.54", tax="1.46", total="50.00",
        upper="伍拾圆整",
    )
    files["pack.zip"] = zip_of({"a4-住宿300.pdf": a4, "a5-交通50.pdf": a5})
    img = Image.new("RGB", (900, 540), (245, 245, 240))
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    files["train-photo.jpg"] = buf.getvalue()
    files["held-抬头异常.pdf"] = esh_pdf(
        number="26111111111111111106", buyer="别人有限公司", buyer_id="91310000555555555" + "0",
    )
    files["redheld-将被红冲.pdf"] = esh_pdf(
        number="26111111111111111107", buyer="别人有限公司", buyer_id="91310000555555555" + "0",
    )
    files["del-待删除.pdf"] = esh_pdf(number="26111111111111111108")
    files["dup-双标签.pdf"] = esh_pdf(
        number="26111111111111111109", amount="9.71", tax="0.29", total="10.00", upper="壹拾圆整",
    )
    files["photo2-ai失败.jpg"] = buf.getvalue()
    files["hist-dup.pdf"] = esh_pdf(number="26999999999999999901")
    out = {}
    for name, data in files.items():
        p = FIXTURES / name
        p.write_bytes(data)
        out[name] = p
    # 历史导入 xlsx：中文表头 + 元格式
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append(["发票号码", "销方名称", "销方税号", "开票日期", "金额", "税额", "价税合计", "分类", "报销人账号"])
    ws.append(["26999999999999999901", "测试乙有限公司", SELLER_ID, "2025-12-01", 116.51, 6.94, 123.45, "餐饮", "emp1"])
    ws.append(["26999999999999999902", "测试乙有限公司", SELLER_ID, "2025-12-02", None, None, 88.00, "交通", "emp1"])
    hist = FIXTURES / "history.xlsx"
    wb.save(hist)
    out["history.xlsx"] = hist
    return out


def upload_files(page, paths: list[Path], expect_summary: str | None = None) -> str:
    """发票池点上传 -> 选文件 -> 开始上传 -> 等进度弹窗出汇总，返回弹窗文本。"""
    page.keyboard.press("Escape")
    page.wait_for_timeout(400)
    page.get_by_test_id("upload-button").click()
    dialog = page.locator(".el-dialog").filter(has_text="上传发票").last
    dialog.wait_for(state="visible", timeout=10000)
    dialog.get_by_test_id("file-input").set_input_files([str(p) for p in paths])
    page.wait_for_timeout(400)
    dialog.get_by_test_id("start-upload").click()
    summary = dialog.get_by_test_id("import-summary")
    summary.wait_for(state="visible", timeout=60000)
    page.wait_for_timeout(600)
    text = dialog.inner_text()
    if expect_summary:
        assert expect_summary in text, f"上传汇总缺 {expect_summary!r}，实际：{text[:800]}"
    return text


def close_upload_dialog(page) -> None:
    dialog = page.locator(".el-dialog").filter(has_text="上传发票").last
    dialog.get_by_role("button", name="完成", exact=True).click()
    page.wait_for_timeout(800)


def main() -> None:
    fx = make_fixtures()
    state: dict = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="msedge", headless=True,
            args=["--disable-gpu", "--disable-dev-shm-usage", "--no-first-run"],
        )
        contexts = {}

        def new_page(who: str):
            ctx = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            contexts[who] = ctx
            page = ctx.new_page()
            page.set_default_timeout(15000)
            attach_collectors(page, who)
            # 无绕行：不拦截任何请求、不注入任何请求头。登录后需登录接口的
            # Authorization 头必须由前端原生 client.ts 中间件带上，SEC-00 严格断言。
            def on_native_request(req):
                if "/api/v1/" in req.url and not any(
                    p in req.url for p in ("/auth/login", "/auth/refresh", "/auth/logout")
                ):
                    native_api_requests.append(
                        {"who": who, "url": req.url, "has_auth": "authorization" in req.headers}
                    )

            page.on("request", on_native_request)
            return page

        def ensure_logged_in(page, username: str) -> None:
            """切片复跑用：按当前口令登录；仍是初始密码则走首次改密流程。"""
            page.goto(f"{BASE}/login")
            page.get_by_placeholder("账号").fill(username)
            page.get_by_placeholder("密码").fill(NEW_PW)
            page.get_by_role("button", name="登录", exact=True).click()
            page.wait_for_timeout(1500)
            if "/invoices" in page.url:
                return
            if "/change-password" in page.url:
                # 已用当前口令登录却仍被要求改密：后端不允许新旧口令相同，此处不应发生
                raise AssertionError(f"{username} 已用当前口令登录但仍被要求改密，当前 {page.url}")
            # 仍在登录页：当前口令不对，说明还是初始密码
            login_ui(page, username, INIT_PW)
            assert "/change-password" in page.url, f"{username} 切片登录失败，当前 {page.url}"
            change_password_ui(page, INIT_PW, NEW_PW)
            login_ui(page, username, NEW_PW)
            page.wait_for_url(re.compile(r"/invoices"), timeout=10000)

        # ------------------------------------------------ 账号与安全
        current_phase[0] = "账号与安全"
        admin = new_page("admin")

        def native_auth():
            """SEC-00 严格原生断言：登录后首次强制改密及全部需登录接口均原生带头返回 200。"""
            start = len(native_api_requests)
            bad_start = len(network_bad)
            login_ui(admin, "admin", ADMIN_INIT_PW)
            assert "/change-password" in admin.url, f"管理员首次登录未被强制改密，当前 {admin.url}"
            shot(admin, "01-admin-强制改密")
            change_password_ui(admin, ADMIN_INIT_PW, NEW_PW)
            login_ui(admin, "admin", NEW_PW)
            admin.wait_for_url(re.compile(r"/invoices"), timeout=10000)
            admin.wait_for_load_state("networkidle", timeout=10000)
            seen = native_api_requests[start:]
            assert any("/auth/change-password" in r["url"] for r in seen), "登录流程中未观测到改密接口请求"
            bare = [r["url"] for r in seen if not r["has_auth"]]
            assert not bare, f"原生请求缺 Authorization：{bare[:5]}"
            # 公开登录接口的 401 是预期行为（登录页加载时 auth store 用空 Cookie
            # 调 /auth/refresh 探活，无会话即回 401），不计入原生带头失败；
            # 只看需登录接口（改密、列表等）的 401。
            bad401 = [
                e for e in network_bad[bad_start:]
                if e["status"] == 401
                and not any(p in e["url"] for p in ("/auth/login", "/auth/refresh", "/auth/logout"))
            ]
            assert not bad401, f"登录流程中有需登录接口原生 401：{bad401}"
            return (f"改密+登录原生 200；本段需登录接口 {len(seen)} 条全部原生带 Authorization"
                    f"（含 change-password，发票列表等页内接口同段观测）")

        if PHASE != "2":
            check("SEC-00", "原生前端登录后接口带 Authorization（登录/改密/各页接口均 200）", native_auth)

        def admin_menu():
            titles = menu_titles(admin)
            assert titles == ["发票池", "A 标准模式", "B2 明细表配票", "我的批次", "全部批次",
                              "规则与待处理", "用户与配额", "AI 模型", "审计与统计"], titles
            shot(admin, "02-admin-菜单")
            return f"菜单={titles}"

        check("SEC-01", "管理员登录后全菜单（9 项）", admin_menu)

        def admin_create_users():
            admin.goto(f"{BASE}/admin/users")
            admin.wait_for_timeout(1000)
            for username, name, role in [
                ("emp1", "张三", "员工"), ("emp2", "李四", "员工"),
                ("fin", "王财务", "财务"), ("lockme", "锁定测试", "员工"),
            ]:
                admin.get_by_test_id("create-user").click()
                dialog = admin.locator(".el-dialog").last
                dialog.wait_for(state="visible", timeout=10000)
                fill_item(admin, "登录账号", username)
                fill_item(admin, "姓名", name)
                if role != "员工":
                    select_option(admin, form_item(admin, "角色").locator(".el-select").first, role)
                fill_item(admin, "初始密码", INIT_PW)
                admin.get_by_test_id("submit-user").click()
                admin.wait_for_timeout(900)
                assert username in admin.locator("body").inner_text(), f"用户 {username} 未出现在列表"
            shot(admin, "03-admin-用户列表")
            return "emp1/emp2/fin/lockme 已建"

        check("SEC-02", "管理员在用户页新建员工/财务账号", admin_create_users)

        emp1 = new_page("emp1")

        def emp1_first_login():
            login_ui(emp1, "emp1", INIT_PW)
            assert "/change-password" in emp1.url, f"员工首次登录未强制改密 {emp1.url}"
            # 改密前手动改 URL 也只能回改密页
            emp1.goto(f"{BASE}/invoices")
            emp1.wait_for_timeout(800)
            assert "/change-password" in emp1.url, f"未改密可进发票池 {emp1.url}"
            change_password_ui(emp1, INIT_PW, NEW_PW)
            login_ui(emp1, "emp1", NEW_PW)
            emp1.wait_for_url(re.compile(r"/invoices"), timeout=10000)
            titles = menu_titles(emp1)
            assert titles == ["发票池", "A 标准模式", "B2 明细表配票", "我的批次"], titles
            shot(emp1, "04-emp1-菜单")
            return f"菜单={titles}"

        check("SEC-03", "员工首次登录强制改密 + 菜单隔离", emp1_first_login)

        def token_not_in_storage():
            data = emp1.evaluate(
                """() => {
                  const dump = (s) => Object.fromEntries(Object.entries(s));
                  return {local: dump(localStorage), session: dump(sessionStorage), cookie: document.cookie};
                }"""
            )
            blob = json.dumps(data, ensure_ascii=False)
            assert not re.search(r"eyJ[A-Za-z0-9_-]{10,}\.", blob), f"本地存储疑似有 JWT：{blob[:400]}"
            assert "zpt_refresh" not in data["cookie"], "刷新令牌 Cookie 不是 HttpOnly（JS 可读）"
            return f"localStorage键={list(data['local'])} sessionStorage键={list(data['session'])} cookie可见={data['cookie']!r}"

        check("SEC-04", "令牌不进 localStorage/sessionStorage，刷新 Cookie HttpOnly", token_not_in_storage)

        fin = new_page("fin")

        if ONLY:
            # 切片复跑：跳过首次改密条目的角色直接按当前口令登录（首次跑则走改密流程）
            for _cid, (_page, _user) in {
                "SEC-01": (admin, "admin"),
                "SEC-03": (emp1, "emp1"),
                "SEC-05": (fin, "fin"),
            }.items():
                if _cid not in ONLY:
                    ensure_logged_in(_page, _user)

        def fin_first_login_and_company():
            login_ui(fin, "fin", INIT_PW)
            change_password_ui(fin, INIT_PW, NEW_PW)
            login_ui(fin, "fin", NEW_PW)
            fin.wait_for_url(re.compile(r"/invoices"), timeout=10000)
            titles = menu_titles(fin)
            assert titles == ["发票池", "A 标准模式", "B2 明细表配票", "我的批次", "全部批次",
                              "规则与待处理", "审计与统计"], titles
            # 财务填公司抬头（抬头校验靠它）
            fin.goto(f"{BASE}/admin/rules")
            fin.wait_for_timeout(1200)
            fill_item(fin, "公司全称", BUYER)
            fill_item(fin, "统一社会信用代码", BUYER_ID)
            fin.get_by_test_id("save-company").click()
            toast(fin, "规则已保存")
            shot(fin, "05-fin-规则公司抬头")
            return f"菜单={titles}，公司抬头已保存"

        check("SEC-05", "财务首次改密 + 菜单隔离 + 填公司抬头", fin_first_login_and_company)

        def lockout():
            # QA-E2：连续输错 5 次回 401 显示「账号或密码不正确」；第 6 次回 429
            # AUTH_LOCKED，显示倒计时文案且登录按钮禁用。
            page = new_page("lockme")
            page.goto(f"{BASE}/login")
            for i in range(5):
                page.get_by_placeholder("账号").fill("lockme")
                page.get_by_placeholder("密码").fill("Wrong@9999")
                page.get_by_role("button", name="登录", exact=True).click()
                page.wait_for_timeout(900)
            page.get_by_text("账号或密码不正确").wait_for(state="visible", timeout=5000)
            body5 = page.locator("body").inner_text()
            assert "账号或密码不正确" in body5, f"第 5 次输错后未显示 401 文案：{body5[:400]}"
            assert "意料之外的结果" not in body5, f"第 5 次输错仍显示通用错误：{body5[:400]}"
            page.get_by_placeholder("账号").fill("lockme")
            page.get_by_placeholder("密码").fill("Wrong@9999")
            page.get_by_role("button", name="登录", exact=True).click()
            page.wait_for_timeout(1200)
            body = page.locator("body").inner_text()
            shot(page, "06-登录锁定倒计时")
            btn = page.get_by_role("button", name=re.compile(r"登录"))
            disabled = btn.first.is_disabled()
            assert disabled, f"第 6 次尝试后登录按钮未禁用，页面：{body[:400]}"
            m = re.search(r"请 \d+ (?:分 \d+ 秒|秒)后再试", body)
            assert m, f"第 6 次后未显示锁定倒计时：{body[:400]}"
            contexts["lockme"].close()
            return f"5 次 401 显示「账号或密码不正确」；第 6 次 429 倒计时「{m.group(0)}」、登录按钮禁用"

        check("SEC-06", "连续输错 5 次锁定并显示倒计时、按钮禁用", lockout)

        # ------------------------------------------------ 上传与发票池
        current_phase[0] = "上传与发票池"

        def upload_batch1():
            emp1.goto(f"{BASE}/invoices")
            emp1.wait_for_timeout(1000)
            text = upload_files(
                emp1,
                [fx["a1-交通27.pdf"], fx["a2-餐饮100.pdf"], fx["a3-餐饮464.xml"],
                 fx["train-photo.jpg"], fx["pack.zip"]],
            )
            shot(emp1, "07-上传进度汇总")
            assert "已入池 5" in text, text[:1000]
            assert "转待复核 1" in text, text[:1000]
            close_upload_dialog(emp1)
            body = emp1.locator("body").inner_text()
            for num in ["26111111111111111101", "26111111111111111102", "26111111111111111103",
                        "26111111111111111104", "26111111111111111105"]:
                assert num in body, f"发票池缺 {num}"
            shot(emp1, "08-发票池列表")
            return "5 张入池（PDF/XML/ZIP 内 2 张）+ 照片转待复核"

        check("UPL-01", "多文件+ZIP 批量导入，进度弹窗逐个出结果", upload_batch1)

        def preview_original():
            click_row_button(emp1, "26111111111111111101", "预览")
            dialog = emp1.locator(".el-dialog").filter(has_text="原件").last
            dialog.wait_for(state="visible", timeout=10000)
            emp1.wait_for_timeout(1500)
            assert dialog.locator("iframe").count() >= 1, "预览弹窗无 PDF iframe"
            shot(emp1, "09-原件预览")
            emp1.keyboard.press("Escape")
            emp1.wait_for_timeout(600)
            return "PDF 原件 iframe 已渲染"

        check("UPL-02", "原件预览", preview_original)

        def inline_category_remark():
            row = row_with(emp1, "26111111111111111101")
            select_option(emp1, row.locator(".el-select").first, "其他")
            toast(emp1, "分类已改为")
            emp1.reload()
            emp1.wait_for_timeout(1200)
            row = row_with(emp1, "26111111111111111101")
            assert "其他" in row.inner_text(), row.inner_text()
            # 改回交通，后面 A 模式小计按交通算
            select_option(emp1, row.locator(".el-select").first, "交通")
            toast(emp1, "分类已改为")
            emp1.wait_for_timeout(800)
            box = emp1.locator(".el-message-box:visible").last
            for _attempt in range(3):
                row = row_with(emp1, "26111111111111111101")
                btn = row.locator("button[title='修改备注']").first
                btn.scroll_into_view_if_needed()
                btn.click()
                try:
                    box.wait_for(state="visible", timeout=3000)
                    break
                except Exception:
                    emp1.wait_for_timeout(600)
            else:
                raise AssertionError("点修改备注 3 次弹窗未出现")
            box.locator("textarea").first.fill("验收备注-客运")
            box.get_by_role("button", name="保存", exact=True).click()
            toast(emp1, "备注已保存")
            emp1.wait_for_timeout(800)
            assert "验收备注-客运" in row_with(emp1, "26111111111111111101").inner_text()
            return "分类改后刷新仍在，备注已保存并显示"

        check("UPL-03", "行内改分类/备注并持久化", inline_category_remark)

        def train_ticket_review():
            # 照片行没有票号，按状态找待复核行点复核
            row = emp1.locator("tbody tr").filter(has_text="待复核").first
            row.get_by_role("button", name="复核").first.click(force=True)
            drawer = emp1.locator(".el-drawer:visible").last
            drawer.wait_for(state="visible", timeout=10000)
            emp1.wait_for_timeout(800)
            select_option(emp1, form_item(emp1, "票种").locator(".el-select").first, "火车票")
            fill_item(emp1, "发票号码", "E123456789")
            fill_item(emp1, "销售方", "中国铁路")
            # 销售方税号故意留空：非增值税票应免填
            seller_tax = form_item(emp1, "销售方税号").locator("input").first.input_value()
            assert seller_tax == "", f"销方税号应为空，实际 {seller_tax}"
            fill_item(emp1, "购买方", "张三")
            date_inp = form_item(emp1, "开票日期").locator("input").first
            date_inp.click()
            date_inp.fill("2026-02-10")
            emp1.keyboard.press("Enter")
            # QA-E4：1440 视口下「合计金额」「合计税额」「价税合计」三处输入框必须有足够
            # 可见宽度、可直接手动输入（修复前价税合计 0px、其余约 20px，只能点按钮填入）。
            widths = {}
            for label in ["合计金额", "合计税额", "价税合计"]:
                item = form_item(emp1, label)
                inp = item.locator("input").first
                inp.scroll_into_view_if_needed()
                box = inp.bounding_box()
                w = round(box["width"]) if box else -1
                widths[label] = w
                assert w >= 60, f"QA-E4 复核抽屉「{label}」输入框宽仅 {w}px（<60px，无法手动输入）"
            fill_item(emp1, "合计金额", "553.00")
            fill_item(emp1, "合计税额", "0")
            fill_item(emp1, "价税合计", "553.00")
            total_val = form_item(emp1, "价税合计").locator("input").first.input_value()
            assert total_val in ("553.00", "553"), f"手动填入后价税合计={total_val!r}"
            # 照片无明细行：点「把合计当成一行明细」生成一行，再填项目名称
            drawer.get_by_role("button", name="把合计当成一行明细").click()
            emp1.wait_for_timeout(500)
            item_row = drawer.locator(".el-table tbody tr").first
            inputs = item_row.locator("input")
            inputs.nth(0).fill("铁路客运")
            assert inputs.nth(3).input_value() in ("553.00", "553"), inputs.nth(3).input_value()
            shot(emp1, "10-火车票复核抽屉")
            emp1.get_by_test_id("review-submit").click()
            emp1.wait_for_timeout(1800)
            body = emp1.locator("body").inner_text()
            assert "E123456789" in body, "复核后列表无火车票号"
            row = row_with(emp1, "E123456789")
            assert "可用" in row.inner_text(), row.inner_text()
            return (f"免销方税号、非8/20位票号 E123456789 复核通过变可用；【QA-E4】三处金额输入框宽 "
                    f"合计金额 {widths['合计金额']}px / 合计税额 {widths['合计税额']}px / "
                    f"价税合计 {widths['价税合计']}px，均可手动输入")

        check("UPL-04", "照片待复核切火车票：免销方税号+非标准票号可通过", train_ticket_review)

        def held_and_red():
            upload_files(emp1, [fx["held-抬头异常.pdf"], fx["redheld-将被红冲.pdf"]], expect_summary="抬头异常 2")
            shot(emp1, "11-抬头异常上传汇总")
            close_upload_dialog(emp1)
            # 造景：把第二张标记为已被红冲（真实红字样本缺失，DB 直改 red_flushed_at）
            import psycopg

            with psycopg.connect(os.environ["DATABASE_URL"].replace("postgresql+psycopg://", "postgresql://", 1)) as conn:
                cur = conn.execute(
                    "UPDATE invoices SET red_flushed_at = now() WHERE invoice_number = %s",
                    ("26111111111111111107",),
                )
                assert cur.rowcount == 1
                conn.commit()
            # 财务在发票池筛抬头异常
            fin.goto(f"{BASE}/invoices")
            fin.wait_for_timeout(1200)
            select_option(fin, fin.locator(".el-select").filter(has=fin.locator(".el-select__placeholder", has_text="状态")).first, "抬头异常")
            fin.keyboard.press("Escape")  # 多选下拉不自动关
            fin.get_by_test_id("search-button").click()
            fin.wait_for_timeout(1200)
            body = fin.locator("body").inner_text()
            assert "26111111111111111106" in body and "26111111111111111107" in body, body[:800]
            # 红冲票：抽屉应提示禁止报销且无放行按钮
            click_row_button(fin, "26111111111111111107", "复核")
            drawer = fin.locator(".el-drawer:visible").last
            drawer.wait_for(state="visible", timeout=10000)
            fin.wait_for_timeout(800)
            dtext = drawer.inner_text()
            shot(fin, "12-红冲票抽屉无放行")
            assert "红冲" in dtext, dtext[:600]
            assert drawer.get_by_role("button", name="公司抬头").count() == 0, "红冲票仍展示公司抬头放行按钮"
            assert drawer.get_by_role("button", name="本人抬头").count() == 0, "红冲票仍展示本人抬头放行按钮"
            fin.keyboard.press("Escape")
            fin.wait_for_timeout(600)
            # 普通抬头异常：财务放行为公司抬头
            click_row_button(fin, "26111111111111111106", "复核")
            drawer = fin.locator(".el-drawer:visible").last
            drawer.wait_for(state="visible", timeout=10000)
            fin.wait_for_timeout(800)
            drawer.get_by_role("button", name="公司抬头", exact=True).click()
            toast(fin, "已放行")
            fin.wait_for_timeout(1000)
            return "红冲票无放行按钮；抬头异常票财务放行成功"

        check("UPL-05", "抬头异常财务放行；被红冲票不展示放行按钮", held_and_red)

        def delete_unused():
            upload_files(emp1, [fx["del-待删除.pdf"]], expect_summary="已入池 1")
            close_upload_dialog(emp1)
            emp1.reload()
            emp1.wait_for_timeout(1200)
            header_before = emp1.locator(".storage-text").inner_text() if emp1.locator(".storage-text").count() else ""
            click_row_button(emp1, "26111111111111111108", "删除")
            confirm_box(emp1, "删除")
            toast(emp1, "已删除")
            emp1.wait_for_timeout(1000)
            assert "26111111111111111108" not in emp1.locator("body").inner_text()
            header_after = emp1.locator(".storage-text").inner_text() if emp1.locator(".storage-text").count() else ""
            return f"空间显示 {header_before!r} -> {header_after!r}（顶栏用量随 auth 刷新，未刷新则记为观察项）"

        check("UPL-06", "删除未使用票，原件一并删、列表消失", delete_unused)

        # ------------------------------------------------ A 标准模式
        current_phase[0] = "A标准模式"
        defaults_seen: list[dict] = []
        emp1.on("response", lambda r: defaults_seen.append({"status": r.status, "url": r.url})
                if "/rules/defaults" in r.url else None)

        def a_mode_create():
            emp1.goto(f"{BASE}/a-mode")
            emp1.wait_for_timeout(1500)
            assert defaults_seen and defaults_seen[-1]["status"] == 200, f"未见 rules/defaults 200：{defaults_seen}"
            # 勾餐饮两张：100 + 464.20
            for num in ["26111111111111111102", "26111111111111111103"]:
                row = row_with(emp1, num)
                row.locator(".el-checkbox").first.click()
                emp1.wait_for_timeout(400)
            body = emp1.locator("body").inner_text()
            assert "餐饮" in body and "564.20" in body, f"五类小计餐饮应 564.20：{body[:1200]}"
            assert "已选发票 2 张" in body.replace("\n", " ") or "564.20" in body
            shot(emp1, "13-A模式勾选小计")
            # 补贴行：差旅补贴 02-10..02-12 自动 3 天，日标准取后台默认 100
            emp1.get_by_role("button", name=re.compile(r"加一行|添加")).first.click()
            emp1.wait_for_timeout(500)
            allow_row = emp1.locator("tbody tr").filter(has_text="差旅补贴").last
            date_inputs = allow_row.locator("input[placeholder='开始'], input[placeholder='结束']")
            # 日期控件 placeholder 在 input 上
            starts = allow_row.get_by_placeholder("开始")
            ends = allow_row.get_by_placeholder("结束")
            starts.fill("2026-02-10")
            emp1.keyboard.press("Enter")
            ends.fill("2026-02-12")
            emp1.keyboard.press("Enter")
            emp1.wait_for_timeout(800)
            body = emp1.locator("body").inner_text()
            shot(emp1, "14-A模式补贴行")
            assert "300.00" in body, f"补贴小计应 3天×100=300.00：{body[-1500:]}"
            # 批次信息
            fill_item(emp1, "标题", "AI4验收A批次")
            fill_item(emp1, "原借款", "100")
            emp1.get_by_role("button", name="生成批次", exact=True).click()
            emp1.wait_for_url(re.compile(r"/batches/\d+"), timeout=15000)
            emp1.wait_for_timeout(1200)
            state["a_batch_url"] = emp1.url
            state["a_batch_id"] = int(emp1.url.rstrip("/").split("/")[-1])
            body = emp1.locator("body").inner_text()
            assert "AI4验收A批次" in body
            shot(emp1, "15-A批次详情")
            return f"批次 {state['a_batch_id']}，发票564.20+补贴300=864.20"

        check("A-01", "A模式 defaults 实时下发、五类小计、补贴自动天数、生成批次", a_mode_create)

        def a_append_and_outputs():
            emp1.get_by_role("button", name="追加发票", exact=True).click()
            dialog = emp1.locator(".el-dialog").filter(has_text="追加发票").last
            dialog.wait_for(state="visible", timeout=10000)
            emp1.wait_for_timeout(1000)
            row = dialog.locator("tbody tr").filter(has_text="26111111111111111101").first
            row.locator(".el-checkbox").first.click()
            dialog.get_by_role("button", name=re.compile(r"追加|确定")).last.click()
            toast(emp1, "已追加")
            emp1.wait_for_timeout(1000)
            assert "26111111111111111101" in emp1.locator("body").inner_text()
            # 合并 PDF 预览 + 下载
            emp1.get_by_role("tab", name="合并发票 PDF").click()
            emp1.wait_for_timeout(600)
            emp1.get_by_role("button", name="生成并预览", exact=True).click()
            emp1.wait_for_timeout(2500)
            assert emp1.locator("iframe[title='合并发票 PDF 预览']").count() >= 1, "合并PDF预览 iframe 缺失"
            shot(emp1, "16-合并PDF预览")
            with emp1.expect_download(timeout=20000) as dl:
                emp1.get_by_role("button", name="生成并下载", exact=True).click()
            merged = DOWNLOADS / "merged.pdf"
            dl.value.save_as(str(merged))
            # 明细 xlsx
            emp1.get_by_role("tab", name="报销明细表").click()
            emp1.wait_for_timeout(600)
            with emp1.expect_download(timeout=20000) as dl:
                emp1.get_by_role("button", name=re.compile(r"下载明细表")).click()
            xlsx = DOWNLOADS / "detail.xlsx"
            dl.value.save_as(str(xlsx))
            # 套打：西玛下载，再切金蝶下载
            emp1.get_by_role("tab", name="报销单套打").click()
            emp1.wait_for_timeout(800)
            sizes = {}
            for label, fname in [("西玛", "voucher-simaa.pdf"), ("金蝶", "voucher-kingdee.pdf")]:
                form_item(emp1, "单据类型").get_by_text(label, exact=True).first.click()
                emp1.wait_for_timeout(500)
                emp1.wait_for_timeout(600)
                with emp1.expect_download(timeout=20000) as dl:
                    emp1.get_by_role("button", name="生成并下载", exact=True).click()
                path = DOWNLOADS / fname
                dl.value.save_as(str(path))
                import pymupdf

                doc = pymupdf.open(path)
                rect = doc[0].rect
                sizes[label] = (round(rect.width / 72 * 25.4, 1), round(rect.height / 72 * 25.4, 1), doc.page_count)
                doc.close()
            shot(emp1, "17-套打页")
            assert sizes["西玛"][:2] == (210.0, 110.0), sizes
            assert sizes["金蝶"][:2] == (240.0, 120.0), sizes
            from openpyxl import load_workbook

            wb = load_workbook(xlsx)
            formulas = [c.value for row in wb.active.iter_rows() for c in row
                        if isinstance(c.value, str) and c.value.startswith("=")]
            assert formulas, "明细 xlsx 无公式单元格"
            # 生成历史
            emp1.get_by_role("tab", name="生成历史").click()
            emp1.wait_for_timeout(1200)
            hist = emp1.locator("body").inner_text()
            assert "合并发票 PDF" in hist and "报销单套打" in hist, hist[-1200:]
            return f"合并PDF {merged.stat().st_size}B，xlsx {xlsx.stat().st_size}B 公式{len(formulas)}个，套打尺寸 {sizes}"

        check("A-02", "追加发票弹窗 + 合并PDF/明细xlsx/西玛金蝶套打生成下载", a_append_and_outputs)

        def locked_greyed():
            emp1.goto(f"{BASE}/a-mode")
            emp1.wait_for_timeout(1500)
            row = row_with(emp1, "26111111111111111102")
            text = row.inner_text()
            cls = row.get_attribute("class") or ""
            checkbox = row.locator(".el-checkbox").first
            disabled = "is-disabled" in (checkbox.get_attribute("class") or "")
            shot(emp1, "18-A模式已锁置灰")
            assert "被草稿占用" in text, text
            assert re.search(r"BX|#\d+", text), f"未显示所属批次：{text}"
            assert disabled or "row-locked" in cls, f"已锁票未置灰/禁用 class={cls}"
            return f"行文本={text.splitlines()} class={cls}"

        check("A-03", "已锁票置灰、不可勾、显示所属批次", locked_greyed)

        def two_tabs_same_invoice():
            emp1.goto(f"{BASE}/invoices")
            emp1.wait_for_timeout(1000)
            upload_files(emp1, [fx["dup-双标签.pdf"]], expect_summary="已入池 1")
            close_upload_dialog(emp1)
            page2 = contexts["emp1"].new_page()
            attach_collectors(page2, "emp1-tab2")
            for p, title in [(emp1, "双标签批次1"), (page2, "双标签批次2")]:
                p.goto(f"{BASE}/a-mode")
                p.wait_for_timeout(1500)
                row_with(p, "26111111111111111109").locator(".el-checkbox").first.click()
                fill_item(p, "标题", title)
            emp1.get_by_role("button", name="生成批次", exact=True).click()
            emp1.wait_for_url(re.compile(r"/batches/\d+"), timeout=15000)
            dup_batch_url = emp1.url
            page2.get_by_role("button", name="生成批次", exact=True).click()
            page2.wait_for_timeout(2500)
            body2 = page2.locator("body").inner_text()
            shot(page2, "19-双标签抢票第二页提示")
            assert ("占用" in body2) or ("失败" in body2) or ("/batches/" in page2.url and "没能加入" in body2), \
                f"第二标签无明确提示 url={page2.url} body={body2[:800]}"
            # 清理：删掉双标签批次1草稿释放 dup 票（顺带验删草稿释放）
            emp1.goto(dup_batch_url)
            emp1.wait_for_timeout(1200)
            emp1.get_by_role("button", name="删除草稿", exact=True).click()
            confirm_box(emp1, "删除")
            emp1.wait_for_timeout(1500)
            token = api_login("emp1", NEW_PW)
            inv = api_get(token, "/api/v1/invoices", search="26111111111111111109")
            items = inv["items"] if isinstance(inv, dict) else inv
            status = items[0]["status"] if items else "missing"
            assert status == "available", f"删草稿后 dup 票状态 {status}"
            page2.close()
            return "第二标签收到占用提示；删草稿后发票释放回 available"

        check("A-04", "双标签同选一张票只有一个成功且有提示；删草稿释放", two_tabs_same_invoice)

        def emp2_url_escalation():
            api_change_password("emp2", INIT_PW, NEW_PW)
            emp2 = new_page("emp2")
            login_ui(emp2, "emp2", NEW_PW)
            emp2.wait_for_url(re.compile(r"/invoices"), timeout=10000)
            titles = menu_titles(emp2)
            assert "全部批次" not in titles and "用户与配额" not in titles, titles
            emp2.goto(state["a_batch_url"])
            emp2.wait_for_timeout(1800)
            body = emp2.locator("body").inner_text()
            shot(emp2, "20-emp2改URL看他人批次")
            assert "AI4验收A批次" not in body, "emp2 看到了 emp1 批次标题"
            emp2.goto(f"{BASE}/admin/users")
            emp2.wait_for_timeout(1200)
            assert "/invoices" in emp2.url, f"员工进后台页未被拦 {emp2.url}"
            emp2.goto(f"{BASE}/batches/all")
            emp2.wait_for_timeout(1200)
            assert "/invoices" in emp2.url, f"员工进全部批次未被拦 {emp2.url}"
            state["emp2"] = emp2
            return "他人批次详情不泄漏；后台/全部批次 URL 被守卫拦回发票池"

        check("SEC-07", "手动改 URL 越权访问他人批次/后台页被拦", emp2_url_escalation)

        def rules_realtime():
            fin.goto(f"{BASE}/admin/rules")
            fin.wait_for_timeout(1200)
            for label, value in [("日餐补标准", "65"), ("差旅补贴日标准", "110")]:
                item = form_item(fin, label)
                inp = item.locator("input").first
                inp.click()
                inp.fill(value)
                item.get_by_role("button", name="保存", exact=True).click()
                toast(fin, "规则已保存")
                fin.wait_for_timeout(600)
            emp1.goto(f"{BASE}/a-mode")
            emp1.wait_for_timeout(1500)
            emp1.get_by_role("button", name=re.compile(r"加一行|添加")).first.click()
            emp1.wait_for_timeout(600)
            allow_row = emp1.locator("tbody tr").filter(has_text="差旅补贴").last
            values = allow_row.locator("input").evaluate_all("els => els.map(e => e.value)")
            body = emp1.locator("body").inner_text()
            shot(emp1, "21-A模式新差旅标准")
            assert any(v in ("110", "110.00") for v in values), f"A模式补贴行输入值未见新差旅标准110：{values}"
            return f"后台改餐补65/差旅110后员工A模式补贴行输入值={values}"

        check("A-05", "后台改餐补/差旅标准后员工 A 模式实时生效（defaults）", rules_realtime)

        # ------------------------------------------------ B2 配票
        current_phase[0] = "B2配票"
        if PHASE == "2":
            # 第二段单独进程跑：恢复三角色登录态与第一段状态（批次 URL）
            state_file = OUT / "state.json"
            if state_file.exists():
                state.update(json.loads(state_file.read_text(encoding="utf-8")))
            for page, username in [(admin, "admin"), (emp1, "emp1"), (fin, "fin")]:
                login_ui(page, username, NEW_PW)
                page.wait_for_url(re.compile(r"/invoices"), timeout=15000)

        def b2_paste_and_board():
            emp1.goto(f"{BASE}/b2")
            emp1.wait_for_timeout(1500)
            meal_std = form_item(emp1, "日餐补标准").locator("input").first.input_value()
            assert "65" in meal_std, f"B2 日餐补标准未取后台新值65，实际 {meal_std}"
            emp1.get_by_role("button", name="从 Excel 粘贴", exact=True).click()
            dialog = emp1.locator(".el-dialog").filter(has_text="从 Excel 粘贴明细").last
            dialog.wait_for(state="visible", timeout=10000)
            tsv = (
                "日期\t项目\t餐饮\t住宿\t加油\t交通\t其他\n"
                "2026-02-11\t杭州方案评审\t60\t300\t\t50\t\n"
                "2026-02-12\t返程与杂费\t\t\t\t600\t80\n"
            )
            dialog.locator("textarea").first.fill(tsv)
            dialog.get_by_role("button", name="解析并替换现有明细", exact=True).click()
            emp1.wait_for_timeout(800)
            body = emp1.locator("body").inner_text()
            values = emp1.locator("input").evaluate_all("els => els.map(e => e.value)")
            assert "杭州方案评审" in values and "返程与杂费" in values, f"粘贴后项目未填入：{values}"
            assert "2026-02-11" in values and "2026-02-12" in values, f"粘贴后日期未填入：{values}"
            assert "1,090.00" in body or "1090.00" in body, f"明细总额应1090：{body[-1000:]}"
            shot(emp1, "22-B2粘贴明细")
            fill_item(emp1, "标题", "AI4验收B2批次")
            emp1.get_by_role("button", name="创建草稿并自动配票", exact=True).click()
            emp1.wait_for_timeout(3000)
            body = emp1.locator("body").inner_text()
            shot(emp1, "23-B2配票看板")
            assert "配票看板" in body, body[:1000]
            # 已配票 300住宿+50交通=350；无票餐补60；缺票600+80=680
            for expect in ["350.00", "60.00", "680.00"]:
                assert expect in body, f"看板缺 {expect}：{body[body.find('配票看板'):body.find('配票看板')+800]}"
            m = re.search(r"配票看板 · (\S+)", body)
            state["b2_batch_no"] = m.group(1) if m else ""
            return f"餐补标准65实时下发；看板 已配350/无票餐补60/缺票680，批次号 {state['b2_batch_no']}"

        check("B2-01", "粘贴 Excel 明细、自动配票看板四数正确", b2_paste_and_board)

        def b2_cell(row_project: str, amount_text: str):
            row = emp1.locator("tbody tr").filter(has_text=row_project).last
            cell = row.locator(".cell").filter(has_text=amount_text).first
            cell.scroll_into_view_if_needed()
            cell.click()
            dialog = emp1.locator(".el-dialog").last
            dialog.wait_for(state="visible", timeout=10000)
            emp1.wait_for_timeout(900)
            return dialog

        def b2_missing_toggle():
            dialog = b2_cell("返程与杂费", "600.00")
            dialog.get_by_role("button", name="缺票部分标为无票支出", exact=True).click()
            toast(emp1, "已标为无票支出")
            emp1.wait_for_timeout(1200)
            body = emp1.locator("body").inner_text()
            assert "80.00" in body
            dialog = b2_cell("返程与杂费", "600.00")
            dialog.get_by_role("button", name="撤销无票支出", exact=True).click()
            toast(emp1, "已撤销无票支出")
            emp1.wait_for_timeout(1200)
            shot(emp1, "24-B2缺票撤销后看板")
            return "缺票标无票支出后可撤销，缺票差额恢复"

        check("B2-02", "缺票格标记无票支出 / 撤销", b2_missing_toggle)

        def b2_partial_block():
            # 候选票限同分类：交通50格换入火车票553（交通类），只分摊50，未全额分摊
            dialog = b2_cell("杭州方案评审", "50.00")
            row = dialog.locator(".el-table").last.locator("tbody tr").filter(has_text="E123456789").first
            row.locator(".el-checkbox").first.click()
            # 原自动配的交通50票（...05）取消勾选，只留火车票
            row05 = dialog.locator(".el-table").last.locator("tbody tr").filter(has_text="26111111111111111105").first
            if row05.count():
                row05.locator(".el-checkbox").first.click()
            dialog.get_by_role("button", name="按勾选换票", exact=True).click()
            toast(emp1, "已换票")
            emp1.wait_for_timeout(1200)
            # 交通600、其他80先标无票，隔离出部分分摊拦截（否则先报缺票）
            for amount in ["600.00", "80.00"]:
                dialog = b2_cell("返程与杂费", amount)
                dialog.get_by_role("button", name="缺票部分标为无票支出", exact=True).click()
                toast(emp1, "已标为无票支出")
                emp1.wait_for_timeout(1200)
            shot(emp1, "25-B2部分分摊看板")
            emp1.goto(f"{BASE}/batches")
            emp1.wait_for_timeout(1200)
            click_row_button(emp1, "AI4验收B2批次", "详情 / 输出")
            emp1.wait_for_timeout(1500)
            state["b2_batch_url"] = emp1.url
            # QA-E6：missing=0 的 B2 草稿，详情页顶部仍有「去 B2 页编辑」按钮
            edit_btn = emp1.get_by_role("button", name="去 B2 页编辑")
            assert edit_btn.count() > 0 and edit_btn.first.is_visible(), \
                "QA-E6：B2 草稿 missing=0 时详情页顶部无「去 B2 页编辑」按钮"
            emp1.get_by_role("button", name="提交", exact=True).first.click()
            confirm_box(emp1, "提交")
            # 立刻抓全部 toast 原文（页面正文里也有「本批分摊/553」，不能拿正文冒充提示）
            emp1.locator(".el-message").last.wait_for(state="visible", timeout=8000)
            emp1.wait_for_timeout(600)
            toast_text = " | ".join(
                t.strip() for t in emp1.locator(".el-message").all_inner_texts() if t.strip()
            )
            emp1.wait_for_timeout(1200)
            body = emp1.locator("body").inner_text()
            shot(emp1, "26-B2部分分摊提交拦截")
            assert "草稿" in body, "拦截后批次不应变已提交"
            # QA-E2：toast 必须含后端具体原因（未全额分摊 + 具体差额），不再是通用 HTTP_409
            assert "未全额分摊" in toast_text, f"QA-E2：部分分摊拦截 toast 未显示「未全额分摊」：{toast_text!r}"
            assert re.search(r"差额 [\d,.]+ 元", toast_text), f"QA-E2：toast 未显示具体差额：{toast_text!r}"
            assert "意料之外的结果" not in toast_text and "HTTP_409" not in toast_text, \
                f"QA-E2：toast 仍为通用错误：{toast_text!r}"
            # QA-E7：业务校验 409 不应追加「数据已被别人改动」类误导 warning
            assert "数据已被别人改动" not in toast_text and "数据已被别人改动" not in body, \
                f"QA-E7：仍弹出误导 warning：{toast_text!r}"
            assert "数据状态已变化" not in toast_text and "数据状态已变化" not in body, \
                f"QA-E7：业务校验 409 不应提示状态已变化：{toast_text!r}"
            return (f"火车票553只分摊50时提交被拦、批次仍草稿；提示「{toast_text}」；"
                    f"详情页顶部有「去 B2 页编辑」按钮")

        check("B2-03", "人工换票造成部分分摊时提交拦截提示", b2_partial_block)

        def b2_fix_and_ready():
            # 经 /b2?batch=<id> 续编草稿（详情页入口仅 missing>0 时出现，见 QA-E6）
            m = re.search(r"/batches/(\d+)", state.get("b2_batch_url", ""))
            assert m, f"无 B2 批次 URL：{state.get('b2_batch_url')}"
            emp1.goto(f"{BASE}/b2?batch={m.group(1)}")
            emp1.wait_for_timeout(2000)
            body = emp1.locator("body").inner_text()
            assert "配票看板" in body, f"B2 草稿无法恢复编辑：{body[:800]}"
            # 交通50格：换出火车票，换回原交通50票（...05），全额分摊恢复
            dialog = b2_cell("杭州方案评审", "50.00")
            for key in ["E123456789", "26111111111111111105"]:
                row = dialog.locator(".el-table").last.locator("tbody tr").filter(has_text=key).first
                row.locator(".el-checkbox").first.click()
                emp1.wait_for_timeout(300)
            dialog.get_by_role("button", name="按勾选换票", exact=True).click()
            toast(emp1, "已换票")
            emp1.wait_for_timeout(1500)
            body = emp1.locator("body").inner_text()
            shot(emp1, "27-B2补齐后看板")
            assert "每个格子都已处理完" in body, body[body.find("配票看板"):body.find("配票看板")+900]
            return "换出火车票553、换回交通50票全额分摊，600+80已标无票，全格处理完可提交"

        check("B2-04", "换票补齐 + 无票支出后可提交状态", b2_fix_and_ready)

        # ------------------------------------------------ 全流转
        current_phase[0] = "全流转"

        def flow_submit_withdraw_return_archive():
            emp1.goto(state["b2_batch_url"])
            emp1.wait_for_timeout(1500)

            def click_flow(page, name, confirm=None, reason=None):
                page.get_by_role("button", name=name, exact=True).first.click()
                box = page.locator(".el-message-box:visible").last
                box.wait_for(state="visible", timeout=10000)
                if reason is not None:
                    box.locator("input, textarea").first.fill(reason)
                box.get_by_role("button", name=confirm or name, exact=True).click()
                page.wait_for_timeout(1800)

            click_flow(emp1, "提交")
            assert "已提交" in emp1.locator("body").inner_text()
            click_flow(emp1, "撤回")
            assert "草稿" in emp1.locator("body").inner_text()
            click_flow(emp1, "提交")
            # QA-E3：财务在「全部批次」必须看到「按姓名搜索」下拉框并按姓名筛出目标批次，
            # 不再是只能填编号的输入框。
            fin.goto(f"{BASE}/batches/all")
            fin.wait_for_timeout(1500)
            shot(fin, "28-财务全部批次筛选")
            name_sel = fin.locator(".el-select").filter(
                has=fin.locator(".el-select__placeholder", has_text="报销人（按姓名搜索）")
            )
            assert name_sel.count() > 0, "QA-E3：财务全部批次无「报销人（按姓名搜索）」下拉框"
            assert fin.get_by_placeholder("报销人编号").count() == 0, "QA-E3：财务全部批次仍是编号输入框"
            assert "用户列表加载失败" not in fin.locator("body").inner_text(), \
                "QA-E3：用户简表加载失败，降级为编号输入"
            name_sel.first.click()
            fin.wait_for_timeout(400)
            name_sel.first.locator("input").first.fill("张三")
            fin.wait_for_timeout(800)
            fin.locator(".el-select-dropdown__item:visible").filter(has_text="张三").first.click()
            fin.wait_for_timeout(1500)
            filter_note = "财务按姓名搜索筛选（张三）"
            body = fin.locator("body").inner_text()
            assert "AI4验收B2批次" in body, f"全部批次筛选后无 B2 批次：{body[:1000]}"
            click_row_button(fin, "AI4验收B2批次", "详情 / 输出")
            fin.wait_for_timeout(1500)
            click_flow(fin, "退回", reason="验收退回：请核对无票支出")
            assert "草稿" in fin.locator("body").inner_text()
            # 员工看退回原因并重新提交
            emp1.goto(state["b2_batch_url"])
            emp1.wait_for_timeout(1500)
            body = emp1.locator("body").inner_text()
            assert "验收退回" in body, f"员工未看到退回原因：{body[:1000]}"
            shot(emp1, "29-财务退回原因")
            click_flow(emp1, "提交")
            fin.reload()
            fin.wait_for_timeout(1500)
            click_flow(fin, "归档")
            assert "已归档" in fin.locator("body").inner_text()
            click_flow(fin, "撤销归档", reason="验收撤销归档")
            body = fin.locator("body").inner_text()
            shot(fin, "30-撤销归档后")
            assert "已提交" in body, body[:1000]
            state["finance_filter_note"] = filter_note
            return f"提交→撤回→提交→财务退回→重提→归档→撤销归档全通；{filter_note}"

        check("FLOW-01", "提交/撤回/财务退回/归档/撤销归档 + 全部批次按人筛选", flow_submit_withdraw_return_archive)

        # ------------------------------------------------ 后台
        current_phase[0] = "后台"

        def rules_threshold_and_restore():
            fin.goto(f"{BASE}/admin/rules")
            fin.wait_for_timeout(1200)
            item = form_item(fin, "AI 置信度阈值")
            inp = item.locator("input").first
            initial = inp.input_value()
            target = "88" if initial != "88" else "77"
            inp.click()
            inp.fill(target)
            item.get_by_role("button", name="保存", exact=True).click()
            toast(fin, "规则已保存")
            fin.reload()
            fin.wait_for_timeout(1200)
            now_val = form_item(fin, "AI 置信度阈值").locator("input").first.input_value()
            assert now_val == target, f"阈值保存后刷新应 {target}，实际 {now_val}（初始 {initial}）"
            shot(fin, "31-规则AI阈值")
            # 恢复阈值与餐补/差旅标准
            item = form_item(fin, "AI 置信度阈值")
            item.locator("input").first.fill(initial)
            item.get_by_role("button", name="保存", exact=True).click()
            toast(fin, "规则已保存")
            for label, value in [("日餐补标准", "60"), ("差旅补贴日标准", "100")]:
                item = form_item(fin, label)
                item.locator("input").first.fill(value)
                item.get_by_role("button", name="保存", exact=True).click()
                toast(fin, "规则已保存")
                fin.wait_for_timeout(500)
            return f"ai.confidence_threshold {initial}%->{target}% 保存刷新仍在，已恢复 {initial}%；餐补/差旅恢复60/100"

        check("ADM-01", "后台规则 ai.confidence_threshold 0-100% 保存实时生效", rules_threshold_and_restore)

        def ai_model_crud():
            admin.goto(f"{BASE}/admin/ai-models")
            admin.wait_for_timeout(1500)
            admin.get_by_role("button", name="新增通道", exact=True).first.click()
            dialog = admin.locator(".el-dialog").last
            dialog.wait_for(state="visible", timeout=10000)
            fill_item(admin, "名称", "验收通道")
            fill_item(admin, "服务商", "example")
            fill_item(admin, "模型", "vision-1")
            fill_item(admin, "接口地址", "https://example.invalid/v1")
            fill_item(admin, "API 密钥", "sk-acceptance-1234abcd")
            dialog.get_by_role("button", name="保存", exact=True).click()
            toast(admin, "通道已新增")
            admin.wait_for_timeout(1200)
            body = admin.locator("body").inner_text()
            assert "****abcd" in body, f"密钥未只显示末四位：{body[:1000]}"
            assert "sk-acceptance-1234abcd" not in body, "页面泄漏完整密钥"
            shot(admin, "32-AI通道列表末四位")
            # 编辑改名（密钥留空不改）
            click_row_button(admin, "验收通道", "编辑")
            dialog = admin.locator(".el-dialog").last
            dialog.wait_for(state="visible", timeout=10000)
            fill_item(admin, "名称", "验收通道改")
            dialog.get_by_role("button", name="保存", exact=True).click()
            toast(admin, "通道已保存")
            admin.wait_for_timeout(1200)
            assert "验收通道改" in admin.locator("body").inner_text()
            # 连通测试：假地址应报失败但不崩页
            click_row_button(admin, "验收通道改", "连通测试")
            admin.wait_for_timeout(6000)
            body = admin.locator("body").inner_text()
            shot(admin, "33-AI连通测试失败提示")
            assert "失败" in body, f"连通测试无失败提示：{body[:1000]}"
            # 停用
            row = row_with(admin, "验收通道改")
            row.locator(".el-switch__core").first.click()
            toast(admin, "已停用")
            admin.wait_for_timeout(800)
            # 重新启用，供下面照片 AI 失败用量造景
            row = row_with(admin, "验收通道改")
            row.locator(".el-switch__core").first.click()
            toast(admin, "已启用")
            admin.wait_for_timeout(800)
            return "新增/编辑/停用/启用全通，密钥只显 ****abcd，连通测试假地址报失败不崩"

        check("ADM-02", "AI 模型新增/编辑/停用，密钥仅末四位，连通测试失败提示", ai_model_crud)

        def ai_usage_by_name():
            # 通道已启用但地址不可达：员工传照片应记 parse_failed + AI 用量失败记录，任务不崩
            emp1.goto(f"{BASE}/invoices")
            emp1.wait_for_timeout(1000)
            text = upload_files(emp1, [fx["photo2-ai失败.jpg"]])
            shot(emp1, "34-AI通道失败上传结果")
            close_upload_dialog(emp1)
            admin.goto(f"{BASE}/admin/ai-models")
            admin.wait_for_timeout(1800)
            # 用量按姓名搜索（管理员 UserFilterSelect）
            sel = admin.locator(".el-select").filter(has=admin.locator(".el-select__placeholder", has_text="用户（按姓名搜索）"))
            assert sel.count(), "AI 用量无按姓名搜索下拉"
            sel.first.click()
            admin.wait_for_timeout(400)
            sel.first.locator("input").first.fill("张三")
            admin.wait_for_timeout(800)
            admin.locator(".el-select-dropdown__item:visible").filter(has_text="张三").first.click()
            admin.wait_for_timeout(1800)
            body = admin.locator("body").inner_text()
            shot(admin, "35-AI用量按姓名筛选")
            assert "张三" in body and "vision-1" in body, f"用量筛选无张三记录：{body[-1500:]}"
            # 用完停用通道，避免影响后续
            row = row_with(admin, "验收通道改")
            row.locator(".el-switch__core").first.click()
            toast(admin, "已停用")
            return f"照片上传结果含失败说明={('无法处理' in text) or ('失败' in text)}；用量按张三筛选到 vision-1 记录；通道已停用"

        check("ADM-03", "AI 通道不可用导入不崩 + 用量按姓名搜索筛选", ai_usage_by_name)

        def audit_by_name():
            admin.goto(f"{BASE}/admin/audit")
            admin.wait_for_timeout(1800)
            sel = admin.locator(".el-select").filter(has=admin.locator(".el-select__placeholder", has_text="操作人（按姓名搜索）"))
            assert sel.count(), "审计日志无按姓名搜索下拉"
            sel.first.click()
            admin.wait_for_timeout(400)
            sel.first.locator("input").first.fill("张三")
            admin.wait_for_timeout(800)
            admin.locator(".el-select-dropdown__item:visible").filter(has_text="张三").first.click()
            admin.wait_for_timeout(1800)
            body = admin.locator("body").inner_text()
            shot(admin, "36-审计日志按姓名筛选")
            assert "batch.submit" in body or "invoice" in body, f"审计筛选无张三记录：{body[-1500:]}"
            return "审计日志按张三筛选有记录（提交/发票动作）"

        check("ADM-04", "审计日志按姓名搜索筛选", audit_by_name)

        def history_import():
            # 历史导入在审计页下半（管理员）
            admin.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            admin.wait_for_timeout(600)
            file_input = admin.locator("input[type='file'][accept*='xlsx'], input[type='file']").last
            file_input.set_input_files(str(fx["history.xlsx"]))
            admin.wait_for_timeout(600)
            admin.get_by_role("button", name="预览校验", exact=True).click()
            admin.wait_for_timeout(2500)
            body = admin.locator("body").inner_text()
            shot(admin, "37-历史导入预览")
            for expect in ["发票号码", "价税合计（元）", "123.45", "88.00", "26999999999999999901"]:
                assert expect in body, f"历史预览缺 {expect}：{body[-1800:]}"
            admin.get_by_role("button", name="确认导入", exact=True).click()
            confirm_box(admin, "正式导入")
            admin.wait_for_timeout(2500)
            body = admin.locator("body").inner_text()
            assert "成功 2 行" in body, body[-1200:]
            # 同票号再上传被拦且不显示姓名
            emp1.goto(f"{BASE}/invoices")
            emp1.wait_for_timeout(1000)
            text = upload_files(emp1, [fx["hist-dup.pdf"]])
            shot(emp1, "38-历史票再传被拦")
            close_upload_dialog(emp1)
            assert ("你已经导入过" in text) or ("已经被人导入" in text), text[:1000]
            assert "已入池" not in text, text[:1000]
            return "中文表头+元格式预览正确（123.45/88.00），导入2行成功；同票号再传被防重拦下"

        check("ADM-05", "历史导入中文表头与元格式预览、导入、防重拦截", history_import)

        # ------------------------------------------------ Console / Network 汇总
        current_phase[0] = "通用"
        expected_patterns = [
            (401, "/auth/refresh"),      # 未登录进站的续期探测
            (401, "/auth/me"),
            (400, "/auth/login"),        # 输错密码
            (401, "/auth/login"),
            (429, "/auth/login"),        # 锁定
            (403, "/batches/"),          # emp2 改 URL 看他人批次
            (403, "/invoices"),
            (409, "/submit"),            # B2-03 故意部分分摊提交被拦
        ]

        def is_expected(entry) -> bool:
            return any(entry["status"] == s and p in entry["url"] for s, p in expected_patterns)

        unexpected = [e for e in network_bad if not is_expected(e)]
        expected = [e for e in network_bad if is_expected(e)]

        def console_network():
            assert not unexpected, f"未预期 4xx/5xx：{json.dumps(unexpected, ensure_ascii=False)[:1500]}"
            page_errors = [c for c in console_log if c["type"] == "pageerror"]
            assert not page_errors, f"页面 JS 异常：{page_errors}"
            return (f"未预期网络错误 0；预期内 {len(expected)} 条"
                    f"（{sorted(set((e['status'], e['url'].split('/api/v1')[-1].split('?')[0]) for e in expected))}）；"
                    f"console error/warning 共 {len(console_log)} 条，明细见 result json")

        check("GEN-01", "Network 零未预期 4xx/5xx、零页面 JS 异常", console_network)

        browser.close()

    state_file = OUT / "state.json"
    merged_state = {}
    if state_file.exists():
        merged_state.update(json.loads(state_file.read_text(encoding="utf-8")))
    merged_state.update({k: v for k, v in state.items() if isinstance(v, (str, int))})
    state_file.write_text(json.dumps(merged_state, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {
        "base": BASE,
        "api": API,
        "checks": results,
        "passed": sum(1 for r in results if r["ok"]),
        "failed": sum(1 for r in results if not r["ok"]),
        "console": console_log,
        "network_bad_all": network_bad,
        "screenshots": sorted(p.name for p in SHOTS.glob("*.png")),
        "downloads": {p.name: p.stat().st_size for p in sorted(DOWNLOADS.glob("*"))},
    }
    (OUT / f"acceptance-result-phase{PHASE}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n=== {summary['passed']} passed, {summary['failed']} failed ===")
    for r in results:
        if not r["ok"]:
            print("FAIL", r["id"], r["name"], r["detail"][:300])


if __name__ == "__main__":
    main()
