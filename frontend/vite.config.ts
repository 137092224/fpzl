import { fileURLToPath } from "node:url";

import vue from "@vitejs/plugin-vue";
import { ElementPlusResolver } from "unplugin-vue-components/resolvers";
import Components from "unplugin-vue-components/vite";
import { defineConfig } from "vite";

// 后端接口服务的地址。开发时页面和接口要同源（刷新登录状态的 Cookie 才发得回去），
// 所以由开发服务器把 /api 转给后端，而不是让页面直接访问另一个端口
const backend = process.env.VITE_BACKEND_URL || "http://127.0.0.1:8800";

export default defineConfig({
  resolve: {
    // 和 tsconfig.json 的 paths 一致：@ 指向 src。开发服务器和测试都靠它解析
    alias: { "@": fileURLToPath(new URL("./src", import.meta.url)) },
  },
  plugins: [
    vue(),
    // 模板里用到的 Element Plus 组件按需引入，不用逐个 import，打包时只带用到的部分。
    // 类型声明生成到 src/components.d.ts（自动生成的，不要手改）
    Components({
      resolvers: [ElementPlusResolver({ importStyle: "css" })],
      dts: "src/components.d.ts",
    }),
  ],
  server: {
    // 默认 5174：这台开发机上 5173 被别的程序占着。要换端口用环境变量 VITE_DEV_PORT
    port: Number(process.env.VITE_DEV_PORT) || 5174,
    strictPort: true, // 端口被占就直接报错，不悄悄换到别的端口
    proxy: {
      "/api": { target: backend, changeOrigin: false },
    },
  },
  build: {
    sourcemap: false,
    chunkSizeWarningLimit: 1500,
  },
});
