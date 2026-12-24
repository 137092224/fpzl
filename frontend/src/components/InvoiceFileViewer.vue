<script setup lang="ts">
// 发票原件的查看器：PDF 用浏览器自带的查看器显示，图片直接显示，XML 显示文本；OFD 浏览器显示不了，只能下载。
// 原件接口要带令牌，所以先用 fetch 取下来，再转成临时地址给页面显示
import { Download, Loading } from "@element-plus/icons-vue";
import { computed, onBeforeUnmount, ref, watch } from "vue";

import { invoiceApi } from "@/api";
import type { FileKind, InvoiceDetail } from "@/api";

const props = withDefaults(defineProps<{ invoice: InvoiceDetail; height?: string }>(), { height: "520px" });

const state = ref<"loading" | "ready" | "error" | "unsupported">("loading");
const message = ref("");
const objectUrl = ref("");
const xmlText = ref("");

// 显示哪种文件：优先 PDF，其次图片、XML；OFD 显示不了
const kind = computed<FileKind | null>(() => {
  const kinds = props.invoice.files.map((file) => file.kind);
  return (
    (["pdf", "image", "xml", "ofd"].find((candidate) => kinds.includes(candidate)) as FileKind | undefined) ??
    null
  );
});
const unsupported = computed(() => kind.value === null || kind.value === "ofd");

let createdUrl = "";

function revoke() {
  if (createdUrl) URL.revokeObjectURL(createdUrl);
  createdUrl = "";
  objectUrl.value = "";
}

async function load() {
  revoke();
  state.value = "loading";
  const current = kind.value;
  if (unsupported.value || current === null) {
    state.value = "unsupported";
    return;
  }
  try {
    const response = await invoiceApi.fetchFile(props.invoice.id, current);
    const blob = await response.blob();
    if (current === "xml") {
      xmlText.value = await blob.text();
    } else {
      createdUrl = URL.createObjectURL(blob);
      objectUrl.value = createdUrl;
    }
    state.value = "ready";
  } catch (caught) {
    message.value = caught instanceof Error ? caught.message : String(caught);
    state.value = "error";
  }
}

const fileExtension = computed(
  () => ({ pdf: "pdf", ofd: "ofd", xml: "xml", image: "jpg" })[kind.value ?? "image"],
);

async function download() {
  if (!kind.value) return;
  try {
    const response = await invoiceApi.fetchFile(props.invoice.id, kind.value);
    const blob = await response.blob();
    createdUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = createdUrl;
    link.download = `${props.invoice.invoice_number || props.invoice.id}.${fileExtension.value}`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(revoke, 1000);
  } catch (caught) {
    message.value = caught instanceof Error ? caught.message : String(caught);
    state.value = "error";
  }
}

watch(() => props.invoice.id, load, { immediate: true });
onBeforeUnmount(revoke);
</script>

<template>
  <div class="file-viewer" :style="{ height }">
    <div v-if="state === 'loading'" class="file-viewer-state">
      <el-icon class="is-loading"><Loading /></el-icon>
      <span>正在打开原件…</span>
    </div>

    <div v-else-if="state === 'error'" class="file-viewer-state">
      <el-alert :title="message" type="error" show-icon :closable="false" />
      <el-button @click="load">重试</el-button>
    </div>

    <div v-else-if="state === 'unsupported'" class="file-viewer-state">
      <template v-if="kind === 'ofd'">
        <p>这张票只有 OFD 文件，浏览器里显示不了，请下载后用 OFD 阅读器打开。</p>
        <el-button type="primary" :icon="Download" @click="download">下载 OFD</el-button>
      </template>
      <p v-else>这张票没有可以显示的原件。</p>
    </div>

    <template v-else>
      <iframe v-if="kind === 'pdf'" :src="objectUrl" class="file-viewer-frame" title="发票原件" />
      <div v-else-if="kind === 'image'" class="file-viewer-image">
        <img :src="objectUrl" alt="发票原件" />
      </div>
      <pre v-else class="file-viewer-xml">{{ xmlText }}</pre>
      <div class="file-viewer-tools">
        <el-button size="small" :icon="Download" @click="download">下载原件</el-button>
      </div>
    </template>
  </div>
</template>

<style scoped>
.file-viewer {
  position: relative;
  display: flex;
  flex-direction: column;
  background: #f5f7fa;
  border: 1px solid #e4e7ed;
  border-radius: 4px;
  overflow: hidden;
}

.file-viewer-state {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
  padding: 20px;
  color: #606266;
  text-align: center;
}

.file-viewer-state p {
  margin: 0;
}

.file-viewer-frame {
  flex: 1;
  width: 100%;
  border: 0;
  background: #fff;
}

.file-viewer-image {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: auto;
  padding: 12px;
}

.file-viewer-image img {
  max-width: 100%;
  max-height: 100%;
  background: #fff;
  box-shadow: 0 1px 4px rgb(0 0 0 / 15%);
}

.file-viewer-xml {
  flex: 1;
  margin: 0;
  padding: 12px;
  overflow: auto;
  font-family: Consolas, "Courier New", monospace;
  font-size: 12px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
  background: #fff;
}

.file-viewer-tools {
  position: absolute;
  right: 10px;
  bottom: 10px;
}
</style>
