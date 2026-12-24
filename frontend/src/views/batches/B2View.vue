<script setup lang="ts">
// B2 明细表配票（docs/06-页面清单.md 2.5）：先填明细表（可从 Excel 粘贴），创建草稿后进入配票看板，
// 点格子看填充明细、换票、标无票支出；明细改完保存，服务端重算格子。
import { Delete, Plus, Refresh } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import type { TableInstance } from "element-plus";
import { computed, nextTick, onMounted, reactive, ref } from "vue";
import { useRoute, useRouter } from "vue-router";

import type {
  BatchCell,
  BatchDetail,
  CandidateInvoice,
  DetailRowInput,
  MealStrategy,
  VoucherType,
} from "@/api";
import { batchApi, loadRuleDefaults } from "@/api";
import { ApiError, errorText } from "@/api/errors";
import CellBoard from "@/components/CellBoard.vue";
import StatusTag from "@/components/StatusTag.vue";
import { useAuthStore } from "@/stores/auth";
import { today } from "@/utils/format";
import { CELL_STATE, MEAL_STRATEGY, VOUCHER_TYPE } from "@/utils/labels";
import { centsToYuan, formatCents, yuanToCents } from "@/utils/money";
import { cellState, parsePasteRows } from "@/utils/pasteRows";
import type { DetailRowCents } from "@/utils/pasteRows";

const auth = useAuthStore();
const router = useRouter();
const route = useRoute();

// ---------------------------------------------------------------- 编辑态明细行（金额按元输入）
interface EditRow {
  expense_date: string | null;
  project: string;
  meal: string;
  lodging: string;
  fuel: string;
  transport: string;
  other: string;
  note: string;
}

const AMOUNT_KEYS = ["meal", "lodging", "fuel", "transport", "other"] as const;
type AmountKey = (typeof AMOUNT_KEYS)[number];
const AMOUNT_LABELS: Record<AmountKey, string> = {
  meal: "餐饮",
  lodging: "住宿",
  fuel: "加油",
  transport: "交通",
  other: "其他",
};

function blankRow(): EditRow {
  return {
    expense_date: null,
    project: "",
    meal: "",
    lodging: "",
    fuel: "",
    transport: "",
    other: "",
    note: "",
  };
}

function editRowFromCents(row: DetailRowCents): EditRow {
  const toYuan = (cents: number) => (cents > 0 ? centsToYuan(cents) : "");
  return {
    expense_date: row.expense_date,
    project: row.project,
    meal: toYuan(row.meal_cents),
    lodging: toYuan(row.lodging_cents),
    fuel: toYuan(row.fuel_cents),
    transport: toYuan(row.transport_cents),
    other: toYuan(row.other_cents),
    note: row.note ?? "",
  };
}

const editRows = ref<EditRow[]>([blankRow(), blankRow(), blankRow()]);

function rowSubtotal(row: EditRow): number {
  return AMOUNT_KEYS.reduce((sum, key) => sum + (yuanToCents(row[key] || "0") ?? 0), 0);
}

const editTotal = computed(() => editRows.value.reduce((sum, row) => sum + rowSubtotal(row), 0));

function addRow() {
  editRows.value.push(blankRow());
}

/** 编辑行换成接口入参；全空行丢弃。有问题返回错误说明 */
function rowsToInput(): DetailRowInput[] | string {
  const result: DetailRowInput[] = [];
  for (const [index, row] of editRows.value.entries()) {
    const amounts = {} as Record<AmountKey, number>;
    for (const key of AMOUNT_KEYS) {
      const cents = yuanToCents(row[key].trim() || "0");
      if (cents === null || cents < 0) {
        return `第 ${index + 1} 行${AMOUNT_LABELS[key]}金额要写成不小于零的金额，最多两位小数`;
      }
      amounts[key] = cents;
    }
    if (
      !row.expense_date &&
      !row.project.trim() &&
      !row.note.trim() &&
      AMOUNT_KEYS.every((key) => amounts[key] === 0)
    ) {
      continue;
    }
    if (!row.expense_date) return `第 ${index + 1} 行的日期不能为空，请选择费用日期`;
    if (!row.project.trim()) return `第 ${index + 1} 行的项目不能为空，请填写项目名称`;
    if (row.project.trim().length > 64) return `第 ${index + 1} 行的项目不能超过 64 个字`;
    if (row.note.trim().length > 255) return `第 ${index + 1} 行的备注不能超过 255 个字`;
    result.push({
      row_no: result.length + 1,
      expense_date: row.expense_date,
      project: row.project.trim(),
      meal_cents: amounts.meal,
      lodging_cents: amounts.lodging,
      fuel_cents: amounts.fuel,
      transport_cents: amounts.transport,
      other_cents: amounts.other,
      note: row.note.trim() || null,
    });
  }
  if (result.length === 0) return "明细表还是空的：至少填一行日期、项目和金额，或从 Excel 粘贴进来";
  return result;
}

// ---------------------------------------------------------------- 从 Excel 粘贴
const pasteOpen = ref(false);
const pasteText = ref("");

function applyPaste(replace: boolean) {
  const { rows, errors } = parsePasteRows(pasteText.value);
  if (rows.length === 0) {
    ElMessage.error("没解析出明细行。请在 Excel 里选中包含日期、项目和五类金额的区域再复制粘贴");
    return;
  }
  const parsed = rows.map(editRowFromCents);
  const kept = editRows.value.filter((row) => rowSubtotal(row) > 0 || row.project);
  editRows.value = replace ? parsed : [...kept, ...parsed];
  pasteOpen.value = false;
  pasteText.value = "";
  if (errors.length > 0) {
    void ElMessageBox.alert(errors.join("\n"), `已填入 ${rows.length} 行，有 ${errors.length} 处没认出来`, {
      confirmButtonText: "知道了",
      type: "warning",
    }).catch(() => {});
  } else {
    ElMessage.success(`已填入 ${rows.length} 行`);
  }
}

// ---------------------------------------------------------------- 规则栏与批次信息
const form = reactive({
  title: `${today().slice(0, 7).replace("-", " 年 ")} 月差旅报销`,
  voucher_type: "simaa" as VoucherType,
  mealRateYuan: "60",
  meal_strategy: "A" as MealStrategy,
  loanYuan: "0",
  tripDates: null as [string, string] | null,
  tripRoute: "",
  tripPurpose: "",
});

function mealRateCents(): number | null {
  const cents = yuanToCents(form.mealRateYuan || "0");
  return cents === null || cents < 0 ? null : cents;
}

function tripInput() {
  return {
    start_date: form.tripDates?.[0] ?? null,
    end_date: form.tripDates?.[1] ?? null,
    route: form.tripRoute.trim(),
    purpose: form.tripPurpose.trim(),
  };
}

// ---------------------------------------------------------------- 创建 / 保存 / 重新配票
const batch = ref<BatchDetail | null>(null);
const busy = ref(false);

function syncFromBatch(detail: BatchDetail, keepEditRows = false) {
  batch.value = detail;
  if (!keepEditRows) {
    editRows.value = detail.rows.map((row) =>
      editRowFromCents({
        expense_date: row.expense_date,
        project: row.project,
        meal_cents: row.meal_cents,
        lodging_cents: row.lodging_cents,
        fuel_cents: row.fuel_cents,
        transport_cents: row.transport_cents,
        other_cents: row.other_cents,
        note: row.note,
      }),
    );
  }
  if (!keepEditRows && editRows.value.length === 0) editRows.value = [blankRow()];
  form.title = detail.title;
  form.voucher_type = detail.voucher_type;
  if (detail.meal_rate_cents !== null) form.mealRateYuan = centsToYuan(detail.meal_rate_cents);
  if (detail.meal_strategy === "A" || detail.meal_strategy === "B") form.meal_strategy = detail.meal_strategy;
  form.loanYuan = centsToYuan(detail.loan_cents);
  form.tripDates =
    detail.trip_start_date && detail.trip_end_date ? [detail.trip_start_date, detail.trip_end_date] : null;
  form.tripRoute = detail.trip_route ?? "";
  form.tripPurpose = detail.trip_purpose ?? "";
}

async function reportFailure(caught: unknown) {
  ElMessage.error(errorText(caught));
  if (caught instanceof ApiError && caught.status === 409 && batch.value) {
    try {
      syncFromBatch(await batchApi.detail(batch.value.id));
    } catch {
      // 刷新也失败就保留当前页面，错误已经提示过了
    }
  }
}

async function createDraft() {
  if (!form.title.trim()) return ElMessage.error("请填写批次标题");
  const rate = mealRateCents();
  if (rate === null) return ElMessage.error("日餐补标准要写成不小于零的金额");
  const loan = yuanToCents(form.loanYuan || "0");
  if (loan === null || loan < 0) return ElMessage.error("原借款要写成不小于零的金额");
  const rows = rowsToInput();
  if (typeof rows === "string") return ElMessage.error(rows);
  busy.value = true;
  try {
    const detail = await batchApi.create({
      source_mode: "B2",
      title: form.title.trim(),
      voucher_type: form.voucher_type,
      rows,
      meal_rate_cents: rate,
      meal_strategy: form.meal_strategy,
      loan_cents: loan,
      trip: tripInput(),
    });
    syncFromBatch(detail);
    ElMessage.success(`草稿 ${detail.batch_no} 已创建，下面是配票结果`);
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    busy.value = false;
  }
}

async function saveRows() {
  if (!batch.value) return;
  const rate = mealRateCents();
  if (rate === null) return ElMessage.error("日餐补标准要写成不小于零的金额");
  const rows = rowsToInput();
  if (typeof rows === "string") return ElMessage.error(rows);
  busy.value = true;
  try {
    syncFromBatch(
      await batchApi.putRows(batch.value.id, {
        rows,
        meal_rate_cents: rate,
        meal_strategy: form.meal_strategy,
      }),
    );
    ElMessage.success("明细已保存，格子已重新计算");
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    busy.value = false;
  }
}

async function saveMeta() {
  if (!batch.value) return;
  const loan = yuanToCents(form.loanYuan || "0");
  if (loan === null || loan < 0) return ElMessage.error("原借款要写成不小于零的金额");
  busy.value = true;
  try {
    syncFromBatch(
      await batchApi.patch(batch.value.id, {
        title: form.title.trim(),
        voucher_type: form.voucher_type,
        loan_cents: loan,
        trip: tripInput(),
      }),
      true,
    );
    ElMessage.success("基本信息已保存");
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    busy.value = false;
  }
}

async function rematch() {
  if (!batch.value) return;
  busy.value = true;
  try {
    syncFromBatch(await batchApi.match(batch.value.id));
    ElMessage.success("已重新自动配票");
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    busy.value = false;
  }
}

// ---------------------------------------------------------------- 看板顶部四个数字
const boardTotals = computed(() => {
  const cells = batch.value?.cells ?? [];
  return {
    total: (batch.value?.rows ?? []).reduce((sum, row) => sum + row.subtotal_cents, 0),
    invoiced: cells.reduce((sum, cell) => sum + cell.invoice_cents, 0),
    allowance: cells.reduce((sum, cell) => sum + cell.allowance_cents, 0),
    missing: cells.reduce((sum, cell) => sum + cell.missing_cents, 0),
    unvouchered: cells.reduce((sum, cell) => sum + cell.unvouchered_cents, 0),
  };
});

// ---------------------------------------------------------------- 点格子：填充明细 / 换票 / 无票支出
const cellOpen = ref(false);
const activeCell = ref<BatchCell | null>(null);
const candidates = ref<CandidateInvoice[]>([]);
const candidatesLoading = ref(false);
const pickedIds = ref<number[]>([]);
const cellBusy = ref(false);
const candidateTable = ref<TableInstance>();

const boundInvoices = computed(() => {
  if (!batch.value || !activeCell.value) return [];
  const cell = activeCell.value;
  // 只按 cell_match_id 归格：一张票跨多格分摊时 invoice_ids 会在多格出现，按它过滤会重复显示
  return batch.value.invoices.filter((item) => item.cell_match_id === cell.id);
});

function allocatedOf(invoiceId: number): number {
  return activeCell.value?.allocations.find((item) => item.invoice_id === invoiceId)?.allocated_cents ?? 0;
}

async function openCell(cell: BatchCell) {
  activeCell.value = cell;
  cellOpen.value = true;
  pickedIds.value = [...cell.invoice_ids];
  candidates.value = [];
  if (!batch.value) return;
  candidatesLoading.value = true;
  try {
    candidates.value = (await batchApi.candidates(batch.value.id, cell.id)).items;
    await nextTick();
    candidateTable.value?.clearSelection();
    for (const item of candidates.value) {
      if (item.bound || cell.invoice_ids.includes(item.id)) {
        candidateTable.value?.toggleRowSelection(item, true);
      }
    }
  } catch (caught) {
    ElMessage.error(errorText(caught));
  } finally {
    candidatesLoading.value = false;
  }
}

function onCandidateSelection(selection: CandidateInvoice[]) {
  pickedIds.value = selection.map((item) => item.id);
}

async function swapInvoices() {
  if (!batch.value || !activeCell.value) return;
  if (pickedIds.value.length === 0) {
    try {
      await ElMessageBox.confirm("一张票都不选，这个格子会变成缺票。确定吗？", "移走全部发票", {
        type: "warning",
        confirmButtonText: "确定移走",
        cancelButtonText: "取消",
      });
    } catch {
      return;
    }
  }
  cellBusy.value = true;
  try {
    const detail = await batchApi.swap(batch.value.id, activeCell.value.id, pickedIds.value);
    syncFromBatch(detail, true);
    activeCell.value = detail.cells.find((cell) => cell.id === activeCell.value?.id) ?? null;
    ElMessage.success("已换票");
    cellOpen.value = false;
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    cellBusy.value = false;
  }
}

async function toggleUnvouchered() {
  if (!batch.value || !activeCell.value) return;
  const target = activeCell.value.unvouchered_cents <= 0;
  cellBusy.value = true;
  try {
    const detail = await batchApi.setUnvouchered(batch.value.id, activeCell.value.id, target);
    syncFromBatch(detail, true);
    activeCell.value = detail.cells.find((cell) => cell.id === activeCell.value?.id) ?? null;
    ElMessage.success(target ? "已标为无票支出" : "已撤销无票支出");
    cellOpen.value = false;
  } catch (caught) {
    await reportFailure(caught);
  } finally {
    cellBusy.value = false;
  }
}

onMounted(async () => {
  const defaults = await loadRuleDefaults(auth.hasRole("finance"));
  form.mealRateYuan = centsToYuan(defaults.mealRateCents);
  form.meal_strategy = defaults.mealStrategy;
  // 从批次详情跳过来续编已有草稿：?batch=<id>
  const existingId = Number(route.query["batch"]);
  if (Number.isInteger(existingId) && existingId > 0) {
    busy.value = true;
    try {
      syncFromBatch(await batchApi.detail(existingId));
    } catch (caught) {
      ElMessage.error(errorText(caught));
    } finally {
      busy.value = false;
    }
  }
});

const candidateOf = (row: unknown) => row as CandidateInvoice;
</script>

<template>
  <div class="b2">
    <section class="panel block">
      <h2>配票规则与批次信息</h2>
      <el-form label-width="110px" class="meta-form" @submit.prevent>
        <el-form-item label="日餐补标准">
          <el-input v-model="form.mealRateYuan" inputmode="decimal" style="width: 160px">
            <template #append>元 / 天</template>
          </el-input>
          <span class="muted small">同一天的餐饮按天合并判定，再分回各行</span>
        </el-form-item>
        <el-form-item label="超额策略">
          <el-radio-group v-model="form.meal_strategy">
            <el-radio v-for="(label, code) in MEAL_STRATEGY" :key="code" :value="code">{{ label }}</el-radio>
          </el-radio-group>
        </el-form-item>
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
        </el-form-item>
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
            maxlength="255"
            placeholder="如：方案评审"
            style="max-width: 420px"
          />
        </el-form-item>
        <el-form-item v-if="batch">
          <el-button :loading="busy" @click="saveMeta">保存基本信息</el-button>
          <span class="muted small">餐补标准和策略改完后点下面“保存明细”才会重新配票</span>
        </el-form-item>
      </el-form>
    </section>

    <section class="panel block">
      <div class="section-head">
        <div>
          <h2>明细表</h2>
          <p class="muted">金额按元填。可以直接在表格里改，也可以从 Excel 复制整块粘贴进来。</p>
        </div>
        <div class="head-actions">
          <el-button @click="pasteOpen = true">从 Excel 粘贴</el-button>
          <el-button :icon="Plus" @click="addRow">加一行</el-button>
        </div>
      </div>

      <el-table :data="editRows" size="small" class="edit-table">
        <el-table-column label="序号" width="56" align="center">
          <template #default="{ $index }">{{ $index + 1 }}</template>
        </el-table-column>
        <el-table-column label="日期" width="150">
          <template #default="{ row }">
            <el-date-picker
              v-model="row.expense_date"
              type="date"
              value-format="YYYY-MM-DD"
              placeholder="日期"
              style="width: 100%"
            />
          </template>
        </el-table-column>
        <el-table-column label="项目" min-width="170">
          <template #default="{ row }">
            <el-input v-model="row.project" maxlength="64" placeholder="如：杭州方案评审" />
          </template>
        </el-table-column>
        <el-table-column v-for="key in AMOUNT_KEYS" :key="key" :label="AMOUNT_LABELS[key]" width="118">
          <template #default="{ row }">
            <el-input v-model="row[key]" inputmode="decimal" placeholder="0.00" />
          </template>
        </el-table-column>
        <el-table-column label="备注" min-width="150">
          <template #default="{ row }">
            <el-input v-model="row.note" maxlength="255" placeholder="可选" />
          </template>
        </el-table-column>
        <el-table-column label="小计" width="110" align="right">
          <template #default="{ row }">
            <span class="numeric">{{ formatCents(rowSubtotal(row as EditRow)) }}</span>
          </template>
        </el-table-column>
        <el-table-column width="52" align="center">
          <template #default="{ $index }">
            <el-button
              link
              type="danger"
              :icon="Delete"
              title="删掉这一行"
              @click="editRows.splice($index, 1)"
            />
          </template>
        </el-table-column>
      </el-table>

      <div class="edit-actions">
        <span
          >明细表总额 <strong class="numeric">{{ formatCents(editTotal) }}</strong> 元</span
        >
        <span class="spacer" />
        <template v-if="!batch">
          <span class="muted">创建草稿后系统会自动配票，有缺票也可以先建草稿</span>
          <el-button type="primary" size="large" :loading="busy" @click="createDraft">
            创建草稿并自动配票
          </el-button>
        </template>
        <template v-else>
          <el-button :icon="Refresh" :loading="busy" @click="rematch">重新配票</el-button>
          <el-button type="primary" :loading="busy" @click="saveRows">保存明细</el-button>
          <el-button
            type="primary"
            plain
            @click="router.push({ name: 'batch-detail', params: { id: batch.id } })"
          >
            去批次详情 / 输出
          </el-button>
        </template>
      </div>
    </section>

    <section v-if="batch" class="panel block">
      <h2>配票看板 · {{ batch.batch_no }}</h2>
      <div class="board-stats">
        <div class="board-stat">
          <div class="stat-value numeric">{{ formatCents(boardTotals.total) }}</div>
          <div class="muted">明细表总额</div>
        </div>
        <div class="board-stat">
          <div class="stat-value numeric">{{ formatCents(boardTotals.invoiced) }}</div>
          <div class="muted">已配票金额</div>
        </div>
        <div class="board-stat">
          <div class="stat-value numeric">{{ formatCents(boardTotals.allowance) }}</div>
          <div class="muted">无票餐补</div>
        </div>
        <div class="board-stat" :class="{ danger: boardTotals.missing > 0 }">
          <div class="stat-value numeric">{{ formatCents(boardTotals.missing) }}</div>
          <div class="muted">缺票差额</div>
        </div>
      </div>
      <el-alert
        v-if="boardTotals.missing > 0"
        :title="`还有 ${formatCents(boardTotals.missing)} 元缺票未处理：点红色格子换票，或标为无票支出。缺票没处理完不能提交。`"
        type="warning"
        show-icon
        :closable="false"
        class="block-alert"
      />
      <el-alert
        v-else
        title="每个格子都已处理完（配上票、无票餐补或无票支出），可以去批次详情提交。"
        type="success"
        show-icon
        :closable="false"
        class="block-alert"
      />
      <CellBoard :rows="batch.rows" :cells="batch.cells" clickable @select="openCell" />
    </section>

    <!-- 粘贴弹窗 -->
    <el-dialog v-model="pasteOpen" title="从 Excel 粘贴明细" width="720px">
      <p class="muted dialog-note">
        在 Excel
        里选中包含日期、项目、餐饮、住宿、加油、交通、其他的区域复制，粘贴到下面。带表头和序号列也能认；金额列可以缺。
      </p>
      <el-input
        v-model="pasteText"
        type="textarea"
        :rows="12"
        placeholder="2026-09-14&#9;杭州方案评审&#9;150&#9;140&#9;&#9;211"
      />
      <template #footer>
        <el-button @click="pasteOpen = false">取消</el-button>
        <el-button @click="applyPaste(false)">解析并追加</el-button>
        <el-button type="primary" @click="applyPaste(true)">解析并替换现有明细</el-button>
      </template>
    </el-dialog>

    <!-- 格子弹窗 -->
    <el-dialog
      v-model="cellOpen"
      :title="activeCell ? `第 ${activeCell.row_no} 行 · ${activeCell.category}` : '格子'"
      width="860px"
    >
      <template v-if="activeCell">
        <el-descriptions :column="3" border size="small" class="cell-desc">
          <el-descriptions-item label="格子金额">
            <span class="numeric">{{ formatCents(activeCell.amount_cents) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="状态">{{ CELL_STATE[cellState(activeCell)] }}</el-descriptions-item>
          <el-descriptions-item label="填充方式">{{ activeCell.match_method || "—" }}</el-descriptions-item>
          <el-descriptions-item label="发票填充">
            <span class="numeric">{{ formatCents(activeCell.invoice_cents) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="无票餐补">
            <span class="numeric">{{ formatCents(activeCell.allowance_cents) }}</span>
          </el-descriptions-item>
          <el-descriptions-item label="缺票 / 无票支出">
            <span class="numeric">
              {{ formatCents(activeCell.missing_cents) }} / {{ formatCents(activeCell.unvouchered_cents) }}
            </span>
          </el-descriptions-item>
        </el-descriptions>
        <p v-if="activeCell.category === '餐饮'" class="muted dialog-note">
          餐饮按天合并判定餐补，再分回各行，所以这一格的餐补可能来自同一天的其他行。
        </p>
        <p v-if="activeCell.date_off" class="dialog-note warning-text">
          配上的票开票日期离这一行日期较远，请核对是不是这笔支出。
        </p>

        <h3 class="sub-title">现在绑定的票</h3>
        <el-table :data="boundInvoices" size="small" empty-text="这个格子现在没有绑票">
          <el-table-column label="开票日期" width="112">
            <template #default="{ row }">{{ row.invoice.issue_date || "—" }}</template>
          </el-table-column>
          <el-table-column label="销方" min-width="200">
            <template #default="{ row }">{{ row.invoice.seller_name || "—" }}</template>
          </el-table-column>
          <el-table-column label="票号" min-width="170">
            <template #default="{ row }">
              <span class="numeric">{{ row.invoice.invoice_number || "—" }}</span>
            </template>
          </el-table-column>
          <el-table-column label="票面金额" width="110" align="right">
            <template #default="{ row }">
              <span class="numeric">{{ formatCents(row.invoice.total_cents) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="本格分摊" width="110" align="right">
            <template #default="{ row }">
              <span class="numeric">{{ formatCents(allocatedOf(row.invoice_id)) }}</span>
            </template>
          </el-table-column>
        </el-table>

        <h3 class="sub-title">换票：勾选要放进这个格子的票（可多选组合）</h3>
        <el-table
          ref="candidateTable"
          v-loading="candidatesLoading"
          :data="candidates"
          size="small"
          row-key="id"
          max-height="300"
          @selection-change="onCandidateSelection"
        >
          <el-table-column type="selection" width="48" reserve-selection />
          <el-table-column label="开票日期" width="112">
            <template #default="{ row }">{{ row.issue_date || "—" }}</template>
          </el-table-column>
          <el-table-column label="销方" min-width="200">
            <template #default="{ row }">{{ row.seller_name || "—" }}</template>
          </el-table-column>
          <el-table-column label="票号" min-width="170">
            <template #default="{ row }">
              <span class="numeric">{{ row.invoice_number || "—" }}</span>
            </template>
          </el-table-column>
          <el-table-column label="分类" width="76">
            <template #default="{ row }">{{ row.category || "其他" }}</template>
          </el-table-column>
          <el-table-column label="价税合计" width="110" align="right">
            <template #default="{ row }">
              <span class="numeric">{{ formatCents(row.total_cents) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="状态" width="150">
            <template #default="{ row }">
              <el-tag v-if="candidateOf(row).bound" type="success" size="small" effect="light"
                >已在本格</el-tag
              >
              <StatusTag v-else :status="row.status" />
            </template>
          </el-table-column>
        </el-table>
        <p class="muted dialog-note">
          已勾选 {{ pickedIds.length }} 张。换票后服务端会重新计算这个格子的填充和差额。
        </p>
      </template>
      <template #footer>
        <el-button
          v-if="activeCell && (activeCell.missing_cents > 0 || activeCell.unvouchered_cents > 0)"
          :loading="cellBusy"
          @click="toggleUnvouchered"
        >
          {{ activeCell.unvouchered_cents > 0 ? "撤销无票支出" : "缺票部分标为无票支出" }}
        </el-button>
        <el-button @click="cellOpen = false">关闭</el-button>
        <el-button type="primary" :loading="cellBusy" @click="swapInvoices">按勾选换票</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.block {
  margin-bottom: 16px;
}

h2 {
  margin: 0 0 10px;
  font-size: 16px;
}

.section-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.section-head p {
  margin: 0 0 12px;
}

.head-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.meta-form {
  margin-top: 4px;
}

.small {
  margin-left: 10px;
  font-size: 12px;
}

.edit-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px 14px;
  margin-top: 14px;
}

.spacer {
  flex: 1;
}

.board-stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin-bottom: 14px;
}

.board-stat {
  padding: 12px 16px;
  background: #f5f7fa;
  border-radius: 6px;
}

.board-stat.danger {
  background: #fef0f0;
}

.stat-value {
  font-size: 24px;
  font-weight: 600;
  line-height: 1.25;
}

.block-alert {
  margin-bottom: 14px;
}

.dialog-note {
  margin: 8px 0;
  line-height: 1.6;
}

.warning-text {
  color: #b88230;
}

.cell-desc {
  margin-bottom: 6px;
}

.sub-title {
  margin: 16px 0 8px;
  font-size: 14px;
}
</style>
