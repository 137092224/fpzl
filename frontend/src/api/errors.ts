// 统一的接口错误。后端的错误格式是 { code, message, detail }（见 docs/05-接口清单.md 第 9 节）；
// 连不上服务器、请求体过大这类后端没有给出格式的情况，也包成同一个类，页面上只需要处理 ApiError

export class ApiError extends Error {
  readonly code: string;
  readonly status: number;
  readonly detail: Record<string, unknown>;

  constructor(message: string, code: string, status: number, detail: Record<string, unknown> = {}) {
    super(message);
    this.name = "ApiError";
    this.code = code;
    this.status = status;
    this.detail = detail;
  }

  /** detail 里的 problems 列表：复核没过时后端把全部原因列在这里 */
  get problems(): string[] {
    const value = this.detail["problems"];
    return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
  }

  get isUnauthorized(): boolean {
    return this.status === 401;
  }

  get isNetwork(): boolean {
    return this.code === "NETWORK";
  }
}

interface Envelope {
  code: string;
  message: string;
  detail?: Record<string, unknown>;
}

function isEnvelope(value: unknown): value is Envelope {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return typeof record["code"] === "string" && typeof record["message"] === "string";
}

/**
 * 把一个不成功的响应翻译成 ApiError。
 * openapi-fetch 已经消费响应流并把解析后的错误体放在 error 字段里，调用方应传 parsedError，
 * 避免再次读空的 response.text() 丢弃后端的 { code, message, detail } 信封（QA-E2）。
 */
export async function toApiError(response: Response, parsedError?: unknown): Promise<ApiError> {
  const requestId = response.headers.get("x-request-id");
  if (parsedError !== undefined) {
    if (isEnvelope(parsedError)) {
      return new ApiError(parsedError.message, parsedError.code, response.status, parsedError.detail ?? {});
    }
    if (typeof parsedError === "string") {
      return apiErrorFrom(response.status, parsedError, requestId);
    }
    return apiErrorFrom(response.status, "", requestId);
  }
  const text = await response.text().catch(() => "");
  return apiErrorFrom(response.status, text, requestId);
}

/** 上传用的是 XMLHttpRequest，拿不到 Response 对象，所以单独给一个按状态码和正文构造的入口 */
export function apiErrorFrom(status: number, text: string, requestId: string | null): ApiError {
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (isEnvelope(body)) {
    return new ApiError(body.message, body.code, status, body.detail ?? {});
  }
  if (status === 413) {
    // 请求体超过上限时，框架直接回纯文本，不带统一格式
    return new ApiError("上传的内容太大，请分批上传", "PAYLOAD_TOO_LARGE", 413);
  }
  const suffix = requestId ? `（请求编号 ${requestId}，报给管理员可以在日志里查到）` : "";
  return new ApiError(`服务器返回了意料之外的结果（${status}）${suffix}`, `HTTP_${status}`, status);
}

export function networkError(): ApiError {
  return new ApiError("连不上服务器，请检查网络后重试", "NETWORK", 0);
}

/** 页面上直接给人看的错误文字 */
export function errorText(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return String(error);
}
