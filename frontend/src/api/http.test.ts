// 验证 openapi-fetch 鉴权中间件（QA-E1）与错误信封保留（QA-E2），防止真实浏览器回归。
import { createPinia, setActivePinia } from "pinia";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { client, setAccessTokenProvider } from "@/api/client";
import { ApiError } from "@/api/errors";
import { api } from "@/api/http";
import { useAuthStore } from "@/stores/auth";

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json", ...headers },
  });
}

const DEMO_USER = {
  id: 1,
  username: "zhang",
  name: "张三",
  department: null,
  job_title: null,
  role: "employee" as const,
  is_active: true,
  must_change_password: false,
  storage_quota_bytes: 1024 * 1024,
  storage_used_bytes: 0,
};

describe("openapi-fetch 鉴权与错误信封（QA-E1 / QA-E2）", () => {
  beforeEach(() => {
    setActivePinia(createPinia());
  });

  afterEach(() => {
    setAccessTokenProvider(() => "");
    vi.restoreAllMocks();
  });

  it("QA-E1：登录后 api() 与 reloadUser() 自动带 Authorization，公开登录/续期接口不带，401 续期后用新令牌重试", async () => {
    const seen: Array<{ path: string; auth: string | null }> = [];
    let rulesCalls = 0;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const request = input instanceof Request ? input : new Request(input);
      const path = new URL(request.url).pathname;
      seen.push({ path, auth: request.headers.get("Authorization") });
      if (path === "/api/v1/auth/refresh") {
        // 首次启动时无 Cookie 返回 401；登录后遇到 401 触发续期返回新令牌
        return rulesCalls === 0
          ? jsonResponse({ code: "AUTH_FAILED", message: "未登录", detail: {} }, 401)
          : jsonResponse({ access_token: "tok-new", expires_in: 900, user: DEMO_USER });
      }
      if (path === "/api/v1/auth/login") {
        return jsonResponse({ access_token: "tok-123", expires_in: 900, user: DEMO_USER });
      }
      if (path === "/api/v1/auth/me") {
        return jsonResponse(DEMO_USER);
      }
      if (path === "/api/v1/rules/defaults") {
        rulesCalls += 1;
        if (rulesCalls === 1) {
          return jsonResponse({ code: "AUTH_FAILED", message: "令牌已失效", detail: {} }, 401);
        }
        return jsonResponse({ meal_rate_cents: 6000, meal_strategy: "A", travel_rate_cents: 10000 });
      }
      return jsonResponse({}, 404);
    });

    const auth = useAuthStore();
    await auth.start();
    await auth.login("zhang", "password123");
    const defaults = await api(() => client.GET("/api/v1/rules/defaults"));
    await auth.reloadUser();

    expect(defaults.meal_rate_cents).toBe(6000);
    expect(seen).toEqual([
      { path: "/api/v1/auth/refresh", auth: null },
      { path: "/api/v1/auth/login", auth: null },
      { path: "/api/v1/rules/defaults", auth: "Bearer tok-123" },
      { path: "/api/v1/auth/refresh", auth: null },
      { path: "/api/v1/rules/defaults", auth: "Bearer tok-new" },
      { path: "/api/v1/auth/me", auth: "Bearer tok-new" },
    ]);
  });

  it("QA-E2：login() 保留 401 AUTH_FAILED 与 429 AUTH_LOCKED 的 message 和 retry_after_seconds", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ code: "AUTH_FAILED", message: "账号或密码不正确", detail: {} }, 401),
    );
    const auth = useAuthStore();
    await expect(auth.login("zhang", "wrong")).rejects.toMatchObject({
      name: "ApiError",
      code: "AUTH_FAILED",
      status: 401,
      message: "账号或密码不正确",
    });

    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          code: "AUTH_LOCKED",
          message: "尝试次数过多，请 5 分钟后再试",
          detail: { retry_after_seconds: 299 },
        },
        429,
      ),
    );
    try {
      await auth.login("zhang", "wrong");
      expect.unreachable("应该抛出 ApiError");
    } catch (caught) {
      expect(caught).toBeInstanceOf(ApiError);
      const err = caught as ApiError;
      expect(err.code).toBe("AUTH_LOCKED");
      expect(err.status).toBe(429);
      expect(err.message).toBe("尝试次数过多，请 5 分钟后再试");
      expect(err.detail["retry_after_seconds"]).toBe(299);
    }
  });

  it("QA-E2：api() 保留 409 业务校验与 400 复核 problems 信封，不再退化成 HTTP_4xx", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ code: "AUTH_FAILED", message: "未登录", detail: {} }, 401),
    );
    fetchMock.mockResolvedValueOnce(
      jsonResponse({ access_token: "tok-456", expires_in: 900, user: DEMO_USER }),
    );
    const auth = useAuthStore();
    await auth.start();
    await auth.login("zhang", "password123");

    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          code: "INVOICE_NOT_FULLY_ALLOCATED",
          message: "有发票未全额分摊，不能提交",
          detail: {
            invoice_ids: [12],
            unallocated: [{ invoice_id: 12, allocated_cents: 5000, total_cents: 55300, diff_cents: 50300 }],
          },
        },
        409,
      ),
    );
    try {
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/submit", { params: { path: { batch_id: 1 } } }),
      );
      expect.unreachable("应该抛出 ApiError");
    } catch (caught) {
      expect(caught).toBeInstanceOf(ApiError);
      const err = caught as ApiError;
      expect(err.code).toBe("INVOICE_NOT_FULLY_ALLOCATED");
      expect(err.status).toBe(409);
      expect(err.message).toBe("有发票未全额分摊，不能提交");
      expect(err.detail["invoice_ids"]).toEqual([12]);
    }

    fetchMock.mockResolvedValueOnce(
      jsonResponse(
        {
          code: "VALIDATION_FAILED",
          message: "还有问题没解决，不能转为可用",
          detail: { problems: ["销售方名称缺失", "没有明细行"] },
        },
        400,
      ),
    );
    try {
      await api(() =>
        client.POST("/api/v1/invoices/{invoice_id}/review", {
          params: { path: { invoice_id: 9 } },
          body: { fields: {} },
        }),
      );
      expect.unreachable("应该抛出 ApiError");
    } catch (caught) {
      expect(caught).toBeInstanceOf(ApiError);
      const err = caught as ApiError;
      expect(err.code).toBe("VALIDATION_FAILED");
      expect(err.problems).toEqual(["销售方名称缺失", "没有明细行"]);
    }
  });
});
