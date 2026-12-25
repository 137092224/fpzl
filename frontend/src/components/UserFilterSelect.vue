<script setup lang="ts">
// 按人筛选（QA-E3）：财务和管理员统一拉 /api/v1/admin/user-options 只读简表按姓名搜索下拉；
// 拉列表失败才降级为编号输入，不报错卡页面。
import { nextTick, onMounted, ref } from "vue";

import type { UserOption } from "@/api";
import { adminExtraApi } from "@/api";
import { useAuthStore } from "@/stores/auth";

const props = withDefaults(defineProps<{ placeholder?: string }>(), { placeholder: "用户" });
const model = defineModel<number | undefined>({ default: undefined });
const emit = defineEmits<{ change: [] }>();

const auth = useAuthStore();
const canSearchByName = auth.hasRole("finance");
const users = ref<UserOption[]>([]);
const loadFailed = ref(false);

async function loadUsers() {
  if (!canSearchByName) return;
  try {
    const result = await adminExtraApi.userOptions();
    users.value = result.items;
  } catch {
    loadFailed.value = true;
  }
}

onMounted(() => void loadUsers());

function onNumberInput(value: string) {
  const parsed = value.trim() ? Number(value.trim()) : undefined;
  model.value = Number.isInteger(parsed) ? parsed : undefined;
}

/**
 * 通知父级按新筛选值刷新。等一拍再发：清空时 el-select / el-input 的 change / clear
 * 可能赶在 v-model 更新之前触发，父级同步读筛选值会读到旧值、列表不刷新。
 */
function emitChange() {
  void nextTick(() => emit("change"));
}

function onClear() {
  model.value = undefined;
  emitChange();
}
</script>

<template>
  <span class="user-filter">
    <el-select
      v-if="canSearchByName && !loadFailed"
      v-model="model"
      :placeholder="`${props.placeholder}（按姓名搜索）`"
      clearable
      filterable
      style="width: 200px"
      @change="emitChange"
      @clear="onClear"
    >
      <el-option
        v-for="user in users"
        :key="user.id"
        :label="`${user.name}（${user.username}）`"
        :value="user.id"
      />
    </el-select>
    <template v-else>
      <el-input
        :model-value="model ?? ''"
        :placeholder="`${props.placeholder}编号`"
        clearable
        style="width: 140px"
        @update:model-value="onNumberInput"
        @keyup.enter="emitChange"
        @change="emitChange"
        @clear="onClear"
      />
      <span class="muted note">用户列表加载失败，可按编号筛选</span>
    </template>
  </span>
</template>

<style scoped>
.user-filter {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}

.note {
  font-size: 12px;
}
</style>
