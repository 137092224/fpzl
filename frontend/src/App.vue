<script setup lang="ts">
// Element Plus 的日期选择、分页等组件的文字用简体中文
import zhCn from "element-plus/es/locale/lang/zh-cn";
</script>

<template>
  <el-config-provider :locale="zhCn">
    <router-view />
  </el-config-provider>
</template>
