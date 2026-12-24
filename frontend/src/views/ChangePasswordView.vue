<script setup lang="ts">
// 修改密码（docs/06-页面清单.md 2.1）。首次登录、被管理员重置密码之后，只能进这一个页面，改完才能用别的功能。
// 改完之后这个账号在别处的登录全部失效（后端的行为），所以这里直接回到登录页，用新密码重新登录。
import type { FormInstance, FormRules } from "element-plus";
import { ElMessage } from "element-plus";
import { computed, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import { sessionApi } from "@/api";
import { useAuthStore } from "@/stores/auth";

const auth = useAuthStore();
const router = useRouter();

const forced = computed(() => auth.mustChangePassword);
const userName = computed(() => auth.user?.name ?? "");

const formRef = ref<FormInstance>();
const form = reactive({ oldPassword: "", newPassword: "", confirmPassword: "" });
const rules: FormRules<typeof form> = {
  oldPassword: [{ required: true, message: "请输入现在的密码", trigger: "blur" }],
  newPassword: [
    { required: true, message: "请输入新密码", trigger: "blur" },
    { min: 8, max: 128, message: "新密码至少 8 位", trigger: "blur" },
    {
      validator: (_rule, value: string, callback) => {
        if (value && value === form.oldPassword) callback(new Error("新密码不能和现在的密码相同"));
        else callback();
      },
      trigger: "blur",
    },
  ],
  confirmPassword: [
    { required: true, message: "请再输入一次新密码", trigger: "blur" },
    {
      validator: (_rule, value: string, callback) => {
        if (value && value !== form.newPassword) callback(new Error("两次输入的新密码不一致"));
        else callback();
      },
      trigger: "blur",
    },
  ],
};

const loading = ref(false);
const serverError = ref("");

async function submit() {
  if (!(await formRef.value?.validate().catch(() => false))) return;
  loading.value = true;
  serverError.value = "";
  try {
    await sessionApi.changePassword(form.oldPassword, form.newPassword);
    auth.clearSession(); // 刷新令牌已被后端作废，本地状态同步清掉
    ElMessage.success("密码已修改，请用新密码重新登录");
    await router.replace({ name: "login" });
  } catch (caught) {
    // “原密码不正确”这类提示是后端给的，直接显示
    serverError.value = caught instanceof Error ? caught.message : String(caught);
  } finally {
    loading.value = false;
  }
}

async function leave() {
  await auth.logout();
  await router.replace({ name: "login" });
}
</script>

<template>
  <div class="password-page">
    <el-card class="password-card">
      <div class="password-heading">
        <h1>修改密码</h1>
        <p class="muted">
          {{ userName }}，{{
            forced
              ? "为了账号安全，请先修改密码再使用其他功能。"
              : "修改之后，这个账号在别处的登录会全部退出。"
          }}
        </p>
      </div>

      <el-alert
        v-if="serverError"
        :title="serverError"
        type="error"
        show-icon
        :closable="false"
        class="password-alert"
      />

      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" size="large">
        <el-form-item label="现在的密码" prop="oldPassword">
          <el-input
            v-model="form.oldPassword"
            type="password"
            autocomplete="current-password"
            show-password
          />
        </el-form-item>
        <el-form-item label="新密码" prop="newPassword">
          <el-input v-model="form.newPassword" type="password" autocomplete="new-password" show-password />
        </el-form-item>
        <el-form-item label="再输入一次新密码" prop="confirmPassword">
          <el-input
            v-model="form.confirmPassword"
            type="password"
            autocomplete="new-password"
            show-password
            @keyup.enter="submit"
          />
        </el-form-item>
        <div class="password-actions">
          <el-button @click="leave">退出登录</el-button>
          <el-button type="primary" :loading="loading" @click="submit">保存新密码</el-button>
        </div>
      </el-form>
    </el-card>
  </div>
</template>

<style scoped>
.password-page {
  min-height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px 16px;
}

.password-card {
  width: 440px;
  border-radius: 8px;
}

.password-heading h1 {
  margin: 0 0 6px;
  font-size: 20px;
}

.password-heading p {
  margin: 0 0 18px;
  line-height: 1.6;
}

.password-alert {
  margin-bottom: 16px;
}

.password-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
}
</style>
