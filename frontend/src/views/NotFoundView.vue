<template>
  <el-result icon="info" title="页面不存在" sub-title="这个地址没有对应的页面，或者这一块功能还没有做。">
    <template #extra>
      <el-button type="primary" @click="$router.replace({ name: 'invoices' })">回到发票池</el-button>
    </template>
  </el-result>
</template>
