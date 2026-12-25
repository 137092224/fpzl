<script setup lang="ts">
// 复核（docs/06-页面清单.md 2.3）：左边是票面预览，右边是可以改的字段。
// 点“确认无误”后服务端重新做全部校验，还有问题就留在这里并说明是哪一项。财务可以在这里放行抬头异常的票。
import { Delete, Plus } from "@element-plus/icons-vue";
import { ElMessage, type FormInstance, type FormRules } from "element-plus";
import { computed, reactive, ref, watch } from "vue";

import { ApiError, invoiceApi } from "@/api";
import type { InvoiceDetail } from "@/api";
import { useAuthStore } from "@/stores/auth";
import { formatCents, centsToYuan, yuanToCents } from "@/utils/money";
import {
  invoiceNumberError,
  isNonVatType,
  sellerTaxNoError,
  sellerTaxNoForSubmit,
} from "@/utils/invoiceReview";
import { BUYER_KIND, CATEGORIES, PARSE_METHOD, statusLabel } from "@/utils/labels";

const visible = defineModel<boolean>({ default: false });
const props = defineProps<{ invoiceId: number | null }>();
const emit = defineEmits<{ done: [] }>();

const auth = useAuthStore();

// 明细行的一行。金额在表单里用“元”的字符串，提交时换算成分
interface ItemRow {
  name: string;
  tax_category: string;
  tax_rate: string;
  amount: string;
  tax: string;
}

const invoice = ref<InvoiceDetail | null>(null);
const loading = ref(false);
const saving = ref(false);
const serverProblems = ref<string[]>([]);
const formRef = ref<FormInstance>();

const form = reactive({
  invoice_type: "",
  invoice_number: "",
  invoice_code: "",
  seller_name: "",
  seller_tax_no: "",
  buyer_name: "",
  buyer_tax_no: "",
  issue_date: "",
  amount: "",
  tax: "",
  total: "",
  total_in_words: "",
  category: "",
  items: [] as ItemRow[],
});

const INVOICE_TYPES = [
  "数电票普票",
  "数电票专票",
  "增值税电子普通发票",
  "增值税专用发票",
  "增值税普通发票",
  "火车票",
  "行程单",
  "定额票",
  "其他",
];

const isLegacy = computed(() => /^\d{8}$/.test(form.invoice_number.trim()));
const title = computed(() => {
  if (!invoice.value) return "复核";
  return `发票 #${invoice.value.id} · ${statusLabel(invoice.value.status).label}`;
});
const editable = computed(() => invoice.value?.status === "pending_review");
// 被红字发票红冲的票也是 held，但绝不能按抬头异常放行（口径 C6）
const isRedFlushed = computed(
  () => invoice.value?.status === "held" && Boolean(invoice.value?.red_flushed_at),
);
const canRelease = computed(
  () => invoice.value?.status === "held" && !isRedFlushed.value && auth.hasRole("finance"),
);
// 导入时记下的、要复核的原因
const reviewReasons = computed(() => {
  const extra = invoice.value?.extra ?? {};
  const problems = Array.isArray(extra["review_problems"]) ? (extra["review_problems"] as string[]) : [];
  if (problems.length) return problems;
  if (extra["needs_manual_entry"])
    return ["文件里读不出票面（照片、扫描件，或者不认识的版式）。请对照左边的原件把字段填上。"];
  return [];
});
const amountPlusTax = computed(() => {
  const amount = yuanToCents(form.amount);
  const tax = yuanToCents(form.tax);
  return amount !== null && tax !== null ? centsToYuan(amount + tax) : "";
});

const amountRule = (label: string, allowNegative = false) => ({
  validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
    const cents = yuanToCents(value ?? "");
    if (cents === null) callback(new Error(`${label}要写成金额，最多两位小数，比如 27.31`));
    else if (!allowNegative && cents < 0) callback(new Error(`${label}不能是负数`));
    else callback();
  },
  trigger: "blur",
});

const rules: FormRules<typeof form> = {
  invoice_type: [{ required: true, message: "请选择票种", trigger: "change" }],
  invoice_number: [
    {
      // 非增值税票（火车票 / 行程单 / 定额票）只查非空；增值税类查 8 位或 20 位纯数字
      validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
        const error = invoiceNumberError(form.invoice_type, value ?? "");
        if (error) callback(new Error(error));
        else callback();
      },
      trigger: "blur",
    },
  ],
  invoice_code: [
    {
      validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
        if (isLegacy.value && !/^\d{10,12}$/.test(value.trim()))
          callback(new Error("旧式发票要填 10 位或 12 位的发票代码"));
        else callback();
      },
      trigger: "blur",
    },
  ],
  seller_name: [{ required: true, message: "请输入销售方名称", trigger: "blur" }],
  seller_tax_no: [
    {
      // 非增值税票没有销售方税号，不必填；增值税类必填
      validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
        const error = sellerTaxNoError(form.invoice_type, value ?? "");
        if (error) callback(new Error(error));
        else callback();
      },
      trigger: "blur",
    },
  ],
  issue_date: [{ required: true, message: "请选择开票日期", trigger: "change" }],
  amount: [amountRule("合计金额"), { required: true, message: "请输入合计金额", trigger: "blur" }],
  tax: [amountRule("合计税额"), { required: true, message: "请输入合计税额", trigger: "blur" }],
  total: [
    { required: true, message: "请输入价税合计", trigger: "blur" },
    {
      validator: (_rule: unknown, value: string, callback: (error?: Error) => void) => {
        const total = yuanToCents(value ?? "");
        const sum = yuanToCents(amountPlusTax.value);
        if (total === null || sum === null) callback();
        else if (total !== sum) callback(new Error("金额加税额不等于价税合计"));
        else callback();
      },
      trigger: "blur",
    },
  ],
};

function rowOf(item: {
  name: string;
  tax_category?: string | null;
  tax_rate?: string | null;
  amount_cents: number;
  tax_cents: number;
}): ItemRow {
  return {
    name: item.name,
    tax_category: item.tax_category ?? "",
    tax_rate: item.tax_rate ?? "",
    amount: centsToYuan(item.amount_cents),
    tax: centsToYuan(item.tax_cents),
  };
}

async function load() {
  if (!props.invoiceId) return;
  loading.value = true;
  serverProblems.value = [];
  try {
    const detail = await invoiceApi.detail(props.invoiceId);
    invoice.value = detail;
    form.invoice_type = detail.invoice_type ?? "";
    form.invoice_number = detail.invoice_number ?? "";
    form.invoice_code = detail.invoice_code ?? "";
    form.seller_name = detail.seller_name ?? "";
    form.seller_tax_no = detail.seller_tax_no ?? "";
    form.buyer_name = detail.buyer_name ?? "";
    form.buyer_tax_no = detail.buyer_tax_no ?? "";
    form.issue_date = detail.issue_date ?? "";
    form.amount = centsToYuan(detail.amount_cents);
    form.tax = centsToYuan(detail.tax_cents);
    form.total = centsToYuan(detail.total_cents);
    form.total_in_words = detail.total_in_words ?? "";
    form.category = detail.category ?? "";
    form.items = detail.items.map(rowOf);
  } catch (caught) {
    ElMessage.error(caught instanceof Error ? caught.message : String(caught));
    visible.value = false;
  } finally {
    loading.value = false;
  }
}

watch(
  () => [props.invoiceId, visible.value],
  ([, open]) => {
    if (open) load();
  },
);

function addItem() {
  form.items.push({ name: "", tax_category: "", tax_rate: "", amount: "", tax: "" });
}

/** 照片、扫描件常常只有合计没有明细。把合计金额和税额当成一行明细，项目名称由人填 */
function fillTotalsAsOneItem() {
  form.items = [{ name: "", tax_category: "", tax_rate: "", amount: form.amount, tax: form.tax }];
}

const itemSum = computed(() => {
  let amount = 0;
  let tax = 0;
  let valid = true;
  for (const row of form.items) {
    const a = yuanToCents(row.amount);
    const t = yuanToCents(row.tax);
    if (a === null || t === null) valid = false;
    else {
      amount += a;
      tax += t;
    }
  }
  return {
    valid,
    amount,
    tax,
    differs: valid && (amount !== yuanToCents(form.amount) || tax !== yuanToCents(form.tax)),
  };
});

async function submit() {
  if (!invoice.value) return;
  if (!(await formRef.value?.validate().catch(() => false))) return;
  if (!form.items.length) {
    serverProblems.value = ["至少要有一行明细。票面没有明细的话，点“把合计当成一行明细”。"];
    return;
  }
  if (itemSum.value.differs) {
    serverProblems.value = [
      `明细行的金额合计（${formatCents(itemSum.value.amount)}）和税额合计（${formatCents(itemSum.value.tax)}）要和票面的合计金额、合计税额对得上`,
    ];
    return;
  }
  const fields = {
    invoice_type: form.invoice_type,
    invoice_number: form.invoice_number.trim(),
    invoice_code: form.invoice_code.trim() || null,
    seller_name: form.seller_name.trim(),
    seller_tax_no: sellerTaxNoForSubmit(form.invoice_type, form.seller_tax_no),
    buyer_name: form.buyer_name.trim() || null,
    buyer_tax_no: form.buyer_tax_no.trim() || null,
    issue_date: form.issue_date,
    amount_cents: yuanToCents(form.amount) ?? 0,
    tax_cents: yuanToCents(form.tax) ?? 0,
    total_cents: yuanToCents(form.total) ?? 0,
    total_in_words: form.total_in_words.trim() || null,
    items: form.items.map((row) => ({
      name: row.name.trim(),
      tax_category: row.tax_category.trim() || null,
      tax_rate: row.tax_rate.trim() || null,
      amount_cents: yuanToCents(row.amount) ?? 0,
      tax_cents: yuanToCents(row.tax) ?? 0,
    })),
  };
  saving.value = true;
  serverProblems.value = [];
  try {
    const result = await invoiceApi.review(invoice.value.id, {
      fields,
      category: form.category || undefined,
    });
    ElMessage.success(
      result.status === "available"
        ? "校验通过，这张票现在可以用了"
        : `已保存。抬头类型是“${BUYER_KIND[result.buyer_kind] ?? result.buyer_kind}”，暂停使用，等财务放行`,
    );
    emit("done");
    visible.value = false;
  } catch (caught) {
    if (caught instanceof ApiError) {
      serverProblems.value = caught.problems.length ? caught.problems : [caught.message];
    } else {
      serverProblems.value = [caught instanceof Error ? caught.message : String(caught)];
    }
  } finally {
    saving.value = false;
  }
}

async function release(kind: "company" | "self") {
  if (!invoice.value) return;
  saving.value = true;
  try {
    await invoiceApi.update(invoice.value.id, { buyer_kind: kind });
    ElMessage.success(`已放行为${kind === "company" ? "公司抬头" : "本人抬头"}，这张票现在可以用了`);
    emit("done");
    visible.value = false;
  } catch (caught) {
    ElMessage.error(caught instanceof Error ? caught.message : String(caught));
  } finally {
    saving.value = false;
  }
}
</script>

<template>
  <el-drawer
    v-model="visible"
    :title="title"
    size="86%"
    :destroy-on-close="true"
    :close-on-click-modal="false"
  >
    <div v-loading="loading" class="review">
      <div class="review-preview">
        <InvoiceFileViewer v-if="invoice" :invoice="invoice" height="100%" />
      </div>

      <div class="review-form">
        <el-alert
          v-if="reviewReasons.length && invoice?.status === 'pending_review'"
          type="warning"
          show-icon
          :closable="false"
          class="review-block"
        >
          <template #title>这张票需要复核，原因：</template>
          <ul class="reason-list">
            <li v-for="(reason, index) in reviewReasons" :key="index">{{ reason }}</li>
          </ul>
        </el-alert>

        <el-alert
          v-if="isRedFlushed"
          type="error"
          show-icon
          :closable="false"
          class="review-block"
          title="该发票已被红字发票红冲，禁止报销"
        />
        <el-alert
          v-else-if="invoice?.status === 'held'"
          type="error"
          show-icon
          :closable="false"
          class="review-block"
          title="这张票的抬头既不是公司，也不是上传人本人，所以暂停使用，等财务确认。"
        />

        <el-alert v-if="serverProblems.length" type="error" show-icon :closable="false" class="review-block">
          <template #title>还有问题没解决：</template>
          <ul class="reason-list">
            <li v-for="(problem, index) in serverProblems" :key="index">{{ problem }}</li>
          </ul>
        </el-alert>

        <el-descriptions v-if="invoice" :column="3" size="small" border class="review-block">
          <el-descriptions-item label="上传人">{{ invoice.user_name || "—" }}</el-descriptions-item>
          <el-descriptions-item label="识别方式">{{
            PARSE_METHOD[invoice.parse_method] ?? invoice.parse_method
          }}</el-descriptions-item>
          <el-descriptions-item label="抬头类型">{{
            BUYER_KIND[invoice.buyer_kind] ?? invoice.buyer_kind
          }}</el-descriptions-item>
          <el-descriptions-item v-if="invoice.reviewer_name" label="复核人">{{
            invoice.reviewer_name
          }}</el-descriptions-item>
        </el-descriptions>

        <el-form
          ref="formRef"
          :model="form"
          :rules="rules"
          label-position="top"
          :disabled="!editable || saving"
          class="review-fields"
        >
          <el-row :gutter="16">
            <el-col :span="8">
              <el-form-item label="票种" prop="invoice_type">
                <el-select
                  v-model="form.invoice_type"
                  filterable
                  allow-create
                  default-first-option
                  style="width: 100%"
                  @change="formRef?.clearValidate(['invoice_number', 'seller_tax_no'])"
                >
                  <el-option v-for="type in INVOICE_TYPES" :key="type" :label="type" :value="type" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="10">
              <el-form-item label="发票号码" prop="invoice_number">
                <el-input
                  v-model="form.invoice_number"
                  maxlength="32"
                  placeholder="数电票 20 位，旧式发票 8 位"
                />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item label="发票代码" prop="invoice_code">
                <el-input
                  v-model="form.invoice_code"
                  maxlength="12"
                  :placeholder="isLegacy ? '旧式发票必填' : '数电票不用填'"
                />
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="14">
              <el-form-item label="销售方" prop="seller_name">
                <el-input v-model="form.seller_name" maxlength="128" />
              </el-form-item>
            </el-col>
            <el-col :span="10">
              <el-form-item
                label="销售方税号"
                prop="seller_tax_no"
                :required="!isNonVatType(form.invoice_type)"
              >
                <el-input v-model="form.seller_tax_no" maxlength="20" />
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="14">
              <el-form-item label="购买方" prop="buyer_name">
                <el-input v-model="form.buyer_name" maxlength="128" placeholder="发票开给谁" />
              </el-form-item>
            </el-col>
            <el-col :span="10">
              <el-form-item label="购买方税号" prop="buyer_tax_no">
                <el-input v-model="form.buyer_tax_no" maxlength="20" placeholder="个人抬头可以不填" />
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="10">
              <el-form-item label="开票日期" prop="issue_date">
                <el-date-picker
                  v-model="form.issue_date"
                  type="date"
                  value-format="YYYY-MM-DD"
                  placeholder="选日期"
                  :clearable="false"
                  :disabled-date="(date: Date) => date.getTime() > Date.now()"
                  style="width: 100%"
                />
              </el-form-item>
            </el-col>
            <el-col :span="14">
              <el-form-item label="分类">
                <el-select
                  v-model="form.category"
                  clearable
                  placeholder="不选就按规则自动分类"
                  style="width: 100%"
                >
                  <el-option
                    v-for="category in CATEGORIES"
                    :key="category"
                    :label="category"
                    :value="category"
                  />
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>
          <el-row :gutter="12">
            <el-col :span="7">
              <el-form-item label="合计金额" prop="amount">
                <el-input v-model="form.amount" inputmode="decimal" placeholder="不含税，元"
                  ><template #append>元</template></el-input
                >
              </el-form-item>
            </el-col>
            <el-col :span="7">
              <el-form-item label="合计税额" prop="tax">
                <el-input v-model="form.tax" inputmode="decimal" placeholder="税额，元"
                  ><template #append>元</template></el-input
                >
              </el-form-item>
            </el-col>
            <el-col :span="10">
              <el-form-item label="价税合计" prop="total">
                <el-input v-model="form.total" inputmode="decimal" placeholder="价税合计，元">
                  <template #append>
                    <el-tooltip :disabled="!amountPlusTax" content="按合计金额加合计税额填入" placement="top">
                      <el-button :disabled="!amountPlusTax" @click="form.total = amountPlusTax"
                        >= 合计</el-button
                      >
                    </el-tooltip>
                  </template>
                </el-input>
              </el-form-item>
            </el-col>
          </el-row>
          <el-form-item label="大写金额" prop="total_in_words">
            <el-input
              v-model="form.total_in_words"
              maxlength="64"
              placeholder="票面上印的大写金额，比如：贰拾柒圆叁角壹分。不填就不核对"
            />
          </el-form-item>

          <el-form-item label="明细行">
            <div class="items">
              <el-table :data="form.items" size="small" empty-text="还没有明细行">
                <el-table-column label="项目名称" min-width="150">
                  <template #default="{ row }">
                    <el-input v-model="row.name" maxlength="128" placeholder="项目名称" />
                  </template>
                </el-table-column>
                <el-table-column label="税收分类" width="110">
                  <template #default="{ row }">
                    <el-input v-model="row.tax_category" maxlength="64" />
                  </template>
                </el-table-column>
                <el-table-column label="税率" width="76">
                  <template #default="{ row }">
                    <el-input v-model="row.tax_rate" maxlength="16" placeholder="如 6%" />
                  </template>
                </el-table-column>
                <el-table-column label="金额（元）" width="110">
                  <template #default="{ row }">
                    <el-input v-model="row.amount" inputmode="decimal" />
                  </template>
                </el-table-column>
                <el-table-column label="税额（元）" width="110">
                  <template #default="{ row }">
                    <el-input v-model="row.tax" inputmode="decimal" />
                  </template>
                </el-table-column>
                <el-table-column width="44" align="center">
                  <template #default="{ $index }">
                    <el-button
                      link
                      type="danger"
                      :icon="Delete"
                      :disabled="!editable || saving"
                      @click="form.items.splice($index, 1)"
                    />
                  </template>
                </el-table-column>
              </el-table>
              <div class="items-tools">
                <el-button :icon="Plus" :disabled="!editable || saving" @click="addItem">加一行</el-button>
                <el-button
                  :disabled="!editable || saving || !form.amount.trim() || !form.tax.trim()"
                  @click="fillTotalsAsOneItem"
                >
                  把合计当成一行明细
                </el-button>
                <span v-if="form.items.length && itemSum.differs" class="items-warn">
                  明细合计 {{ formatCents(itemSum.amount) }} +
                  {{ formatCents(itemSum.tax) }} 税，和票面的合计对不上
                </span>
              </div>
            </div>
          </el-form-item>
        </el-form>

        <p class="muted review-hint">
          点“确认无误”后，服务端会按票面规则重新校验一遍（金额勾稽、税号校验位、票号位数、开票日期）。还有问题会留在这里，并说明是哪一项。
        </p>
      </div>
    </div>

    <template #footer>
      <div class="review-footer">
        <template v-if="canRelease">
          <span class="review-footer-hint">核对无误后，把这张票放行为：</span>
          <el-button :loading="saving" @click="release('company')">公司抬头</el-button>
          <el-button type="primary" :loading="saving" @click="release('self')">本人抬头</el-button>
        </template>
        <el-button
          v-else-if="editable"
          type="primary"
          :loading="saving"
          data-testid="review-submit"
          @click="submit"
          >确认无误</el-button
        >
        <el-button @click="visible = false">{{ editable || canRelease ? "取消" : "关闭" }}</el-button>
      </div>
    </template>
  </el-drawer>
</template>

<style scoped>
.review {
  display: flex;
  gap: 20px;
  height: 100%;
  min-height: 480px;
}

.review-preview {
  flex: 0 0 42%;
  min-width: 0;
}

.review-form {
  flex: 1;
  min-width: 0;
  overflow: auto;
  padding-right: 4px;
}

.review-block {
  margin-bottom: 14px;
}

.reason-list {
  margin: 6px 0 0;
  padding-left: 18px;
  line-height: 1.7;
}

.review-fields {
  margin-top: 4px;
}

.items {
  width: 100%;
}

.items-tools {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
  margin-top: 8px;
}

.items-warn {
  color: #e6a23c;
  font-size: 13px;
}

.review-hint {
  margin: 6px 0 0;
  font-size: 12px;
  line-height: 1.6;
}

.review-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
}

.review-footer-hint {
  margin-right: 6px;
  color: #606266;
}
</style>
