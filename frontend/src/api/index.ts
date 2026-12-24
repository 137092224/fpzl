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

// ============================================================================
// 批次、输出、后台扩展（AI 模型 / 用量 / 审计 / 统计 / 历史导入）。
// 这些接口还没进 schema.d.ts（后端并行实现中），先用 authorizedFetch 手写调用，
// 类型按 docs/05-接口清单.md 与后端契约在这里定义；等 schema 重新生成后再迁回 typed client。
// 金额一律整数分。

export type SourceMode = "A" | "B2";
export type VoucherType = "simaa" | "kingdee";
export type BatchStatus = "draft" | "submitted" | "archived";
export type AllowanceKind = "travel" | "meal" | "lodging_saving";
export type MealStrategy = "A" | "B";

/** 发票列表行新增的所属批次号；schema 还没生成这个字段，先在这里叠加 */
export type InvoiceRow = InvoiceSummary & { locked_batch_no?: string | null };

export interface PageResult<T> {
  items: T[];
  total: number;
}

export interface BatchSummary {
  id: number;
  batch_no: string;
  user_id: number;
  user_name: string;
  title: string;
  source_mode: SourceMode;
  voucher_type: VoucherType;
  status: BatchStatus;
  invoice_total_cents: number;
  allowance_total_cents: number;
  unvouchered_total_cents: number;
  grand_total_cents: number;
  loan_cents: number;
  meal_rate_cents: number | null;
  meal_strategy: string | null;
  trip_start_date: string | null;
  trip_end_date: string | null;
  trip_days: number | null;
  trip_route: string | null;
  trip_purpose: string | null;
  submitted_at: string | null;
  archived_at: string | null;
  returned_at: string | null;
  return_reason: string | null;
  created_at: string;
  updated_at: string;
  invoice_count: number;
  missing_cents: number;
}

export interface BatchRow {
  id: number;
  row_no: number;
  expense_date: string | null;
  project: string;
  meal_cents: number;
  lodging_cents: number;
  fuel_cents: number;
  transport_cents: number;
  other_cents: number;
  note: string | null;
  subtotal_cents: number;
}

export interface CellAllocation {
  invoice_id: number;
  allocated_cents: number;
}

export interface BatchCell {
  id: number;
  row_id: number;
  row_no: number;
  category: string;
  amount_cents: number;
  allowance_cents: number;
  invoice_cents: number;
  missing_cents: number;
  unvouchered_cents: number;
  match_method: string | null;
  invoice_ids: number[];
  allocations: CellAllocation[];
  date_off: boolean;
}

export interface Allowance {
  id: number;
  kind: AllowanceKind;
  start_date: string | null;
  end_date: string | null;
  place: string | null;
  days: number;
  rate_cents: number;
  amount_cents: number;
}

export interface BatchInvoice {
  invoice_id: number;
  allocated_cents: number;
  cell_match_id: number | null;
  invoice: InvoiceRow;
}

export interface BatchOutput {
  id: number;
  kind: string;
  file_sha256: string;
  params: Record<string, unknown>;
  generated_by: number;
  generated_at: string;
}

export interface BatchDetail extends BatchSummary {
  rows: BatchRow[];
  cells: BatchCell[];
  allowances: Allowance[];
  invoices: BatchInvoice[];
  outputs: BatchOutput[];
  category_totals: Record<string, number>;
  failed_invoice_ids: number[];
}

export interface AllowanceInput {
  kind: AllowanceKind;
  start_date: string | null;
  end_date: string | null;
  place: string;
  days: number;
  rate_cents: number;
}

export interface DetailRowInput {
  row_no: number;
  expense_date: string | null;
  project: string;
  meal_cents: number;
  lodging_cents: number;
  fuel_cents: number;
  transport_cents: number;
  other_cents: number;
  note?: string | null;
}

export interface TripInput {
  start_date: string | null;
  end_date: string | null;
  route: string;
  purpose: string;
}

export interface CreateBatchInput {
  source_mode: SourceMode;
  title: string;
  voucher_type: VoucherType;
  invoice_ids?: number[];
  allowances?: AllowanceInput[];
  rows?: DetailRowInput[];
  meal_rate_cents?: number;
  meal_strategy?: MealStrategy;
  trip?: TripInput;
  loan_cents?: number;
}

export interface PatchBatchInput {
  title?: string;
  voucher_type?: VoucherType;
  loan_cents?: number;
  meal_rate_cents?: number;
  meal_strategy?: MealStrategy;
  trip?: TripInput;
}

export type BatchListQuery = {
  status?: string;
  voucher_type?: string;
  source_mode?: string;
  date_from?: string;
  date_to?: string;
  user_id?: number;
  page?: number;
  page_size?: number;
};

export type CandidateInvoice = InvoiceRow & { bound: boolean; allocated_cents: number };

export interface PrintOffset {
  id?: number;
  voucher_type: VoucherType;
  printer_name: string;
  offset_x_mm: number;
  offset_y_mm: number;
}

export interface AiModel {
  id: number;
  name: string;
  provider: string;
  model: string;
  capability: string;
  base_url: string;
  api_key_last4: string | null;
  is_primary: boolean;
  priority: number;
  enabled: boolean;
  created_at: string;
  updated_at: string;
}

export interface AiModelInput {
  name?: string;
  provider?: string;
  model?: string;
  capability?: string;
  base_url?: string;
  /** 只写不读；编辑时留空表示不改，调用方不要传空串 */
  api_key?: string;
  is_primary?: boolean;
  priority?: number;
  enabled?: boolean;
}

export interface AiModelTestResult {
  ok: boolean;
  latency_ms: number | null;
  error: string | null;
  model: string;
}

export interface AiUsageItem {
  id: number;
  user_id: number;
  user_name: string;
  model_config_id: number | null;
  model_name: string;
  invoice_id: number | null;
  purpose: string;
  input_tokens: number;
  output_tokens: number;
  latency_ms: number | null;
  ok: boolean;
  error: string | null;
  created_at: string;
}

export interface AiUsageResult extends PageResult<AiUsageItem> {
  summary: {
    total_calls: number;
    total_input_tokens: number;
    total_output_tokens: number;
    avg_latency_ms: number | null;
    failed_calls: number;
  };
}

export type AiUsageQuery = {
  date_from?: string;
  date_to?: string;
  user_id?: number;
  model_config_id?: number;
  ok?: boolean;
  page?: number;
  page_size?: number;
};

export interface AuditLogItem {
  id: number;
  actor_id: number | null;
  actor_name: string;
  action: string;
  entity_type: string;
  entity_id: number | null;
  detail: Record<string, unknown> | string | null;
  ip: string | null;
  created_at: string;
}

export type AuditLogQuery = {
  actor_id?: number;
  action?: string;
  entity_type?: string;
  entity_id?: number;
  date_from?: string;
  date_to?: string;
  page?: number;
  page_size?: number;
};

export interface AdminStats {
  invoice_status_counts: Record<string, number>;
  pending_review: number;
  held: number;
  total_users: number;
  storage_used_bytes: number;
  storage_quota_bytes: number;
  batch_status_counts: Record<string, number>;
  monthly_imports: { month: string; count: number }[];
  ai_calls_30d: number;
  ai_failed_30d: number;
}

export interface HistoryImportResult {
  preview: boolean;
  total: number;
  valid?: number;
  invalid: number;
  imported?: number;
  rows?: Record<string, unknown>[];
  duplicates?: unknown[];
  errors?: { row: number; error: string }[];
}

// ---------------------------------------------------------------- 手写调用的通用件

type QueryValue = string | number | boolean | undefined | null;

function withQuery(path: string, query: Record<string, QueryValue> = {}): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    params.set(key, String(value));
  }
  const text = params.toString();
  return text ? `${path}?${text}` : path;
}

function jsonInit(method: string, body?: unknown): RequestInit & { headers: Record<string, string> } {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  };
}

/** 发 JSON 请求：失败抛统一的 ApiError（toApiError），204 返回 undefined */
async function requestJson<T>(
  path: string,
  init?: RequestInit & { headers?: Record<string, string> },
): Promise<T> {
  const response = await authorizedFetch(path, init);
  if (!response.ok) throw await toApiError(response);
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** 拿文件流（PDF / xlsx）：失败抛 ApiError，成功给 Blob，调用方做预览或下载 */
async function requestBlob(path: string, body: unknown): Promise<Blob> {
  const response = await authorizedFetch(path, jsonInit("POST", body));
  if (!response.ok) throw await toApiError(response);
  return response.blob();
}

// ---------------------------------------------------------------- 批次

export const batchApi = {
  create: (body: CreateBatchInput) => requestJson<BatchDetail>("/api/v1/batches", jsonInit("POST", body)),
  list: (query: BatchListQuery = {}) =>
    requestJson<PageResult<BatchSummary>>(withQuery("/api/v1/batches", { ...query })),
  detail: (id: number) => requestJson<BatchDetail>(`/api/v1/batches/${id}`),
  patch: (id: number, body: PatchBatchInput) =>
    requestJson<BatchDetail>(`/api/v1/batches/${id}`, jsonInit("PATCH", body)),
  remove: (id: number) => requestJson<void>(`/api/v1/batches/${id}`, { method: "DELETE" }),
  addInvoices: (id: number, invoiceIds: number[]) =>
    requestJson<BatchDetail>(`/api/v1/batches/${id}/invoices`, jsonInit("POST", { invoice_ids: invoiceIds })),
  removeInvoice: (id: number, invoiceId: number) =>
    requestJson<BatchDetail>(`/api/v1/batches/${id}/invoices/${invoiceId}`, { method: "DELETE" }),
  putAllowances: (id: number, allowances: AllowanceInput[]) =>
    requestJson<BatchDetail>(`/api/v1/batches/${id}/allowances`, jsonInit("PUT", { allowances })),
  putRows: (
    id: number,
    body: {
      rows: DetailRowInput[];
      meal_rate_cents?: number;
      meal_strategy?: MealStrategy;
      paste_text?: string;
    },
  ) => requestJson<BatchDetail>(`/api/v1/batches/${id}/rows`, jsonInit("PUT", body)),
  match: (id: number) => requestJson<BatchDetail>(`/api/v1/batches/${id}/match`, jsonInit("POST", {})),
  candidates: (id: number, cellId: number) =>
    requestJson<PageResult<CandidateInvoice>>(`/api/v1/batches/${id}/cells/${cellId}/candidates`),
  swap: (id: number, cellId: number, invoiceIds: number[]) =>
    requestJson<BatchDetail>(
      `/api/v1/batches/${id}/cells/${cellId}/swap`,
      jsonInit("POST", { invoice_ids: invoiceIds }),
    ),
  setUnvouchered: (id: number, cellId: number, unvouchered: boolean) =>
    requestJson<BatchDetail>(
      `/api/v1/batches/${id}/cells/${cellId}/unvouchered`,
      jsonInit("POST", { unvouchered }),
    ),
  submit: (id: number) => requestJson<BatchDetail>(`/api/v1/batches/${id}/submit`, jsonInit("POST", {})),
  withdraw: (id: number) => requestJson<BatchDetail>(`/api/v1/batches/${id}/withdraw`, jsonInit("POST", {})),
  returnBatch: (id: number, reason: string) =>
    requestJson<BatchDetail>(`/api/v1/batches/${id}/return`, jsonInit("POST", { reason })),
  archive: (id: number) => requestJson<BatchDetail>(`/api/v1/batches/${id}/archive`, jsonInit("POST", {})),
  unarchive: (id: number, reason: string) =>
    requestJson<BatchDetail>(`/api/v1/batches/${id}/unarchive`, jsonInit("POST", { reason })),
};

// ---------------------------------------------------------------- 输出与套打校准

export const outputApi = {
  mergedPdf: (id: number, body: { layout: "2up" | "1up"; tags: boolean }) =>
    requestBlob(`/api/v1/batches/${id}/outputs/merged-pdf`, body),
  detailXlsx: (id: number) => requestBlob(`/api/v1/batches/${id}/outputs/detail-xlsx`, {}),
  voucher: (
    id: number,
    body: {
      voucher_type: VoucherType;
      mode: "blank" | "overlay";
      offset_x_mm: number;
      offset_y_mm: number;
      printer_name: string;
    },
  ) => requestBlob(`/api/v1/batches/${id}/outputs/voucher`, body),
  history: (id: number) => requestJson<PageResult<BatchOutput>>(`/api/v1/batches/${id}/outputs`),
  printOffsets: (voucherType: VoucherType) =>
    requestJson<PageResult<PrintOffset>>(withQuery("/api/v1/print-offsets", { voucher_type: voucherType })),
  savePrintOffset: (body: PrintOffset) =>
    requestJson<PrintOffset>("/api/v1/print-offsets", jsonInit("PUT", body)),
};

// ---------------------------------------------------------------- 后台扩展

export const adminExtraApi = {
  aiModels: async (): Promise<PageResult<AiModel>> => {
    const result = await requestJson<PageResult<AiModel> | AiModel[]>("/api/v1/admin/ai-models");
    return Array.isArray(result) ? { items: result, total: result.length } : result;
  },
  createAiModel: (body: AiModelInput) =>
    requestJson<AiModel>("/api/v1/admin/ai-models", jsonInit("POST", body)),
  updateAiModel: (id: number, body: AiModelInput) =>
    requestJson<AiModel>(`/api/v1/admin/ai-models/${id}`, jsonInit("PATCH", body)),
  removeAiModel: (id: number) => requestJson<void>(`/api/v1/admin/ai-models/${id}`, { method: "DELETE" }),
  testAiModel: (id: number) =>
    requestJson<AiModelTestResult>(`/api/v1/admin/ai-models/${id}/test`, jsonInit("POST", {})),
  aiUsage: (query: AiUsageQuery = {}) =>
    requestJson<AiUsageResult>(withQuery("/api/v1/admin/ai-usage", { ...query })),
  auditLogs: (query: AuditLogQuery = {}) =>
    requestJson<PageResult<AuditLogItem>>(withQuery("/api/v1/admin/audit-logs", { ...query })),
  stats: () => requestJson<AdminStats>("/api/v1/admin/stats"),
  historyImport: (file: File, preview: boolean, userId?: number) => {
    const form = new FormData();
    form.append("file", file);
    form.append("preview", preview ? "true" : "false");
    if (userId) form.append("user_id", String(userId));
    return requestJson<HistoryImportResult>("/api/v1/admin/history-import", { method: "POST", body: form });
  },
};

/**
 * 规则默认值（餐补标准/策略、差旅补贴日标准）：财务和管理员能读规则接口就读，
 * 员工没有权限（403）时用内置默认值（餐补 60 元、策略 A、差旅 100 元），不报错、不卡页面。
 */
export interface RuleDefaults {
  mealRateCents: number;
  mealStrategy: MealStrategy;
  travelRateCents: number;
}

export async function loadRuleDefaults(canReadRules: boolean): Promise<RuleDefaults> {
  const defaults: RuleDefaults = { mealRateCents: 6000, mealStrategy: "A", travelRateCents: 10000 };
  if (!canReadRules) return defaults;
  try {
    const result = await adminApi.rules();
    for (const rule of result.items) {
      const cents = rule.value["cents"];
      const travelCents = rule.value["default_cents"];
      if (rule.key === "meal.default_rate" && typeof cents === "number") {
        defaults.mealRateCents = cents;
      } else if (rule.key === "meal.default_strategy" && rule.value["strategy"] === "B") {
        defaults.mealStrategy = "B";
      } else if (rule.key === "allowance.travel" && typeof travelCents === "number") {
        defaults.travelRateCents = travelCents;
      }
    }
  } catch {
    // 读不到就用默认值，页面照常能填、能改
  }
  return defaults;
}
