import { describe, expect, it } from "vitest";

import { readServerEvents } from "@/api/stream";

/** 把几段文本按给定分片切开，模拟网络一次只到一小块 */
function streamOf(...chunks: string[]): ReadableStream<Uint8Array> {
  const encoder = new TextEncoder();
  return new ReadableStream({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
}

async function collect(...chunks: string[]) {
  const events = [];
  for await (const event of readServerEvents(streamOf(...chunks))) events.push(event);
  return events;
}

describe("readServerEvents", () => {
  it("按空行切开事件，event 和 data 配对", async () => {
    expect(await collect('event: progress\ndata: {"done_count":1}\n\nevent: done\ndata: {}\n\n')).toEqual([
      { event: "progress", data: '{"done_count":1}' },
      { event: "done", data: "{}" },
    ]);
  });

  it("事件可以跨多个网络分片到达", async () => {
    expect(await collect("event: it", 'em\ndata: {"id":', "1}\n", "\n")).toEqual([
      { event: "item", data: '{"id":1}' },
    ]);
  });

  it("多行 data 用换行接起来；冒号开头的注释行忽略", async () => {
    expect(await collect(": keep-alive\n\nevent: note\ndata: 第一行\ndata: 第二行\n\n")).toEqual([
      { event: "note", data: "第一行\n第二行" },
    ]);
  });

  it("只有 data 没有 event 的是默认事件 message", async () => {
    expect(await collect("data: hello\n\n")).toEqual([{ event: "message", data: "hello" }]);
  });

  it("兼容 CRLF 换行", async () => {
    expect(await collect('event: item\r\ndata: {"id":2}\r\n\r\n')).toEqual([
      { event: "item", data: '{"id":2}' },
    ]);
  });

  it("结尾没有空行的事件也要读出来", async () => {
    expect(await collect('event: done\ndata: {"status":"done"}')).toEqual([
      { event: "done", data: '{"status":"done"}' },
    ]);
  });

  it("没有 data 的块不产生事件", async () => {
    expect(await collect("event: ping\n\n: only comment\n\n")).toEqual([]);
  });

  it("data 值前面的一个空格去掉，后面的空格保留", async () => {
    expect(await collect("data:  leading\n\n")).toEqual([{ event: "message", data: " leading" }]);
  });
});
