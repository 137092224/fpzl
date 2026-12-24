// 金额换算。后端一律用整数“分”（docs/05-接口清单.md 第 1 节）；页面上显示和输入用“元”。
// 全部按字符串处理，不经过浮点数：0.1 + 0.2 !== 0.3 这类问题从源头上避开。

const YUAN = /^-?\d+(\.\d{1,2})?$/;

/** 把输入框里的元换成分：“27.31” → 2731，“27” → 2700。允许千分位的逗号和首尾空格；写得不合法返回 null */
export function yuanToCents(input: string): number | null {
  const text = input.trim().replace(/,/g, "");
  if (!YUAN.test(text)) return null;
  const negative = text.startsWith("-");
  const [whole, fraction = ""] = text.replace("-", "").split(".");
  const cents = Number(whole + fraction.padEnd(2, "0"));
  return negative ? -cents : cents;
}

/** 把分换成给输入框用的元：“27.31”。没有值给空串 */
export function centsToYuan(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  return `${sign}${Math.trunc(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/** 给人看的金额：保留两位小数、加千分位。1234567 → “12,345.67”；没有值显示 “—” */
export function formatCents(cents: number | null | undefined): string {
  if (cents === null || cents === undefined) return "—";
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  const yuan = String(Math.trunc(abs / 100)).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${sign}${yuan}.${String(abs % 100).padStart(2, "0")}`;
}

/** 输入框校验：是不是一个不小于零的金额（元） */
export function isNonNegativeYuan(input: string): boolean {
  const cents = yuanToCents(input);
  return cents !== null && cents >= 0;
}
