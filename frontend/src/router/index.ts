import { createRouter, createWebHistory } from "vue-router";
import type { RouteRecordRaw } from "vue-router";

import { useAuthStore } from "@/stores/auth";
import type { Role } from "@/api/index";

declare module "vue-router" {
  interface RouteMeta {
    /** 页面标题，显示在浏览器标签上 */
    title?: string;
    /** 不用登录就能看 */
    public?: boolean;
    /** 最低角色（层级判断：财务页管理员也能进）。不写就是登录即可 */
    roles?: Role[];
  }
}

const routes: RouteRecordRaw[] = [
  {
    path: "/login",
    name: "login",
    component: () => import("@/views/login/LoginView.vue"),
    meta: { public: true, title: "登录" },
  },
  {
    path: "/change-password",
    name: "change-password",
    component: () => import("@/views/ChangePasswordView.vue"),
    meta: { title: "修改密码" },
  },
  {
    path: "/",
    component: () => import("@/layouts/AppLayout.vue"),
    children: [
      { path: "", redirect: { name: "invoices" } },
      {
        path: "invoices",
        name: "invoices",
        component: () => import("@/views/invoices/InvoicesView.vue"),
        meta: { title: "发票池" },
      },
      {
        path: "a-mode",
        name: "a-mode",
        component: () => import("@/views/batches/AModeView.vue"),
        meta: { title: "A 标准模式" },
      },
      {
        path: "b2",
        name: "b2",
        component: () => import("@/views/batches/B2View.vue"),
        meta: { title: "B2 明细表配票" },
      },
      {
        path: "batches",
        name: "batches",
        component: () => import("@/views/batches/BatchListView.vue"),
        props: { all: false },
        meta: { title: "我的批次" },
      },
      {
        path: "batches/all",
        name: "batches-all",
        component: () => import("@/views/batches/BatchListView.vue"),
        props: { all: true },
        meta: { title: "全部批次", roles: ["finance"] },
      },
      {
        path: "batches/:id",
        name: "batch-detail",
        component: () => import("@/views/batches/BatchDetailView.vue"),
        meta: { title: "批次详情" },
      },
      {
        path: "admin/rules",
        name: "admin-rules",
        component: () => import("@/views/admin/AdminRulesView.vue"),
        meta: { title: "规则与待处理", roles: ["finance"] },
      },
      {
        path: "admin/users",
        name: "admin-users",
        component: () => import("@/views/admin/AdminUsersView.vue"),
        meta: { title: "用户与配额", roles: ["admin"] },
      },
      {
        path: "admin/ai-models",
        name: "admin-ai-models",
        component: () => import("@/views/admin/AdminAiModelsView.vue"),
        meta: { title: "AI 模型", roles: ["admin"] },
      },
      {
        path: "admin/audit",
        name: "admin-audit",
        component: () => import("@/views/admin/AdminAuditView.vue"),
        meta: { title: "审计与统计", roles: ["finance"] },
      },
      {
        path: ":pathMatch(.*)*",
        name: "not-found",
        component: () => import("@/views/NotFoundView.vue"),
        meta: { title: "页面不存在" },
      },
    ],
  },
];

export const router = createRouter({
  history: createWebHistory(),
  routes,
  scrollBehavior: () => ({ top: 0 }),
});

// 权限守卫：没登录去登录页；必须改密码的只能进改密码页；角色不够的回发票池
router.beforeEach(async (to) => {
  const auth = useAuthStore();
  await auth.start();
  document.title = to.meta.title ? `${to.meta.title} · 智票通` : "智票通";

  if (to.meta.public) {
    return auth.isLoggedIn && to.name === "login" ? { name: "invoices" } : true;
  }
  if (!auth.isLoggedIn) {
    return to.name === "login" ? true : { name: "login", query: { redirect: to.fullPath } };
  }
  if (auth.mustChangePassword && to.name !== "change-password") {
    return { name: "change-password" };
  }
  const allowed = to.meta.roles;
  // 层级判断：roles 写的是最低角色，财务的页面管理员也能进（hasRole 本身就是层级的）
  if (allowed && auth.user && !allowed.some((role) => auth.hasRole(role))) return { name: "invoices" };
  return true;
});
