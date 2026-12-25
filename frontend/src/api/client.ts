// 带类型的接口客户端。路径、参数、响应的字段都来自 schema.d.ts（由后端的接口定义生成）。
// 通过中间件统一给需要登录的请求注入 Authorization 头，避免调用方遗漏（QA-E1）。
import createClient, { type Middleware } from "openapi-fetch";

import type { paths } from "./schema.d.ts";

let tokenProvider: () => string = () => "";

/** 由 auth store 在初始化时注册当前内存访问令牌的读取函数，避免模块循环初始化 */
export function setAccessTokenProvider(provider: () => string): void {
  tokenProvider = provider;
}

const PUBLIC_AUTH_PATHS = new Set(["/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout"]);

const authMiddleware: Middleware = {
  onRequest({ request }) {
    const pathname = new URL(request.url, "http://localhost").pathname;
    if (PUBLIC_AUTH_PATHS.has(pathname)) return request;
    const token = tokenProvider();
    if (token && !request.headers.has("Authorization")) {
      request.headers.set("Authorization", `Bearer ${token}`);
    }
    return request;
  },
};

export const client = createClient<paths>({
  // 浏览器里接口路径本身带 /api/v1 前缀且与页面同源，留空即可；Node/Vitest 测试环境无 window.location，用占位基址保证 Request 构造合法
  baseUrl: typeof window === "undefined" ? "http://localhost" : "",
  credentials: "same-origin", // 续期登录状态靠 Cookie，必须带上
  // 动态委托给 globalThis.fetch，避免模块导入时写死引用，方便单测拦截真实请求
  fetch: (request: Request) => globalThis.fetch(request),
});

client.use(authMiddleware);
