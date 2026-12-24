import { describe, expect, it, vi } from "vitest";

import { createTabLock, TokenRefresher } from "@/auth/crossTab";
import type { FreshToken, TabChannel, TabLock, TabMessage } from "@/auth/crossTab";

function memoryStorage() {
  const data = new Map<string, string>();
  return {
    data,
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
  };
}

function freshToken(tag: string): FreshToken {
  return {
    accessToken: `access-${tag}`,
    expiresIn: 900,
    user: {
      id: 1,
      username: "zhang",
      name: "张三",
      department: null,
      job_title: null,
      role: "employee",
      storage_quota_bytes: 1,
      storage_used_bytes: 0,
      must_change_password: false,
    },
  };
}

/** 可控的标签页通道：send 记下来，waitNext 依次给出事先排好的回复 */
function fakeChannel(replies: TabMessage[] = []) {
  const sent: TabMessage[] = [];
  const queue = [...replies];
  const channel = {
    send: (message: TabMessage) => sent.push(message),
    waitNext: async () => queue.shift() ?? null,
    subscribe: () => () => {},
    close: () => {},
  } as unknown as TabChannel;
  return { channel, sent };
}

function fixedLock(value: boolean): TabLock {
  return { heldByOther: () => value, acquire: () => !value, release: () => {} };
}

describe("createTabLock", () => {
  it("拿到锁之后别人看得到，放锁之后就没有了", () => {
    const storage = memoryStorage();
    const mine = createTabLock(storage, "lock", "tab-a", () => 1000);
    const other = createTabLock(storage, "lock", "tab-b", () => 1000);
    expect(mine.acquire(5000)).toBe(true);
    expect(mine.heldByOther()).toBe(false);
    expect(other.heldByOther()).toBe(true);
    expect(other.acquire(5000)).toBe(false); // 别人拿着，拿不到
    mine.release();
    expect(other.heldByOther()).toBe(false);
    expect(other.acquire(5000)).toBe(true);
  });

  it("过期的锁等于没有锁；只放自己拿的那把", () => {
    let now = 1000;
    const storage = memoryStorage();
    const mine = createTabLock(storage, "lock", "tab-a", () => now);
    const other = createTabLock(storage, "lock", "tab-b", () => now);
    expect(mine.acquire(5000)).toBe(true);
    now = 6001; // 锁过期
    expect(other.heldByOther()).toBe(false);
    expect(other.acquire(5000)).toBe(true);
    mine.release(); // 不能把别人刚拿到的锁放掉
    expect(other.heldByOther()).toBe(false);
    expect(storage.getItem("lock")).not.toBeNull();
  });

  it("存在本地存储里的只有编号和过期时刻，没有令牌", () => {
    const storage = memoryStorage();
    const lock = createTabLock(storage, "lock", "tab-a", () => 1000);
    lock.acquire(5000);
    const stored = JSON.parse(storage.getItem("lock") ?? "{}") as Record<string, unknown>;
    expect(Object.keys(stored).sort()).toEqual(["id", "until"]);
    expect(stored["id"]).toBe("tab-a");
  });

  it("存储里的内容坏了当作没人拿着", () => {
    const storage = memoryStorage();
    storage.setItem("lock", "not json");
    const lock = createTabLock(storage, "lock", "tab-a", () => 1000);
    expect(lock.heldByOther()).toBe(false);
    expect(lock.acquire(5000)).toBe(true);
  });
});

describe("TokenRefresher", () => {
  it("本标签页同时发起的多次续期合并成一次请求", async () => {
    const token = freshToken("one");
    let resolveRequest: (value: FreshToken | null) => void = () => {};
    const request = vi.fn(() => new Promise<FreshToken | null>((resolve) => (resolveRequest = resolve)));
    const { channel, sent } = fakeChannel();
    const refresher = new TokenRefresher({ request, lock: fixedLock(false), channel });
    const first = refresher.refresh();
    const second = refresher.refresh();
    resolveRequest(token);
    expect(await first).toEqual(token);
    expect(await second).toEqual(token);
    expect(request).toHaveBeenCalledTimes(1);
    expect(sent).toEqual([{ type: "token", token }]); // 续到之后转告其他标签页
  });

  it("别的标签页正在续期时，直接用它转告的令牌，不自己续", async () => {
    const theirs = freshToken("theirs");
    const request = vi.fn(async () => freshToken("mine"));
    const { channel } = fakeChannel([{ type: "token", token: theirs }]);
    const refresher = new TokenRefresher({ request, lock: fixedLock(true), channel });
    expect(await refresher.refresh()).toEqual(theirs);
    expect(request).not.toHaveBeenCalled();
  });

  it("抢锁输了、对方续上并转告时，用对方的令牌", async () => {
    const theirs = freshToken("theirs");
    const request = vi.fn(async () => freshToken("mine"));
    const { channel } = fakeChannel([{ type: "token", token: theirs }]);
    const lock: TabLock = { heldByOther: () => false, acquire: () => false, release: () => {} };
    const refresher = new TokenRefresher({ request, lock, channel });
    expect(await refresher.refresh()).toEqual(theirs);
    expect(request).not.toHaveBeenCalled();
  });

  it("自己续期返回空时，等别的标签页抢先续上的令牌", async () => {
    const theirs = freshToken("theirs");
    const { channel, sent } = fakeChannel([{ type: "token", token: theirs }]);
    const request = vi.fn(async () => null);
    const refresher = new TokenRefresher({ request, lock: fixedLock(false), channel });
    expect(await refresher.refresh()).toEqual(theirs);
    expect(request).toHaveBeenCalledTimes(1);
    expect(sent).toEqual([]); // 自己没续到，不转告
  });

  it("谁都没续上时返回 null", async () => {
    const request = vi.fn(async () => null);
    const refresher = new TokenRefresher({ request, lock: fixedLock(false), channel: null });
    expect(await refresher.refresh()).toBeNull();
  });

  it("续期时即使没有通道也能照常工作", async () => {
    const token = freshToken("solo");
    const request = vi.fn(async () => token);
    const refresher = new TokenRefresher({ request, lock: fixedLock(false), channel: null });
    expect(await refresher.refresh()).toEqual(token);
  });
});
