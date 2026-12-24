// 补贴行的编辑态：日标准在页面上按元输入（字符串），提交时换成分。
import type { Allowance, AllowanceInput, AllowanceKind } from "@/api";
import { today } from "@/utils/format";
import { centsToYuan, yuanToCents } from "@/utils/money";
import { inclusiveDays } from "@/utils/pasteRows";

export interface AllowanceEdit {
  kind: AllowanceKind;
  start_date: string | null;
  end_date: string | null;
  place: string;
  days: number;
  rateYuan: string;
}

export function newAllowanceEdit(kind: AllowanceKind, rateCents: number): AllowanceEdit {
  const day = today();
  return { kind, start_date: day, end_date: day, place: "", days: 1, rateYuan: centsToYuan(rateCents) };
}

export function allowanceEditFrom(item: Allowance): AllowanceEdit {
  return {
    // schema 里 kind 是 string；认不出的种类按差旅补贴兜底，页面上可改
    kind: (["travel", "meal", "lodging_saving"].includes(item.kind) ? item.kind : "travel") as AllowanceKind,
    start_date: item.start_date,
    end_date: item.end_date,
    place: item.place ?? "",
    days: item.days,
    rateYuan: centsToYuan(item.rate_cents),
  };
}

/** 小计（分）；日标准写得不合法时按 0 算，提交校验时会拦住 */
export function allowanceSubtotalCents(row: AllowanceEdit): number {
  const rate = yuanToCents(row.rateYuan);
  if (rate === null || rate < 0 || !Number.isFinite(row.days) || row.days <= 0) return 0;
  return rate * row.days;
}

/** 起止日期变了就按含首尾天数重算天数（之后仍可手工改） */
export function syncAllowanceDays(row: AllowanceEdit): void {
  const days = inclusiveDays(row.start_date, row.end_date);
  if (days > 0) row.days = days;
}

/** 校验并换成接口入参；有问题返回错误说明字符串 */
export function allowancesToInput(rows: AllowanceEdit[]): AllowanceInput[] | string {
  const result: AllowanceInput[] = [];
  for (const [index, row] of rows.entries()) {
    const rate = yuanToCents(row.rateYuan);
    if (rate === null || rate < 0) return `第 ${index + 1} 行补贴的日标准要写成不小于零的金额`;
    if (!Number.isInteger(row.days) || row.days <= 0) return `第 ${index + 1} 行补贴的天数要是正整数`;
    if (!row.start_date) return `第 ${index + 1} 行补贴的开始日期不能为空，请选择开始日期`;
    if (!row.end_date) return `第 ${index + 1} 行补贴的结束日期不能为空，请选择结束日期`;
    if (row.end_date < row.start_date) {
      return `第 ${index + 1} 行补贴的结束日期不能早于开始日期`;
    }
    result.push({
      kind: row.kind,
      start_date: row.start_date,
      end_date: row.end_date,
      place: row.place.trim(),
      days: row.days,
      rate_cents: rate,
    });
  }
  return result;
}
