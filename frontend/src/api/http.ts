// 页面上发接口请求统一走这里：带上令牌、把失败统一成 ApiError、令牌中途失效时自动续期并重发一次。
// 调用方法：api(() => client.GET("/api/v1/invoices", { params: { query } }))，返回的数据带着后端生成的类型。
import { ApiError, apiErrorFrom, networkError, toApiError } from "@/api/errors";
import { useAuthStore } from "@/stores/auth";

// openapi-fetch 的返回类型是“成功 / 失败”两个分支的联合：成功分支才有 data，失败分支 data 是 never，
// 所以约束里 data 必须写成可选，否则具体接口的返回类型都塞不进来
type CallResult = Promise<{ data?: unknown; error?: unknown; response: Response }>;
/** 成功时的数据类型：逐个分支看 data 的类型，失败分支是 never，剩下的就是成功值 */
type OkData<R> = Awaited<R> extends infer T ? (T extends { data?: infer D } ? NonNullable<D> : never) : never;

export async function api<R extends CallResult>(call: () => R, again = true): Promise<OkData<R>> {
  const auth = useAuthStore();
  await auth.ensureToken();
  const send = async (): Promise<{ data?: unknown; error?: unknown; response: Response }> => {
    try {
      return await call();
    } catch {
      throw networkError();
    }
  };

  const first = await send();
  if (first.response.ok) return first.data as OkData<R>;
  if (first.response.status === 401 && again && (await auth.recoverFromUnauthorized())) {
    // 令牌中途失效（比如服务器时间和本机差得多）：续期一次再重发
    const second = await send();
    if (second.response.ok) return second.data as OkData<R>;
    throw await toApiError(second.response, second.error);
  }
  throw await toApiError(first.response, first.error);
}

/** 取文件、读进度流这类拿不到结构化数据的请求用这个：同样带令牌，401 时续期后重试一次。调用方自己检查 response.ok */
export async function authorizedFetch(
  path: string,
  init: Omit<RequestInit, "headers"> & { headers?: Record<string, string> } = {},
): Promise<Response> {
  const auth = useAuthStore();
  await auth.ensureToken();
  const send = () =>
    fetch(path, {
      ...init,
      credentials: "same-origin",
      headers: { ...init.headers, Authorization: `Bearer ${auth.token}` },
    });
  let response: Response;
  try {
    response = await send();
  } catch (error) {
    if (isAbort(error)) throw error;
    throw networkError();
  }
  if (response.status === 401 && (await auth.recoverFromUnauthorized())) response = await send();
  return response;
}

function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === "AbortError";
}

/** 上传文件。要用 XMLHttpRequest 才能拿到上传进度；状态码和正文交回给调用方判断 */
export interface Uploaded {
  status: number;
  body: string;
  requestId: string | null;
}

export function upload(path: string, form: FormData, onProgress: (ratio: number) => void): Promise<Uploaded> {
  const auth = useAuthStore();
  const send = () =>
    new Promise<Uploaded>((resolve, reject) => {
      const request = new XMLHttpRequest();
      request.open("POST", path);
      request.withCredentials = true;
      request.setRequestHeader("Authorization", `Bearer ${auth.token}`);
      if (request.upload) {
        request.upload.onprogress = (event) => {
          if (event.lengthComputable) onProgress(event.loaded / event.total);
        };
      }
      request.onerror = () => reject(networkError());
      request.onabort = () => reject(new DOMException("上传已取消", "AbortError"));
      request.onload = () =>
        resolve({
          status: request.status,
          body: request.responseText,
          requestId: request.getResponseHeader("x-request-id"),
        });
      request.send(form);
    });

  return (async () => {
    // 上传大文件要花时间：令牌剩余寿命不够五分钟就先续期，别传到一半过期
    await auth.ensureTokenFresh();
    const first = await send();
    if (first.status === 401 && (await auth.recoverFromUnauthorized())) {
      const second = await send();
      return second;
    }
    return first;
  })();
}

/** 上传结果不是 2xx 时调用：把它变成 ApiError */
export function uploadedError(result: Uploaded): ApiError {
  return apiErrorFrom(result.status, result.body, result.requestId);
}
