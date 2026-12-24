<script setup lang="ts">
// 后台 · 审计与统计（docs/06-页面清单.md 2.11）：财务看只读统计；审计日志和历史导入仅管理员。
import { Refresh, Search, UploadFilled } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";

import type { AdminStats, AuditLogItem, HistoryImportResult } from "@/api";
import { adminExtraApi } from "@/api";
import { errorText } from "@/api/errors";
import UserFilterSelect from "@/components/UserFilterSelect.vue";
import { useAuthStore } from "@/stores/auth";
import { formatBytes, formatDateTime } from "@/utils/format";
import { BATCH_STATUS, INVOICE_STATUS } from "@/utils/labels";
import { formatCents } from "@/utils/money";

const auth = useAuthStore();
const isAdmin = computed(() => auth.hasRole("admin"));

// ---------------------------------------------------------------- 统计
const stats = ref<AdminStats | null>(null);
const statsLoading = ref(false);
const statsFailure = ref("");

async function loadStats() {
  statsLoading.value = true;
  statsFailure.value = "";
  try {
    stats.value = await adminExtraApi.stats();
  } catch (caught) {
    statsFailure.value = errorText(caught);
  } finally {
    statsLoading.value = false;
  }
}

const invoiceCards = computed(() =>
  Object.entries(INVOICE_STATUS).map(([code, meta]) => ({
    code,
    label: meta.label,
    count: stats.value?.invoice_status_counts[code] ?? 0,
  })),
);

const batchCards = computed(() =>
  Object.entries(BATCH_STATUS).map(([code, meta]) => ({
    code,
    label: meta.label,
    count: stats.value?.batch_status_counts[code] ?? 0,
  })),
);

const storagePercent = computed(() => {
  if (!stats.value || stats.value.storage_quota_bytes <= 0) return 0;
  const percent = (stats.value.storage_used_bytes / stats.value.storage_quota_bytes) * 100;
  return Math.min(100, Math.round(percent * 10) / 10);
});

const monthlyMax = computed(() =>
  Math.max(1, ...(stats.value?.monthly_imports ?? []).map((item) => item.count)),
);

// ---------------------------------------------------------------- 审计日志（管理员）
const auditFilters = reactive({
  action: "",
  entity_type: "",
  actorId: undefined as number | undefined,
  dates: null as [string, string] | null,
  page: 1,
  pageSize: 20,
});
const auditRows = ref<AuditLogItem[]>([]);
const auditTotal = ref(0);
const auditLoading = ref(false);
const auditFailure = ref("");

async function loadAudit() {
  if (!isAdmin.value) return;
  auditLoading.value = true;
  auditFailure.value = "";
  try {
    const actorId = auditFilters.actorId;
    const result = await adminExtraApi.auditLogs({
      action: auditFilters.action.trim() || undefined,
      entity_type: auditFilters.entity_type.trim() || undefined,
      actor_id: Number.isInteger(actorId) ? actorId : undefined,
      date_from: auditFilters.dates?.[0],
      date_to: auditFilters.dates?.[1],
      page: auditFilters.page,
      page_size: auditFilters.pageSize,
    });
    auditRows.value = result.items;
    auditTotal.value = result.total;
  } catch (caught) {
    auditFailure.value = errorText(caught);
  } finally {
    auditLoading.value = false;
  }
}

function searchAudit() {
  auditFilters.page = 1;
  void loadAudit();
}

function detailText(detail: AuditLogItem["detail"]): string {
  if (detail === null || detail === undefined || detail === "") return "—";
  return typeof detail === "string" ? detail : JSON.stringify(detail);
}

// ---------------------------------------------------------------- 历史导入（管理员）
const importFile = ref<File | null>(null);
const importUserId = ref<number | undefined>(undefined);
const importBusy = ref(false);
const importResult = ref<HistoryImportResult | null>(null);
const fileInput = ref<HTMLInputElement | null>(null);

function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement;
  importFile.value = input.files?.[0] ?? null;
  importResult.value = null;
}

const previewColumns = computed(() => {
  const columns: string[] = [];
  for (const row of importResult.value?.rows ?? []) {
    for (const key of Object.keys(row)) {
      if (!columns.includes(key)) columns.push(key);
    }
  }
  return columns;
});

// 历史导入预览的字段名换成中文；不认识的字段保留原名
const PREVIEW_LABELS: Record<string, string> = {
  row: "行号",
  invoice_number: "发票号码",
  invoice_code: "发票代码",
  seller_name: "销方",
  seller_tax_no: "销方税号",
  buyer_name: "购方",
  buyer_tax_no: "购方税号",
  issue_date: "开票日期",
  amount_cents: "金额（元）",
  tax_cents: "税额（元）",
  total_cents: "价税合计（元）",
  category: "分类",
  username: "报销人账号",
  errors: "错误",
  error: "错误",
};

function previewLabel(column: string): string {
  return PREVIEW_LABELS[column] ?? column;
}

function previewValue(row: Record<string, unknown>, column: string): string {
  const value = row[column];
  if (value === null || value === undefined || value === "") return "—";
  if (column.endsWith("_cents") && typeof value === "number") return formatCents(value);
  if (Array.isArray(value)) return value.length ? value.map(String).join("；") : "—";
  return String(value);
}

async function runImport(preview: boolean) {
  if (!importFile.value) return ElMessage.error("先选择要导入的 xlsx 文件");
  if (!preview) {
    try {
      await ElMessageBox.confirm(
        `确定把「${importFile.value.name}」里的历史发票正式导入吗？导入后写成已归档记录用于防重，不能撤销。`,
        "确认导入",
        { type: "warning", confirmButtonText: "正式导入", cancelButtonText: "取消" },
      );
    } catch {
      return;
    }
  }
  const userId = importUserId.value;
  importBusy.value = true;
  try {
    importResult.value = await adminExtraApi.historyImport(
      importFile.value,
      preview,
      Number.isInteger(userId) ? userId : undefined,
    );
    ElMessage.success(
      preview
        ? `预览完成：共 ${importResult.value.total} 行，有效 ${importResult.value.valid ?? 0} 行`
        : `导入完成：成功 ${importResult.value.imported ?? 0} 行`,
    );
    if (!preview) void loadStats();
  } catch (caught) {
    ElMessage.error(errorText(caught));
  } finally {
    importBusy.value = false;
  }
}

onMounted(() => {
  void loadStats();
  void loadAudit();
});
</script>

<template>
  <div>
    <section v-loading="statsLoading && !stats" class="panel block">
      <div class="section-head">
        <h2>统计</h2>
        <el-button :icon="Refresh" title="刷新" @click="loadStats" />
      </div>
      <el-alert
        v-if="statsFailure"
        :title="`统计没能加载出来：${statsFailure}`"
        type="error"
        show-icon
        :closable="false"
      >
        <el-button class="retry" @click="loadStats">重试</el-button>
      </el-alert>
      <template v-else-if="stats">
        <h3 class="sub-title">发票（各状态）</h3>
        <div class="cards">
          <div v-for="card in invoiceCards" :key="card.code" class="card">
            <div class="card-value numeric">{{ card.count }}</div>
            <div class="muted">{{ card.label }}</div>
          </div>
        </div>
        <div class="cards">
          <div class="card">
            <div class="card-value numeric">{{ stats.pending_review }}</div>
            <div class="muted">待复核</div>
          </div>
          <div class="card">
            <div class="card-value numeric">{{ stats.held }}</div>
            <div class="muted">抬头异常待放行</div>
          </div>
          <div class="card">
            <div class="card-value numeric">{{ stats.total_users }}</div>
            <div class="muted">账号总数</div>
          </div>
          <div class="card">
            <div class="card-value numeric">{{ stats.ai_calls_30d }}</div>
            <div class="muted">近 30 天 AI 调用（失败 {{ stats.ai_failed_30d }}）</div>
          </div>
        </div>

        <h3 class="sub-title">批次（各状态）</h3>
        <div class="cards cards-3">
          <div v-for="card in batchCards" :key="card.code" class="card">
            <div class="card-value numeric">{{ card.count }}</div>
            <div class="muted">{{ card.label }}</div>
          </div>
        </div>

        <h3 class="sub-title">存储空间</h3>
        <div class="storage-row">
          <el-progress :percentage="storagePercent" :stroke-width="12" class="storage-bar" />
          <span>
            已用 {{ formatBytes(stats.storage_used_bytes) }} / 总配额
            {{ formatBytes(stats.storage_quota_bytes) }}
          </span>
        </div>

        <h3 class="sub-title">每月导入量</h3>
        <div v-if="stats.monthly_imports.length" class="monthly">
          <div v-for="item in stats.monthly_imports" :key="item.month" class="monthly-row">
            <span class="monthly-month numeric">{{ item.month }}</span>
            <div class="monthly-track">
              <div class="monthly-fill" :style="{ width: `${(item.count / monthlyMax) * 100}%` }" />
            </div>
            <span class="numeric">{{ item.count }} 张</span>
          </div>
        </div>
        <p v-else class="muted">还没有导入记录。</p>
      </template>
    </section>

    <section v-if="isAdmin" class="panel block">
      <h2>审计日志</h2>
      <div class="toolbar">
        <el-input
          v-model="auditFilters.action"
          placeholder="动作，如 batch.archive"
          clearable
          style="width: 220px"
          @keyup.enter="searchAudit"
          @clear="searchAudit"
        />
        <el-input
          v-model="auditFilters.entity_type"
          placeholder="对象类型，如 batch"
          clearable
          style="width: 180px"
          @keyup.enter="searchAudit"
          @clear="searchAudit"
        />
        <UserFilterSelect v-model="auditFilters.actorId" placeholder="操作人" @change="searchAudit" />
        <el-date-picker
          v-model="auditFilters.dates"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="到"
          start-placeholder="日期从"
          end-placeholder="到"
          unlink-panels
          style="width: 250px"
          @change="searchAudit"
        />
        <el-button type="primary" plain :icon="Search" @click="searchAudit">查询</el-button>
      </div>
      <el-table v-loading="auditLoading" :data="auditRows" size="small" class="audit-table">
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="操作人" width="120">
          <template #default="{ row }">{{ row.actor_name || row.actor_id || "系统" }}</template>
        </el-table-column>
        <el-table-column label="动作" width="190">
          <template #default="{ row }"
            ><span class="numeric">{{ row.action }}</span></template
          >
        </el-table-column>
        <el-table-column label="对象" width="150">
          <template #default="{ row }">
            {{ row.entity_type }}<template v-if="row.entity_id !== null"> #{{ row.entity_id }}</template>
          </template>
        </el-table-column>
        <el-table-column label="详情" min-width="260">
          <template #default="{ row }">
            <span class="ellipsis detail" :title="detailText(row.detail)">{{ detailText(row.detail) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="IP" width="140">
          <template #default="{ row }"
            ><span class="numeric">{{ row.ip || "—" }}</span></template
          >
        </el-table-column>
        <template #empty>
          <div class="empty">
            <template v-if="auditFailure">
              <p>审计日志没能加载出来：{{ auditFailure }}</p>
              <el-button type="primary" plain @click="loadAudit">重试</el-button>
            </template>
            <p v-else>这个范围内没有审计记录。</p>
          </div>
        </template>
      </el-table>
      <div class="pager">
        <el-pagination
          v-model:current-page="auditFilters.page"
          v-model:page-size="auditFilters.pageSize"
          :total="auditTotal"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @current-change="loadAudit"
          @size-change="searchAudit"
        />
      </div>
    </section>
    <section v-else class="panel block">
      <h2>审计日志</h2>
      <p class="muted">审计日志只有管理员能看；财务在这里看上面的只读统计。</p>
    </section>

    <section v-if="isAdmin" class="panel">
      <h2>历史发票导入</h2>
      <p class="muted section-note">
        把以前已经报销过的发票清单（xlsx）导入成已归档记录，保留指纹防止重复报销。先预览校验，确认无误再正式导入。
      </p>
      <div class="toolbar">
        <input ref="fileInput" type="file" accept=".xlsx" class="hidden-file" @change="onFileChange" />
        <el-button :icon="UploadFilled" @click="fileInput?.click()">选择 xlsx 文件</el-button>
        <span v-if="importFile" class="numeric">{{ importFile.name }}</span>
        <span v-else class="muted">还没选文件</span>
        <UserFilterSelect v-model="importUserId" placeholder="归属用户（可选）" />
        <el-button :disabled="!importFile" :loading="importBusy" @click="runImport(true)">预览校验</el-button>
        <el-button type="primary" :disabled="!importFile" :loading="importBusy" @click="runImport(false)">
          确认导入
        </el-button>
      </div>

      <template v-if="importResult">
        <el-alert
          :title="
            importResult.preview
              ? `预览：共 ${importResult.total} 行，有效 ${importResult.valid ?? 0} 行，无效 ${importResult.invalid} 行，疑似重复 ${(importResult.duplicates ?? []).length} 行。确认无误后点“确认导入”。`
              : `导入完成：共 ${importResult.total} 行，成功 ${importResult.imported ?? 0} 行，无效 ${importResult.invalid} 行，重复 ${(importResult.duplicates ?? []).length} 行。`
          "
          :type="importResult.invalid > 0 ? 'warning' : 'success'"
          show-icon
          :closable="false"
          class="import-alert"
        />
        <el-table
          v-if="importResult.preview && (importResult.rows ?? []).length"
          :data="(importResult.rows ?? []).slice(0, 20)"
          size="small"
          class="import-table"
        >
          <el-table-column
            v-for="column in previewColumns"
            :key="column"
            :label="previewLabel(column)"
            min-width="140"
            :align="column.endsWith('_cents') ? 'right' : 'left'"
          >
            <template #default="{ row }">
              <span :class="{ numeric: column.endsWith('_cents') }">{{ previewValue(row, column) }}</span>
            </template>
          </el-table-column>
        </el-table>
        <p v-if="importResult.preview && (importResult.rows ?? []).length > 20" class="muted">
          只预览前 20 行，共 {{ importResult.rows?.length }} 行。
        </p>
        <el-table
          v-if="(importResult.errors ?? []).length"
          :data="importResult.errors"
          size="small"
          class="import-table"
        >
          <el-table-column label="行号" width="100">
            <template #default="{ row }">第 {{ row.row }} 行</template>
          </el-table-column>
          <el-table-column label="问题" min-width="300">
            <template #default="{ row }">{{ row.error }}</template>
          </el-table-column>
        </el-table>
      </template>
    </section>
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 16px;
}

.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

h2 {
  margin: 0 0 10px;
  font-size: 16px;
}

.sub-title {
  margin: 18px 0 10px;
  font-size: 14px;
}

.section-note {
  margin: 0 0 12px;
  line-height: 1.6;
}

.retry {
  margin-top: 8px;
}

.cards {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 16px;
  margin-bottom: 16px;
}

.cards-3 {
  grid-template-columns: repeat(3, 1fr);
}

.card {
  padding: 12px 16px;
  background: #f5f7fa;
  border-radius: 6px;
}

.card-value {
  font-size: 24px;
  font-weight: 600;
  line-height: 1.25;
}

.storage-row {
  display: flex;
  align-items: center;
  gap: 18px;
}

.storage-bar {
  flex: 1;
  max-width: 560px;
}

.monthly-row {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 8px;
}

.monthly-month {
  width: 76px;
}

.monthly-track {
  flex: 1;
  max-width: 560px;
  height: 16px;
  background: #f0f2f5;
  border-radius: 4px;
  overflow: hidden;
}

.monthly-fill {
  height: 100%;
  min-width: 2px;
  background: #409eff;
}

.audit-table,
.import-table {
  margin-top: 14px;
}

.detail {
  display: block;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.empty {
  padding: 32px 20px;
  line-height: 1.7;
}

.hidden-file {
  display: none;
}

.import-alert {
  margin-top: 14px;
}
</style>
