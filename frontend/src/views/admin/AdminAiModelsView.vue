<script setup lang="ts">
// 后台 · AI 模型（docs/06-页面清单.md 2.10），仅管理员。
// 通道列表（密钥只显示末四位）、新增/编辑、启停、设主通道、连通测试；下面是用量统计。
import { Plus, Refresh, Search } from "@element-plus/icons-vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { computed, onMounted, reactive, ref } from "vue";

import type { AiModel, AiModelCreate, AiModelTestResult, AiModelUpdate, AiUsageItem } from "@/api";
import { adminExtraApi } from "@/api";
import { errorText } from "@/api/errors";
import UserFilterSelect from "@/components/UserFilterSelect.vue";
import { formatDateTime } from "@/utils/format";

const CAPABILITIES = ["vision", "text"];

// ---------------------------------------------------------------- 通道列表
const models = ref<AiModel[]>([]);
const loading = ref(false);
const failure = ref("");
const testResults = ref<Record<number, AiModelTestResult>>({});
const testingId = ref<number | null>(null);

async function loadModels() {
  loading.value = true;
  failure.value = "";
  try {
    models.value = (await adminExtraApi.aiModels()).items;
  } catch (caught) {
    failure.value = errorText(caught);
  } finally {
    loading.value = false;
  }
}

const modelOf = (row: unknown) => row as AiModel;

async function toggleEnabled(row: AiModel, enabled: boolean) {
  try {
    const updated = await adminExtraApi.updateAiModel(row.id, { enabled });
    Object.assign(row, updated);
    ElMessage.success(enabled ? `通道「${row.name}」已启用` : `通道「${row.name}」已停用`);
  } catch (caught) {
    ElMessage.error(errorText(caught));
  }
}

async function setPrimary(row: AiModel) {
  try {
    await adminExtraApi.updateAiModel(row.id, { is_primary: true });
    ElMessage.success(`「${row.name}」已设为主通道`);
    await loadModels();
  } catch (caught) {
    ElMessage.error(errorText(caught));
  }
}

async function testModel(row: AiModel) {
  testingId.value = row.id;
  try {
    const result = await adminExtraApi.testAiModel(row.id);
    testResults.value[row.id] = result;
    if (result.ok) ElMessage.success(`「${row.name}」连通正常，耗时 ${result.latency_ms ?? "—"} ms`);
    else ElMessage.error(`「${row.name}」连通失败：${result.error || "未知错误"}`);
  } catch (caught) {
    ElMessage.error(errorText(caught));
  } finally {
    testingId.value = null;
  }
}

async function removeModel(row: AiModel) {
  try {
    await ElMessageBox.confirm(
      `确定删除 AI 通道「${row.name}」（${row.model}）吗？删除后不能恢复。已有调用记录的通道禁止删除、只能停用。`,
      "删除 AI 通道",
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
    await adminExtraApi.removeAiModel(row.id);
    ElMessage.success("已删除");
    await loadModels();
  } catch (caught) {
    ElMessage.error(`删除失败：${errorText(caught)}。已有调用记录的通道只能停用，请用启用开关停用。`);
  }
}

// ---------------------------------------------------------------- 新增 / 编辑
const dialogOpen = ref(false);
const editing = ref<AiModel | null>(null);
const saving = ref(false);
const form = reactive({
  name: "",
  provider: "",
  model: "",
  capability: "vision",
  base_url: "",
  api_key: "",
  priority: 0,
  is_primary: false,
  enabled: true,
});

function openCreate() {
  editing.value = null;
  Object.assign(form, {
    name: "",
    provider: "",
    model: "",
    capability: "vision",
    base_url: "",
    api_key: "",
    priority: 0,
    is_primary: models.value.length === 0,
    enabled: true,
  });
  dialogOpen.value = true;
}

function openEdit(row: AiModel) {
  editing.value = row;
  Object.assign(form, {
    name: row.name,
    provider: row.provider,
    model: row.model,
    capability: row.capability,
    base_url: row.base_url,
    api_key: "", // 密钥只写不读，编辑时留空表示不改
    priority: row.priority,
    is_primary: row.is_primary,
    enabled: row.enabled,
  });
  dialogOpen.value = true;
}

async function saveModel() {
  if (!form.name.trim() || !form.provider.trim() || !form.model.trim()) {
    return ElMessage.error("名称、服务商和模型都要填");
  }
  if (!CAPABILITIES.includes(form.capability)) {
    return ElMessage.error("能力只能选 vision（看图识别）或 text（文本），请重新选择");
  }
  const baseUrl = form.base_url.trim();
  if (!baseUrl) return ElMessage.error("接口地址不能为空，请填写以 http:// 或 https:// 开头的地址");
  if (!/^https?:\/\//.test(baseUrl)) {
    return ElMessage.error("接口地址要以 http:// 或 https:// 开头");
  }
  if (!editing.value && !form.api_key.trim()) {
    return ElMessage.error("新增通道要填 API 密钥");
  }
  const fields = {
    name: form.name.trim(),
    provider: form.provider.trim(),
    model: form.model.trim(),
    capability: form.capability,
    base_url: form.base_url.trim(),
    priority: form.priority,
    is_primary: form.is_primary,
    enabled: form.enabled,
  };
  saving.value = true;
  try {
    if (editing.value) {
      // 编辑时密钥留空表示不改，不传 api_key
      const body: AiModelUpdate = { ...fields };
      if (form.api_key.trim()) body.api_key = form.api_key.trim();
      await adminExtraApi.updateAiModel(editing.value.id, body);
    } else {
      const body: AiModelCreate = { ...fields, api_key: form.api_key.trim() };
      await adminExtraApi.createAiModel(body);
    }
    ElMessage.success(editing.value ? "通道已保存" : "通道已新增");
    dialogOpen.value = false;
    await loadModels();
  } catch (caught) {
    ElMessage.error(errorText(caught));
  } finally {
    saving.value = false;
  }
}

// ---------------------------------------------------------------- 用量统计
const usageFilters = reactive({
  dates: null as [string, string] | null,
  userId: undefined as number | undefined,
  modelConfigId: undefined as number | undefined,
  ok: "",
  page: 1,
  pageSize: 20,
});
const usageRows = ref<AiUsageItem[]>([]);
const usageTotal = ref(0);
const usageLoading = ref(false);
const usageFailure = ref("");
const usageSummary = ref({
  total_calls: 0,
  total_input_tokens: 0,
  total_output_tokens: 0,
  avg_latency_ms: null as number | null,
  failed_calls: 0,
});

async function loadUsage() {
  usageLoading.value = true;
  usageFailure.value = "";
  try {
    const userId = usageFilters.userId;
    const result = await adminExtraApi.aiUsage({
      date_from: usageFilters.dates?.[0],
      date_to: usageFilters.dates?.[1],
      user_id: Number.isInteger(userId) ? userId : undefined,
      model_config_id: usageFilters.modelConfigId,
      ok: usageFilters.ok === "" ? undefined : usageFilters.ok === "true",
      page: usageFilters.page,
      page_size: usageFilters.pageSize,
    });
    usageRows.value = result.items;
    usageTotal.value = result.total;
    usageSummary.value = result.summary;
  } catch (caught) {
    usageFailure.value = errorText(caught);
  } finally {
    usageLoading.value = false;
  }
}

function searchUsage() {
  usageFilters.page = 1;
  void loadUsage();
}

const summaryCards = computed(() => [
  { title: "调用次数", value: usageSummary.value.total_calls },
  { title: "输入令牌", value: usageSummary.value.total_input_tokens },
  { title: "输出令牌", value: usageSummary.value.total_output_tokens },
  {
    title: "平均耗时",
    value:
      usageSummary.value.avg_latency_ms === null
        ? "—"
        : `${Math.round(usageSummary.value.avg_latency_ms)} ms`,
  },
  { title: "失败次数", value: usageSummary.value.failed_calls },
]);

onMounted(() => {
  void loadModels();
  void loadUsage();
});
</script>

<template>
  <div>
    <section class="panel block">
      <div class="section-head">
        <div>
          <h2>模型通道</h2>
          <p class="muted">
            发票识别走主通道。第一版不做多模型失败自动切换；已有调用记录的通道禁止删除、只能停用。密钥只显示末四位，编辑时留空表示不改。
          </p>
        </div>
        <div class="head-actions">
          <el-button :icon="Refresh" title="刷新" @click="loadModels" />
          <el-button type="primary" :icon="Plus" @click="openCreate">新增通道</el-button>
        </div>
      </div>

      <el-table v-loading="loading" :data="models" row-key="id">
        <el-table-column label="名称" min-width="150">
          <template #default="{ row }">
            {{ row.name }}
            <el-tag v-if="row.is_primary" type="success" size="small" effect="light" class="primary-tag">
              主通道</el-tag
            >
          </template>
        </el-table-column>
        <el-table-column label="服务商" width="120">
          <template #default="{ row }">{{ row.provider }}</template>
        </el-table-column>
        <el-table-column label="模型" min-width="160">
          <template #default="{ row }"
            ><span class="numeric">{{ row.model }}</span></template
          >
        </el-table-column>
        <el-table-column label="能力" width="100">
          <template #default="{ row }">{{ row.capability }}</template>
        </el-table-column>
        <el-table-column label="地址" min-width="200">
          <template #default="{ row }">
            <span class="ellipsis" :title="row.base_url">{{ row.base_url || "—" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="密钥" width="110">
          <template #default="{ row }">
            <span class="numeric">{{ row.api_key_last4 ? `****${row.api_key_last4}` : "未设置" }}</span>
          </template>
        </el-table-column>
        <el-table-column label="优先级" width="80" align="center">
          <template #default="{ row }">{{ row.priority }}</template>
        </el-table-column>
        <el-table-column label="启用" width="80" align="center">
          <template #default="{ row }">
            <el-switch
              :model-value="row.enabled"
              @change="(value: boolean | string | number) => toggleEnabled(modelOf(row), value === true)"
            />
          </template>
        </el-table-column>
        <el-table-column label="最近测试" width="170">
          <template #default="{ row }">
            <template v-if="testResults[row.id]">
              <el-tag :type="testResults[row.id]?.ok ? 'success' : 'danger'" size="small" effect="light">
                {{ testResults[row.id]?.ok ? `正常 ${testResults[row.id]?.latency_ms ?? "—"} ms` : "失败" }}
              </el-tag>
              <div v-if="!testResults[row.id]?.ok" class="test-error">{{ testResults[row.id]?.error }}</div>
            </template>
            <span v-else class="muted">未测试</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="260" fixed="right">
          <template #default="{ row }">
            <el-button
              link
              type="primary"
              size="small"
              :loading="testingId === row.id"
              @click="testModel(modelOf(row))"
            >
              连通测试
            </el-button>
            <el-button
              v-if="!row.is_primary"
              link
              type="primary"
              size="small"
              @click="setPrimary(modelOf(row))"
            >
              设为主通道
            </el-button>
            <el-button link type="primary" size="small" @click="openEdit(modelOf(row))">编辑</el-button>
            <el-button link type="danger" size="small" @click="removeModel(modelOf(row))">删除</el-button>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">
            <template v-if="failure">
              <p>通道列表没能加载出来：{{ failure }}</p>
              <el-button type="primary" plain @click="loadModels">重试</el-button>
            </template>
            <template v-else>
              <p>还没有 AI 通道。新增一个通道后，读不出票面的发票才能用 AI 识别。</p>
              <el-button type="primary" plain @click="openCreate">新增通道</el-button>
            </template>
          </div>
        </template>
      </el-table>
    </section>

    <section class="panel">
      <h2>用量统计</h2>
      <div class="toolbar">
        <el-date-picker
          v-model="usageFilters.dates"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="到"
          start-placeholder="日期从"
          end-placeholder="到"
          unlink-panels
          style="width: 250px"
          @change="searchUsage"
        />
        <el-select
          v-model="usageFilters.modelConfigId"
          placeholder="通道"
          clearable
          style="width: 180px"
          @change="searchUsage"
        >
          <el-option v-for="model in models" :key="model.id" :label="model.name" :value="model.id" />
        </el-select>
        <UserFilterSelect v-model="usageFilters.userId" placeholder="用户" @change="searchUsage" />
        <el-select
          v-model="usageFilters.ok"
          placeholder="结果"
          clearable
          style="width: 110px"
          @change="searchUsage"
        >
          <el-option label="成功" value="true" />
          <el-option label="失败" value="false" />
        </el-select>
        <el-button type="primary" plain :icon="Search" @click="searchUsage">查询</el-button>
      </div>

      <div class="summary-cards">
        <div v-for="card in summaryCards" :key="card.title" class="summary-card">
          <div class="summary-value numeric">{{ card.value }}</div>
          <div class="muted">{{ card.title }}</div>
        </div>
      </div>

      <el-table v-loading="usageLoading" :data="usageRows" size="small">
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="用户" width="110">
          <template #default="{ row }">{{ row.user_name || row.user_id }}</template>
        </el-table-column>
        <el-table-column label="模型" min-width="150">
          <template #default="{ row }">{{ row.model_name || "—" }}</template>
        </el-table-column>
        <el-table-column label="用途" width="120">
          <template #default="{ row }">{{ row.purpose }}</template>
        </el-table-column>
        <el-table-column label="发票编号" width="100">
          <template #default="{ row }">{{ row.invoice_id ?? "—" }}</template>
        </el-table-column>
        <el-table-column label="输入令牌" width="100" align="right">
          <template #default="{ row }"
            ><span class="numeric">{{ row.input_tokens }}</span></template
          >
        </el-table-column>
        <el-table-column label="输出令牌" width="100" align="right">
          <template #default="{ row }"
            ><span class="numeric">{{ row.output_tokens }}</span></template
          >
        </el-table-column>
        <el-table-column label="耗时" width="100" align="right">
          <template #default="{ row }">
            <span class="numeric">{{ row.latency_ms === null ? "—" : `${row.latency_ms} ms` }}</span>
          </template>
        </el-table-column>
        <el-table-column label="结果" min-width="160">
          <template #default="{ row }">
            <el-tag :type="row.ok ? 'success' : 'danger'" size="small" effect="light">
              {{ row.ok ? "成功" : "失败" }}
            </el-tag>
            <span v-if="!row.ok && row.error" class="test-error">{{ row.error }}</span>
          </template>
        </el-table-column>
        <template #empty>
          <div class="empty">
            <template v-if="usageFailure">
              <p>用量没能加载出来：{{ usageFailure }}</p>
              <el-button type="primary" plain @click="loadUsage">重试</el-button>
            </template>
            <p v-else>这个范围内还没有 AI 调用记录。</p>
          </div>
        </template>
      </el-table>
      <div class="pager">
        <el-pagination
          v-model:current-page="usageFilters.page"
          v-model:page-size="usageFilters.pageSize"
          :total="usageTotal"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @current-change="loadUsage"
          @size-change="searchUsage"
        />
      </div>
    </section>

    <el-dialog v-model="dialogOpen" :title="editing ? '编辑 AI 通道' : '新增 AI 通道'" width="560px">
      <el-form label-width="110px" @submit.prevent>
        <el-form-item label="名称" required>
          <el-input v-model="form.name" maxlength="64" placeholder="如：主力识别通道" />
        </el-form-item>
        <el-form-item label="服务商" required>
          <el-input v-model="form.provider" maxlength="32" placeholder="如：openai / qwen / 自建网关" />
        </el-form-item>
        <el-form-item label="模型" required>
          <el-input v-model="form.model" maxlength="64" placeholder="模型名" />
        </el-form-item>
        <el-form-item label="能力">
          <el-select v-model="form.capability" style="width: 200px">
            <el-option v-for="item in CAPABILITIES" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item label="接口地址" required>
          <el-input v-model="form.base_url" maxlength="255" placeholder="https://…" />
        </el-form-item>
        <el-form-item label="API 密钥" :required="!editing">
          <el-input
            v-model="form.api_key"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="editing ? '留空表示不改密钥' : '填入密钥，只保存不回显'"
          />
        </el-form-item>
        <el-form-item label="优先级">
          <el-input-number v-model="form.priority" :min="0" :max="999" controls-position="right" />
          <span class="muted small">数字越小越优先（第一版不做失败自动切换，仅作排序参考）</span>
        </el-form-item>
        <el-form-item label="主通道">
          <el-switch v-model="form.is_primary" />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveModel">保存</el-button>
      </template>
    </el-dialog>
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
  margin: 0 0 10px;
  font-size: 16px;
}

.section-head p {
  margin: 0 0 12px;
  line-height: 1.6;
}

.head-actions {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}

.primary-tag {
  margin-left: 8px;
}

.test-error {
  margin-left: 8px;
  color: #c45656;
  font-size: 12px;
  word-break: break-all;
}

.empty {
  padding: 32px 20px;
  line-height: 1.7;
}

.summary-cards {
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 16px;
  margin: 14px 0;
}

.summary-card {
  padding: 12px 16px;
  background: #f5f7fa;
  border-radius: 6px;
}

.summary-value {
  font-size: 24px;
  font-weight: 600;
  line-height: 1.25;
}

.pager {
  display: flex;
  justify-content: flex-end;
  margin-top: 14px;
}

.small {
  margin-left: 10px;
  font-size: 12px;
}
</style>
