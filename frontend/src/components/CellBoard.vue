<script setup lang="ts">
// B2 配票看板（B2 页和批次详情共用）：明细行 × 五类格子，颜色表示填充状态（docs/06 2.5）。
// 绿已配票 / 黄组合票或日期较远 / 蓝无票餐补 / 红缺票 / 灰无票支出。点格子由父页面处理。
import { computed } from "vue";

import type { BatchCell, BatchRow } from "@/api";
import { CELL_STATE } from "@/utils/labels";
import { formatCents } from "@/utils/money";
import { cellState } from "@/utils/pasteRows";

const props = withDefaults(defineProps<{ rows: BatchRow[]; cells: BatchCell[]; clickable?: boolean }>(), {
  clickable: false,
});
const emit = defineEmits<{ select: [cell: BatchCell] }>();

const COLUMNS = [
  { category: "餐饮", field: "meal_cents" },
  { category: "住宿", field: "lodging_cents" },
  { category: "加油", field: "fuel_cents" },
  { category: "交通", field: "transport_cents" },
  { category: "其他", field: "other_cents" },
] as const;

const cellMap = computed(() => {
  const map = new Map<string, BatchCell>();
  for (const cell of props.cells) map.set(`${cell.row_id}|${cell.category}`, cell);
  return map;
});

function cellOf(row: BatchRow, category: string): BatchCell | undefined {
  return cellMap.value.get(`${row.id}|${category}`);
}

function cellText(cell: BatchCell): string {
  const state = cellState(cell);
  if (state === "missing") return `缺 ${formatCents(cell.missing_cents)}`;
  if (state === "allowance") return "无票餐补";
  if (state === "unvouchered") return "无票支出";
  if (state === "combo") return cell.date_off ? "日期较远" : `${cell.invoice_ids.length} 张票`;
  if (state === "matched") return "已配票";
  return "";
}

function onClick(cell: BatchCell | undefined) {
  if (props.clickable && cell && cell.amount_cents > 0) emit("select", cell);
}
</script>

<template>
  <div>
    <div class="legend muted">
      <span v-for="(label, state) in CELL_STATE" :key="state" class="legend-item">
        <i class="swatch" :class="`state-${state}`" />{{ label }}
      </span>
      <span v-if="clickable">点格子可以看填充明细、换票或标无票支出。</span>
    </div>
    <el-table :data="rows" size="small" empty-text="还没有明细行" class="board">
      <el-table-column label="序号" width="56" align="center">
        <template #default="{ row }">{{ row.row_no }}</template>
      </el-table-column>
      <el-table-column label="日期" width="112">
        <template #default="{ row }">{{ row.expense_date || "—" }}</template>
      </el-table-column>
      <el-table-column label="项目" min-width="150">
        <template #default="{ row }">
          <span class="ellipsis" :title="row.project">{{ row.project || "—" }}</span>
        </template>
      </el-table-column>
      <el-table-column v-for="column in COLUMNS" :key="column.category" :label="column.category" width="138">
        <template #default="{ row }">
          <template v-if="cellOf(row as BatchRow, column.category) && row[column.field] > 0">
            <button
              type="button"
              class="cell"
              :class="[`state-${cellState(cellOf(row as BatchRow, column.category)!)}`, { clickable }]"
              :title="CELL_STATE[cellState(cellOf(row as BatchRow, column.category)!)]"
              @click="onClick(cellOf(row as BatchRow, column.category))"
            >
              <span class="numeric">{{ formatCents(row[column.field]) }}</span>
              <small>{{ cellText(cellOf(row as BatchRow, column.category)!) }}</small>
            </button>
          </template>
          <span v-else class="muted">—</span>
        </template>
      </el-table-column>
      <el-table-column label="小计" width="110" align="right">
        <template #default="{ row }">
          <span class="numeric">{{ formatCents(row.subtotal_cents) }}</span>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>

<style scoped>
.legend {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 14px;
  margin-bottom: 10px;
  font-size: 12px;
}

.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}

.swatch {
  width: 12px;
  height: 12px;
  border-radius: 3px;
  border: 1px solid rgb(0 0 0 / 12%);
}

.cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 1px;
  width: 100%;
  padding: 5px 8px;
  border: 1px solid rgb(0 0 0 / 10%);
  border-radius: 5px;
  font: inherit;
  text-align: left;
  color: #303133;
  background: #f5f7fa;
}

.cell small {
  font-size: 11px;
  color: #606266;
}

.cell.clickable {
  cursor: pointer;
}

.cell.clickable:hover {
  border-color: #409eff;
}

.state-matched {
  background: #e1f3d8;
}

.state-combo {
  background: #fdf6ec;
}

.state-allowance {
  background: #d9ecff;
}

.state-missing {
  background: #fde2e2;
}

.state-unvouchered {
  background: #e9e9eb;
}

.state-empty {
  background: #f5f7fa;
}

.board :deep(.el-table__cell) {
  vertical-align: middle;
}
</style>
