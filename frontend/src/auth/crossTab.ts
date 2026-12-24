// 登录续期时跨标签页的协调，不依赖 Vue，可以单独测试。
//
// 后端每次续期都把旧的刷新令牌作废（docs/05-接口清单.md 的 /auth/refresh）。两个标签页同时拿同一个旧令牌
// 去续期，只有一个能成功，另一个会被判成“登录已过期”而退出。所以这里做两件事：
//   1. 同一时间只让一个标签页去续期（用一个放在 localStorage 里的锁）；
//   2. 续期成功的标签页把新令牌转告其他标签页（用 BroadcastChannel，只在内存之间传递，不落盘）。
// 锁只是少走弯路，正确性靠第 2 条：就算两个标签页同时发了续期，输的那个等一下就能拿到赢的那个转告的令牌。

import type { components } from "@/api/schema.d.ts";

export interface FreshToken {
  accessToken: string;
  /** 多少秒后过期 */
  expiresIn: number;
  user: components["schemas"]["UserPublic"];
}

export type TabMessage = { type: "token"; token: FreshToken } | { type: "logout" };

/** 标签页之间传消息。waitNext 等下一条指定类型的消息，超时返回 null */
export interface TabChannel {
  send(message: TabMessage): void;
  /** 等下一条指定类型的消息，超时返回 null。按类型收窄：等 "token" 拿到的就是带 token 的那种消息 */
  waitNext<T extends TabMessage["type"]>(
    type: T,
    timeoutMs: number,
  ): Promise<Extract<TabMessage, { type: T }> | null>;
  subscribe(handler: (message: TabMessage) => void): () => void;
  close(): void;
}

export function createTabChannel(name: string): TabChannel | null {
  if (typeof BroadcastChannel === "undefined") return null; // 太旧的浏览器没有：退回各管各的
  const channel = new BroadcastChannel(name);
  const waiters = new Set<{
    type: TabMessage["type"];
    resolve: (message: TabMessage | null) => void;
    timer: ReturnType<typeof setTimeout>;
  }>();
  const subscribers = new Set<(message: TabMessage) => void>();

  channel.onmessage = (event: MessageEvent) => {
    const message = event.data as TabMessage | null;
    if (!message || (message.type !== "token" && message.type !== "logout")) return;
    for (const waiter of [...waiters]) {
      if (waiter.type !== message.type) continue;
      clearTimeout(waiter.timer);
      waiters.delete(waiter);
      waiter.resolve(message);
    }
    for (const handler of subscribers) handler(message);
  };

  return {
    send: (message) => channel.postMessage(message),
    waitNext: ((type: TabMessage["type"], timeoutMs: number) =>
      new Promise<TabMessage | null>((resolve) => {
        const waiter = {
          type,
          resolve,
          timer: setTimeout(() => {
            waiters.delete(waiter);
            resolve(null);
          }, timeoutMs),
        };
        waiters.add(waiter);
      })) as TabChannel["waitNext"],
    subscribe: (handler) => {
      subscribers.add(handler);
      return () => subscribers.delete(handler);
    },
    close: () => channel.close(),
  };
}

/** 标签页之间的锁，存在 localStorage 里。里面只有持有者的随机编号和过期时刻，没有任何令牌 */
export interface TabLock {
  /** 现在是不是别的标签页拿着锁 */
  heldByOther(): boolean;
  /** 试着拿锁。写进去之后再读一次，确认还是自己写的（两个标签页同时写时，只有后写的那个能读到自己） */
  acquire(ttlMs: number): boolean;
  /** 放锁。只放自己拿的那把 */
  release(): void;
}

type LockStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export function createTabLock(
  storage: LockStorage,
  key: string,
  tabId: string,
  now: () => number = Date.now,
): TabLock {
  const holder = (): string | null => {
    const raw = storage.getItem(key);
    if (!raw) return null;
    try {
      const value = JSON.parse(raw) as { id?: unknown; until?: unknown } | null;
      if (!value || typeof value.id !== "string") return null;
      return typeof value.until === "number" && value.until > now() ? value.id : null; // 过期的锁等于没有锁
    } catch {
      return null; // 内容坏了当作没人拿着；下次拿锁时会把它覆盖掉
    }
  };
  return {
    heldByOther: () => {
      const id = holder();
      return id !== null && id !== tabId;
    },
    acquire: (ttlMs) => {
      if (holder()) return false;
      try {
        storage.setItem(key, JSON.stringify({ id: tabId, until: now() + ttlMs }));
      } catch {
        return true; // 存储不可用（被禁用、空间满了）：协调不了，只能各管各的
      }
      return holder() === tabId;
    },
    release: () => {
      try {
        if (holder() === tabId) storage.removeItem(key);
      } catch {
        // 存储不可用时无锁可放
      }
    },
  };
}

export interface RefresherOptions {
  /** 调后端的续期接口。续不上（没有登录状态、已过期）返回 null */
  request: () => Promise<FreshToken | null>;
  lock: TabLock;
  channel: TabChannel | null;
  now?: () => number;
  sleep?: (ms: number) => Promise<void>;
}

const LOCK_TTL = 10_000; // 锁最多有效 10 秒：拿着锁的标签页突然关掉，别的标签页最多等这么久
const WAIT_FOR_OTHER = 5_000; // 别的标签页正在续期时，每次最多等它这么久

export class TokenRefresher {
  private inflight: Promise<FreshToken | null> | null = null;

  constructor(private readonly options: RefresherOptions) {}

  /** 续期。本标签页里同时发起的多次续期合并成一次 */
  refresh(): Promise<FreshToken | null> {
    if (!this.inflight) {
      this.inflight = this.run().finally(() => {
        this.inflight = null;
      });
    }
    return this.inflight;
  }

  private async run(): Promise<FreshToken | null> {
    const { lock, channel, request } = this.options;
    const now = this.options.now ?? Date.now;
    const sleep = this.options.sleep ?? ((ms) => new Promise<void>((resolve) => setTimeout(resolve, ms)));
    // 别的标签页拿着锁不放（比如它中途关掉了）：等锁过期（LOCK_TTL）以后自己续期，再留一秒余量
    const deadline = now() + LOCK_TTL + 1_000;
    while (true) {
      if (lock.heldByOther()) {
        const theirs = channel ? await channel.waitNext("token", WAIT_FOR_OTHER) : await sleep(500);
        if (theirs) return theirs.token;
        if (now() >= deadline) return null;
        continue;
      }
      if (!lock.acquire(LOCK_TTL)) {
        // 和别的标签页同时去拿锁，输给了对方：等它转告
        const theirs = channel ? await channel.waitNext("token", WAIT_FOR_OTHER) : null;
        if (theirs) return theirs.token;
        continue;
      }
      try {
        const mine = await request();
        if (mine) {
          channel?.send({ type: "token", token: mine });
          return mine;
        }
        // 没续上。可能是刚好被别的标签页抢先了（同一个旧令牌只能用一次）：等它转告
        const theirs = channel ? await channel.waitNext("token", 2_000) : null;
        return theirs ? theirs.token : null;
      } finally {
        lock.release();
      }
    }
  }
}
