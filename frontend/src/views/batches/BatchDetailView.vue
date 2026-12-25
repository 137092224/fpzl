<script setup lang="ts">
// 批次详情 / 输出中心（docs/06-页面清单.md 2.7）：流转按钮按角色和状态出现；
// 标签页：批次内容、合并发票 PDF、报销明细表、报销单套打、生成历史。
import { Download, Plus, Refresh } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";

import type { BatchDetail, BatchOutput, InvoiceRow, VoucherType } from "@/api";
import { batchApi, invoiceApi, loadRuleDefaults, outputApi } from "@/api";
import { ApiError, errorText } from "@/api/errors";
import AllowanceEditor from "@/components/AllowanceEditor.vue";
import CellBoard from "@/components/CellBoard.vue";
import StatusTag from "@/components/StatusTag.vue";
import { useAuthStore } from "@/stores/auth";
import type { AllowanceEdit } from "@/utils/allowanceEdit";
import { allowanceEditFrom, allowancesToInput } from "@/utils/allowanceEdit";
import { formatDateTime } from "@/utils/format";
import {
  ALLOWANCE_KIND,
  CATEGORIES,
  OUTPUT_KIND,
  SOURCE_MODE,
  VOUCHER_TYPE,
  batchStatusLabel,
} from "@/utils/labels";
import { centsToYuan, formatCents, yuanToCents } from "@/utils/money";

const auth = useAuthStore();
const route = useRoute();
const router = useRouter();

const batchId = computed(() => Number(route.params["id"]));
const batch = ref<BatchDetail | null>(null);
const loading = ref(false);
const failure = ref("");
const busy = ref(false);
const activeTab = ref("content");

const isOwner = computed(() => batch.value !== null && batch.value.user_id === auth.user?.id);
const isFinance = computed(() => auth.hasRole("finance"));
const isDraft = computed(() => batch.value?.status === "draft");

// ---------------------------------------------------------------- 加载
const allowanceEdits = ref<AllowanceEdit[]>([]);
const travelRateCents = ref(10000);
const mealRateCents = ref(6000);
const loanYuan = ref("0");

async function load() {
  loading.value = true;
  failure.value = "";
  try {
    const detail = await batchApi.detail(batchId.value);
    applyDetail(detail);
  } catch (caught) {
    failure.value = errorText(caught);
  } finally {
    loading.value = false;
  }
}

function applyDetail(detail: BatchDetail) {
  const firstLoad = batch.value === null;
  batch.value = detail;
  allowanceEdits.value = detail.allowances.map(allowanceEditFrom);
  loanYuan.value = centsToYuan(detail.loan_cents);
  if (firstLoad && (detail.voucher_type === "simaa" || detail.voucher_type === "kingdee")) {
    voucherForm.voucher_type = detail.voucher_type;
  }
}

function formatFailure(caught: unknown): string {
  const base = errorText(caught);
  if (
    caught instanceof ApiError &&
    caught.code === "INVOICE_NOT_FULLY_ALLOCATED" &&
    Array.isArray(caught.detail["unallocated"])
  ) {
    const parts = (caught.detail["unallocated"] as Array<Record<string, unknown>>)
      .map((item) => {
        const id = item["invoice_id"];
        const diff = item["diff_cents"];
        return typeof id === "number" && typeof diff === "number"
          ? `发票 #${id} 差额 ${formatCents(diff)} 元`
          : null;
      })
      .filter((text): text is string => text !== null);
    if (parts.length) return `${base}（${parts.join("；")}）`;
  }
  return base;
}

async function reportFailure(caught: unknown) {
  ElMessage.error(formatFailure(caught));
  // QA-E7：只有并发状态冲突才提示已刷新；部分分摊 / 缺票 / 空批次 / 红冲等业务校验 409 只显示后端具体原因
  if (caught instanceof ApiError && caught.code === "STATE_CONFLICT") {
    ElMessage.warning("数据状态已变化，已刷新为最新状态");
    await load();
  }
}

watch(batchId, () => void load());
onMounted(async () => {
  void load();
  const defaults = await loadRuleDefaults();
  travelRateCents.value = defaults.travelRateCents;
  mealRateCents.value = defaults.mealRateCents;
});

// ---------------------------------------------------------------- 流转
async function confirmAction(message: string, title: string, confirmText: string): Promise<boolean> {
  try {
    await ElMessageBox.confirm(message, title, {
      type: "warning",
      confirmButtonText: confirmText,
      cancelButtonText: "取消",
    });
    return true;
  } catch {
    return false;
  }
}

async function promptReason(message: string, title: string, confirmText: string): Promise<string | null> {
  try {
    const { value } = await ElMessageBox.prompt(message, title, {
      inputType: "textarea",
      inputPlaceholder: "请填写原因，报销人能看到",
      inputValidator: (value: string) => (value.trim() ? true : "原因不能为空"),
      confirmButtonText: confirmText,
      cancelButtonText: "取消",
    });
    return value.trim();
  } catch {
    return null;
  }
}

async function runFlow(action: () => Promise<BatchDetail>, successText: string) {
  busy.value = true;
  try {
    applyDetail(await action());
    ElMessage.success(successText);
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    busy.value = false;
  }
}

async function submit() {
  if (!batch.value) return;
  const missing = batch.value.missing_cents;
  const message =
    missing > 0
      ? `还有 ${formatCents(missing)} 元缺票未处理，提交会被服务端拒绝。先去 B2 页点红色格子换票或标无票支出。仍要尝试提交吗？`
      : `确定提交批次 ${batch.value.batch_no}「${batch.value.title}」吗？提交后不能再改内容，可以撤回。`;
  if (!(await confirmAction(message, "提交批次", "提交"))) return;
  await runFlow(() => batchApi.submit(batchId.value), "已提交");
}

async function withdraw() {
  if (!batch.value) return;
  if (
    !(await confirmAction(
      `确定撤回批次 ${batch.value.batch_no} 吗？撤回后回到草稿，可以继续修改。`,
      "撤回批次",
      "撤回",
    ))
  )
    return;
  await runFlow(() => batchApi.withdraw(batchId.value), "已撤回为草稿");
}

async function archive() {
  if (!batch.value) return;
  if (
    !(await confirmAction(
      `确定归档批次 ${batch.value.batch_no}「${batch.value.title}」吗？归档后发票永久锁定、不能再报销。`,
      "归档批次",
      "归档",
    ))
  ) {
    return;
  }
  await runFlow(() => batchApi.archive(batchId.value), "已归档，发票已永久锁定");
}

async function returnBatch() {
  const reason = await promptReason("退回后批次回到草稿，报销人修改后可重新提交。", "退回批次", "退回");
  if (reason === null) return;
  await runFlow(() => batchApi.returnBatch(batchId.value, reason), "已退回");
}

async function unarchive() {
  const reason = await promptReason(
    "撤销归档后批次回到已提交状态，发票解除永久锁定。",
    "撤销归档",
    "撤销归档",
  );
  if (reason === null) return;
  await runFlow(() => batchApi.unarchive(batchId.value, reason), "已撤销归档");
}

async function removeDraft() {
  if (!batch.value) return;
  if (
    !(await confirmAction(
      `确定删除草稿 ${batch.value.batch_no}「${batch.value.title}」吗？发票会全部释放，删除后不能恢复。`,
      "删除草稿",
      "删除",
    ))
  ) {
    return;
  }
  busy.value = true;
  try {
    await batchApi.remove(batchId.value);
    ElMessage.success("草稿已删除");
    await router.push({ name: "batches" });
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    busy.value = false;
  }
}

// ---------------------------------------------------------------- 批次内容：移出票 / 改补贴
async function removeInvoice(invoiceId: number, label: string) {
  if (
    !(await confirmAction(
      `确定把发票 ${label} 从这个批次移出吗？移出后回到发票池可用状态。`,
      "移出发票",
      "移出",
    ))
  )
    return;
  await runFlow(() => batchApi.removeInvoice(batchId.value, invoiceId), "已移出");
}

// ---------------------------------------------------------------- A 模式草稿追加发票
const canAppendInvoices = computed(() => isDraft.value && isOwner.value && batch.value?.source_mode === "A");
const appendOpen = ref(false);
const appendLoading = ref(false);
const appendBusy = ref(false);
const appendRows = ref<InvoiceRow[]>([]);
const appendFailure = ref("");
const appendSelected = ref<InvoiceRow[]>([]);

async function openAppendInvoices() {
  appendOpen.value = true;
  appendSelected.value = [];
  appendLoading.value = true;
  appendFailure.value = "";
  try {
    const inBatch = new Set((batch.value?.invoices ?? []).map((item) => item.invoice_id));
    const all: InvoiceRow[] = [];
    let page = 1;
    for (;;) {
      const result = await invoiceApi.list({
        status: "available",
        user_id: auth.user?.id,
        page,
        page_size: 200,
      });
      all.push(...(result.items as InvoiceRow[]));
      if (all.length >= result.total || result.items.length === 0) break;
      page += 1;
    }
    appendRows.value = all.filter((row) => !inBatch.has(row.id));
  } catch (caught) {
    appendFailure.value = errorText(caught);
    appendRows.value = [];
  } finally {
    appendLoading.value = false;
  }
}

async function confirmAppendInvoices() {
  if (!appendSelected.value.length) return ElMessage.error("先勾选要追加的发票");
  appendBusy.value = true;
  try {
    const detail = await batchApi.addInvoices(
      batchId.value,
      appendSelected.value.map((row) => row.id),
    );
    applyDetail(detail);
    appendOpen.value = false;
    const failed = detail.failed_invoice_ids.filter((id) =>
      appendSelected.value.some((row) => row.id === id),
    );
    if (failed.length) {
      ElMessage.warning(
        `已追加其余发票；有 ${failed.length} 张刚被别的批次占用、没能加入（编号 ${failed.join("、")}）`,
      );
    } else {
      ElMessage.success(`已追加 ${appendSelected.value.length} 张发票`);
    }
  } catch (caught) {
    ElMessage.error(errorText(caught));
    if (caught instanceof ApiError && caught.status === 409) await load();
  } finally {
    appendBusy.value = false;
  }
}

async function saveAllowances() {
  const input = allowancesToInput(allowanceEdits.value);
  if (typeof input === "string") return ElMessage.error(input);
  await runFlow(() => batchApi.putAllowances(batchId.value, input), "补贴已保存");
}

async function saveLoan() {
  const loan = yuanToCents(loanYuan.value || "0");
  if (loan === null || loan < 0) return ElMessage.error("原借款要写成不小于零的金额");
  await runFlow(() => batchApi.patch(batchId.value, { loan_cents: loan }), "原借款已保存");
}

// ---------------------------------------------------------------- 输出文件（blob 预览 / 下载）
const objectUrls: string[] = [];

function blobUrl(blob: Blob): string {
  const url = URL.createObjectURL(blob);
  objectUrls.push(url);
  return url;
}

function downloadBlob(blob: Blob, filename: string) {
  const url = blobUrl(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
}

onBeforeUnmount(() => {
  for (const url of objectUrls) URL.revokeObjectURL(url);
});

const generating = ref("");

// 合并 PDF
const mergedForm = reactive({ layout: "2up" as "2up" | "1up", tags: true });
const mergedUrl = ref("");

async function generateMerged(previewOnly: boolean) {
  generating.value = "merged";
  try {
    const blob = await outputApi.mergedPdf(batchId.value, { ...mergedForm });
    mergedUrl.value = blobUrl(blob);
    void loadHistory();
    if (!previewOnly) downloadBlob(blob, `${batch.value?.batch_no ?? "batch"}-合并发票.pdf`);
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    generating.value = "";
  }
}

// 明细表 xlsx
async function downloadDetailXlsx() {
  generating.value = "detail";
  try {
    const blob = await outputApi.detailXlsx(batchId.value);
    downloadBlob(blob, `${batch.value?.batch_no ?? "batch"}-报销明细表.xlsx`);
    void loadHistory();
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    generating.value = "";
  }
}

// 套打
const voucherForm = reactive({
  voucher_type: "simaa" as VoucherType,
  mode: "overlay" as "blank" | "overlay",
  printer_name: "",
  offset_x_mm: 0,
  offset_y_mm: 0,
});
const voucherUrl = ref("");

async function loadPrintOffsets() {
  try {
    const result = await outputApi.printOffsets(voucherForm.voucher_type);
    const matched =
      result.items.find((item) => item.printer_name === voucherForm.printer_name) ?? result.items[0];
    if (matched) {
      voucherForm.printer_name = matched.printer_name;
      voucherForm.offset_x_mm = matched.offset_x_mm;
      voucherForm.offset_y_mm = matched.offset_y_mm;
    }
  } catch {
    // 校准值读不到就用 0，页面上可调、可保存
  }
}

watch(
  () => voucherForm.voucher_type,
  () => void loadPrintOffsets(),
);
onMounted(() => void loadPrintOffsets());

async function savePrintOffset() {
  generating.value = "offset";
  try {
    await outputApi.savePrintOffset({
      voucher_type: voucherForm.voucher_type,
      printer_name: voucherForm.printer_name.trim(),
      offset_x_mm: voucherForm.offset_x_mm,
      offset_y_mm: voucherForm.offset_y_mm,
    });
    ElMessage.success("校准值已保存，下次选这个单据类型和打印机时自动带出");
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    generating.value = "";
  }
}

async function generateVoucher(download: boolean) {
  generating.value = "voucher";
  try {
    const blob = await outputApi.voucher(batchId.value, {
      voucher_type: voucherForm.voucher_type,
      mode: voucherForm.mode,
      offset_x_mm: voucherForm.offset_x_mm,
      offset_y_mm: voucherForm.offset_y_mm,
      printer_name: voucherForm.printer_name.trim(),
    });
    voucherUrl.value = blobUrl(blob);
    void loadHistory();
    if (download) {
      const name = `${batch.value?.batch_no ?? "batch"}-${VOUCHER_TYPE[voucherForm.voucher_type]}报销单.pdf`;
      downloadBlob(blob, name);
    }
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    generating.value = "";
  }
}

// 生成历史
const outputs = ref<BatchOutput[]>([]);
const outputsLoading = ref(false);

async function loadHistory() {
  outputsLoading.value = true;
  try {
    outputs.value = (await outputApi.history(batchId.value)).items;
  } catch {
    outputs.value = batch.value?.outputs ?? [];
  } finally {
    outputsLoading.value = false;
  }
}

watch(activeTab, (tab) => {
  if (tab === "history") void loadHistory();
});

function paramsText(params: Record<string, unknown>): string {
  const entries = Object.entries(params ?? {});
  return entries.length ? entries.map(([key, value]) => `${key}=${String(value)}`).join("，") : "—";
}
</script>

<template>
  <div v-loading="loading && !batch" class="detail">
    <el-alert
      v-if="failure && !batch"
      :title="`批次没能加载出来：${failure}`"
      type="error"
      show-icon
      :closable="false"
    >
      <el-button class="retry" @click="load">重试</el-button>
    </el-alert>

    <template v-if="batch">
      <section class="panel block">
        <div class="head">
          <div>
            <h2>
              {{ batch.title }}
              <el-tag :type="batchStatusLabel(batch.status).type" effect="light" class="status-tag">
                {{ batchStatusLabel(batch.status).label }}
              </el-tag>
            </h2>
            <p class="muted head-meta">
              批次号 <span class="numeric">{{ batch.batch_no }}</span> ·
              {{ SOURCE_MODE[batch.source_mode] }} · {{ VOUCHER_TYPE[batch.voucher_type] }}单 · 报销人
              {{ batch.user_name }} · 创建
              {{ formatDateTime(batch.created_at) }}
              <template v-if="batch.submitted_at"> · 提交 {{ formatDateTime(batch.submitted_at) }}</template>
              <template v-if="batch.archived_at"> · 归档 {{ formatDateTime(batch.archived_at) }}</template>
            </p>
          </div>
          <div class="head-actions">
            <el-button :icon="Refresh" title="刷新" @click="load" />
            <template v-if="batch.status === 'draft'">
              <el-button
                v-if="isOwner && batch.source_mode === 'B2'"
                @click="router.push({ name: 'b2', query: { batch: batch.id } })"
              >
                去 B2 页编辑
              </el-button>
              <el-button v-if="isOwner" type="primary" :loading="busy" @click="submit">提交</el-button>
              <el-button v-if="isOwner" type="danger" plain :loading="busy" @click="removeDraft">
                删除草稿
              </el-button>
            </template>
            <template v-else-if="batch.status === 'submitted'">
              <el-button v-if="isOwner" type="warning" plain :loading="busy" @click="withdraw"
                >撤回</el-button
              >
              <el-button v-if="isFinance" type="primary" :loading="busy" @click="archive">归档</el-button>
              <el-button v-if="isFinance" type="warning" plain :loading="busy" @click="returnBatch">
                退回
              </el-button>
            </template>
            <template v-else-if="batch.status === 'archived'">
              <el-button v-if="isFinance" type="warning" plain :loading="busy" @click="unarchive">
                撤销归档
              </el-button>
            </template>
          </div>
        </div>

        <div class="totals">
          <span
            >报销总额 <strong class="numeric">{{ formatCents(batch.grand_total_cents) }}</strong> 元</span
          >
          <span
            >发票 {{ batch.invoice_count }} 张 /
            <span class="numeric">{{ formatCents(batch.invoice_total_cents) }}</span> 元</span
          >
          <span
            >补贴 <span class="numeric">{{ formatCents(batch.allowance_total_cents) }}</span> 元</span
          >
          <span
            >无票支出 <span class="numeric">{{ formatCents(batch.unvouchered_total_cents) }}</span> 元</span
          >
          <span
            >原借款 <span class="numeric">{{ formatCents(batch.loan_cents) }}</span> 元</span
          >
          <span v-if="batch.trip_route || batch.trip_purpose">
            差旅：{{ batch.trip_start_date || ""
            }}<template v-if="batch.trip_end_date"> 到 {{ batch.trip_end_date }}</template>
            {{ batch.trip_route || "" }} {{ batch.trip_purpose || "" }}
          </span>
        </div>

        <el-alert
          v-if="batch.missing_cents > 0"
          :title="`还有 ${formatCents(batch.missing_cents)} 元缺票未处理，提交和归档都会被拒绝。`"
          type="warning"
          show-icon
          :closable="false"
          class="head-alert"
        >
          <el-button size="small" @click="activeTab = 'content'">看缺票格子</el-button>
          <el-button
            v-if="isOwner && isDraft && batch.source_mode === 'B2'"
            size="small"
            @click="router.push({ name: 'b2', query: { batch: batch.id } })"
          >
            去 B2 页处理
          </el-button>
        </el-alert>
        <el-alert
          v-if="batch.return_reason"
          :title="`财务退回原因：${batch.return_reason}（${formatDateTime(batch.returned_at)}）`"
          type="info"
          show-icon
          :closable="false"
          class="head-alert"
        />
        <el-alert
          v-if="batch.failed_invoice_ids.length > 0"
          :title="`生成时有 ${batch.failed_invoice_ids.length} 张发票没能加入（编号 ${batch.failed_invoice_ids.join('、')}），它们已被别的批次占用。`"
          type="warning"
          show-icon
          :closable="false"
          class="head-alert"
        />
      </section>

      <section class="panel">
        <el-tabs v-model="activeTab">
          <!-- 批次内容 -->
          <el-tab-pane label="批次内容" name="content">
            <div class="category-bar">
              <span v-for="category in CATEGORIES" :key="category" class="category-chip">
                {{ category }}
                <strong class="numeric">{{ formatCents(batch.category_totals[category] ?? 0) }}</strong>
              </span>
            </div>

            <div class="sub-title-row">
              <h3 class="sub-title">发票（{{ batch.invoice_count }} 张）</h3>
              <el-button
                v-if="canAppendInvoices"
                type="primary"
                plain
                :icon="Plus"
                @click="openAppendInvoices"
              >
                追加发票
              </el-button>
            </div>
            <el-table :data="batch.invoices" size="small" empty-text="这个批次还没有发票">
              <el-table-column label="开票日期" width="112">
                <template #default="{ row }">{{ row.invoice.issue_date || "—" }}</template>
              </el-table-column>
              <el-table-column label="销方" min-width="210">
                <template #default="{ row }">
                  <span class="ellipsis" :title="row.invoice.seller_name ?? ''">{{
                    row.invoice.seller_name || "—"
                  }}</span>
                </template>
              </el-table-column>
              <el-table-column label="票号" min-width="180">
                <template #default="{ row }">
                  <span class="numeric">{{ row.invoice.invoice_number || "—" }}</span>
                </template>
              </el-table-column>
              <el-table-column label="分类" width="76">
                <template #default="{ row }">{{ row.invoice.category || "其他" }}</template>
              </el-table-column>
              <el-table-column label="票面金额" width="112" align="right">
                <template #default="{ row }">
                  <span class="numeric">{{ formatCents(row.invoice.total_cents) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="本批分摊" width="112" align="right">
                <template #default="{ row }">
                  <span class="numeric">{{ formatCents(row.allocated_cents) }}</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="116">
                <template #default="{ row }"><StatusTag :status="row.invoice.status" /></template>
              </el-table-column>
              <el-table-column v-if="isDraft && isOwner && batch.source_mode === 'A'" label="操作" width="90">
                <template #default="{ row }">
                  <el-button
                    link
                    type="danger"
                    size="small"
                    @click="removeInvoice(row.invoice_id, row.invoice.invoice_number || `#${row.invoice_id}`)"
                  >
                    移出
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
            <p v-if="batch.source_mode === 'B2'" class="muted note">
              B2 批次的发票绑定在明细格子上，要换票请到 B2 页点格子操作（草稿状态下）。
            </p>

            <template v-if="batch.source_mode === 'A' || batch.allowances.length > 0">
              <h3 class="sub-title">补贴</h3>
              <AllowanceEditor
                v-if="isDraft && isOwner"
                v-model="allowanceEdits"
                :travel-rate-cents="travelRateCents"
                :meal-rate-cents="mealRateCents"
              />
              <el-table v-else :data="batch.allowances" size="small" empty-text="没有补贴">
                <el-table-column label="类型" width="120">
                  <template #default="{ row }">{{ ALLOWANCE_KIND[row.kind] ?? row.kind }}</template>
                </el-table-column>
                <el-table-column label="起止日期" width="210">
                  <template #default="{ row }">
                    {{ row.start_date || "—" }} 到 {{ row.end_date || "—" }}
                  </template>
                </el-table-column>
                <el-table-column label="地点" min-width="120">
                  <template #default="{ row }">{{ row.place || "—" }}</template>
                </el-table-column>
                <el-table-column label="天数" width="80" align="center">
                  <template #default="{ row }">{{ row.days }}</template>
                </el-table-column>
                <el-table-column label="日标准" width="110" align="right">
                  <template #default="{ row }">
                    <span class="numeric">{{ formatCents(row.rate_cents) }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="小计" width="110" align="right">
                  <template #default="{ row }">
                    <span class="numeric">{{ formatCents(row.amount_cents) }}</span>
                  </template>
                </el-table-column>
              </el-table>
              <el-button
                v-if="isDraft && isOwner"
                type="primary"
                class="save-allowances"
                :loading="busy"
                @click="saveAllowances"
              >
                保存补贴
              </el-button>
            </template>

            <template v-if="batch.rows.length > 0">
              <h3 class="sub-title">明细行与配票格子</h3>
              <CellBoard :rows="batch.rows" :cells="batch.cells" />
            </template>
          </el-tab-pane>

          <!-- 合并 PDF -->
          <el-tab-pane label="合并发票 PDF" name="merged">
            <div class="toolbar">
              <el-radio-group v-model="mergedForm.layout">
                <el-radio value="2up">一页两张</el-radio>
                <el-radio value="1up">一页一张</el-radio>
              </el-radio-group>
              <span class="switch-label">核对角标 <el-switch v-model="mergedForm.tags" /></span>
              <el-button type="primary" :loading="generating === 'merged'" @click="generateMerged(true)">
                生成并预览
              </el-button>
              <el-button :icon="Download" :loading="generating === 'merged'" @click="generateMerged(false)">
                生成并下载
              </el-button>
              <span class="muted">改了版式或角标后重新生成，预览和下载用的是同一次生成的文件。</span>
            </div>
            <iframe v-if="mergedUrl" :src="mergedUrl" class="preview" title="合并发票 PDF 预览" />
            <p v-else class="muted note">还没有生成。点“生成并预览”后在这里看每一页，确认无误再下载打印。</p>
          </el-tab-pane>

          <!-- 明细表 -->
          <el-tab-pane label="报销明细表" name="detail-xlsx">
            <div class="toolbar">
              <el-button
                type="primary"
                :icon="Download"
                :loading="generating === 'detail'"
                @click="downloadDetailXlsx"
              >
                下载明细表 xlsx
              </el-button>
              <span class="muted">下面是明细表的主要数据预览，下载的 xlsx 以服务端生成为准。</span>
            </div>
            <template v-if="batch.rows.length > 0">
              <CellBoard :rows="batch.rows" :cells="batch.cells" />
            </template>
            <template v-else>
              <el-table :data="batch.invoices" size="small" empty-text="没有发票">
                <el-table-column label="开票日期" width="112">
                  <template #default="{ row }">{{ row.invoice.issue_date || "—" }}</template>
                </el-table-column>
                <el-table-column label="销方" min-width="220">
                  <template #default="{ row }">{{ row.invoice.seller_name || "—" }}</template>
                </el-table-column>
                <el-table-column label="分类" width="90">
                  <template #default="{ row }">{{ row.invoice.category || "其他" }}</template>
                </el-table-column>
                <el-table-column label="金额" width="120" align="right">
                  <template #default="{ row }">
                    <span class="numeric">{{ formatCents(row.allocated_cents) }}</span>
                  </template>
                </el-table-column>
              </el-table>
              <p class="muted note">
                补贴合计 {{ formatCents(batch.allowance_total_cents) }} 元，报销总额
                {{ formatCents(batch.grand_total_cents) }} 元。
              </p>
            </template>
          </el-tab-pane>

          <!-- 套打 -->
          <el-tab-pane label="报销单套打" name="voucher">
            <el-alert
              title="打印时缩放选 100%（实际大小），不要选“适合页面”，否则套打位置会对不齐。"
              type="warning"
              show-icon
              :closable="false"
              class="head-alert"
            />
            <el-form label-width="120px" class="voucher-form" @submit.prevent>
              <el-form-item label="单据类型">
                <el-radio-group v-model="voucherForm.voucher_type">
                  <el-radio v-for="(label, code) in VOUCHER_TYPE" :key="code" :value="code">
                    {{ label }}</el-radio
                  >
                </el-radio-group>
              </el-form-item>
              <el-form-item label="原借款">
                <el-input
                  v-model="loanYuan"
                  inputmode="decimal"
                  :disabled="!isDraft || !isOwner"
                  style="width: 180px"
                >
                  <template #append>元</template>
                </el-input>
                <el-button
                  v-if="isDraft && isOwner"
                  type="primary"
                  plain
                  class="inline-btn"
                  :loading="busy"
                  @click="saveLoan"
                >
                  保存原借款
                </el-button>
                <span v-else class="muted small">只有草稿状态、报销人本人能改</span>
              </el-form-item>
              <el-form-item label="打印模式">
                <el-radio-group v-model="voucherForm.mode">
                  <el-radio value="overlay">套打（打在现成单据上）</el-radio>
                  <el-radio value="blank">白纸（连表格一起打）</el-radio>
                </el-radio-group>
              </el-form-item>
              <el-form-item label="打印机名">
                <el-input
                  v-model="voucherForm.printer_name"
                  maxlength="128"
                  placeholder="如：财务室打印机（校准值按打印机分别保存）"
                  style="max-width: 360px"
                />
              </el-form-item>
              <el-form-item label="横向偏移 X">
                <div class="offset-row">
                  <el-slider
                    v-model="voucherForm.offset_x_mm"
                    :min="-20"
                    :max="20"
                    :step="0.5"
                    class="offset-slider"
                  />
                  <el-input-number
                    v-model="voucherForm.offset_x_mm"
                    :min="-50"
                    :max="50"
                    :step="0.5"
                    controls-position="right"
                    style="width: 140px"
                  />
                  <span class="muted">mm，正数往右</span>
                </div>
              </el-form-item>
              <el-form-item label="纵向偏移 Y">
                <div class="offset-row">
                  <el-slider
                    v-model="voucherForm.offset_y_mm"
                    :min="-20"
                    :max="20"
                    :step="0.5"
                    class="offset-slider"
                  />
                  <el-input-number
                    v-model="voucherForm.offset_y_mm"
                    :min="-50"
                    :max="50"
                    :step="0.5"
                    controls-position="right"
                    style="width: 140px"
                  />
                  <span class="muted">mm，正数往下</span>
                </div>
              </el-form-item>
              <el-form-item>
                <el-button :loading="generating === 'offset'" @click="savePrintOffset">保存校准</el-button>
                <el-button type="primary" :loading="generating === 'voucher'" @click="generateVoucher(false)">
                  生成并预览
                </el-button>
                <el-button
                  :icon="Download"
                  :loading="generating === 'voucher'"
                  @click="generateVoucher(true)"
                >
                  生成并下载
                </el-button>
              </el-form-item>
            </el-form>
            <iframe v-if="voucherUrl" :src="voucherUrl" class="preview" title="报销单套打预览" />
            <p v-else class="muted note">
              先用白纸模式打一张核对内容，再切套打模式微调偏移。下载 PDF 后用浏览器自带的查看器打印。
            </p>
          </el-tab-pane>

          <!-- 生成历史 -->
          <el-tab-pane label="生成历史" name="history">
            <el-table
              v-loading="outputsLoading"
              :data="outputs"
              size="small"
              empty-text="还没有生成过输出文件"
            >
              <el-table-column label="类型" width="160">
                <template #default="{ row }">{{ OUTPUT_KIND[row.kind] ?? row.kind }}</template>
              </el-table-column>
              <el-table-column label="生成时间" width="160">
                <template #default="{ row }">{{ formatDateTime(row.generated_at) }}</template>
              </el-table-column>
              <el-table-column label="生成人编号" width="110">
                <template #default="{ row }">{{ row.generated_by }}</template>
              </el-table-column>
              <el-table-column label="参数" min-width="220">
                <template #default="{ row }">{{ paramsText(row.params) }}</template>
              </el-table-column>
              <el-table-column label="文件校验值" min-width="200">
                <template #default="{ row }">
                  <span class="numeric muted" :title="row.file_sha256"
                    >{{ row.file_sha256?.slice(0, 16) }}…</span
                  >
                </template>
              </el-table-column>
            </el-table>
          </el-tab-pane>
        </el-tabs>
      </section>

      <!-- A 模式草稿追加发票 -->
      <el-dialog v-model="appendOpen" title="追加发票" width="820px">
        <p class="muted note">只列你本人当前可用的发票，勾选后加入这个草稿。</p>
        <el-alert
          v-if="appendFailure"
          :title="`可用发票没能加载出来：${appendFailure}`"
          type="error"
          show-icon
          :closable="false"
          class="head-alert"
        >
          <el-button size="small" @click="openAppendInvoices">重试</el-button>
        </el-alert>
        <el-table
          v-loading="appendLoading"
          :data="appendRows"
          size="small"
          row-key="id"
          max-height="420"
          empty-text="没有可追加的可用发票"
          @selection-change="(selection: InvoiceRow[]) => (appendSelected = selection)"
        >
          <el-table-column type="selection" width="48" />
          <el-table-column label="开票日期" width="112">
            <template #default="{ row }">{{ row.issue_date || "—" }}</template>
          </el-table-column>
          <el-table-column label="销方" min-width="210">
            <template #default="{ row }">{{ row.seller_name || "—" }}</template>
          </el-table-column>
          <el-table-column label="票号" min-width="180">
            <template #default="{ row }">
              <span class="numeric">{{ row.invoice_number || "—" }}</span>
            </template>
          </el-table-column>
          <el-table-column label="分类" width="76">
            <template #default="{ row }">{{ row.category || "其他" }}</template>
          </el-table-column>
          <el-table-column label="价税合计" width="112" align="right">
            <template #default="{ row }">
              <span class="numeric">{{ formatCents(row.total_cents) }}</span>
            </template>
          </el-table-column>
        </el-table>
        <template #footer>
          <span class="muted">已勾选 {{ appendSelected.length }} 张</span>
          <el-button @click="appendOpen = false">取消</el-button>
          <el-button type="primary" :loading="appendBusy" @click="confirmAppendInvoices">
            追加所选发票
          </el-button>
        </template>
      </el-dialog>
    </template>
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 16px;
}

.head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

h2 {
  margin: 0 0 6px;
  font-size: 18px;
}

.status-tag {
  margin-left: 10px;
  vertical-align: 2px;
}

.head-meta {
  margin: 0;
  line-height: 1.6;
}

.head-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.totals {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 26px;
  margin-top: 14px;
  padding: 12px 16px;
  background: #f5f7fa;
  border-radius: 6px;
}

.head-alert {
  margin-top: 12px;
}

.retry {
  margin-top: 8px;
}

.category-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 20px;
  padding: 10px 14px;
  background: #f5f7fa;
  border-radius: 6px;
}

.sub-title {
  margin: 18px 0 8px;
  font-size: 14px;
}

.sub-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.note {
  margin: 10px 0 0;
  line-height: 1.6;
}

.save-allowances {
  margin-top: 12px;
}

.switch-label {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.preview {
  width: 100%;
  height: 720px;
  margin-top: 14px;
  border: 1px solid #e4e7ed;
  border-radius: 6px;
  background: #fff;
}

.voucher-form {
  margin-top: 14px;
}

.inline-btn {
  margin-left: 10px;
}

.small {
  margin-left: 10px;
  font-size: 12px;
}

.offset-row {
  display: flex;
  align-items: center;
  gap: 16px;
  width: 100%;
  max-width: 640px;
}

.offset-slider {
  flex: 1;
}
</style>
