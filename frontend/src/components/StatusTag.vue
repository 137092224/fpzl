<script setup lang="ts">
// 发票状态的标签。颜色和文字只有这一份
import { computed } from "vue";

import { statusLabel } from "@/utils/labels";

const props = defineProps<{ status: string }>();
const meta = computed(() => statusLabel(props.status));
</script>

<template>
  <el-tag :type="meta.type" size="small" effect="light" class="status-tag">{{ meta.label }}</el-tag>
</template>
