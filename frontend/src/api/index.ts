// 页面上用的接口函数，按业务分组。每个函数就是“带类型的客户端调用 + 统一的令牌和错误处理”，
// 参数和返回值的类型都来自 schema.d.ts，改了后端接口、重新生成类型之后，对不上的地方在编译时就会报错。
import type { components, paths } from "@/api/schema.d.ts";

import { client } from "@/api/client";
import { ApiError, toApiError } from "@/api/errors";
import { api, authorizedFetch } from "@/api/http";

type Schemas = components["schemas"];
type ListInvoicesQuery = NonNullable<paths["/api/v1/invoices"]["get"]["parameters"]["query"]>;
type ListUsersQuery = NonNullable<paths["/api/v1/admin/users"]["get"]["parameters"]["query"]>;
type Schema<K extends keyof Schemas> = Schemas[K];
export type InvoiceSummary = Schema<"InvoiceSummary">;
export type InvoiceDetail = Schema<"InvoiceDetail">;
export type InvoiceFields = Schema<"InvoiceFields">;
export type InvoiceItemFields = Schema<"InvoiceItemFields">;
export type InvoiceStatusCounts = Schema<"InvoiceStatusCounts">;
export type ImportTask = Schema<"ImportTaskPublic">;
export type ImportItem = Schema<"ImportItemPublic">;
export type Rule = Schema<"RulePublic">;
export type UserWithStats = Schema<"UserWithStats">;
export type UserPublic = Schema<"UserPublic">;
export type Role = UserPublic["role"];
export type FileKind = "pdf" | "ofd" | "xml" | "image";

export const sessionApi = {
  me: () => api(() => client.GET("/api/v1/auth/me")),
  changePassword: (oldPassword: string, newPassword: string) =>
    api(() =>
      client.POST("/api/v1/auth/change-password", {
        body: { old_password: oldPassword, new_password: newPassword },
      }),
    ),
};

export const invoiceApi = {
  list: (query: ListInvoicesQuery = {}) => api(() => client.GET("/api/v1/invoices", { params: { query } })),
  summary: (userId?: number) =>
    api(() =>
      client.GET("/api/v1/invoices/summary", { params: { query: userId ? { user_id: userId } : {} } }),
    ),
  detail: (id: number) =>
    api(() => client.GET("/api/v1/invoices/{invoice_id}", { params: { path: { invoice_id: id } } })),
  update: (id: number, body: Schema<"InvoiceUpdate">) =>
    api(() => client.PATCH("/api/v1/invoices/{invoice_id}", { params: { path: { invoice_id: id } }, body })),
  remove: (id: number) =>
    api(() => client.DELETE("/api/v1/invoices/{invoice_id}", { params: { path: { invoice_id: id } } })),
  review: (id: number, body: { fields: InvoiceFields; category?: string }) =>
    api(() =>
      client.POST("/api/v1/invoices/{invoice_id}/review", { params: { path: { invoice_id: id } }, body }),
    ),
  similar: (id: number) =>
    api(() => client.GET("/api/v1/invoices/{invoice_id}/similar", { params: { path: { invoice_id: id } } })),
  /** 取原件。成功返回响应（调用方转成 Blob 做预览或下载），失败抛 ApiError */
  fetchFile: async (id: number, kind: FileKind): Promise<Response> => {
    const response = await authorizedFetch(`/api/v1/invoices/${id}/file?kind=${kind}`);
    if (!response.ok) throw await toApiError(response);
    return response;
  },
};

export const importApi = {
  /** 一个任务里每个文件的结果。一次最多 200 个文件，一页就全拿到了 */
  items: (taskId: number) =>
    api(() =>
      client.GET("/api/v1/imports/{task_id}/items", {
        params: { path: { task_id: taskId }, query: { page_size: 200 } },
      }),
    ),
};

export const adminApi = {
  users: (query: ListUsersQuery = {}) => api(() => client.GET("/api/v1/admin/users", { params: { query } })),
  createUser: (body: Schema<"UserCreate">) => api(() => client.POST("/api/v1/admin/users", { body })),
  updateUser: (id: number, body: Schema<"UserUpdate">) =>
    api(() => client.PATCH("/api/v1/admin/users/{user_id}", { params: { path: { user_id: id } }, body })),
  resetPassword: (id: number, newPassword: string) =>
    api(() =>
      client.POST("/api/v1/admin/users/{user_id}/reset-password", {
        params: { path: { user_id: id } },
        body: { new_password: newPassword },
      }),
    ),
  rules: () => api(() => client.GET("/api/v1/admin/rules")),
  setRule: (key: string, value: Record<string, unknown>) =>
    api(() => client.PUT("/api/v1/admin/rules/{key}", { params: { path: { key } }, body: value })),
};

export { ApiError };
