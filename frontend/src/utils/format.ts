// 显示用的格式化：大小、日期、时间

/** 字节数给人看：“12 字节”“320 KB”“20 MB”“1.5 GB”“3.4 GB”（和后端的提示口径一致） */
export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} 字节`;
  const mb = bytes / (1 << 20);
  if (mb < 1) return `${Math.round(bytes / 1024)} KB`;
  const [value, unit] = mb < 1024 ? [mb, "MB"] : [mb / 1024, "GB"];
  return `${value.toFixed(1).replace(/\.0$/, "")} ${unit}`;
}

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function toDate(value: string | Date): Date | null {
  const date = value instanceof Date ? value : new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** 带时区的时间换成 “2026-02-11 14:05”（按浏览器本地的时区）；没有值显示 “—” */
export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = toDate(value);
  if (!date) return "—";
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** 本机今天的日期，YYYY-MM-DD。开票日期不能晚于今天，表单用它限制可选范围 */
export function today(): string {
  const date = new Date();
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}
