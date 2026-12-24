<script setup lang="ts">
// A 标准模式（docs/06-页面清单.md 2.4）：勾选自己的可用发票 + 补贴行，生成批次草稿。
// 已锁定的票也列出来置灰，显示所属批次号；只有 available 能勾。
import { Refresh } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import type { TableInstance } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";
import { useRouter } from "vue-router";

import type { InvoiceRow, VoucherType } from "@/api";
import { batchApi, invoiceApi, loadRuleDefaults } from "@/api";
import { ApiError, errorText } from "@/api/errors";
import AllowanceEditor from "@/components/AllowanceEditor.vue";
import StatusTag from "@/components/StatusTag.vue";
import { useAuthStore } from "@/stores/auth";
import type { AllowanceEdit } from "@/utils/allowanceEdit";
import { allowanceSubtotalCents, allowancesToInput } from "@/utils/allowanceEdit";
import { today } from "@/utils/format";
import { CATEGORIES, VOUCHER_TYPE } from "@/utils/labels";
import { formatCents, yuanToCents } from "@/utils/money";

const auth = useAuthStore();
const router = useRouter();

// ---------------------------------------------------------------- 发票列表
const rows = ref<InvoiceRow[]>([]);
const loading = ref(false);
const failure = ref("");
const selected = ref<InvoiceRow[]>([]);
const tableRef = ref<TableInstance>();

async function loadInvoices() {
  loading.value = true;
  failure.value = "";
  try {
    // 只看自己的票（财务默认看全公司的，要带 user_id）；可用 + 已锁定的都列出来
    const all: InvoiceRow[] = [];
    let page = 1;
    for (;;) {
      const result = await invoiceApi.list({
        status: "available,draft_locked,submitted_locked,reimbursed",
        user_id: auth.user?.id,
        page,
        page_size: 200,
      });
      all.push(...(result.items as InvoiceRow[]));
      if (all.length >= result.total || result.items.length === 0) break;
      page += 1;
    }
    rows.value = all;
    selected.value = selected.value.filter((item) =>
      all.some((row) => row.id === item.id && row.status === "available"),
    );
  } catch (caught) {
    failure.value = errorText(caught);
  } finally {
    loading.value = false;
  }
}

const availableRows = computed(() => rows.value.filter((row) => row.status === "available"));

function isSelectable(row: InvoiceRow): boolean {
  return row.status === "available";
}

function rowClass({ row }: { row: InvoiceRow }): string {
  return row.status === "available" ? "" : "row-locked";
}

function onSelectionChange(selection: InvoiceRow[]) {
  selected.value = selection;
}

function selectAllAvailable() {
  for (const row of availableRows.value) tableRef.value?.toggleRowSelection(row, true);
}

function clearSelection() {
  tableRef.value?.clearSelection();
}

const categoryTotals = computed(() =>
  CATEGORIES.map((category) => ({
    category,
    cents: selected.value
      .filter((row) => (row.category ?? "其他") === category)
      .reduce((sum, row) => sum + (row.total_cents ?? 0), 0),
    count: selected.value.filter((row) => (row.category ?? "其他") === category).length,
  })),
);
const invoiceTotal = computed(() => selected.value.reduce((sum, row) => sum + (row.total_cents ?? 0), 0));

// ---------------------------------------------------------------- 补贴与批次信息
const travelRateCents = ref(10000);
const mealRateCents = ref(6000);
const allowances = ref<AllowanceEdit[]>([]);
const allowanceTotal = computed(() =>
  allowances.value.reduce((sum, row) => sum + allowanceSubtotalCents(row), 0),
);

const form = reactive({
  title: `${today().slice(0, 7).replace("-", " 年 ")} 月报销`,
  voucher_type: "simaa" as VoucherType,
  loanYuan: "0",
  tripDates: null as [string, string] | null,
  tripRoute: "",
  tripPurpose: "",
});

const grandTotal = computed(() => invoiceTotal.value + allowanceTotal.value);
const canCreate = computed(() => selected.value.length > 0 || allowances.value.length > 0);
const creating = ref(false);

async function create() {
  if (!form.title.trim()) {
    ElMessage.error("请填写批次标题");
    return;
  }
  const loanCents = yuanToCents(form.loanYuan || "0");
  if (loanCents === null || loanCents < 0) {
    ElMessage.error("原借款要写成不小于零的金额，最多两位小数");
    return;
  }
  const allowanceInput = allowancesToInput(allowances.value);
  if (typeof allowanceInput === "string") {
    ElMessage.error(allowanceInput);
    return;
  }
  creating.value = true;
  try {
    const detail = await batchApi.create({
      source_mode: "A",
      title: form.title.trim(),
      voucher_type: form.voucher_type,
      invoice_ids: selected.value.map((row) => row.id),
      allowances: allowanceInput,
      loan_cents: loanCents,
      trip:
        form.voucher_type === "kingdee"
          ? {
              start_date: form.tripDates?.[0] ?? null,
              end_date: form.tripDates?.[1] ?? null,
              route: form.tripRoute.trim(),
              purpose: form.tripPurpose.trim(),
            }
          : undefined,
    });
    if (detail.failed_invoice_ids.length > 0) {
      await ElMessageBox.alert(
        `批次 ${detail.batch_no} 已生成，但有 ${detail.failed_invoice_ids.length} 张发票刚被别的批次占用、没能加入（发票编号 ${detail.failed_invoice_ids.join("、")}）。其余发票和补贴已正常加入。`,
        "部分发票没能加入",
        { confirmButtonText: "去看这个批次", type: "warning" },
      ).catch(() => {});
    } else {
      ElMessage.success(`批次 ${detail.batch_no} 已生成`);
    }
    await router.push({ name: "batch-detail", params: { id: detail.id } });
  } catch (caught) {
    ElMessage.error(errorText(caught));
    if (caught instanceof ApiError && caught.status === 409) await loadInvoices();
  } finally {
    creating.value = false;
  }
}

onMounted(async () => {
  void loadInvoices();
  const defaults = await loadRuleDefaults(auth.hasRole("finance"));
  travelRateCents.value = defaults.travelRateCents;
  mealRateCents.value = defaults.mealRateCents;
});

const invoiceOf = (row: unknown) => row as InvoiceRow;
</script>

<template>
  <div class="a-mode">
    <section class="panel block">
      <div class="section-head">
        <div>
          <h2>选发票</h2>
          <p class="muted">
            只列你自己的发票。可用票可以勾选；已锁定的置灰并显示所属批次，不能重复报销。待复核、抬头异常的票在发票池里处理好后才会出现在这里。
          </p>
        </div>
        <el-button :icon="Refresh" title="刷新" @click="loadInvoices" />
      </div>

      <div class="category-bar">
        <span v-for="item in categoryTotals" :key="item.category" class="category-chip">
          {{ item.category }}
          <strong class="numeric">{{ formatCents(item.cents) }}</strong>
          <span class="muted">（{{ item.count }} 张）</span>
        </span>
        <span class="spacer" />
        <el-button link type="primary" @click="selectAllAvailable">全选可用</el-button>
        <el-button link @click="clearSelection">清空</el-button>
      </div>

      <el-table
        ref="tableRef"
        v-loading="loading"
        :data="rows"
        row-key="id"
        :row-class-name="rowClass"
        max-height="480"
        @selection-change="onSelectionChange"
      >
        <el-table-column type="selection" width="48" :selectable="isSelectable" reserve-selection />
        <el-table-column label="开票日期" width="112">
          <template #default="{ row }">{{ row.issue_date || "—" }}</template>
        </el-table-column>
        <el-table-column label="销方" min-width="210">
          <template #default="{ row }">
            <span class="ellipsis" :title="row.seller_name ?? ''">{{ row.seller_name || "（待填写）" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="票号" min-width="180">
          <template #default="{ row }"
            ><span class="numeric">{{ row.invoice_number || "—" }}</span></template
          >
        </el-table-column>
        <el-table-column label="分类" width="84">
          <template #default="{ row }">{{ row.category || "其他" }}</template>
        </el-table-column>
        <el-table-column label="价税合计" width="122" align="right">
          <template #default="{ row }">
            <span class="numeric">{{ formatCents(row.total_cents) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="116">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="所属批次" width="150">
          <template #default="{ row }">
            <span v-if="invoiceOf(row).locked_batch_no" class="numeric">
              {{ invoiceOf(row).locked_batch_no }}
            </span>
            <span v-else-if="row.locked_by_batch_id" class="numeric">#{{ row.locked_by_batch_id }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">
            <template v-if="failure">
              <p>发票没能加载出来：{{ failure }}</p>
              <el-button type="primary" plain @click="loadInvoices">重试</el-button>
            </template>
            <template v-else>
              <p>你还没有可用或已锁定的发票。先去发票池上传发票，处理好之后再来这里组批。</p>
              <el-button type="primary" plain @click="router.push({ name: 'invoices' })">去发票池</el-button>
            </template>
          </div>
        </template>
      </el-table>
    </section>

    <section class="panel block">
      <h2>补贴</h2>
      <p class="muted section-note">
        差旅补贴、餐补、住宿节约按天算：天数按起止日期自动算（可以改），日标准可以按实际情况调整。
      </p>
      <AllowanceEditor
        v-model="allowances"
        :travel-rate-cents="travelRateCents"
        :meal-rate-cents="mealRateCents"
      />
    </section>

    <section class="panel block">
      <h2>批次信息</h2>
      <el-form label-width="110px" class="meta-form" @submit.prevent>
        <el-form-item label="标题" required>
          <el-input v-model="form.title" maxlength="128" style="max-width: 420px" />
        </el-form-item>
        <el-form-item label="单据类型">
          <el-radio-group v-model="form.voucher_type">
            <el-radio v-for="(label, code) in VOUCHER_TYPE" :key="code" :value="code">{{ label }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="原借款">
          <el-input v-model="form.loanYuan" inputmode="decimal" style="width: 180px">
            <template #append>元</template>
          </el-input>
          <span class="muted small">没有借款填 0</span>
        </el-form-item>
        <template v-if="form.voucher_type === 'kingdee'">
          <el-form-item label="差旅日期">
            <el-date-picker
              v-model="form.tripDates"
              type="daterange"
              value-format="YYYY-MM-DD"
              range-separator="到"
              start-placeholder="出发"
              end-placeholder="返回"
              unlink-panels
              style="width: 280px"
            />
          </el-form-item>
          <el-form-item label="差旅路线">
            <el-input
              v-model="form.tripRoute"
              maxlength="128"
              placeholder="如：成都—杭州"
              style="max-width: 420px"
            />
          </el-form-item>
          <el-form-item label="出差事由">
            <el-input
              v-model="form.tripPurpose"
              maxlength="256"
              placeholder="如：方案评审"
              style="max-width: 420px"
            />
          </el-form-item>
        </template>
      </el-form>
    </section>

    <div class="bottom-bar panel">
      <span
        >已选发票 <strong class="numeric">{{ selected.length }}</strong> 张，合计
        <strong class="numeric">{{ formatCents(invoiceTotal) }}</strong> 元</span
      >
      <span
        >补贴合计 <strong class="numeric">{{ formatCents(allowanceTotal) }}</strong> 元</span
      >
      <span class="grand"
        >报销总额 <strong class="numeric">{{ formatCents(grandTotal) }}</strong> 元</span
      >
      <span class="spacer" />
      <span v-if="!canCreate" class="muted">至少勾选一张可用发票，或加一行补贴，才能生成批次</span>
      <el-button type="primary" size="large" :disabled="!canCreate" :loading="creating" @click="create">
        生成批次
      </el-button>
    </div>
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 16px;
}

.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

h2 {
  margin: 0 0 6px;
  font-size: 16px;
}

.section-head p,
.section-note {
  margin: 0 0 12px;
  line-height: 1.6;
}

.category-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 18px;
  margin-bottom: 12px;
  padding: 10px 14px;
  background: #f5f7fa;
  border-radius: 6px;
}

.spacer {
  flex: 1;
}

.a-mode :deep(.row-locked) {
  color: #a8abb2;
}

.empty {
  padding: 32px 20px;
  line-height: 1.7;
}

.meta-form {
  margin-top: 8px;
}

.small {
  margin-left: 10px;
  font-size: 12px;
}

.bottom-bar {
  position: sticky;
  bottom: 0;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 26px;
  box-shadow: 0 -4px 16px rgb(0 0 0 / 8%);
}

.grand {
  font-size: 16px;
}
</style>
