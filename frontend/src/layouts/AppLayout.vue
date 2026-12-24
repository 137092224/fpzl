<script setup lang="ts">
// 整体布局：左边菜单按角色显示，顶栏固定显示当前用户、角色和个人空间用量（docs/06-页面清单.md 第 1 节）
import {
  ArrowDown,
  Cpu,
  DataAnalysis,
  Document,
  Files,
  Grid,
  List,
  Setting,
  Tickets,
  User,
} from "@element-plus/icons-vue";
import { computed } from "vue";
import { useRoute, useRouter } from "vue-router";

import { useAuthStore } from "@/stores/auth";
import { formatBytes } from "@/utils/format";
import { ROLE } from "@/utils/labels";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();

// 菜单顺序和可见性按 docs/06-页面清单.md 第 1 节；hasRole 是层级判断，管理员能看到财务的菜单
const menu = computed(() =>
  [
    { path: "/invoices", title: "发票池", icon: Tickets, show: true },
    { path: "/a-mode", title: "A 标准模式", icon: Document, show: true },
    { path: "/b2", title: "B2 明细表配票", icon: Grid, show: true },
    { path: "/batches", title: "我的批次", icon: List, show: true },
    { path: "/batches/all", title: "全部批次", icon: Files, show: auth.hasRole("finance") },
    { path: "/admin/rules", title: "规则与待处理", icon: Setting, show: auth.hasRole("finance") },
    { path: "/admin/users", title: "用户与配额", icon: User, show: auth.hasRole("admin") },
    { path: "/admin/ai-models", title: "AI 模型", icon: Cpu, show: auth.hasRole("admin") },
    { path: "/admin/audit", title: "审计与统计", icon: DataAnalysis, show: auth.hasRole("finance") },
  ].filter((item) => item.show),
);

// 批次详情没有自己的菜单项，高亮“我的批次”（全部批次页本身精确匹配优先）
const activePath = computed(() =>
  route.path.startsWith("/batches/") && route.path !== "/batches/all" ? "/batches" : route.path,
);

const storage = computed(() => {
  const user = auth.user;
  if (!user || user.storage_quota_bytes <= 0) return null;
  const percent = (user.storage_used_bytes / user.storage_quota_bytes) * 100;
  const color = percent >= 90 ? "#f56c6c" : percent >= 70 ? "#e6a23c" : "#67c23a";
  return {
    percent: Math.min(100, Math.round(percent * 10) / 10),
    color,
    text: `个人空间 ${formatBytes(user.storage_used_bytes)} / ${formatBytes(user.storage_quota_bytes)}`,
  };
});

async function onCommand(command: string | number | object) {
  if (command === "password") {
    await router.push({ name: "change-password" });
  } else if (command === "logout") {
    await auth.logout();
    await router.push({ name: "login" });
  }
}
</script>

<template>
  <el-container class="layout">
    <el-aside width="216px" class="layout-aside">
      <div class="brand">
        <el-icon :size="22"><Tickets /></el-icon><span>智票通</span>
      </div>
      <el-menu :default-active="activePath" router class="layout-menu">
        <el-menu-item v-for="item in menu" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.title }}</span>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header height="56px" class="layout-header">
        <div class="header-title">{{ route.meta.title }}</div>
        <div class="header-right">
          <div v-if="storage" class="storage">
            <el-progress
              :percentage="storage.percent"
              :color="storage.color"
              :stroke-width="8"
              :show-text="false"
              class="storage-bar"
            />
            <span class="storage-text">{{ storage.text }}</span>
          </div>
          <el-dropdown trigger="click" @command="onCommand">
            <span class="user" data-testid="user-menu">
              <span>{{ auth.user?.name }}</span>
              <el-tag size="small" type="info" effect="plain">{{
                auth.user ? ROLE[auth.user.role] : ""
              }}</el-tag>
              <el-icon><ArrowDown /></el-icon>
            </span>
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="password">修改密码</el-dropdown-item>
                <el-dropdown-item command="logout" divided>退出登录</el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </div>
      </el-header>

      <el-main class="layout-main">
        <router-view />
      </el-main>
    </el-container>
  </el-container>
</template>

<style scoped>
.layout {
  height: 100%;
}

.layout-aside {
  background: var(--zpt-aside-bg);
  color: var(--zpt-aside-text);
}

.brand {
  display: flex;
  align-items: center;
  gap: 10px;
  height: 56px;
  padding: 0 22px;
  font-size: 18px;
  font-weight: 600;
  color: #fff;
}

.layout-menu {
  border-right: none;
  background: var(--zpt-aside-bg);
  --el-menu-bg-color: var(--zpt-aside-bg);
  --el-menu-text-color: var(--zpt-aside-text);
  --el-menu-hover-bg-color: #263445;
  --el-menu-active-color: #ffffff;
}

.layout-menu :deep(.el-menu-item.is-active) {
  background: #409eff;
}

.layout-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  background: #fff;
  border-bottom: 1px solid #e4e7ed;
}

.header-title {
  font-size: 16px;
  font-weight: 600;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 24px;
}

.storage {
  display: flex;
  align-items: center;
  gap: 10px;
}

.storage-bar {
  width: 160px;
}

.storage-text {
  color: #606266;
  white-space: nowrap;
}

.user {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  outline: none;
}

.layout-main {
  padding: 20px;
}
</style>
