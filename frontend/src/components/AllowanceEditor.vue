<script setup lang="ts">
// 补贴行编辑（A 模式和批次详情共用）：类型 / 起止日期 / 地点 / 天数（按日期自动算，可改）/ 日标准 / 小计。
import { Delete, Plus } from "@element-plus/icons-vue";

import type { AllowanceKind } from "@/api";
import type { AllowanceEdit } from "@/utils/allowanceEdit";
import { allowanceSubtotalCents, newAllowanceEdit, syncAllowanceDays } from "@/utils/allowanceEdit";
import { ALLOWANCE_KIND } from "@/utils/labels";
import { centsToYuan, formatCents } from "@/utils/money";

const rows = defineModel<AllowanceEdit[]>({ required: true });
const props = withDefaults(
  defineProps<{
    /** 差旅补贴日标准默认值（分） */
    travelRateCents: number;
    /** 餐补日标准默认值（分） */
    mealRateCents: number;
    disabled?: boolean;
  }>(),
  { disabled: false },
);

function defaultRate(kind: AllowanceKind): number {
  return kind === "meal" ? props.mealRateCents : props.travelRateCents;
}

function addRow() {
  rows.value.push(newAllowanceEdit("travel", props.travelRateCents));
}

function onKindChange(row: AllowanceEdit) {
  row.rateYuan = centsToYuan(defaultRate(row.kind));
}
</script>

<template>
  <div>
    <el-table :data="rows" size="small" empty-text="还没有补贴行。没有补贴可以不加，只报发票也行">
      <el-table-column label="类型" width="140">
        <template #default="{ row }">
          <el-select v-model="row.kind" :disabled="disabled" @change="onKindChange(row as AllowanceEdit)">
            <el-option v-for="(label, code) in ALLOWANCE_KIND" :key="code" :label="label" :value="code" />
          </el-select>
        </template>
      </el-table-column>
      <el-table-column label="开始日期" width="150">
        <template #default="{ row }">
          <el-date-picker
            v-model="row.start_date"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="开始"
            :disabled="disabled"
            style="width: 100%"
            @change="syncAllowanceDays(row as AllowanceEdit)"
          />
        </template>
      </el-table-column>
      <el-table-column label="结束日期" width="150">
        <template #default="{ row }">
          <el-date-picker
            v-model="row.end_date"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="结束"
            :disabled="disabled"
            style="width: 100%"
            @change="syncAllowanceDays(row as AllowanceEdit)"
          />
        </template>
      </el-table-column>
      <el-table-column label="地点" min-width="130">
        <template #default="{ row }">
          <el-input v-model="row.place" maxlength="64" placeholder="如：杭州" :disabled="disabled" />
        </template>
      </el-table-column>
      <el-table-column label="天数" width="110">
        <template #default="{ row }">
          <el-input-number
            v-model="row.days"
            :min="1"
            :max="366"
            :step="1"
            controls-position="right"
            :disabled="disabled"
            style="width: 100%"
          />
        </template>
      </el-table-column>
      <el-table-column label="日标准（元）" width="140">
        <template #default="{ row }">
          <el-input v-model="row.rateYuan" inputmode="decimal" :disabled="disabled" />
        </template>
      </el-table-column>
      <el-table-column label="小计" width="110" align="right">
        <template #default="{ row }">
          <span class="numeric">{{ formatCents(allowanceSubtotalCents(row as AllowanceEdit)) }}</span>
        </template>
      </el-table-column>
      <el-table-column v-if="!disabled" width="52" align="center">
        <template #default="{ $index }">
          <el-button link type="danger" :icon="Delete" title="删掉这行补贴" @click="rows.splice($index, 1)" />
        </template>
      </el-table-column>
    </el-table>
    <el-button v-if="!disabled" link type="primary" :icon="Plus" class="add-row" @click="addRow">
      加一行补贴
    </el-button>
  </div>
</template>

<style scoped>
.add-row {
  margin-top: 8px;
}
</style>
