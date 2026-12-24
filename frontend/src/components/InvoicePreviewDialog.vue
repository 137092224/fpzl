<script setup lang="ts">
// 发票预览：左边原件，右边票面字段（只读）。点列表里的“预览”打开
import { computed, ref, watch } from "vue";

import { invoiceApi } from "@/api";
import type { InvoiceDetail } from "@/api";
import { formatBytes, formatDateTime } from "@/utils/format";
import { formatCents } from "@/utils/money";
import { BUYER_KIND, CATEGORY_SOURCE, PARSE_METHOD } from "@/utils/labels";

const visible = defineModel<boolean>({ default: false });
const props = defineProps<{ invoiceId: number | null }>();

const invoice = ref<InvoiceDetail | null>(null);
const loading = ref(false);
const failure = ref("");

const rows = computed(() => {
  const value = invoice.value;
  if (!value) return [];
  const text = (v: string | null | undefined) => v || "—";
  return [
    ["票种", text(value.invoice_type)],
    ["发票号码", text(value.invoice_number)],
    ["发票代码", value.invoice_code ? text(value.invoice_code) : "—"],
    ["开票日期", text(value.issue_date)],
    ["销售方", text(value.seller_name)],
    ["销售方税号", text(value.seller_tax_no)],
    ["购买方", text(value.buyer_name)],
    ["购买方税号", text(value.buyer_tax_no)],
    ["合计金额", formatCents(value.amount_cents)],
    ["合计税额", formatCents(value.tax_cents)],
    ["价税合计", formatCents(value.total_cents)],
    ["大写金额", text(value.total_in_words)],
    ["抬头类型", BUYER_KIND[value.buyer_kind] ?? value.buyer_kind],
    [
      "分类",
      value.category ? `${value.category}（${CATEGORY_SOURCE[value.category_source ?? ""] ?? "默认"}）` : "—",
    ],
    ["识别方式", PARSE_METHOD[value.parse_method] ?? value.parse_method],
    ["上传人", text(value.user_name)],
    ["上传时间", formatDateTime(value.created_at)],
    [
      "原件",
      value.files
        .map((file) => `${file.kind.toUpperCase()} ${formatBytes(file.file_size_bytes)}`)
        .join("、") || "—",
    ],
    ["备注", text(value.remark)],
  ];
});

async function load() {
  if (!props.invoiceId) return;
  loading.value = true;
  failure.value = "";
  try {
    invoice.value = await invoiceApi.detail(props.invoiceId);
  } catch (caught) {
    failure.value = caught instanceof Error ? caught.message : String(caught);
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
</script>

<template>
  <el-dialog v-model="visible" title="发票详情" width="76%" top="4vh" :destroy-on-close="true">
    <div v-loading="loading" class="preview">
      <div class="preview-file">
        <InvoiceFileViewer v-if="invoice" :invoice="invoice" height="640px" />
      </div>
      <div class="preview-fields">
        <el-alert v-if="failure" :title="failure" type="error" show-icon :closable="false" />
        <el-descriptions v-else :column="1" border size="small">
          <el-descriptions-item
            v-for="[label, value] in rows"
            :key="label"
            :label="label"
            label-width="110px"
          >
            <span class="preview-value">{{ value }}</span>
          </el-descriptions-item>
        </el-descriptions>
      </div>
    </div>
  </el-dialog>
</template>

<style scoped>
.preview {
  display: flex;
  gap: 20px;
  min-height: 320px;
}

.preview-file {
  flex: 0 0 55%;
  min-width: 0;
}

.preview-fields {
  flex: 1;
  min-width: 0;
  max-height: 640px;
  overflow: auto;
}

.preview-value {
  word-break: break-all;
}
</style>
