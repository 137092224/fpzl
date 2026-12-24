// 带类型的接口客户端。路径、参数、响应的字段都来自 schema.d.ts（由后端的接口定义生成）。
// 这里只负责“怎么发请求”；带令牌、出错时抛统一错误在 http.ts 里
import createClient from "openapi-fetch";

import type { paths } from "./schema.d.ts";

export const client = createClient<paths>({
  // 接口定义里的路径本身就带 /api/v1 前缀，所以这里不写 baseUrl：页面和接口同源
  baseUrl: "",
  credentials: "same-origin", // 续期登录状态靠 Cookie，必须带上
});
