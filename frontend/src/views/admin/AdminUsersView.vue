<script setup lang="ts">
// 后台 · 用户与配额（docs/06-页面清单.md 2.9），仅管理员。
// 表格：账号、姓名、部门、职别、角色、发票数、空间已用和上限、启用状态。新建、编辑、重置密码、调整配额、停用。
import { Plus, Refresh, Search } from "@element-plus/icons-vue";
import type { FormInstance, FormRules } from "element-plus";
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";

import type { Role, UserWithStats } from "@/api";
import { adminApi, ApiError } from "@/api";
import { errorText } from "@/api/errors";
import { useAuthStore } from "@/stores/auth";
import { formatBytes } from "@/utils/format";
import { ROLE } from "@/utils/labels";

const auth = useAuthStore();

const GB = 1024 ** 3;
const QUOTA_PRESETS = [1, 2, 5];

// ---------------------------------------------------------------- 列表和筛选
const filters = reactive({
  q: "",
  role: "",
  active: "", // "" 全部， "true" 启用， "false" 已停用
  page: 1,
  pageSize: 20,
});
const rows = ref<UserWithStats[]>([]);
const total = ref(0);
const loading = ref(false);
const failure = ref("");
let sequence = 0;

async function loadUsers() {
  const current = ++sequence;
  loading.value = true;
  failure.value = "";
  try {
    const result = await adminApi.users({
      q: filters.q.trim() || undefined,
      role: filters.role || undefined,
      is_active: filters.active === "" ? undefined : filters.active === "true",
      page: filters.page,
      page_size: filters.pageSize,
    });
    if (current !== sequence) return;
    rows.value = result.items;
    total.value = result.total;
  } catch (caught) {
    if (current === sequence) failure.value = errorText(caught);
  } finally {
    if (current === sequence) loading.value = false;
  }
}

function search() {
  filters.page = 1;
  void loadUsers();
}

function resetFilters() {
  filters.q = "";
  filters.role = "";
  filters.active = "";
  search();
}

onMounted(loadUsers);

// el-table 的插槽把每行标成宽泛的 DefaultRow，这里收窄回账号类型
const userOf = (row: unknown) => row as UserWithStats;

function isSelf(row: UserWithStats): boolean {
  return row.id === auth.user?.id;
}

function quotaPercent(row: UserWithStats): number {
  if (row.storage_quota_bytes <= 0) return 0;
  return Math.min(100, Math.round((row.storage_used_bytes / row.storage_quota_bytes) * 1000) / 10);
}

function quotaColor(row: UserWithStats): string {
  const percent = quotaPercent(row);
  return percent >= 90 ? "#f56c6c" : percent >= 70 ? "#e6a23c" : "#67c23a";
}

// ---------------------------------------------------------------- 新建 / 编辑
const dialogOpen = ref(false);
const mode = ref<"create" | "edit">("create");
const editing = ref<UserWithStats | null>(null);
const formRef = ref<FormInstance>();
const saving = ref(false);
const serverError = ref("");

const form = reactive({
  username: "",
  name: "",
  department: "",
  job_title: "",
  role: "employee" as Role,
  password: "",
  quotaGb: 1,
});

const rules: FormRules<typeof form> = {
  username: [
    { required: true, message: "请输入登录账号", trigger: "blur" },
    {
      validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
        if (!value.trim()) callback();
        else if (!/^[A-Za-z0-9._@-]{2,64}$/.test(value.trim()))
          callback(new Error("2 到 64 位，只能用英文字母、数字和 . _ @ -"));
        else callback();
      },
      trigger: "blur",
    },
  ],
  name: [{ required: true, message: "请输入姓名", trigger: "blur" }],
  password: [
    { required: true, message: "请设置初始密码", trigger: "blur" },
    { min: 8, max: 128, message: "密码至少 8 位", trigger: "blur" },
  ],
  role: [{ required: true, message: "请选择角色", trigger: "change" }],
};

const dialogTitle = computed(() =>
  mode.value === "create" ? "新建账号" : `编辑账号 · ${editing.value?.username ?? ""}`,
);
const minQuotaGb = computed(() => {
  // 配额不能低于已用空间；给一个比“已用”稍大的下限，后端还会再检查一次
  const used = editing.value?.storage_used_bytes ?? 0;
  return Math.max(0.1, Math.ceil((used / GB) * 100) / 100);
});

function openCreate() {
  mode.value = "create";
  editing.value = null;
  serverError.value = "";
  Object.assign(form, {
    username: "",
    name: "",
    department: "",
    job_title: "",
    role: "employee" as Role,
    password: "",
    quotaGb: 1,
  });
  dialogOpen.value = true;
  formRef.value?.clearValidate();
}

function openEdit(row: UserWithStats) {
  mode.value = "edit";
  editing.value = row;
  serverError.value = "";
  Object.assign(form, {
    username: row.username,
    name: row.name,
    department: row.department ?? "",
    job_title: row.job_title ?? "",
    role: row.role as Role,
    password: "",
    quotaGb: Math.round((row.storage_quota_bytes / GB) * 100) / 100,
  });
  dialogOpen.value = true;
  formRef.value?.clearValidate();
}

function setQuota(gb: number) {
  form.quotaGb = gb;
}

async function submit() {
  if (!(await formRef.value?.validate().catch(() => false))) return;
  if (form.quotaGb < minQuotaGb.value) {
    serverError.value = `配额不能低于已用空间（${minQuotaGb.value} GB）`;
    return;
  }
  saving.value = true;
  serverError.value = "";
  try {
    const quotaBytes = Math.round(form.quotaGb * GB);
    if (mode.value === "create") {
      await adminApi.createUser({
        username: form.username.trim().toLowerCase(),
        password: form.password,
        name: form.name.trim(),
        department: form.department.trim() || null,
        job_title: form.job_title.trim() || null,
        role: form.role,
        storage_quota_bytes: quotaBytes,
      });
      ElMessage.success(`账号 ${form.username.trim().toLowerCase()} 已创建，本人首次登录要先改密码`);
    } else if (editing.value) {
      const row = editing.value;
      const patch: Parameters<typeof adminApi.updateUser>[1] = {};
      if (form.name.trim() !== row.name) patch.name = form.name.trim();
      const department = form.department.trim() || null;
      if (department !== (row.department ?? null)) patch.department = department;
      const jobTitle = form.job_title.trim() || null;
      if (jobTitle !== (row.job_title ?? null)) patch.job_title = jobTitle;
      if (form.role !== row.role) patch.role = form.role;
      if (quotaBytes !== row.storage_quota_bytes) patch.storage_quota_bytes = quotaBytes;
      if (!Object.keys(patch).length) {
        dialogOpen.value = false;
        return;
      }
      await adminApi.updateUser(row.id, patch);
      ElMessage.success("已保存");
    }
    dialogOpen.value = false;
    await loadUsers();
  } catch (caught) {
    serverError.value = errorText(caught);
  } finally {
    saving.value = false;
  }
}

// ---------------------------------------------------------------- 重置密码
const resetOpen = ref(false);
const resetTarget = ref<UserWithStats | null>(null);
const resetFormRef = ref<FormInstance>();
const resetForm = reactive({ password: "", confirm: "" });
const resetSaving = ref(false);
const resetError = ref("");

const resetRules: FormRules<typeof resetForm> = {
  password: [
    { required: true, message: "请输入新密码", trigger: "blur" },
    { min: 8, max: 128, message: "密码至少 8 位", trigger: "blur" },
  ],
  confirm: [
    { required: true, message: "请再输入一次新密码", trigger: "blur" },
    {
      validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
        if (value && value !== resetForm.password) callback(new Error("两次输入的新密码不一致"));
        else callback();
      },
      trigger: "blur",
    },
  ],
};

function openReset(row: UserWithStats) {
  resetTarget.value = row;
  resetForm.password = "";
  resetForm.confirm = "";
  resetError.value = "";
  resetOpen.value = true;
  resetFormRef.value?.clearValidate();
}

async function submitReset() {
  if (!resetTarget.value) return;
  if (!(await resetFormRef.value?.validate().catch(() => false))) return;
  resetSaving.value = true;
  resetError.value = "";
  try {
    await adminApi.resetPassword(resetTarget.value.id, resetForm.password);
    ElMessage.success(`已重置 ${resetTarget.value.name} 的密码，本人下次登录必须先改密码`);
    resetOpen.value = false;
  } catch (caught) {
    resetError.value = errorText(caught);
  } finally {
    resetSaving.value = false;
  }
}

// ---------------------------------------------------------------- 停用 / 启用
async function toggleActive(row: UserWithStats) {
  if (row.is_active) {
    try {
      await ElMessageBox.confirm(
        `停用后 ${row.name}（${row.username}）立即无法登录，已经登录的会话也马上失效。之后可以再启用。`,
        "停用账号",
        {
          type: "warning",
          confirmButtonText: "停用",
          cancelButtonText: "取消",
          confirmButtonClass: "el-button--danger",
        },
      );
    } catch {
      return;
    }
  }
  try {
    await adminApi.updateUser(row.id, { is_active: !row.is_active });
    ElMessage.success(row.is_active ? `已停用 ${row.name}` : `已启用 ${row.name}`);
    await loadUsers();
  } catch (caught) {
    ElMessage.error(errorText(caught));
    if (caught instanceof ApiError && caught.status === 409) await loadUsers();
  }
}
</script>

<template>
  <div class="users-page">
    <div class="panel">
      <div class="toolbar">
        <el-input
          v-model="filters.q"
          placeholder="账号或姓名"
          clearable
          style="width: 220px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-select v-model="filters.role" placeholder="角色" clearable style="width: 130px" @change="search">
          <el-option v-for="(label, code) in ROLE" :key="code" :label="label" :value="code" />
        </el-select>
        <el-select
          v-model="filters.active"
          placeholder="启用状态"
          clearable
          style="width: 130px"
          @change="search"
        >
          <el-option label="启用" value="true" />
          <el-option label="已停用" value="false" />
        </el-select>
        <el-button type="primary" plain :icon="Search" @click="search">查询</el-button>
        <el-button link @click="resetFilters">重置</el-button>
        <span class="spacer" />
        <el-button :icon="Refresh" title="刷新" @click="loadUsers" />
        <el-button type="primary" :icon="Plus" data-testid="create-user" @click="openCreate"
          >新建账号</el-button
        >
      </div>

      <el-table
        v-loading="loading"
        :data="rows"
        row-key="id"
        class="users-table"
        data-testid="users-table"
        :row-class-name="({ row }: { row: UserWithStats }) => (row.is_active ? '' : 'row-disabled')"
      >
        <el-table-column label="账号" min-width="120">
          <template #default="{ row }">
            <span class="numeric">{{ row.username }}</span>
            <el-tag v-if="isSelf(userOf(row))" size="small" type="info" effect="plain" class="self-tag"
              >我</el-tag
            >
          </template>
        </el-table-column>
        <el-table-column label="姓名" min-width="100">
          <template #default="{ row }">{{ row.name }}</template>
        </el-table-column>
        <el-table-column label="部门" min-width="110">
          <template #default="{ row }">{{ row.department || "—" }}</template>
        </el-table-column>
        <el-table-column label="职别" min-width="110">
          <template #default="{ row }">{{ row.job_title || "—" }}</template>
        </el-table-column>
        <el-table-column label="角色" width="92">
          <template #default="{ row }">
            <el-tag
              :type="row.role === 'admin' ? 'danger' : row.role === 'finance' ? 'warning' : 'info'"
              size="small"
              effect="plain"
            >
              {{ ROLE[row.role] ?? row.role }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="发票数" width="84" align="right">
          <template #default="{ row }"
            ><span class="numeric">{{ row.invoice_count }}</span></template
          >
        </el-table-column>
        <el-table-column label="空间（已用 / 上限）" min-width="210">
          <template #default="{ row }">
            <div class="quota">
              <span class="numeric"
                >{{ formatBytes(row.storage_used_bytes) }} / {{ formatBytes(row.storage_quota_bytes) }}</span
              >
              <el-progress
                :percentage="quotaPercent(userOf(row))"
                :color="quotaColor(userOf(row))"
                :stroke-width="6"
                :show-text="false"
              />
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="86">
          <template #default="{ row }">
            <el-tag :type="row.is_active ? 'success' : 'info'" size="small" effect="light">{{
              row.is_active ? "启用" : "已停用"
            }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openEdit(userOf(row))">编辑</el-button>
            <el-button link type="primary" size="small" @click="openReset(userOf(row))">重置密码</el-button>
            <el-tooltip
              v-if="isSelf(userOf(row)) && row.is_active"
              content="不能停用自己的账号"
              placement="top"
            >
              <span class="disabled-wrap"
                ><el-button link type="danger" size="small" disabled>停用</el-button></span
              >
            </el-tooltip>
            <el-button
              v-else
              link
              :type="row.is_active ? 'danger' : 'success'"
              size="small"
              :data-testid="`toggle-${row.username}`"
              @click="toggleActive(userOf(row))"
            >
              {{ row.is_active ? "停用" : "启用" }}
            </el-button>
          </template>
        </el-table-column>

        <template #empty>
          <div class="empty">
            <template v-if="failure">
              <p>账号列表没能加载出来：{{ failure }}</p>
              <el-button type="primary" plain @click="loadUsers">重试</el-button>
            </template>
            <template v-else-if="filters.q || filters.role || filters.active">
              <p>没有符合条件的账号。</p>
              <el-button link type="primary" @click="resetFilters">清除筛选条件</el-button>
            </template>
            <template v-else>
              <p>还没有账号。</p>
            </template>
          </div>
        </template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="filters.page"
          v-model:page-size="filters.pageSize"
          :total="total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          background
          @current-change="loadUsers"
          @size-change="search"
        />
      </div>
    </div>

    <!-- 新建 / 编辑 -->
    <el-dialog
      v-model="dialogOpen"
      :title="dialogTitle"
      width="520px"
      :close-on-click-modal="false"
      :destroy-on-close="false"
    >
      <el-alert
        v-if="serverError"
        :title="serverError"
        type="error"
        show-icon
        :closable="false"
        class="dialog-alert"
      />
      <el-form ref="formRef" :model="form" :rules="rules" label-width="92px" @submit.prevent>
        <el-form-item label="登录账号" prop="username">
          <el-input
            v-model="form.username"
            maxlength="64"
            :disabled="mode === 'edit'"
            placeholder="英文字母、数字和 . _ @ -"
            autocomplete="off"
          />
        </el-form-item>
        <el-form-item label="姓名" prop="name">
          <el-input v-model="form.name" maxlength="64" autocomplete="off" />
        </el-form-item>
        <el-form-item label="部门">
          <el-input v-model="form.department" maxlength="64" placeholder="可不填" autocomplete="off" />
        </el-form-item>
        <el-form-item label="职别">
          <el-input
            v-model="form.job_title"
            maxlength="64"
            placeholder="可不填，如：经理"
            autocomplete="off"
          />
        </el-form-item>
        <el-form-item label="角色" prop="role">
          <el-select v-model="form.role" :disabled="mode === 'edit' && editing !== null && isSelf(editing)">
            <el-option v-for="(label, code) in ROLE" :key="code" :label="label" :value="code" />
          </el-select>
          <span class="form-hint muted">管理员包含财务和员工的全部权限</span>
        </el-form-item>
        <el-form-item v-if="mode === 'create'" label="初始密码" prop="password">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            maxlength="128"
            autocomplete="new-password"
            placeholder="至少 8 位"
          />
          <span class="form-hint muted">本人首次登录必须先改密码</span>
        </el-form-item>
        <el-form-item label="空间配额">
          <div class="quota-input">
            <el-input-number
              v-model="form.quotaGb"
              :min="minQuotaGb"
              :max="1000"
              :step="0.5"
              :precision="2"
              controls-position="right"
              style="width: 140px"
            />
            <span>GB</span>
            <el-button
              v-for="preset in QUOTA_PRESETS"
              :key="preset"
              size="small"
              :type="form.quotaGb === preset ? 'primary' : ''"
              @click="setQuota(preset)"
            >
              {{ preset }} GB
            </el-button>
          </div>
          <span v-if="mode === 'edit' && editing" class="form-hint muted"
            >已用 {{ formatBytes(editing.storage_used_bytes) }}，配额不能低于已用空间</span
          >
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" data-testid="submit-user" @click="submit">{{
          mode === "create" ? "创建" : "保存"
        }}</el-button>
      </template>
    </el-dialog>

    <!-- 重置密码 -->
    <el-dialog
      v-model="resetOpen"
      :title="`重置密码 · ${resetTarget?.name ?? ''}`"
      width="440px"
      :close-on-click-modal="false"
    >
      <el-alert
        type="warning"
        show-icon
        :closable="false"
        class="dialog-alert"
        :title="`重置后 ${resetTarget?.username ?? ''} 已有的登录全部失效，下次登录必须先改密码。`"
      />
      <el-alert
        v-if="resetError"
        :title="resetError"
        type="error"
        show-icon
        :closable="false"
        class="dialog-alert"
      />
      <el-form ref="resetFormRef" :model="resetForm" :rules="resetRules" label-width="92px" @submit.prevent>
        <el-form-item label="新密码" prop="password">
          <el-input
            v-model="resetForm.password"
            type="password"
            show-password
            maxlength="128"
            autocomplete="new-password"
            placeholder="至少 8 位"
          />
        </el-form-item>
        <el-form-item label="再输一次" prop="confirm">
          <el-input
            v-model="resetForm.confirm"
            type="password"
            show-password
            maxlength="128"
            autocomplete="new-password"
            @keyup.enter="submitReset"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="resetOpen = false">取消</el-button>
        <el-button type="primary" :loading="resetSaving" @click="submitReset">重置密码</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.users-table {
  margin-top: 14px;
  width: 100%;
}

.users-table :deep(.row-disabled) {
  color: #a8abb2;
}

.self-tag {
  margin-left: 6px;
}

.quota {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.disabled-wrap {
  display: inline-block;
  margin-left: 12px;
}

.empty {
  padding: 32px 16px;
  line-height: 1.7;
}

.empty p {
  margin: 0 0 8px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.dialog-alert {
  margin-bottom: 14px;
}

.form-hint {
  display: block;
  width: 100%;
  margin-top: 2px;
  font-size: 12px;
  line-height: 1.5;
}

.quota-input {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
</style>
