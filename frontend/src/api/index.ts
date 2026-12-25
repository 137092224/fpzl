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
// AI-0 已重新生成 schema.d.ts（49 接口 / 71 结构），这些接口全部迁回 openapi-fetch
// 强类型 client：路径、参数、返回形状都以 schema 为准，类型名在这里做一层别名，
// 页面侧的 import 不用跟着后端结构名改。金额一律整数分。
// 只有文件流 / Blob 下载（合并 PDF、明细 xlsx、套打 PDF）拿不到结构化数据，
// 仍走 authorizedFetch，入参类型同样取自 schema。

/** 前端下拉用的窄枚举；schema 里这些字段是 string，提交时窄类型是 string 的子集 */
export type SourceMode = "A" | "B2";
export type VoucherType = "simaa" | "kingdee";
export type BatchStatus = "draft" | "submitted" | "archived";
export type AllowanceKind = "travel" | "meal" | "lodging_saving";
export type MealStrategy = Schema<"RuleDefaults">["meal_strategy"];

/** 发票列表行（含所属批次号 locked_batch_no，schema 已生成该字段） */
export type InvoiceRow = InvoiceSummary;

export type BatchSummary = Schema<"BatchSummary">;
export type BatchRow = Schema<"BatchRowOut">;
export type CellAllocation = Schema<"AllocationOut">;
export type BatchCell = Schema<"CellOut">;
export type Allowance = Schema<"AllowanceOut">;
export type BatchInvoice = Schema<"BatchInvoiceOut">;
export type BatchOutput = Schema<"BatchOutputOut">;
export type AllowanceInput = Schema<"AllowanceIn">;
export type DetailRowInput = Schema<"RowIn">;
export type TripInput = Schema<"TripIn">;
export type CreateBatchInput = Schema<"BatchCreate">;
export type PatchBatchInput = Schema<"BatchUpdate">;
export type CandidateInvoice = Schema<"CandidateInvoice">;
export type PrintOffsetIn = Schema<"PrintOffsetIn">;
export type PrintOffsetOut = Schema<"PrintOffsetOut">;
export type AiModel = Schema<"AiModelPublic">;
export type AiModelCreate = Schema<"AiModelCreate">;
export type AiModelUpdate = Schema<"AiModelUpdate">;
export type AiModelTestResult = Schema<"AiModelTestResult">;
export type AiUsageItem = Schema<"AiUsageItem">;
export type AiUsageResult = Schema<"AiUsagePage">;
export type AuditLogItem = Schema<"AuditLogItem">;
export type AdminStats = Schema<"AdminStats">;
export type HistoryImportResult = Schema<"HistoryImportResult">;
export type UserOption = Schema<"UserOption">;

export type BatchListQuery = NonNullable<paths["/api/v1/batches"]["get"]["parameters"]["query"]>;
export type AiUsageQuery = NonNullable<paths["/api/v1/admin/ai-usage"]["get"]["parameters"]["query"]>;
export type AuditLogQuery = NonNullable<paths["/api/v1/admin/audit-logs"]["get"]["parameters"]["query"]>;

/**
 * 批次详情。schema 里 rows / cells / allowances / invoices / outputs /
 * category_totals / failed_invoice_ids 是可选字段（有默认值），页面处处直接用，
 * 这里在接口层归一化成必填，缺省补空数组 / 空对象，页面不用到处判空。
 */
export type BatchDetail = Omit<
  Schema<"BatchDetail">,
  "rows" | "cells" | "allowances" | "invoices" | "outputs" | "category_totals" | "failed_invoice_ids"
> & {
  rows: BatchRow[];
  cells: BatchCell[];
  allowances: Allowance[];
  invoices: BatchInvoice[];
  outputs: BatchOutput[];
  category_totals: Record<string, number>;
  failed_invoice_ids: number[];
};

function normalizeBatchDetail(detail: Schema<"BatchDetail">): BatchDetail {
  return {
    ...detail,
    rows: detail.rows ?? [],
    cells: detail.cells ?? [],
    allowances: detail.allowances ?? [],
    invoices: detail.invoices ?? [],
    outputs: detail.outputs ?? [],
    category_totals: detail.category_totals ?? {},
    failed_invoice_ids: detail.failed_invoice_ids ?? [],
  };
}

/** 查询参数里 undefined / null / 空串一律不发（清空筛选后参数真正移除，不带空值去查） */
function cleanQuery<T extends Record<string, unknown>>(query: T): T {
  const result: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(query)) {
    if (value === undefined || value === null || value === "") continue;
    result[key] = value;
  }
  return result as T;
}

/** 拿文件流（PDF / xlsx）：失败抛 ApiError，成功给 Blob，调用方做预览或下载 */
async function requestBlob(path: string, body: unknown): Promise<Blob> {
  const response = await authorizedFetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw await toApiError(response);
  return response.blob();
}

// ---------------------------------------------------------------- 批次

export const batchApi = {
  create: async (body: CreateBatchInput) =>
    normalizeBatchDetail(await api(() => client.POST("/api/v1/batches", { body }))),
  list: (query: BatchListQuery = {}) =>
    api(() => client.GET("/api/v1/batches", { params: { query: cleanQuery({ ...query }) } })),
  detail: async (id: number) =>
    normalizeBatchDetail(
      await api(() => client.GET("/api/v1/batches/{batch_id}", { params: { path: { batch_id: id } } })),
    ),
  patch: async (id: number, body: PatchBatchInput) =>
    normalizeBatchDetail(
      await api(() =>
        client.PATCH("/api/v1/batches/{batch_id}", { params: { path: { batch_id: id } }, body }),
      ),
    ),
  remove: (id: number) =>
    api(() => client.DELETE("/api/v1/batches/{batch_id}", { params: { path: { batch_id: id } } })),
  addInvoices: async (id: number, invoiceIds: number[]) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/invoices", {
          params: { path: { batch_id: id } },
          body: { invoice_ids: invoiceIds },
        }),
      ),
    ),
  removeInvoice: async (id: number, invoiceId: number) =>
    normalizeBatchDetail(
      await api(() =>
        client.DELETE("/api/v1/batches/{batch_id}/invoices/{invoice_id}", {
          params: { path: { batch_id: id, invoice_id: invoiceId } },
        }),
      ),
    ),
  putAllowances: async (id: number, allowances: AllowanceInput[]) =>
    normalizeBatchDetail(
      await api(() =>
        client.PUT("/api/v1/batches/{batch_id}/allowances", {
          params: { path: { batch_id: id } },
          body: { allowances },
        }),
      ),
    ),
  putRows: async (id: number, body: Schema<"RowsIn">) =>
    normalizeBatchDetail(
      await api(() =>
        client.PUT("/api/v1/batches/{batch_id}/rows", { params: { path: { batch_id: id } }, body }),
      ),
    ),
  match: async (id: number) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/match", { params: { path: { batch_id: id } } }),
      ),
    ),
  candidates: (id: number, cellId: number) =>
    api(() =>
      client.GET("/api/v1/batches/{batch_id}/cells/{cell_id}/candidates", {
        params: { path: { batch_id: id, cell_id: cellId } },
      }),
    ),
  swap: async (id: number, cellId: number, invoiceIds: number[]) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/cells/{cell_id}/swap", {
          params: { path: { batch_id: id, cell_id: cellId } },
          body: { invoice_ids: invoiceIds },
        }),
      ),
    ),
  setUnvouchered: async (id: number, cellId: number, unvouchered: boolean) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/cells/{cell_id}/unvouchered", {
          params: { path: { batch_id: id, cell_id: cellId } },
          body: { unvouchered },
        }),
      ),
    ),
  submit: async (id: number) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/submit", { params: { path: { batch_id: id } } }),
      ),
    ),
  withdraw: async (id: number) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/withdraw", { params: { path: { batch_id: id } } }),
      ),
    ),
  returnBatch: async (id: number, reason: string) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/return", {
          params: { path: { batch_id: id } },
          body: { reason },
        }),
      ),
    ),
  archive: async (id: number) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/archive", { params: { path: { batch_id: id } } }),
      ),
    ),
  unarchive: async (id: number, reason: string) =>
    normalizeBatchDetail(
      await api(() =>
        client.POST("/api/v1/batches/{batch_id}/unarchive", {
          params: { path: { batch_id: id } },
          body: { reason },
        }),
      ),
    ),
};

// ---------------------------------------------------------------- 输出与套打校准

export const outputApi = {
  mergedPdf: (id: number, body: Schema<"MergedPdfIn">) =>
    requestBlob(`/api/v1/batches/${id}/outputs/merged-pdf`, body),
  detailXlsx: (id: number) => requestBlob(`/api/v1/batches/${id}/outputs/detail-xlsx`, {}),
  voucher: (id: number, body: Schema<"VoucherIn">) =>
    requestBlob(`/api/v1/batches/${id}/outputs/voucher`, body),
  history: (id: number) =>
    api(() => client.GET("/api/v1/batches/{batch_id}/outputs", { params: { path: { batch_id: id } } })),
  printOffsets: (voucherType: VoucherType) =>
    api(() => client.GET("/api/v1/print-offsets", { params: { query: { voucher_type: voucherType } } })),
  savePrintOffset: (body: PrintOffsetIn) => api(() => client.PUT("/api/v1/print-offsets", { body })),
};

// ---------------------------------------------------------------- 后台扩展

export const adminExtraApi = {
  aiModels: () => api(() => client.GET("/api/v1/admin/ai-models")),
  createAiModel: (body: AiModelCreate) => api(() => client.POST("/api/v1/admin/ai-models", { body })),
  updateAiModel: (id: number, body: AiModelUpdate) =>
    api(() =>
      client.PATCH("/api/v1/admin/ai-models/{model_id}", {
        params: { path: { model_id: id } },
        body,
      }),
    ),
  removeAiModel: (id: number) =>
    api(() => client.DELETE("/api/v1/admin/ai-models/{model_id}", { params: { path: { model_id: id } } })),
  testAiModel: (id: number) =>
    api(() => client.POST("/api/v1/admin/ai-models/{model_id}/test", { params: { path: { model_id: id } } })),
  aiUsage: (query: AiUsageQuery = {}) =>
    api(() => client.GET("/api/v1/admin/ai-usage", { params: { query: cleanQuery({ ...query }) } })),
  auditLogs: (query: AuditLogQuery = {}) =>
    api(() => client.GET("/api/v1/admin/audit-logs", { params: { query: cleanQuery({ ...query }) } })),
  stats: () => api(() => client.GET("/api/v1/admin/stats")),
  userOptions: () => api(() => client.GET("/api/v1/admin/user-options")),
  historyImport: (file: File, preview: boolean, userId?: number) => {
    const form = new FormData();
    form.append("file", file);
    form.append("preview", preview ? "true" : "false");
    if (userId) form.append("user_id", String(userId));
    // schema 里文件字段生成的是 string（binary），实际要发 FormData，
    // 用 bodySerializer 原样交出，类型在这里对齐一次
    return api(() =>
      client.POST("/api/v1/admin/history-import", {
        body: form as unknown as Schema<"Body_history_import_api_v1_admin_history_import_post">,
        bodySerializer: (body) => body as unknown as FormData,
      }),
    );
  },
};

/**
 * 规则默认值（餐补标准/策略、差旅补贴日标准，口径 C3 & C5）：
 * 统一读 GET /api/v1/rules/defaults，员工 / 财务 / 管理员全员可读、实时生效，
 * 不再按角色跳过，也不再给普通员工写死一套。读不到（断网等）才退回内置兜底，
 * 页面照常能填、能改，不卡死。
 */
export interface RuleDefaults {
  mealRateCents: number;
  mealStrategy: MealStrategy;
  travelRateCents: number;
}

export const FALLBACK_RULE_DEFAULTS: RuleDefaults = {
  mealRateCents: 6000,
  mealStrategy: "A",
  travelRateCents: 10000,
};

/** 后端 RuleDefaults（snake_case）换成页面用的形状；字段不合法时逐项退回兜底，不静默用错值 */
export function parseRuleDefaults(raw: Schema<"RuleDefaults">): RuleDefaults {
  const cents = (value: unknown, fallback: number) =>
    typeof value === "number" && Number.isFinite(value) && value >= 0 ? value : fallback;
  return {
    mealRateCents: cents(raw.meal_rate_cents, FALLBACK_RULE_DEFAULTS.mealRateCents),
    mealStrategy: raw.meal_strategy === "B" ? "B" : "A",
    travelRateCents: cents(raw.travel_rate_cents, FALLBACK_RULE_DEFAULTS.travelRateCents),
  };
}

export async function loadRuleDefaults(
  fetchDefaults: () => Promise<Schema<"RuleDefaults">> = () =>
    api(() => client.GET("/api/v1/rules/defaults")),
): Promise<RuleDefaults> {
  try {
    return parseRuleDefaults(await fetchDefaults());
  } catch {
    return { ...FALLBACK_RULE_DEFAULTS };
  }
}
