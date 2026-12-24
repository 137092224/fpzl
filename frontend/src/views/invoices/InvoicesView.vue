<script setup lang="ts">
// 发票池（docs/06-页面清单.md 2.2）
import { Delete, EditPen, Refresh, Search, UploadFilled, View } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";

import type { InvoiceStatusCounts, InvoiceSummary } from "@/api";
import { invoiceApi } from "@/api";
import { ApiError, errorText } from "@/api/errors";
import { useAuthStore } from "@/stores/auth";
import { formatCents } from "@/utils/money";
import { BUYER_KIND, CATEGORIES, INVOICE_STATUS, PARSE_METHOD } from "@/utils/labels";

const auth = useAuthStore();

// ---------------------------------------------------------------- 列表和筛选
const filters = reactive({
  q: "",
  status: [] as string[],
  category: "",
  buyer_kind: "",
  dates: null as [string, string] | null,
  page: 1,
  pageSize: 50,
});
// 有没有在筛选：用来区分“池里本来就没有票”和“筛完没有结果”两种空状态
const hasFilter = computed(
  () =>
    filters.q.trim() !== "" ||
    filters.status.length > 0 ||
    filters.category !== "" ||
    filters.buyer_kind !== "" ||
    filters.dates !== null,
);
const rows = ref<InvoiceSummary[]>([]);
const total = ref(0);
const loading = ref(false);
const failure = ref("");
let sequence = 0; // 条件连续变化时，只认最后一次发出的请求的结果

async function loadList() {
  const current = ++sequence;
  loading.value = true;
  failure.value = "";
  try {
    const result = await invoiceApi.list({
      q: filters.q.trim() || undefined,
      status: filters.status.length ? filters.status.join(",") : undefined,
      category: filters.category || undefined,
      buyer_kind: filters.buyer_kind || undefined,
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
  void loadList();
}

function resetFilters() {
  filters.q = "";
  filters.status = [];
  filters.category = "";
  filters.buyer_kind = "";
  filters.dates = null;
  search();
}

// ---------------------------------------------------------------- 顶部的数字
const summary = ref<InvoiceStatusCounts | null>(null);

const cards = computed(() => {
  const counts = summary.value;
  return [
    {
      key: "available",
      title: "可用发票",
      count: counts?.available ?? 0,
      statuses: ["available"],
      hint: "可以选进报销单",
    },
    {
      key: "locked",
      title: "已锁定",
      count: (counts?.draft_locked ?? 0) + (counts?.submitted_locked ?? 0),
      statuses: ["draft_locked", "submitted_locked"],
      hint: "被报销单占用",
    },
    {
      key: "reimbursed",
      title: "已归档",
      count: counts?.reimbursed ?? 0,
      statuses: ["reimbursed"],
      hint: "已经报完，永久锁定",
    },
    {
      key: "pending",
      title: "待处理",
      count: (counts?.pending_review ?? 0) + (counts?.held ?? 0),
      statuses: ["pending_review", "held"],
      hint: "待复核、抬头异常",
    },
  ];
});

function isCardActive(statuses: string[]) {
  return (
    filters.status.length === statuses.length && statuses.every((status) => filters.status.includes(status))
  );
}

function applyCard(statuses: string[]) {
  filters.status = isCardActive(statuses) ? [] : [...statuses]; // 再点一次取消筛选
  search();
}

async function loadSummary() {
  try {
    summary.value = await invoiceApi.summary();
  } catch {
    // 顶部的数字拿不到不影响列表；列表出错时页面会提示
  }
}

function refreshAll() {
  void loadList();
  void loadSummary();
  void auth.reloadUser(); // 已用空间会变
}

onMounted(refreshAll);

// ---------------------------------------------------------------- 疑似重复
const similar = ref<Record<number, InvoiceSummary[]>>({});

async function showSimilar(row: InvoiceSummary) {
  if (similar.value[row.id]) return;
  try {
    similar.value[row.id] = (await invoiceApi.similar(row.id)).items;
  } catch (caught) {
    ElMessage.error(errorText(caught));
  }
}

// el-table 的插槽把每行标成宽泛的 DefaultRow，这里收窄回发票的类型再交给下面的函数
const invoiceOf = (row: unknown) => row as InvoiceSummary;

// ---------------------------------------------------------------- 行内操作
// 这几种状态的票还没被任何报销单用过，可以改、可以删
const UNUSED = new Set(["available", "pending_review", "held"]);
const isUnused = (row: InvoiceSummary) => UNUSED.has(row.status);
const isEmpty = (row: InvoiceSummary) => !row.invoice_number;

function rowClass({ row }: { row: InvoiceSummary }): string {
  if (row.status === "held") return "row-held";
  return isUnused(row) ? "" : "row-locked";
}

/** 改动没成功时的统一处理：提示原因；是状态冲突（409）就刷新列表，别让页面停在新旧不一的数据上 */
async function reportFailure(caught: unknown) {
  ElMessage.error(errorText(caught));
  if (caught instanceof ApiError && caught.status === 409) await loadList();
}

async function saveCategory(row: InvoiceSummary) {
  try {
    await invoiceApi.update(row.id, { category: row.category });
    ElMessage.success("分类已改为“" + row.category + "”");
    await loadList();
  } catch (caught) {
    await reportFailure(caught);
  }
}

async function editRemark(row: InvoiceSummary) {
  let text: string;
  try {
    ({ value: text } = await ElMessageBox.prompt(
      "备注只有你自己和财务能看到。留空就是清除备注。",
      "修改备注",
      {
        inputValue: row.remark ?? "",
        inputType: "textarea",
        inputPlaceholder: "比如：拜访客户的午餐",
        inputValidator: (value: string) => (value.trim().length <= 255 ? true : "备注最多 255 个字"),
        confirmButtonText: "保存",
        cancelButtonText: "取消",
      },
    ));
  } catch {
    return; // 点了取消
  }
  try {
    await invoiceApi.update(row.id, { remark: text.trim() || null });
    ElMessage.success("备注已保存");
    await loadList();
  } catch (caught) {
    await reportFailure(caught);
  }
}

async function remove(row: InvoiceSummary) {
  const what = row.invoice_number ? `票号 ${row.invoice_number}` : "这张还没填票号的票";
  try {
    await ElMessageBox.confirm(
      `确定删除${what}吗？价税合计 ${formatCents(row.total_cents)}。原件会一起删掉、占用的空间会释放，删除后不能恢复。`,
      "删除发票",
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
    await invoiceApi.remove(row.id);
    ElMessage.success("已删除");
    refreshAll();
  } catch (caught) {
    await reportFailure(caught);
  }
}

// ---------------------------------------------------------------- 弹窗
const uploadOpen = ref(false);
const previewOpen = ref(false);
const previewId = ref<number | null>(null);
const reviewOpen = ref(false);
const reviewId = ref<number | null>(null);

function openPreview(invoiceId: number) {
  previewId.value = invoiceId;
  previewOpen.value = true;
}

function openReview(invoiceId: number) {
  reviewId.value = invoiceId;
  reviewOpen.value = true;
}
</script>

<template>
  <div class="invoices">
    <div class="stats">
      <div
        v-for="card in cards"
        :key="card.key"
        class="stat panel"
        :class="{ 'stat-active': isCardActive(card.statuses) }"
        role="button"
        tabindex="0"
        data-testid="stat-card"
        @click="applyCard(card.statuses)"
        @keyup.enter="applyCard(card.statuses)"
      >
        <div class="stat-count numeric">{{ card.count }}</div>
        <div class="stat-title">{{ card.title }}</div>
        <div class="stat-hint muted">{{ card.hint }}</div>
      </div>
    </div>

    <div class="panel">
      <div class="toolbar">
        <el-input
          v-model="filters.q"
          placeholder="销方、票号、购买方、项目名称"
          clearable
          style="width: 260px"
          @keyup.enter="search"
          @clear="search"
        />
        <el-select
          v-model="filters.status"
          multiple
          collapse-tags
          collapse-tags-tooltip
          placeholder="状态"
          clearable
          style="width: 210px"
          @change="search"
        >
          <el-option v-for="(meta, code) in INVOICE_STATUS" :key="code" :label="meta.label" :value="code" />
        </el-select>
        <el-select
          v-model="filters.category"
          placeholder="分类"
          clearable
          style="width: 120px"
          @change="search"
        >
          <el-option v-for="category in CATEGORIES" :key="category" :label="category" :value="category" />
        </el-select>
        <el-select
          v-model="filters.buyer_kind"
          placeholder="抬头类型"
          clearable
          style="width: 130px"
          @change="search"
        >
          <el-option v-for="(label, code) in BUYER_KIND" :key="code" :label="label" :value="code" />
        </el-select>
        <el-date-picker
          v-model="filters.dates"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="到"
          start-placeholder="开票日期从"
          end-placeholder="到"
          unlink-panels
          style="width: 250px"
          @change="search"
        />
        <el-button type="primary" plain :icon="Search" data-testid="search-button" @click="search"
          >查询</el-button
        >
        <el-button link @click="resetFilters">重置</el-button>
        <span class="spacer" />
        <el-button :icon="Refresh" title="刷新" @click="refreshAll" />
        <el-button type="primary" :icon="UploadFilled" data-testid="upload-button" @click="uploadOpen = true"
          >上传发票</el-button
        >
      </div>

      <el-table
        v-loading="loading"
        :data="rows"
        row-key="id"
        :row-class-name="rowClass"
        class="invoice-table"
        data-testid="invoice-table"
        @row-dblclick="(row: InvoiceSummary) => openPreview(row.id)"
      >
        <el-table-column label="开票日期" width="112">
          <template #default="{ row }">{{ row.issue_date || "—" }}</template>
        </el-table-column>

        <el-table-column label="销方" min-width="210">
          <template #default="{ row }">
            <div class="seller">
              <span class="ellipsis" :title="row.seller_name ?? ''">{{
                row.seller_name || "（待填写）"
              }}</span>
              <el-popover
                v-if="row.suspect_duplicate"
                trigger="hover"
                width="380"
                placement="top"
                @show="showSimilar(invoiceOf(row))"
              >
                <template #reference>
                  <el-tag type="warning" size="small" effect="plain" class="suspect-tag">疑似重复</el-tag>
                </template>
                <p class="suspect-title">
                  池里有销方和金额相同、开票日期相近的已归档发票。不拦截，请核对是不是重复报销：
                </p>
                <ul class="suspect-list">
                  <li v-for="item in similar[row.id] ?? []" :key="item.id">
                    {{ item.issue_date }} · 票号 {{ item.invoice_number }} ·
                    {{ formatCents(item.total_cents) }}
                  </li>
                </ul>
              </el-popover>
            </div>
          </template>
        </el-table-column>

        <el-table-column label="票号" min-width="190">
          <template #default="{ row }">
            <span class="numeric">{{ row.invoice_number || "—" }}</span>
            <div v-if="row.invoice_code" class="muted small numeric">代码 {{ row.invoice_code }}</div>
          </template>
        </el-table-column>

        <el-table-column v-if="auth.hasRole('finance')" label="报销人" width="96">
          <template #default="{ row }">{{ row.user_name || "—" }}</template>
        </el-table-column>

        <el-table-column label="分类" width="132">
          <template #default="{ row }">
            <el-select
              v-if="isUnused(invoiceOf(row))"
              v-model="row.category"
              size="small"
              placeholder="其他"
              :loading="false"
              @change="saveCategory(invoiceOf(row))"
            >
              <el-option v-for="category in CATEGORIES" :key="category" :label="category" :value="category" />
            </el-select>
            <span v-else>{{ row.category || "其他" }}</span>
          </template>
        </el-table-column>

        <el-table-column label="价税合计" width="122" align="right">
          <template #default="{ row }"
            ><span class="numeric">{{ formatCents(row.total_cents) }}</span></template
          >
        </el-table-column>

        <el-table-column label="来源" width="104">
          <template #default="{ row }">
            <el-tooltip v-if="row.category_source === 'ai'" content="分类由 AI 判断" placement="top">
              <span>{{ PARSE_METHOD[row.parse_method] ?? row.parse_method }}</span>
            </el-tooltip>
            <span v-else>{{ PARSE_METHOD[row.parse_method] ?? row.parse_method }}</span>
          </template>
        </el-table-column>

        <el-table-column label="抬头" width="84">
          <template #default="{ row }">{{ BUYER_KIND[row.buyer_kind] ?? row.buyer_kind }}</template>
        </el-table-column>

        <el-table-column label="状态" width="112">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>

        <el-table-column label="所属批次" width="96">
          <template #default="{ row }">
            <span v-if="row.locked_by_batch_id" class="numeric">#{{ row.locked_by_batch_id }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>

        <el-table-column label="备注" min-width="130">
          <template #default="{ row }">
            <div class="remark">
              <span class="ellipsis" :title="row.remark ?? ''">{{ row.remark || "" }}</span>
              <el-button
                v-if="isUnused(invoiceOf(row))"
                link
                size="small"
                :icon="EditPen"
                title="修改备注"
                @click="editRemark(invoiceOf(row))"
              />
            </div>
          </template>
        </el-table-column>

        <el-table-column label="操作" width="196" fixed="right">
          <template #default="{ row }">
            <el-button
              v-if="!isEmpty(invoiceOf(row))"
              link
              type="primary"
              size="small"
              :icon="View"
              @click="openPreview(row.id)"
              >预览</el-button
            >
            <el-button
              v-if="row.status === 'pending_review' || row.status === 'held'"
              link
              type="warning"
              size="small"
              data-testid="review-button"
              @click="openReview(row.id)"
            >
              复核
            </el-button>
            <el-button
              v-if="isUnused(invoiceOf(row))"
              link
              type="danger"
              size="small"
              :icon="Delete"
              data-testid="delete-button"
              @click="remove(invoiceOf(row))"
              >删除</el-button
            >
          </template>
        </el-table-column>

        <template #empty>
          <div class="empty">
            <template v-if="failure">
              <p>发票列表没能加载出来：{{ failure }}</p>
              <el-button type="primary" plain @click="loadList">重试</el-button>
            </template>
            <template v-else-if="hasFilter">
              <p>没有符合这些条件的发票。</p>
              <el-button link type="primary" @click="resetFilters">清除筛选条件</el-button>
            </template>
            <template v-else>
              <p class="empty-title">发票池里还没有发票</p>
              <p class="muted">
                点“上传发票”，把电子发票的
                PDF、XML，或者纸质票的照片拖进去。系统会自动读取票面、查重、校验、分类，
                需要你处理的票会标出来。也支持打包成 ZIP 一次上传。
              </p>
              <el-button type="primary" :icon="UploadFilled" @click="uploadOpen = true">上传发票</el-button>
            </template>
          </div>
        </template>
      </el-table>

      <div class="pager">
        <el-pagination
          v-model:current-page="filters.page"
          v-model:page-size="filters.pageSize"
          :total="total"
          :page-sizes="[20, 50, 100, 200]"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @current-change="loadList"
          @size-change="search"
        />
      </div>
    </div>

    <InvoiceUploadDialog v-model="uploadOpen" @finished="refreshAll" @open="openPreview" />
    <InvoicePreviewDialog v-model="previewOpen" :invoice-id="previewId" />
    <InvoiceReviewDrawer v-model="reviewOpen" :invoice-id="reviewId" @done="refreshAll" />
  </div>
</template>

<style scoped>
.stats {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
  margin-bottom: 16px;
}

.stat {
  cursor: pointer;
  border: 1px solid transparent;
  outline: none;
}

.stat:hover,
.stat:focus,
.stat-active {
  border-color: #409eff;
}

.stat-count {
  font-size: 28px;
  font-weight: 600;
  line-height: 1.2;
}

.stat-title {
  margin-top: 2px;
  font-weight: 600;
}

.stat-hint {
  font-size: 12px;
  margin-top: 2px;
}

.invoice-table {
  margin-top: 14px;
  width: 100%;
}

.invoice-table :deep(.row-locked) {
  color: #a8abb2;
}

.invoice-table :deep(.row-held) {
  --el-table-tr-bg-color: #fef0f0;
}

.seller {
  display: flex;
  align-items: center;
  gap: 6px;
}

.seller .ellipsis {
  min-width: 0;
}

.suspect-tag {
  flex-shrink: 0;
  cursor: help;
}

.suspect-title {
  margin: 0 0 6px;
  line-height: 1.5;
}

.suspect-list {
  margin: 0;
  padding-left: 18px;
  line-height: 1.7;
}

.small {
  font-size: 12px;
}

.remark {
  display: flex;
  align-items: center;
}

.remark .ellipsis {
  flex: 1;
  min-height: 22px;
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

.empty p {
  margin: 0 0 10px;
}

.empty-title {
  font-size: 16px;
  font-weight: 600;
}
</style>
