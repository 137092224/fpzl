<script setup lang="ts">
// 后台 · 规则与待处理（docs/06-页面清单.md 2.8），财务和管理员可用。
// 规则表单：公司抬头和税号、分类映射表、餐补标准和默认策略、差旅补贴标准、草稿保留天数、抬头不符的处理方式。
// 待处理列表：全公司待复核的票和抬头异常的票，点进去复核（复核抽屉和发票池里的是同一个）。
import { Delete, Plus, Refresh, Search, View } from "@element-plus/icons-vue";
import { ElMessage } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";

import type { InvoiceStatusCounts, InvoiceSummary, Rule } from "@/api";
import { adminApi, invoiceApi } from "@/api";
import { errorText } from "@/api/errors";
import InvoiceReviewDrawer from "@/components/InvoiceReviewDrawer.vue";
import StatusTag from "@/components/StatusTag.vue";
import { formatDateTime } from "@/utils/format";
import { BUYER_KIND, CATEGORIES } from "@/utils/labels";
import { centsToYuan, formatCents, yuanToCents } from "@/utils/money";

// ---------------------------------------------------------------- 规则
const rules = ref<Record<string, Rule>>({});
const loading = ref(false);
const failure = ref("");
const saving = ref(""); // 正在保存的规则键，防止连点

interface TaxRow {
  tax_category: string;
  name_contains: string;
  category: string;
}

interface KeywordRow {
  keyword: string;
  category: string;
}

const company = reactive({ name: "", tax_no: "", legacy: [] as string[] });
const byTax = ref<TaxRow[]>([]);
const byKeyword = ref<KeywordRow[]>([]);
const meal = reactive({ rate: "", strategy: "A" });
const travel = reactive({ daily: "" });
const draft = reactive({ days: 30 });
const otherPolicy = ref("hold");
const aiConfidence = reactive({ percent: 90 });

function text(value: unknown, fallback = ""): string {
  return typeof value === "string" ? value : fallback;
}

function numberValue(value: unknown, fallback: number): number {
  return typeof value === "number" ? value : fallback;
}

function applyRule(key: string, value: Record<string, unknown>) {
  if (key === "company.info") {
    company.name = text(value["name"]);
    company.tax_no = text(value["tax_no"]);
    company.legacy = Array.isArray(value["legacy_tax_nos"])
      ? value["legacy_tax_nos"].map((item) => String(item))
      : [];
  } else if (key === "category.map") {
    const taxList = Array.isArray(value["by_tax_category"]) ? value["by_tax_category"] : [];
    byTax.value = taxList.map((item) => {
      const row = item as Record<string, unknown>;
      return {
        tax_category: text(row["tax_category"]),
        name_contains: text(row["name_contains"]),
        category: text(row["category"], "其他"),
      };
    });
    const keywordList = Array.isArray(value["by_keyword"]) ? value["by_keyword"] : [];
    byKeyword.value = keywordList.map((item) => {
      const row = item as Record<string, unknown>;
      return { keyword: text(row["keyword"]), category: text(row["category"], "其他") };
    });
  } else if (key === "meal.default_rate") {
    meal.rate = centsToYuan(numberValue(value["cents"], 0));
  } else if (key === "meal.default_strategy") {
    meal.strategy = text(value["strategy"], "A");
  } else if (key === "allowance.travel") {
    travel.daily = centsToYuan(numberValue(value["default_cents"], 0));
  } else if (key === "draft.lock_days") {
    draft.days = numberValue(value["days"], 30);
  } else if (key === "buyer.other_policy") {
    otherPolicy.value = text(value["action"], "hold");
  } else if (key === "ai.confidence_threshold") {
    aiConfidence.percent = numberValue(value["percent"], 90);
  }
}

async function loadRules() {
  loading.value = true;
  failure.value = "";
  try {
    const result = await adminApi.rules();
    const map: Record<string, Rule> = {};
    for (const rule of result.items) {
      map[rule.key] = rule;
      applyRule(rule.key, rule.value);
    }
    rules.value = map;
  } catch (caught) {
    failure.value = errorText(caught);
  } finally {
    loading.value = false;
  }
}

function meta(key: string): string {
  const rule = rules.value[key];
  if (!rule) return "";
  if (!rule.updated_at || !rule.updated_by_name) return "尚未修改，当前是默认值";
  return `最后修改：${rule.updated_by_name} · ${formatDateTime(rule.updated_at)}`;
}

async function save(key: string, value: Record<string, unknown>) {
  saving.value = key;
  try {
    const updated = await adminApi.setRule(key, value);
    rules.value[key] = updated;
    applyRule(updated.key, updated.value);
    ElMessage.success("规则已保存，对新导入的发票马上生效");
  } catch (caught) {
    ElMessage.error(errorText(caught));
  } finally {
    saving.value = "";
  }
}

function saveCompany() {
  void save("company.info", {
    name: company.name.trim(),
    tax_no: company.tax_no.trim().toUpperCase(),
    legacy_tax_nos: company.legacy.map((item) => item.trim().toUpperCase()).filter(Boolean),
  });
}

function saveCategoryMap() {
  const taxRows = byTax.value.map((row) => {
    const item: Record<string, unknown> = { tax_category: row.tax_category.trim(), category: row.category };
    if (row.name_contains.trim()) item["name_contains"] = row.name_contains.trim();
    return item;
  });
  const keywordRows = byKeyword.value.map((row) => ({ keyword: row.keyword.trim(), category: row.category }));
  void save("category.map", { by_tax_category: taxRows, by_keyword: keywordRows });
}

function saveMoneyRule(key: string, field: string, input: string, label: string, done: () => void) {
  const cents = yuanToCents(input);
  if (cents === null || cents < 0) {
    ElMessage.error(`${label}要写成不小于零的金额，最多两位小数，比如 60 或 60.50`);
    return;
  }
  void save(key, { [field]: cents }).then(done);
}

function saveMealRate() {
  saveMoneyRule("meal.default_rate", "cents", meal.rate, "日餐补标准", () => {});
}

function saveMealStrategy() {
  void save("meal.default_strategy", { strategy: meal.strategy });
}

function saveTravel() {
  saveMoneyRule("allowance.travel", "default_cents", travel.daily, "差旅补贴日标准", () => {});
}

function saveDraftDays() {
  void save("draft.lock_days", { days: draft.days });
}

function saveOtherPolicy() {
  void save("buyer.other_policy", { action: otherPolicy.value });
}

function saveAiConfidence() {
  if (!Number.isInteger(aiConfidence.percent) || aiConfidence.percent < 0 || aiConfidence.percent > 100) {
    ElMessage.error("AI 置信度阈值要是 0 到 100 之间的整数（百分数）");
    return;
  }
  void save("ai.confidence_threshold", { percent: aiConfidence.percent });
}

function addTaxRow() {
  byTax.value.push({ tax_category: "", name_contains: "", category: "其他" });
}

function addKeywordRow() {
  byKeyword.value.push({ keyword: "", category: "其他" });
}

function addLegacyTaxNo() {
  company.legacy.push("");
}

// ---------------------------------------------------------------- 待处理列表
type PendingStatus = "pending_review" | "held";

const pendingStatus = ref<PendingStatus>("pending_review");
const pendingRows = ref<InvoiceSummary[]>([]);
const pendingTotal = ref(0);
const pendingPage = ref(1);
const pendingLoading = ref(false);
const pendingFailure = ref("");
const pendingKeyword = ref("");
const counts = ref<InvoiceStatusCounts | null>(null);

async function loadPending() {
  pendingLoading.value = true;
  pendingFailure.value = "";
  try {
    const result = await invoiceApi.list({
      status: pendingStatus.value,
      q: pendingKeyword.value.trim() || undefined,
      page: pendingPage.value,
      page_size: 20,
    });
    pendingRows.value = result.items;
    pendingTotal.value = result.total;
  } catch (caught) {
    pendingFailure.value = errorText(caught);
  } finally {
    pendingLoading.value = false;
  }
}

async function loadCounts() {
  try {
    counts.value = await invoiceApi.summary();
  } catch {
    // 数字拿不到不影响列表
  }
}

function switchPending(status: PendingStatus) {
  if (pendingStatus.value === status) return;
  pendingStatus.value = status;
  pendingPage.value = 1;
  void loadPending();
}

function searchPending() {
  pendingPage.value = 1;
  void loadPending();
}

function refreshPending() {
  void loadPending();
  void loadCounts();
}

const reviewOpen = ref(false);
const reviewId = ref<number | null>(null);

// el-table 的插槽把每行标成宽泛的 DefaultRow，这里收窄回发票类型
const invoiceOf = (row: unknown) => row as InvoiceSummary;

function openReview(row: InvoiceSummary) {
  reviewId.value = row.id;
  reviewOpen.value = true;
}

function onReviewed() {
  refreshPending();
}

const tabs = computed(() => [
  { key: "pending_review" as const, label: "待复核", count: counts.value?.pending_review ?? 0 },
  { key: "held" as const, label: "抬头异常", count: counts.value?.held ?? 0 },
]);

onMounted(() => {
  void loadRules();
  void loadPending();
  void loadCounts();
});
</script>

<template>
  <div v-loading="loading && !Object.keys(rules).length" class="rules-page">
    <el-alert
      v-if="failure"
      :title="`规则没能加载出来：${failure}`"
      type="error"
      show-icon
      :closable="false"
      class="block"
    >
      <el-button class="retry" @click="loadRules">重试</el-button>
    </el-alert>

    <template v-else>
      <!-- 公司抬头 -->
      <section class="panel block">
        <div class="section-head">
          <div>
            <h2>公司抬头</h2>
            <p class="muted">
              发票的购买方是公司或员工本人才能用；其他抬头暂停使用、等财务放行。没填的时候分不出“公司抬头”，所有票都不拦截，也不提示。
              全称要和发票上印的购买方名称完全一致。
            </p>
          </div>
          <span class="muted small">{{ meta("company.info") }}</span>
        </div>
        <el-form label-width="110px" class="rule-form" @submit.prevent>
          <el-form-item label="公司全称" required>
            <el-input
              v-model="company.name"
              maxlength="128"
              placeholder="营业执照上的名称，和发票上印的完全一致"
              style="max-width: 460px"
            />
          </el-form-item>
          <el-form-item label="统一社会信用代码" required>
            <el-input
              v-model="company.tax_no"
              maxlength="20"
              placeholder="18 位税号，校验位不对会被拦住"
              style="width: 300px"
            />
          </el-form-item>
          <el-form-item label="旧税号">
            <div class="legacy-list">
              <div v-for="(_, index) in company.legacy" :key="index" class="legacy-row">
                <el-input
                  v-model="company.legacy[index]"
                  maxlength="20"
                  placeholder="三证合一以前用过的旧税号"
                  style="width: 300px"
                />
                <el-button
                  link
                  type="danger"
                  :icon="Delete"
                  title="删掉这个旧税号"
                  @click="company.legacy.splice(index, 1)"
                />
              </div>
              <div>
                <el-button link type="primary" :icon="Plus" @click="addLegacyTaxNo">加一个旧税号</el-button>
                <span class="muted small">三证合一以前没有旧税号就不用填</span>
              </div>
            </div>
          </el-form-item>
          <el-form-item>
            <el-button
              type="primary"
              :loading="saving === 'company.info'"
              data-testid="save-company"
              @click="saveCompany"
              >保存公司抬头</el-button
            >
          </el-form-item>
        </el-form>
      </section>

      <!-- 分类映射 -->
      <section class="panel block">
        <div class="section-head">
          <div>
            <h2>自动分类映射</h2>
            <p class="muted">
              先按票面的税收分类简称加项目名称匹配；匹配不到再按项目名称里的关键词兜底；都没命中归“其他”。改了之后对新导入的票生效，已有的票不动。
            </p>
          </div>
          <span class="muted small">{{ meta("category.map") }}</span>
        </div>

        <h3 class="sub-title">按税收分类简称</h3>
        <el-table :data="byTax" size="small" class="map-table" empty-text="还没有按税收分类的规则">
          <el-table-column label="税收分类简称" min-width="170">
            <template #default="{ row }"
              ><el-input v-model="row.tax_category" maxlength="64" placeholder="如：运输服务"
            /></template>
          </el-table-column>
          <el-table-column label="项目名称包含（可选）" min-width="170">
            <template #default="{ row }"
              ><el-input v-model="row.name_contains" maxlength="64" placeholder="留空就是不限定项目名称"
            /></template>
          </el-table-column>
          <el-table-column label="归到哪一类" width="140">
            <template #default="{ row }">
              <el-select v-model="row.category">
                <el-option
                  v-for="category in CATEGORIES"
                  :key="category"
                  :label="category"
                  :value="category"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column width="56" align="center">
            <template #default="{ $index }">
              <el-button
                link
                type="danger"
                :icon="Delete"
                title="删掉这条"
                @click="byTax.splice($index, 1)"
              />
            </template>
          </el-table-column>
        </el-table>
        <el-button link type="primary" :icon="Plus" class="add-row" @click="addTaxRow"
          >加一条按税收分类的规则</el-button
        >

        <h3 class="sub-title">按项目名称关键词（兜底）</h3>
        <el-table :data="byKeyword" size="small" class="map-table" empty-text="还没有按关键词的规则">
          <el-table-column label="关键词" min-width="200">
            <template #default="{ row }"
              ><el-input v-model="row.keyword" maxlength="64" placeholder="如：通行费"
            /></template>
          </el-table-column>
          <el-table-column label="归到哪一类" width="140">
            <template #default="{ row }">
              <el-select v-model="row.category">
                <el-option
                  v-for="category in CATEGORIES"
                  :key="category"
                  :label="category"
                  :value="category"
                />
              </el-select>
            </template>
          </el-table-column>
          <el-table-column width="56" align="center">
            <template #default="{ $index }">
              <el-button
                link
                type="danger"
                :icon="Delete"
                title="删掉这条"
                @click="byKeyword.splice($index, 1)"
              />
            </template>
          </el-table-column>
        </el-table>
        <div class="section-actions">
          <el-button link type="primary" :icon="Plus" class="add-row" @click="addKeywordRow"
            >加一条关键词规则</el-button
          >
          <span class="spacer" />
          <el-button
            type="primary"
            :loading="saving === 'category.map'"
            data-testid="save-category-map"
            @click="saveCategoryMap"
            >保存分类映射</el-button
          >
        </div>
      </section>

      <!-- 餐补、差旅、草稿、抬头策略 -->
      <section class="panel block">
        <div class="section-head">
          <div>
            <h2>报销标准与策略</h2>
            <p class="muted">
              这里是默认值，A 模式和 B2 配票新建批次时取用；餐补标准是否按城市或职级区分还没做。
            </p>
          </div>
        </div>

        <el-form label-width="150px" class="rule-form" @submit.prevent>
          <el-form-item label="日餐补标准">
            <div class="inline-rule">
              <el-input v-model="meal.rate" inputmode="decimal" style="width: 140px">
                <template #append>元 / 天</template>
              </el-input>
              <el-button type="primary" :loading="saving === 'meal.default_rate'" @click="saveMealRate"
                >保存</el-button
              >
              <span class="muted small">{{ meta("meal.default_rate") }}</span>
            </div>
          </el-form-item>

          <el-form-item label="餐饮超额时的策略">
            <div class="inline-rule">
              <el-radio-group v-model="meal.strategy">
                <el-radio value="A">A：整笔找票</el-radio>
                <el-radio value="B">B：标准内记餐补，超出部分找票</el-radio>
              </el-radio-group>
              <el-button
                type="primary"
                :loading="saving === 'meal.default_strategy'"
                @click="saveMealStrategy"
                >保存</el-button
              >
              <span class="muted small">{{ meta("meal.default_strategy") }}</span>
            </div>
          </el-form-item>

          <el-form-item label="差旅补贴日标准">
            <div class="inline-rule">
              <el-input v-model="travel.daily" inputmode="decimal" style="width: 140px">
                <template #append>元 / 天</template>
              </el-input>
              <el-button type="primary" :loading="saving === 'allowance.travel'" @click="saveTravel"
                >保存</el-button
              >
              <span class="muted small">{{ meta("allowance.travel") }}</span>
            </div>
          </el-form-item>

          <el-form-item label="草稿保留天数">
            <div class="inline-rule">
              <el-input-number
                v-model="draft.days"
                :min="1"
                :max="365"
                :step="1"
                controls-position="right"
                style="width: 130px"
              />
              <span class="unit">天未提交自动释放发票</span>
              <el-button type="primary" :loading="saving === 'draft.lock_days'" @click="saveDraftDays"
                >保存</el-button
              >
              <span class="muted small">{{ meta("draft.lock_days") }}</span>
            </div>
          </el-form-item>

          <el-form-item label="AI 置信度阈值">
            <div class="inline-rule">
              <el-input-number
                v-model="aiConfidence.percent"
                :min="0"
                :max="100"
                :step="1"
                :precision="0"
                controls-position="right"
                style="width: 130px"
              />
              <span class="unit">%，AI 识别置信度低于此值进待复核</span>
              <el-button
                type="primary"
                :loading="saving === 'ai.confidence_threshold'"
                @click="saveAiConfidence"
                >保存</el-button
              >
              <span class="muted small">{{ meta("ai.confidence_threshold") }}</span>
            </div>
          </el-form-item>

          <el-form-item label="抬头不符时">
            <div class="inline-rule">
              <el-radio-group v-model="otherPolicy">
                <el-radio value="hold">暂停使用，等财务放行</el-radio>
                <el-radio value="allow">不拦截，照常可用</el-radio>
              </el-radio-group>
              <el-button type="primary" :loading="saving === 'buyer.other_policy'" @click="saveOtherPolicy"
                >保存</el-button
              >
              <span class="muted small">{{ meta("buyer.other_policy") }}</span>
            </div>
          </el-form-item>
        </el-form>
      </section>
    </template>

    <!-- 待处理 -->
    <section class="panel block">
      <div class="section-head">
        <div>
          <h2>待处理发票</h2>
          <p class="muted">
            全公司待复核和抬头异常的票。核对原件、改好字段后点“确认无误”，服务端重新校验；抬头异常的票在抽屉里放行。
          </p>
        </div>
      </div>

      <div class="pending-tabs">
        <button
          v-for="tab in tabs"
          :key="tab.key"
          type="button"
          class="pending-tab"
          :class="{ active: pendingStatus === tab.key }"
          :data-testid="`pending-tab-${tab.key}`"
          @click="switchPending(tab.key)"
        >
          {{ tab.label }}
          <span class="count numeric">{{ tab.count }}</span>
        </button>
        <span class="spacer" />
        <el-input
          v-model="pendingKeyword"
          placeholder="销方、票号、购买方、项目名称"
          clearable
          style="width: 240px"
          @keyup.enter="searchPending"
          @clear="searchPending"
        />
        <el-button type="primary" plain :icon="Search" @click="searchPending">查询</el-button>
        <el-button :icon="Refresh" title="刷新" @click="refreshPending" />
      </div>

      <el-table
        v-loading="pendingLoading"
        :data="pendingRows"
        row-key="id"
        class="pending-table"
        data-testid="pending-table"
      >
        <el-table-column label="开票日期" width="112">
          <template #default="{ row }">{{ row.issue_date || "—" }}</template>
        </el-table-column>
        <el-table-column label="销方" min-width="190">
          <template #default="{ row }"
            ><span class="ellipsis" :title="row.seller_name ?? ''">{{
              row.seller_name || "（待填写）"
            }}</span></template
          >
        </el-table-column>
        <el-table-column label="票号" min-width="170">
          <template #default="{ row }"
            ><span class="numeric">{{ row.invoice_number || "—" }}</span></template
          >
        </el-table-column>
        <el-table-column label="购买方" min-width="150">
          <template #default="{ row }">{{ row.buyer_name || "—" }}</template>
        </el-table-column>
        <el-table-column label="抬头" width="84">
          <template #default="{ row }">{{ BUYER_KIND[row.buyer_kind] ?? row.buyer_kind }}</template>
        </el-table-column>
        <el-table-column label="价税合计" width="120" align="right">
          <template #default="{ row }"
            ><span class="numeric">{{ formatCents(row.total_cents) }}</span></template
          >
        </el-table-column>
        <el-table-column label="报销人" width="96">
          <template #default="{ row }">{{ row.user_name || "—" }}</template>
        </el-table-column>
        <el-table-column label="状态" width="112">
          <template #default="{ row }"><StatusTag :status="row.status" /></template>
        </el-table-column>
        <el-table-column label="操作" width="86" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              :icon="View"
              data-testid="pending-review"
              @click="openReview(invoiceOf(row))"
              >复核</el-button
            >
          </template>
        </el-table-column>
        <template #empty>
          <div class="pending-empty">
            <template v-if="pendingFailure">
              <p>列表没能加载出来：{{ pendingFailure }}</p>
              <el-button type="primary" plain @click="loadPending">重试</el-button>
            </template>
            <template v-else>
              <p class="muted">
                {{
                  pendingStatus === "pending_review" ? "没有待复核的发票。" : "没有抬头异常、等放行的发票。"
                }}
              </p>
            </template>
          </div>
        </template>
      </el-table>

      <div v-if="pendingTotal > 20" class="pager">
        <el-pagination
          v-model:current-page="pendingPage"
          :page-size="20"
          :total="pendingTotal"
          layout="total, prev, pager, next"
          background
          @current-change="loadPending"
        />
      </div>
    </section>

    <InvoiceReviewDrawer v-model="reviewOpen" :invoice-id="reviewId" @done="onReviewed" />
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
  margin-bottom: 12px;
}

.section-head h2 {
  margin: 0 0 4px;
  font-size: 16px;
  font-weight: 600;
}

.section-head p {
  margin: 0;
  line-height: 1.6;
  max-width: 900px;
}

.small {
  font-size: 12px;
  white-space: nowrap;
}

.rule-form {
  margin-top: 8px;
}

.legacy-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.legacy-row {
  display: flex;
  align-items: center;
  gap: 6px;
}

.legacy-list .muted {
  margin-left: 8px;
}

.sub-title {
  margin: 14px 0 6px;
  font-size: 14px;
  font-weight: 600;
}

.map-table {
  width: 100%;
}

.add-row {
  margin-top: 4px;
}

.section-actions {
  display: flex;
  align-items: center;
  margin-top: 14px;
}

.section-actions .spacer {
  flex: 1;
}

.inline-rule {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.inline-rule .unit {
  color: #606266;
}

.retry {
  margin-top: 8px;
}

.pending-tabs {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
}

.pending-tabs .spacer {
  flex: 1;
}

.pending-tab {
  padding: 6px 14px;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
  background: #fff;
  color: #606266;
  font-size: 14px;
  cursor: pointer;
}

.pending-tab.active {
  border-color: #409eff;
  background: #ecf5ff;
  color: #409eff;
  font-weight: 600;
}

.pending-tab .count {
  margin-left: 6px;
}

.pending-table {
  width: 100%;
}

.pending-empty {
  padding: 28px 16px;
  line-height: 1.7;
}

.pending-empty p {
  margin: 0 0 8px;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}
</style>
