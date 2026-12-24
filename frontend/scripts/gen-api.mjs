// 从后端导出接口定义，生成 TypeScript 类型。后端改了接口之后跑一次：pnpm gen:api
// 用法：node scripts/gen-api.mjs
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import openapiTS, { astToString } from "openapi-typescript";

const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const backend = path.resolve(frontend, "..", "backend");
const BANNER =
  "// 由 scripts/gen-api.mjs 从后端的接口定义生成，不要手改。后端改了接口就重新跑 pnpm gen:api\n";

// 让后端按 UTF-8 输出：Windows 上管道默认不是 UTF-8，接口里的中文说明会变乱码
const spec = execFileSync("uv", ["run", "python", "-m", "app.cli", "export-openapi"], {
  cwd: backend,
  env: { ...process.env, PYTHONIOENCODING: "utf-8" },
  encoding: "utf8",
  maxBuffer: 64 * 1024 * 1024,
});
const parsed = JSON.parse(spec); // 不是合法的 JSON 就在这里报错，不会留下半截文件

fs.writeFileSync(path.join(frontend, "openapi.json"), spec);
const types = astToString(await openapiTS(parsed));
fs.writeFileSync(path.join(frontend, "src", "api", "schema.d.ts"), BANNER + types + "\n");
console.log(
  `已生成 src/api/schema.d.ts：${Object.keys(parsed.paths).length} 个接口，${Object.keys(parsed.components.schemas).length} 个结构`,
);
