<script setup lang="ts">
// 登录页（docs/06-页面清单.md 2.1）。错误提示不区分“账号不存在”和“密码错误”；被锁定时显示剩余时间
import { Tickets } from "@element-plus/icons-vue";
import type { FormInstance, FormRules } from "element-plus";
import { computed, onBeforeUnmount, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import { ApiError } from "@/api/errors";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const router = useRouter();
const route = useRoute();

const formRef = ref<FormInstance>();
const form = reactive({ username: "", password: "" });
const rules: FormRules<typeof form> = {
  username: [{ required: true, message: "请输入账号", trigger: "blur" }],
  password: [{ required: true, message: "请输入密码", trigger: "blur" }],
};

const loading = ref(false);
const error = ref("");
const lockSeconds = ref(0);
let lockTimer: ReturnType<typeof setInterval> | undefined;

const lockText = computed(() => {
  if (lockSeconds.value <= 0) return "";
  const minutes = Math.floor(lockSeconds.value / 60);
  const seconds = lockSeconds.value % 60;
  return minutes > 0 ? `请 ${minutes} 分 ${seconds} 秒后再试` : `请 ${seconds} 秒后再试`;
});

function startCountdown(seconds: number) {
  clearInterval(lockTimer);
  lockSeconds.value = seconds;
  lockTimer = setInterval(() => {
    lockSeconds.value -= 1;
    if (lockSeconds.value <= 0) clearInterval(lockTimer);
  }, 1000);
}

onBeforeUnmount(() => clearInterval(lockTimer));

async function submit() {
  if (loading.value || lockSeconds.value > 0) return;
  if (!(await formRef.value?.validate().catch(() => false))) return;
  loading.value = true;
  error.value = "";
  try {
    await auth.login(form.username, form.password);
    // 登录前想去的页面：只认站内地址，防止被利用跳到别的网站
    const redirect = route.query.redirect;
    const target =
      typeof redirect === "string" && redirect.startsWith("/") && !redirect.startsWith("//")
        ? redirect
        : { name: "invoices" };
    await router.replace(target);
  } catch (caught) {
    if (caught instanceof ApiError && caught.code === "AUTH_LOCKED") {
      error.value = caught.message;
      const wait = caught.detail["retry_after_seconds"];
      if (typeof wait === "number") startCountdown(wait);
    } else {
      // 后端的提示本来就是给人看的：“账号或密码不正确”“连不上服务器……”
      error.value = caught instanceof Error ? caught.message : String(caught);
    }
  } finally {
    loading.value = false;
  }
}
</script>

<template>
  <div class="login-page">
    <el-card class="login-card">
      <div class="login-brand">
        <el-icon :size="30" color="#409eff"><Tickets /></el-icon>
        <h1>智票通</h1>
      </div>
      <p class="login-sub">发票导入、查重、复核，报销单生成</p>

      <el-alert
        v-if="error && lockSeconds <= 0"
        :title="error"
        type="error"
        show-icon
        :closable="false"
        class="login-alert"
      />
      <el-alert
        v-else-if="lockSeconds > 0"
        :title="`${error}（${lockText}）`"
        type="warning"
        show-icon
        :closable="false"
        class="login-alert"
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        size="large"
        @submit.prevent="submit"
      >
        <el-form-item prop="username">
          <el-input v-model="form.username" placeholder="账号" autocomplete="username" autofocus />
        </el-form-item>
        <el-form-item prop="password">
          <el-input
            v-model="form.password"
            type="password"
            placeholder="密码"
            autocomplete="current-password"
            show-password
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-button
          type="primary"
          size="large"
          class="login-button"
          :loading="loading"
          :disabled="lockSeconds > 0"
          native-type="submit"
        >
          登录
        </el-button>
      </el-form>

      <p class="login-hint muted">账号由管理员开通。首次登录或者密码被重置后，要先修改密码才能使用。</p>
    </el-card>
  </div>
</template>

<style scoped>
.login-page {
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px 16px;
  background: linear-gradient(160deg, #1f2d3d 0%, #2f4a6b 60%, #3d6491 100%);
}

.login-card {
  width: 400px;
  border-radius: 8px;
}

.login-brand {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  color: #303133;
}

.login-brand h1 {
  margin: 0;
  font-size: 24px;
}

.login-sub {
  margin: 8px 0 20px;
  text-align: center;
  color: #909399;
}

.login-alert {
  margin-bottom: 16px;
}

.login-button {
  width: 100%;
  margin-top: 4px;
}

.login-hint {
  margin: 16px 0 0;
  font-size: 12px;
  line-height: 1.6;
}
</style>
