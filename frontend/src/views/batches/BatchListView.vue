<script setup lang="ts">
// 我的批次 / 全部批次（docs/06-页面清单.md 2.6），同一个组件：全部批次多报销人列和按人筛选。
import { Refresh, Search } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { onMounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";

import type { BatchSummary } from "@/api";
import { batchApi } from "@/api";
import { ApiError, errorText } from "@/api/errors";
import { useAuthStore } from "@/stores/auth";
import { formatDateTime } from "@/utils/format";
import { BATCH_STATUS, SOURCE_MODE, VOUCHER_TYPE, batchStatusLabel } from "@/utils/labels";
import { formatCents } from "@/utils/money";

const props = defineProps<{ all: boolean }>();
const auth = useAuthStore();
const router = useRouter();

const filters = reactive({
  status: "",
  source_mode: "",
  voucher_type: "",
  userId: "",
  dates: null as [string, string] | null,
  page: 1,
  pageSize: 20,
});
const rows = ref<BatchSummary[]>([]);
const total = ref(0);
const loading = ref(false);
const failure = ref("");
let sequence = 0;

async function load() {
  const current = ++sequence;
  loading.value = true;
  failure.value = "";
  try {
    const userId = filters.userId.trim() ? Number(filters.userId.trim()) : undefined;
    const result = await batchApi.list({
      status: filters.status || undefined,
      source_mode: filters.source_mode || undefined,
      voucher_type: filters.voucher_type || undefined,
      // “我的批次”即使财务/管理员也只看自己的；全部批次可按报销人编号筛选
      user_id: props.all ? (Number.isInteger(userId) ? userId : undefined) : auth.user?.id,
      date_from: filters.dates?.[0],
      date_to: filters.dates?.[1],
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
  void load();
}

function resetFilters() {
  filters.status = "";
  filters.source_mode = "";
  filters.voucher_type = "";
  filters.userId = "";
  filters.dates = null;
  search();
}

watch(
  () => props.all,
  () => search(),
);
onMounted(load);

const batchOf = (row: unknown) => row as BatchSummary;
const isMine = (row: BatchSummary) => row.user_id === auth.user?.id;

function openDetail(row: BatchSummary) {
  void router.push({ name: "batch-detail", params: { id: row.id } });
}

async function reportFailure(caught: unknown) {
  ElMessage.error(errorText(caught));
  if (caught instanceof ApiError && caught.status === 409) await load();
}

async function removeDraft(row: BatchSummary) {
  try {
    await ElMessageBox.confirm(
      `确定删除草稿 ${row.batch_no}「${row.title}」吗？里面的发票会全部释放回发票池，删除后不能恢复。`,
      "删除草稿",
      {
        type: "warning",
        confirmButtonText: "删除",
        cancelButtonText: "取消",
        confirmButtonClass: "el-button--danger",
      },
    );
  } catch {
    return;
  }
  try {
    await batchApi.remove(row.id);
    ElMessage.success("草稿已删除，发票已释放");
    await load();
  } catch (caught) {
    await reportFailure(caught);
  }
}

async function withdraw(row: BatchSummary) {
  try {
    await ElMessageBox.confirm(
      `确定撤回批次 ${row.batch_no}「${row.title}」吗？撤回后回到草稿，可以继续修改。`,
      "撤回批次",
      { type: "warning", confirmButtonText: "撤回", cancelButtonText: "取消" },
    );
  } catch {
    return;
  }
  try {
    await batchApi.withdraw(row.id);
    ElMessage.success("已撤回为草稿");
    await load();
  } catch (caught) {
    await reportFailure(caught);
  }
}
</script>

<template>
  <div class="panel">
    <div class="toolbar">
      <el-select v-model="filters.status" placeholder="状态" clearable style="width: 130px" @change="search">
        <el-option v-for="(meta, code) in BATCH_STATUS" :key="code" :label="meta.label" :value="code" />
      </el-select>
      <el-select
        v-model="filters.source_mode"
        placeholder="来源模式"
        clearable
        style="width: 170px"
        @change="search"
      >
        <el-option v-for="(label, code) in SOURCE_MODE" :key="code" :label="label" :value="code" />
      </el-select>
      <el-select
        v-model="filters.voucher_type"
        placeholder="单据类型"
        clearable
        style="width: 130px"
        @change="search"
      >
        <el-option v-for="(label, code) in VOUCHER_TYPE" :key="code" :label="label" :value="code" />
      </el-select>
      <el-input
        v-if="all"
        v-model="filters.userId"
        placeholder="报销人编号"
        clearable
        style="width: 140px"
        @keyup.enter="search"
        @clear="search"
      />
      <el-date-picker
        v-model="filters.dates"
        type="daterange"
        value-format="YYYY-MM-DD"
        range-separator="到"
        start-placeholder="创建日期从"
        end-placeholder="到"
        unlink-panels
        style="width: 250px"
        @change="search"
      />
      <el-button type="primary" plain :icon="Search" @click="search">查询</el-button>
      <el-button link @click="resetFilters">重置</el-button>
      <span class="spacer" />
      <el-button :icon="Refresh" title="刷新" @click="load" />
    </div>

    <el-table
      v-loading="loading"
      :data="rows"
      row-key="id"
      class="batch-table"
      @row-dblclick="(row: BatchSummary) => openDetail(row)"
    >
      <el-table-column label="批次号" width="170">
        <template #default="{ row }"
          ><span class="numeric">{{ row.batch_no }}</span></template
        >
      </el-table-column>
      <el-table-column label="标题" min-width="190">
        <template #default="{ row }">
          <el-button link type="primary" class="title-link" @click="openDetail(batchOf(row))">
            {{ row.title }}
          </el-button>
          <div v-if="row.missing_cents > 0" class="missing-note">
            缺票 {{ formatCents(row.missing_cents) }} 元未处理
          </div>
        </template>
      </el-table-column>
      <el-table-column v-if="all" label="报销人" width="110">
        <template #default="{ row }">{{ row.user_name || "—" }}</template>
      </el-table-column>
      <el-table-column label="模式" width="150">
        <template #default="{ row }">{{ SOURCE_MODE[row.source_mode] ?? row.source_mode }}</template>
      </el-table-column>
      <el-table-column label="单据" width="76">
        <template #default="{ row }">{{ VOUCHER_TYPE[row.voucher_type] ?? row.voucher_type }}</template>
      </el-table-column>
      <el-table-column label="总额" width="122" align="right">
        <template #default="{ row }">
          <span class="numeric">{{ formatCents(row.grand_total_cents) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="发票" width="70" align="center">
        <template #default="{ row }">{{ row.invoice_count }} 张</template>
      </el-table-column>
      <el-table-column label="状态" width="100">
        <template #default="{ row }">
          <el-tag :type="batchStatusLabel(row.status).type" size="small" effect="light">
            {{ batchStatusLabel(row.status).label }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="创建时间" width="150">
        <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
      </el-table-column>
      <el-table-column label="提交时间" width="150">
        <template #default="{ row }">{{ formatDateTime(row.submitted_at) }}</template>
      </el-table-column>
      <el-table-column label="归档时间" width="150">
        <template #default="{ row }">{{ formatDateTime(row.archived_at) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="170" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="openDetail(batchOf(row))"
            >详情 / 输出</el-button
          >
          <el-button
            v-if="row.status === 'draft' && isMine(batchOf(row))"
            link
            type="danger"
            size="small"
            @click="removeDraft(batchOf(row))"
          >
            删除草稿
          </el-button>
          <el-button
            v-if="row.status === 'submitted' && isMine(batchOf(row))"
            link
            type="warning"
            size="small"
            @click="withdraw(batchOf(row))"
          >
            撤回
          </el-button>
        </template>
      </el-table-column>
      <template #empty>
        <div class="empty">
          <template v-if="failure">
            <p>批次列表没能加载出来：{{ failure }}</p>
            <el-button type="primary" plain @click="load">重试</el-button>
          </template>
          <template v-else>
            <p>
              {{
                all
                  ? "还没有符合条件的批次。"
                  : "你还没有批次。去 A 标准模式选发票，或用 B2 明细表配票新建一个。"
              }}
            </p>
            <template v-if="!all">
              <el-button type="primary" plain @click="router.push({ name: 'a-mode' })">A 标准模式</el-button>
              <el-button plain @click="router.push({ name: 'b2' })">B2 明细表配票</el-button>
            </template>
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
        layout="total, sizes, prev, pager, next, jumper"
        background
        @current-change="load"
        @size-change="search"
      />
    </div>
  </div>
</template>

<style scoped>
.batch-table {
  margin-top: 14px;
  width: 100%;
}

.title-link {
  max-width: 100%;
  justify-content: flex-start;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.missing-note {
  color: #c45656;
  font-size: 12px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.empty {
  padding: 36px 20px;
  line-height: 1.7;
}
</style>
