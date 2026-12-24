import { fileURLToPath } from "node:url";

import vue from "@vitejs/plugin-vue";
import { defineConfig } from "vitest/config";

// 单元测试只跑纯逻辑（金额换算、续期协调等），不需要浏览器环境
export default defineConfig({
  plugins: [vue()],
  resolve: {
    // 和 vite.config.ts 里一致：@ 指向 src
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  test: {
    environment: "node",
    include: ["src/**/*.test.ts"],
  },
});
