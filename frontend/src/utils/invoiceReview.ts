// 复核校验里和票种有关的规则（对齐 AI-2 已合入的非增值税票据复核口径）。
// 火车票 / 行程单 / 定额票不是增值税发票：号码没有 8 位 / 20 位纯数字的格式，
// 销售方也没有税号。校验逻辑抽在这里，复核抽屉和单元测试共用一份。

export const NON_VAT_TYPES = ["火车票", "行程单", "定额票"] as const;

export function isNonVatType(invoiceType: string): boolean {
  return (NON_VAT_TYPES as readonly string[]).includes(invoiceType.trim());
}

/** 发票号码校验：非增值税票只查非空；增值税类仍是 20 位（数电票）或 8 位（旧式）纯数字 */
export function invoiceNumberError(invoiceType: string, value: string): string | null {
  const number = value.trim();
  if (!number) return "请输入发票号码";
  if (isNonVatType(invoiceType)) return null;
  if (/^\d{20}$/.test(number) || /^\d{8}$/.test(number)) return null;
  return "发票号码是 20 位（数电票）或者 8 位（旧式发票），只能有数字";
}

/** 销售方税号校验：非增值税票不必填；增值税类必填 */
export function sellerTaxNoError(invoiceType: string, value: string): string | null {
  if (isNonVatType(invoiceType)) return null;
  return value.trim() ? null : "请输入销售方税号";
}

/** 提交时的销售方税号：非增值税票空白传 null（不是空串），填了就传去掉首尾空格的值 */
export function sellerTaxNoForSubmit(invoiceType: string, value: string): string | null {
  const trimmed = value.trim();
  if (isNonVatType(invoiceType)) return trimmed || null;
  return trimmed;
}
