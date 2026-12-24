// 读服务器推送事件（text/event-stream）。浏览器的 EventSource 带不了 Authorization 请求头，
// 所以用 fetch 读流，自己按规范切分事件（docs/04-技术方案.md 第 4 节）。
import type { components } from "@/api/schema.d.ts";
import { ApiError, toApiError } from "@/api/errors";
import { authorizedFetch } from "@/api/http";

export interface ServerEvent {
  /** 事件名。只有 data、没有 event 行的是默认事件 message */
  event: string;
  /** 事件的数据。一个事件有多行 data 时用换行接起来 */
  data: string;
}

/** 从响应体里逐个读出事件。以空行分隔；以冒号开头的行是注释（服务端用来保活），跳过 */
export async function* readServerEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<ServerEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
      let cut = buffer.indexOf("\n\n");
      while (cut !== -1) {
        yield* parseBlock(buffer.slice(0, cut));
        buffer = buffer.slice(cut + 2);
        cut = buffer.indexOf("\n\n");
      }
    }
    if (buffer.trim()) yield* parseBlock(buffer); // 结尾可能有一块后面没跟空行
  } finally {
    reader.releaseLock();
  }
}

function* parseBlock(block: string): Generator<ServerEvent> {
  let event = "";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    let value = colon === -1 ? "" : line.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  }
  if (data.length) yield { event: event || "message", data: data.join("\n") };
}

type ImportItem = components["schemas"]["ImportItemPublic"];
export type ImportProgress = { status: string; total_count: number; done_count: number };

export interface ImportFollowers {
  onProgress: (progress: ImportProgress) => void;
  onItem: (item: ImportItem) => void;
  onDone: (done: ImportProgress & { error: string | null }) => void;
}

const MAX_RECONNECTS = 5;

/**
 * 订阅一个导入任务的进度直到它结束。连接中途断开（网络抖动）会自动重连；
 * 服务端每次连上都会把已有的结果从头推一遍，这里按条目编号去重，调用方不用管。
 */
export async function followImport(
  taskId: number,
  handlers: ImportFollowers,
  signal?: AbortSignal,
): Promise<void> {
  const seen = new Set<number>();
  let reconnects = 0;
  for (;;) {
    try {
      const response = await authorizedFetch(`/api/v1/imports/${taskId}/events`, { signal });
      if (!response.ok || !response.body) throw await toApiError(response);
      reconnects = 0;
      let finished = false;
      for await (const event of readServerEvents(response.body)) {
        if (event.event === "item") {
          const item = JSON.parse(event.data) as ImportItem;
          if (!seen.has(item.id)) {
            seen.add(item.id);
            handlers.onItem(item);
          }
        } else if (event.event === "progress") {
          handlers.onProgress(JSON.parse(event.data) as ImportProgress);
        } else if (event.event === "done") {
          const done = JSON.parse(event.data) as ImportProgress & { error: string | null };
          handlers.onProgress(done);
          handlers.onDone(done);
          finished = true;
        }
      }
      if (finished || signal?.aborted) return;
      throw new ApiError("进度连接在任务结束前断开了", "STREAM_INTERRUPTED", 0); // 走下面的重连
    } catch (error) {
      if (signal?.aborted) return;
      const retryable = error instanceof ApiError && (error.isNetwork || error.code === "STREAM_INTERRUPTED");
      if (!retryable) throw error; // 没有权限、任务不存在这类，重连也没用
      reconnects += 1;
      if (reconnects > MAX_RECONNECTS) {
        throw new ApiError(
          "进度连接多次中断。文件还在后台处理，稍后刷新页面查看结果",
          "STREAM_INTERRUPTED",
          0,
        );
      }
      await new Promise<void>((resolve) => setTimeout(resolve, reconnects * 1000));
    }
  }
}
