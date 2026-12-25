// 登录状态。访问令牌只放在内存里（Pinia 的状态），不写 localStorage 或 sessionStorage（docs/04-技术方案.md 第 6 节）；
// 续期靠 HttpOnly Cookie。关掉页面后内存里的令牌就没了，重新打开时用 Cookie 静默续期。
import { computed, ref } from "vue";
import { defineStore } from "pinia";

import type { components } from "@/api/schema.d.ts";
import { client, setAccessTokenProvider } from "@/api/client";
import { ApiError, toApiError } from "@/api/errors";
import { createTabChannel, createTabLock, TokenRefresher } from "@/auth/crossTab";
import type { FreshToken, TabChannel } from "@/auth/crossTab";

type LoginResponse = components["schemas"]["LoginResponse"];
type UserPublic = components["schemas"]["UserPublic"];
type Role = UserPublic["role"];

export const ROLE_RANK: Record<Role, number> = { employee: 0, finance: 1, admin: 2 };

const REFRESH_AHEAD = 90_000; // 令牌过期前这么久就去续期（令牌本身 15 分钟有效）
const STILL_VALID = 30_000; // 剩余寿命多于这个数就直接用，不续期
const RETRY_SOON = 20_000; // 续期时连不上服务器，过这么久再试
const CHANNEL_NAME = "zpt-auth";
const LOCK_KEY = "zpt-auth-refresh-lock";

function toFresh(data: LoginResponse): FreshToken {
  return { accessToken: data.access_token, expiresIn: data.expires_in, user: data.user };
}

type LockStorage = Parameters<typeof createTabLock>[0];

/** 浏览器禁用了本地存储时 localStorage 一访问就抛错。这时退回一个只在本页面内有效的替身：跨标签页协调不了，但不影响使用 */
function lockStorage(): LockStorage {
  try {
    const storage = globalThis.localStorage;
    const probe = "__zpt_probe__";
    storage.setItem(probe, "1");
    storage.removeItem(probe);
    return storage;
  } catch {
    const memory = new Map<string, string>();
    return {
      getItem: (key) => memory.get(key) ?? null,
      setItem: (key, value) => void memory.set(key, value),
      removeItem: (key) => void memory.delete(key),
    };
  }
}

export const useAuthStore = defineStore("auth", () => {
  const user = ref<UserPublic | null>(null);
  const token = ref("");
  const expiresAt = ref(0); // 令牌过期的时刻，毫秒时间戳

  // 注册到 openapi-fetch 中间件：所有带类型接口（含 reloadUser）自动带上最新 Authorization 头（QA-E1）
  setAccessTokenProvider(() => token.value);

  const isLoggedIn = computed(() => token.value !== "" && user.value !== null);
  const mustChangePassword = computed(() => user.value?.must_change_password === true);
  const hasRole = (minimum: Role) =>
    user.value !== null && (ROLE_RANK[user.value.role] ?? 0) >= (ROLE_RANK[minimum] ?? 0);

  // ---------------------------------------------------------------- 续期
  const channel: TabChannel | null = createTabChannel(CHANNEL_NAME);
  const refresher = new TokenRefresher({
    lock: createTabLock(lockStorage(), LOCK_KEY, crypto.randomUUID()),
    channel,
    request: async () => {
      let data: LoginResponse | undefined;
      let response: Response;
      try {
        ({ data, response } = await client.POST("/api/v1/auth/refresh"));
      } catch {
        throw new ApiError("连不上服务器，请检查网络后重试", "NETWORK", 0);
      }
      return response.ok && data ? toFresh(data) : null; // 续不上就是没有登录状态了
    },
  });

  let refreshTimer: ReturnType<typeof setTimeout> | undefined;
  let retryTimer: ReturnType<typeof setTimeout> | undefined;

  function adopt(fresh: FreshToken) {
    token.value = fresh.accessToken;
    expiresAt.value = Date.now() + fresh.expiresIn * 1000;
    user.value = fresh.user;
    scheduleRefresh();
  }

  function clear() {
    clearTimeout(refreshTimer);
    token.value = "";
    expiresAt.value = 0;
    user.value = null;
  }

  function scheduleRefresh() {
    clearTimeout(refreshTimer);
    if (!token.value) return;
    const wait = expiresAt.value - REFRESH_AHEAD - Date.now();
    refreshTimer = setTimeout(() => void refreshSession(), Math.max(wait, 1_000));
  }

  /** 续期登录状态。成功或者“确实已经没有登录状态”都正常返回；只有连不上服务器、而且手里的令牌已经过期时才抛错 */
  async function refreshSession(): Promise<boolean> {
    try {
      clearTimeout(retryTimer);
      const fresh = await refresher.refresh();
      if (fresh) adopt(fresh);
      else clear();
      return fresh !== null;
    } catch (error) {
      // 连不上服务器：令牌还能用就先用着，过一会儿再试；已经过期了就只能把错报出去
      clearTimeout(retryTimer);
      retryTimer = setTimeout(() => void refreshSession().catch(() => {}), RETRY_SOON);
      if (token.value && expiresAt.value > Date.now()) return true;
      clear();
      throw error;
    }
  }

  // ---------------------------------------------------------------- 对外
  let started: Promise<void> | null = null;

  /** 页面打开时调一次：用 Cookie 把登录状态找回来，并开始监听其他标签页 */
  function start(): Promise<void> {
    started ??= (async () => {
      channel?.subscribe((message) => {
        if (message.type === "token") adopt(message.token);
        else clear();
      });
      if (typeof document !== "undefined") {
        document.addEventListener("visibilitychange", () => {
          if (document.visibilityState === "visible" && token.value) void ensureToken().catch(() => {});
        });
      }
      await refreshSession().catch(() => {}); // 没有 Cookie 或者已过期：就是没登录，不算错
    })();
    return started;
  }

  /** 发请求之前调：保证手里有一个还能用的令牌，没有就先续期。续不上就抛 401 */
  function ensureToken(): Promise<void> {
    return ensureTokenFresh(STILL_VALID);
  }

  /** 马上要做一件耗时的事（比如上传大文件）之前调：令牌剩余寿命不够 requiredMs 就先续期 */
  async function ensureTokenFresh(requiredMs = STILL_VALID): Promise<void> {
    await start();
    if (token.value && expiresAt.value - Date.now() > requiredMs) return;
    if (!(await refreshSession())) {
      throw new ApiError("登录已过期，请重新登录", "AUTH_FAILED", 401);
    }
  }

  /** 请求被拒（401）之后调：再续期一次。成功返回 true，调用方可以重发刚才的请求 */
  async function recoverFromUnauthorized(): Promise<boolean> {
    if (!token.value) return false; // 本来就没登录，不用试
    return refreshSession();
  }

  async function login(username: string, password: string): Promise<void> {
    let data: LoginResponse | undefined;
    let error: unknown;
    let response: Response;
    try {
      ({ data, error, response } = await client.POST("/api/v1/auth/login", {
        body: { username: username.trim(), password },
      }));
    } catch {
      throw new ApiError("连不上服务器，请检查网络后重试", "NETWORK", 0);
    }
    if (!response.ok || !data) throw await toApiError(response, error);
    adopt(toFresh(data));
  }

  /** 重新读自己的信息：已用空间、必须改密码的标记在上传、删除之后会变 */
  async function reloadUser(): Promise<void> {
    if (!token.value) return;
    const { data, response } = await client.GET("/api/v1/auth/me");
    if (response.ok && data) user.value = data;
  }

  async function logout(): Promise<void> {
    channel?.send({ type: "logout" });
    try {
      await client.POST("/api/v1/auth/logout"); // 撤销刷新令牌、清掉 Cookie
    } catch {
      // 连不上服务器也要退出：本地的登录状态照清，Cookie 到期后自然失效
    }
    clear();
  }

  return {
    user,
    token,
    isLoggedIn,
    mustChangePassword,
    hasRole,
    start,
    ensureToken,
    ensureTokenFresh,
    recoverFromUnauthorized,
    reloadUser,
    clearSession: clear,
    login,
    logout,
  };
});
