<script setup lang="ts">
// 上传发票（docs/06-页面清单.md 2.2）：选文件 → 上传 → 后台处理。进度窗里逐个文件显示结果，失败的能看清原因。
// 上传只负责把文件交过去、拿到任务号；解析在后端的后台进程里做，进度通过推送事件回来。
import { UploadFilled } from "@element-plus/icons-vue";
import { computed, onBeforeUnmount, ref } from "vue";

import type { ImportItem, ImportTask } from "@/api";
import { followImport } from "@/api/stream";
import { uploadedError, upload } from "@/api/http";
import { formatBytes } from "@/utils/format";
import { IMPORT_RESULT, IMPORT_STATUS } from "@/utils/labels";

const visible = defineModel<boolean>({ default: false });
const emit = defineEmits<{
  /** 这次上传建立的任务已经结束（或者进度连接断了但任务还在后台跑），列表该刷新了 */
  finished: [];
  /** 点了某个结果里的“查看” */
  open: [invoiceId: number];
}>();

// 上传上限（docs/05-接口清单.md 第 3 节的默认值）。这里先拦一遍，给人看得懂的提示；后端会再检查一遍
const ACCEPTED = [".pdf", ".xml", ".ofd", ".jpg", ".jpeg", ".png", ".webp", ".bmp", ".zip"];
const MAX_FILE_BYTES = 20 * 1024 * 1024;
const MAX_FILES = 200;
const MAX_TOTAL_BYTES = 100 * 1024 * 1024;
const TYPE_HINT = "不支持的文件类型，只能上传 PDF、XML、OFD、图片或 ZIP 压缩包";

type Stage = "pick" | "uploading" | "processing" | "finished";

const stage = ref<Stage>("pick");
const inputRef = ref<HTMLInputElement>();
const picked = ref<File[]>([]);
const rejectedLocally = ref<{ name: string; reason: string }[]>([]);
const uploadPercent = ref(0);
const task = ref<ImportTask | null>(null);
const items = ref<ImportItem[]>([]);
const progress = ref({ status: "queued", total_count: 0, done_count: 0 });
const streamInterrupted = ref(false);
const failure = ref("");
let controller: AbortController | null = null;

const totalBytes = computed(() => picked.value.reduce((sum, file) => sum + file.size, 0));
const overTotal = computed(() => totalBytes.value > MAX_TOTAL_BYTES);

function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot === -1 ? "" : name.slice(dot).toLowerCase();
}

function addFiles(list: FileList | File[]) {
  for (const file of Array.from(list)) {
    let reason = "";
    if (!ACCEPTED.includes(extensionOf(file.name))) reason = TYPE_HINT;
    else if (file.size === 0) reason = "文件是空的";
    else if (file.size > MAX_FILE_BYTES) reason = "文件超过 20 MB";
    if (reason) rejectedLocally.value.push({ name: file.name, reason });
    else picked.value.push(file);
  }
  if (picked.value.length > MAX_FILES) {
    const extras = picked.value.splice(MAX_FILES);
    for (const file of extras)
      rejectedLocally.value.push({ name: file.name, reason: `一次最多导入 ${MAX_FILES} 个文件` });
  }
}

function pickFiles() {
  inputRef.value?.click();
}

function onPicked(event: Event) {
  const input = event.target as HTMLInputElement;
  if (input.files) addFiles(input.files);
  input.value = ""; // 再选同一个文件时也要触发 change
}

function onDrop(event: DragEvent) {
  if (event.dataTransfer?.files.length) addFiles(event.dataTransfer.files);
}

async function start() {
  if (!picked.value.length || overTotal.value) return;
  stage.value = "uploading";
  uploadPercent.value = 0;
  failure.value = "";
  streamInterrupted.value = false;
  items.value = [];
  task.value = null;
  const form = new FormData();
  for (const file of picked.value) form.append("files", file, file.name);
  try {
    const result = await upload("/api/v1/imports", form, (ratio) => {
      uploadPercent.value = Math.round(ratio * 100);
    });
    if (result.status !== 202) throw uploadedError(result);
    task.value = JSON.parse(result.body) as ImportTask;
    stage.value = "processing";
    controller = new AbortController();
    await followImport(
      task.value.id,
      {
        onProgress: (value) => {
          progress.value = {
            status: value.status,
            total_count: value.total_count,
            done_count: value.done_count,
          };
        },
        onItem: (item) => {
          items.value.push(item);
          items.value.sort((a, b) => a.id - b.id);
        },
        onDone: () => {
          stage.value = "finished";
          emit("finished");
        },
      },
      controller.signal,
    );
  } catch (caught) {
    if (controller?.signal.aborted) return; // 是自己关掉的，不算错
    failure.value = caught instanceof Error ? caught.message : String(caught);
    if (task.value) {
      // 任务已经建立，文件会在后台处理完；只是进度没法继续看了
      streamInterrupted.value = true;
      stage.value = "finished";
      emit("finished");
    } else {
      stage.value = "pick"; // 上传没成功：文件还留着，可以重试
    }
  }
}

const processPercent = computed(() => {
  const { total_count, done_count } = progress.value;
  return total_count > 0 ? Math.round((done_count / total_count) * 100) : 0;
});

const counted = computed(() => {
  const counts: Record<string, number> = {};
  for (const item of items.value) counts[item.result] = (counts[item.result] ?? 0) + 1;
  return counts;
});

const RESULT_ORDER = [
  "ok",
  "review",
  "held_title",
  "duplicate_file",
  "duplicate_invoice",
  "red_invoice",
  "quota_exceeded",
  "parse_failed",
];

function labelOf(code: string) {
  return IMPORT_RESULT[code] ?? { label: code, type: "info" as const };
}

function close() {
  controller?.abort();
  if (task.value) emit("finished"); // 处理到一半关掉：任务还在后台跑，列表先刷新一次
  visible.value = false;
}

function reset() {
  stage.value = "pick";
  picked.value = [];
  rejectedLocally.value = [];
  items.value = [];
  task.value = null;
  failure.value = "";
}

function again() {
  // 再传一批：保留上一批的结果在页面列表里，这里重新开始
  reset();
}

onBeforeUnmount(() => controller?.abort());
</script>

<template>
  <el-dialog
    v-model="visible"
    title="上传发票"
    width="760px"
    :close-on-click-modal="false"
    :before-close="close"
    @closed="reset"
  >
    <!-- 第一步：选文件 -->
    <template v-if="stage === 'pick'">
      <div
        class="dropzone"
        role="button"
        tabindex="0"
        data-testid="dropzone"
        @click="pickFiles"
        @keyup.enter="pickFiles"
        @dragover.prevent
        @drop.prevent="onDrop"
      >
        <el-icon :size="42" color="#409eff"><UploadFilled /></el-icon>
        <p class="dropzone-main">把发票文件拖到这里，或者点击选择文件</p>
        <p class="dropzone-sub">
          支持 PDF、XML、OFD、图片（JPG、PNG、WebP、BMP）和 ZIP 压缩包，可以一次选多个。<br />
          单个文件不超过 20 MB，一次不超过 {{ MAX_FILES }} 个、加起来不超过
          {{ formatBytes(MAX_TOTAL_BYTES) }}。
        </p>
      </div>
      <input
        ref="inputRef"
        type="file"
        multiple
        :accept="ACCEPTED.join(',')"
        hidden
        data-testid="file-input"
        @change="onPicked"
      />

      <el-alert
        v-if="failure"
        :title="failure"
        type="error"
        show-icon
        :closable="false"
        class="upload-alert"
      />
      <el-alert
        v-if="overTotal"
        :title="`这些文件加起来 ${formatBytes(totalBytes)}，超过了一次上传的上限，请少选一些、分批上传`"
        type="warning"
        show-icon
        :closable="false"
        class="upload-alert"
      />

      <div v-if="picked.length" class="picked">
        <div class="picked-head">
          <span>已选 {{ picked.length }} 个文件，共 {{ formatBytes(totalBytes) }}</span>
          <el-button link type="danger" @click="picked = []">清空</el-button>
        </div>
        <ul class="picked-list">
          <li v-for="(file, index) in picked" :key="`${file.name}-${file.size}-${index}`">
            <span class="ellipsis" :title="file.name">{{ file.name }}</span>
            <span class="muted numeric">{{ formatBytes(file.size) }}</span>
            <el-button link type="danger" @click="picked.splice(index, 1)">移除</el-button>
          </li>
        </ul>
      </div>

      <div v-if="rejectedLocally.length" class="rejected">
        <p>有 {{ rejectedLocally.length }} 个文件不会上传：</p>
        <ul>
          <li v-for="(item, index) in rejectedLocally" :key="`${item.name}-${index}`">
            <span class="ellipsis" :title="item.name">{{ item.name }}</span>
            <span class="muted">{{ item.reason }}</span>
          </li>
        </ul>
      </div>
    </template>

    <!-- 第二步：上传中 -->
    <div v-else-if="stage === 'uploading'" class="upload-progress">
      <p>正在上传 {{ picked.length }} 个文件（{{ formatBytes(totalBytes) }}）…</p>
      <el-progress :percentage="uploadPercent" :stroke-width="14" />
    </div>

    <!-- 第三步、第四步：后台处理，逐个出结果 -->
    <template v-else>
      <div class="upload-progress">
        <p class="upload-status" data-testid="import-progress">
          <el-tag :type="IMPORT_STATUS[progress.status]?.type ?? 'info'" size="small" effect="dark">
            {{ IMPORT_STATUS[progress.status]?.label ?? progress.status }}
          </el-tag>
          <span>已处理 {{ progress.done_count }} / {{ progress.total_count }} 个文件</span>
          <span v-if="stage === 'processing'" class="muted"
            >解析和校验在后台进行，可以关掉这个窗口，处理完会出现在列表里</span
          >
        </p>
        <el-progress
          :percentage="processPercent"
          :status="stage === 'finished' && task?.status === 'failed' ? 'exception' : undefined"
          :stroke-width="14"
        />
        <el-alert
          v-if="failure"
          :title="failure"
          type="error"
          show-icon
          :closable="false"
          class="upload-alert"
        />
        <el-alert
          v-else-if="streamInterrupted"
          title="进度连接中断了。文件还在后台处理，稍后刷新列表查看结果。"
          type="warning"
          show-icon
          :closable="false"
          class="upload-alert"
        />
        <el-alert
          v-if="task?.status === 'failed' && task.error"
          :title="task.error"
          type="error"
          show-icon
          :closable="false"
          class="upload-alert"
        />
      </div>

      <div v-if="stage === 'finished'" class="upload-summary" data-testid="import-summary">
        <el-tag
          v-for="code in RESULT_ORDER"
          v-show="counted[code]"
          :key="code"
          :type="labelOf(code).type"
          effect="light"
        >
          {{ labelOf(code).label }} {{ counted[code] }}
        </el-tag>
      </div>

      <el-table
        :data="items"
        size="small"
        max-height="340"
        class="upload-results"
        empty-text="等待第一个文件的处理结果…"
      >
        <el-table-column label="文件" min-width="220">
          <template #default="{ row }"
            ><span class="ellipsis" :title="row.file_name">{{ row.file_name }}</span></template
          >
        </el-table-column>
        <el-table-column label="结果" width="120">
          <template #default="{ row }">
            <el-tag :type="labelOf(row.result).type" size="small" effect="light">{{
              labelOf(row.result).label
            }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="说明" min-width="260">
          <template #default="{ row }">
            <span class="result-message">{{
              row.message || (row.result === "ok" ? "已入池，可以选进报销单" : "")
            }}</span>
          </template>
        </el-table-column>
        <el-table-column label="" width="70" align="right">
          <template #default="{ row }">
            <el-button v-if="row.invoice_id" link type="primary" @click="emit('open', row.invoice_id)"
              >查看</el-button
            >
          </template>
        </el-table-column>
      </el-table>
    </template>

    <template #footer>
      <template v-if="stage === 'pick'">
        <el-button @click="visible = false">取消</el-button>
        <el-button
          type="primary"
          :disabled="!picked.length || overTotal"
          data-testid="start-upload"
          @click="start"
        >
          上传 {{ picked.length ? `${picked.length} 个文件` : "" }}
        </el-button>
      </template>
      <template v-else-if="stage === 'processing'">
        <el-button @click="close">转到后台</el-button>
      </template>
      <template v-else-if="stage === 'finished'">
        <el-button @click="again">继续上传</el-button>
        <el-button type="primary" @click="visible = false">完成</el-button>
      </template>
      <template v-else>
        <el-button @click="close">取消上传</el-button>
      </template>
    </template>
  </el-dialog>
</template>

<style scoped>
.dropzone {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 34px 20px;
  text-align: center;
  background: #f5faff;
  border: 2px dashed #b3d8ff;
  border-radius: 8px;
  cursor: pointer;
  outline: none;
}

.dropzone:hover,
.dropzone:focus {
  border-color: #409eff;
}

.dropzone-main {
  margin: 12px 0 8px;
  font-size: 16px;
  color: #303133;
}

.dropzone-sub {
  margin: 0;
  font-size: 13px;
  line-height: 1.7;
  color: #909399;
}

.upload-alert {
  margin-top: 14px;
}

.picked {
  margin-top: 16px;
}

.picked-head {
  display: flex;
  justify-content: space-between;
  margin-bottom: 6px;
  font-weight: 600;
}

.picked-list,
.rejected ul {
  margin: 0;
  padding: 0;
  max-height: 200px;
  overflow: auto;
  list-style: none;
}

.picked-list li,
.rejected li {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 5px 8px;
  border-bottom: 1px solid #f0f2f5;
}

.picked-list .ellipsis,
.rejected .ellipsis {
  flex: 1;
}

.rejected {
  margin-top: 14px;
  padding: 10px 12px;
  background: #fdf6ec;
  border-radius: 4px;
  color: #e6a23c;
}

.rejected p {
  margin: 0 0 6px;
}

.rejected .muted {
  flex-shrink: 0;
}

.upload-progress p {
  margin: 0 0 10px;
}

.upload-status {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 10px;
}

.upload-summary {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}

.upload-results {
  margin-top: 12px;
}

.result-message {
  line-height: 1.5;
}
</style>
