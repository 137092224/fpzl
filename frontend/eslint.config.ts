import { defineConfigWithVueTs, vueTsConfigs } from "@vue/eslint-config-typescript";
import skipFormatting from "eslint-config-prettier/flat";
import pluginVue from "eslint-plugin-vue";

export default defineConfigWithVueTs(
  {
    name: "app/files-to-lint",
    files: ["**/*.{ts,mts,tsx,vue}"],
  },
  {
    name: "app/files-to-ignore",
    ignores: [
      "**/dist/**",
      "**/coverage/**",
      "**/node_modules/**",
      "src/api/schema.d.ts",
      "src/components.d.ts",
    ],
  },
  pluginVue.configs["flat/recommended"],
  vueTsConfigs.recommended,
  // 格式交给 Prettier，这里关掉和它冲突的格式类规则
  skipFormatting,
  {
    name: "app/rules",
    rules: {
      // 接口地址和状态值是后端定的英文，界面文字是中文；变量名、提示信息一律用英文写代码、中文写界面文字
      "vue/multi-word-component-names": "off",
    },
  },
);
