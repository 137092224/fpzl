"""链接取票验证：给一个发票链接，判断它属于哪一类；能取到票据文件就存下来并解析。

用法：
    python -I fetch_link.py <链接> [--out 目录] [--allow-private]

--allow-private 只用于本机测试，允许访问内网和本机地址；正常情况下只访问公网。

类别：
    file       链接直接就是票据文件（PDF / OFD / XML / 图片 / ZIP）
    page-link  网页，页面里有可直接下载的文件地址
    page-js    网页，要点按钮或执行脚本才下载，需按平台单独适配
    verify     网页，要求验证码、手机号或登录
    blocked    取不到：非公网地址、超时、大小或格式不符
"""
import hashlib
import io
import ipaddress
import re
import socket
import sys
import zipfile
from pathlib import Path
from urllib import error, parse, request

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent))  # 验证脚本目录，只为复用 parse_invoices
import parse_invoices as pi  # noqa: E402

MAX_BYTES = 20 * 1024 * 1024
TIMEOUT = 15
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"
VERIFY_HINTS = ("验证码", "手机号", "后四位", "后4位", "短信", "身份验证", "请登录")
EXT = {"pdf": "pdf", "ofd": "ofd", "xml": "xml", "zip": "zip", "image": "jpg"}


# ---------------------------------------------------------------- 安全：只替用户访问公网

def is_public(host: str) -> bool:
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    return bool(infos) and all(ipaddress.ip_address(i[4][0]).is_global for i in infos)


def allowed(url: str, allow_private: bool) -> bool:
    u = parse.urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    return allow_private or is_public(u.hostname)


class Guard(request.HTTPRedirectHandler):
    """每跳一次重定向都重新检查目标地址。"""
    allow_private = False
    max_redirections = 5

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl, self.allow_private):
            raise error.URLError("重定向到了非公网地址")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url: str) -> tuple[bytes, str]:
    if not allowed(url, Guard.allow_private):
        raise ValueError("不是公网的 http/https 地址")
    opener = request.build_opener(Guard())
    with opener.open(request.Request(url, headers={"User-Agent": UA}), timeout=TIMEOUT) as resp:
        data = resp.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("超过 20 MB")
        return data, resp.geturl()


# ---------------------------------------------------------------- 识别

def sniff(data: bytes) -> str:
    if data.startswith(b"%PDF"):
        return "pdf"
    if data[:4] == b"PK\x03\x04":
        try:
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
            return "ofd" if any(n.upper().endswith("OFD.XML") for n in names) else "zip"
        except zipfile.BadZipFile:
            return "zip"
    if data.lstrip()[:1] == b"<" and b"einvoice" in data[:4000].lower():
        return "xml"
    if data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8\xff"):
        return "image"
    head = data[:2000].lower()
    if b"<html" in head or head.lstrip().startswith(b"<!doctype html"):
        return "html"
    return "unknown"


def analyze_html(data: bytes, base_url: str) -> tuple[str, list[str]]:
    try:
        html = data.decode("utf-8")
    except UnicodeDecodeError:
        html = data.decode("gb18030", errors="replace")
    visible = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", html, flags=re.I)
    if any(h in visible for h in VERIFY_HINTS):
        return "verify", []
    found = re.findall(r"""(?:href|src|data-url|data-href|action)\s*=\s*["']([^"']+)["']""", html, flags=re.I)
    direct = [parse.urljoin(base_url, f) for f in found if re.search(r"\.(pdf|ofd|xml)(\?|#|$)", f, flags=re.I)]
    return ("page-link", direct[:3]) if direct else ("page-js", [])


def report_file(data: bytes, kind: str, out_dir: Path | None) -> None:
    print(f"     文件类型 {kind}，{len(data) / 1024:.0f} KB，SHA-256 前 12 位 {hashlib.sha256(data).hexdigest()[:12]}")
    if out_dir is None or kind not in ("pdf", "xml"):
        return
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"链接取票_{hashlib.sha256(data).hexdigest()[:12]}.{kind}"
    path.write_bytes(data)
    print(f"     已保存 {path}")
    info = pi.inspect_pdf(path) if kind == "pdf" else pi.inspect_xml(path)
    f = info["字段"]
    print(f"     解析：{info['票种']} | 号码 {f['发票号码']} | 开票日期 {f['开票日期']} | 价税合计 {f['价税合计(小写)']} | 勾稽 {f['勾稽']}")


def main() -> None:
    args = sys.argv[1:]
    Guard.allow_private = "--allow-private" in args
    if Guard.allow_private:
        args.remove("--allow-private")
    out_dir = None
    if "--out" in args:
        i = args.index("--out")
        out_dir = Path(args[i + 1])
        del args[i:i + 2]
    try:
        data, final = fetch(args[0])
    except Exception as e:  # 取不到就如实报告是哪一类原因
        print(f"类别: blocked（{e}）")
        return
    where = parse.urlparse(final)
    print(f"到达: {where.scheme}://{where.netloc}{where.path}")
    kind = sniff(data)
    if kind != "html":
        print(f"类别: file")
        report_file(data, kind, out_dir)
        return
    category, links = analyze_html(data, final)
    print(f"类别: {category}")
    if category == "page-link" and links:
        print(f"     页面里的文件地址数: {len(links)}，取第一个")
        try:
            file_data, _ = fetch(links[0])
        except Exception as e:
            print(f"     文件下载失败: {e}")
            return
        file_kind = sniff(file_data)
        if file_kind == "html":
            print("     第一个地址返回的还是网页，需要按平台适配")
            return
        report_file(file_data, file_kind, out_dir)


if __name__ == "__main__":
    main()
