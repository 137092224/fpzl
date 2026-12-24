// B2 明细表：从 Excel 粘贴（TSV）解析成明细行，以及配票格子状态判定。
// 纯函数，不碰接口和页面，方便单测。金额一律整数分（见 utils/money.ts）。
import type { CellState } from "@/utils/labels";
import { yuanToCents } from "@/utils/money";

/** 一行明细（金额为分）。列顺序固定：餐饮、住宿、加油、交通、其他 */
export interface DetailRowCents {
  expense_date: string | null;
  project: string;
  meal_cents: number;
  lodging_cents: number;
  fuel_cents: number;
  transport_cents: number;
  other_cents: number;
  note?: string | null;
}

export const ROW_AMOUNT_FIELDS = [
  "meal_cents",
  "lodging_cents",
  "fuel_cents",
  "transport_cents",
  "other_cents",
] as const;

export function emptyDetailRow(): DetailRowCents {
  return {
    expense_date: null,
    project: "",
    meal_cents: 0,
    lodging_cents: 0,
    fuel_cents: 0,
    transport_cents: 0,
    other_cents: 0,
  };
}

export function rowSubtotalCents(row: DetailRowCents): number {
  return ROW_AMOUNT_FIELDS.reduce((sum, field) => sum + (row[field] || 0), 0);
}

export interface PasteResult {
  rows: DetailRowCents[];
  /** 哪一行哪一列没解析出来，给人看的说明；解析不出的金额按 0 处理，不整行丢弃 */
  errors: string[];
}

const HEADER_WORDS = ["日期", "项目", "餐饮", "住宿", "加油", "交通", "其他", "小计", "序号", "合计"];
const AMOUNT_LABELS = ["餐饮", "住宿", "加油", "交通", "其他"];

function pad(n: number): string {
  return String(n).padStart(2, "0");
}

function validDate(year: number, month: number, day: number): string | null {
  if (month < 1 || month > 12 || day < 1 || day > 31) return null;
  const date = new Date(Date.UTC(year, month - 1, day));
  if (date.getUTCFullYear() !== year || date.getUTCMonth() !== month - 1 || date.getUTCDate() !== day) {
    return null;
  }
  return `${year}-${pad(month)}-${pad(day)}`;
}

/**
 * 把一个单元格认成日期，认不出返回 null。支持：
 * 2026-09-14、2026/9/14、2026.9.14、2026年9月14日、9月14日、09-14（后两种用 referenceYear 补年）、
 * Excel 日期序列号（如 46279）。
 */
export function parseDateCell(text: string, referenceYear: number): string | null {
  const value = text.trim();
  if (!value) return null;
  let match = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(value);
  if (match) return validDate(Number(match[1]), Number(match[2]), Number(match[3]));
  match = /^(\d{4})年(\d{1,2})月(\d{1,2})日?$/.exec(value);
  if (match) return validDate(Number(match[1]), Number(match[2]), Number(match[3]));
  match = /^(\d{1,2})月(\d{1,2})日?$/.exec(value);
  if (match) return validDate(referenceYear, Number(match[1]), Number(match[2]));
  match = /^(\d{1,2})[-/](\d{1,2})$/.exec(value);
  if (match) return validDate(referenceYear, Number(match[1]), Number(match[2]));
  // Excel 序列号：1899-12-30 为第 0 天。只认落在 2000~2100 年的整数，避免把金额当日期
  if (/^\d{5}$/.test(value)) {
    const serial = Number(value);
    const date = new Date(Date.UTC(1899, 11, 30) + serial * 86_400_000);
    const year = date.getUTCFullYear();
    if (year >= 2000 && year <= 2100) {
      return `${year}-${pad(date.getUTCMonth() + 1)}-${pad(date.getUTCDate())}`;
    }
  }
  return null;
}

/** 把一个单元格认成金额（分）。空、"-"、"—" 当 0；带 ¥/￥/元/千分位逗号都能认；认不出返回 null */
export function parseAmountCell(text: string): number | null {
  let value = text.trim();
  if (!value || value === "-" || value === "—" || value === "–") return 0;
  value = value.replace(/^[¥￥]\s*/, "").replace(/\s*元$/, "");
  // 括号表示负数：(123.45)
  const negative = /^\(.*\)$/.test(value);
  if (negative) value = value.slice(1, -1).trim();
  const cents = yuanToCents(value);
  if (cents === null) return null;
  return negative ? -Math.abs(cents) : cents;
}

function isHeaderLine(cells: string[]): boolean {
  const joined = cells.join(" ");
  return HEADER_WORDS.filter((word) => joined.includes(word)).length >= 2;
}

/**
 * 解析从 Excel 复制的明细表文本（制表符分隔）。
 * 列的认法：[序号?] 日期 项目 餐饮 住宿 加油 交通 其他 [小计?]，后面的金额列可以缺（按 0）。
 * 没有日期列时（第一列就是项目）日期留空。表头行和全空行跳过。
 */
export function parsePasteRows(text: string, referenceYear = new Date().getFullYear()): PasteResult {
  const rows: DetailRowCents[] = [];
  const errors: string[] = [];
  const lines = text.replace(/\r\n?/g, "\n").split("\n");

  lines.forEach((line, index) => {
    const lineNo = index + 1;
    if (!line.trim()) return;
    const cells = line.split("\t").map((cell) => cell.trim());
    while (cells.length > 0 && cells[cells.length - 1] === "") cells.pop();
    if (cells.length === 0) return;
    if (isHeaderLine(cells)) return;

    let cursor = 0;
    // 第一列是序号（纯整数）、第二列是日期或项目时，跳过序号
    const secondIsDate = parseDateCell(cells[1] ?? "", referenceYear) !== null;
    if (cells.length >= 3 && /^\d{1,4}$/.test(cells[0] ?? "") && secondIsDate) {
      cursor = 1;
    }
    const row = emptyDetailRow();
    const date = parseDateCell(cells[cursor] ?? "", referenceYear);
    if (date) {
      row.expense_date = date;
      cursor += 1;
    } else if (cells[cursor] && /\d/.test(cells[cursor] ?? "") && /[-/年月日]/.test(cells[cursor] ?? "")) {
      errors.push(`第 ${lineNo} 行的日期“${cells[cursor]}”没认出来，已留空`);
      cursor += 1;
    }
    row.project = cells[cursor] ?? "";
    cursor += 1;

    ROW_AMOUNT_FIELDS.forEach((field, amountIndex) => {
      const cell = cells[cursor + amountIndex];
      if (cell === undefined) return;
      const cents = parseAmountCell(cell);
      if (cents === null) {
        errors.push(`第 ${lineNo} 行${AMOUNT_LABELS[amountIndex]}金额“${cell}”没认出来，已按 0 处理`);
        return;
      }
      if (cents < 0) {
        errors.push(`第 ${lineNo} 行${AMOUNT_LABELS[amountIndex]}金额不能是负数，已按 0 处理`);
        return;
      }
      row[field] = cents;
    });

    if (!row.expense_date && !row.project && rowSubtotalCents(row) === 0) return;
    rows.push(row);
  });

  return { rows, errors };
}

/** 配票格子的最小形状（后端 BatchCell 的子集） */
export interface CellLike {
  amount_cents: number;
  allowance_cents: number;
  invoice_cents: number;
  missing_cents: number;
  unvouchered_cents: number;
  invoice_ids: number[];
  date_off: boolean;
}

/** 格子颜色判定（docs/06 2.5）：绿已配 / 黄组合或日期远 / 蓝无票餐补 / 红缺票 / 灰无票支出 */
export function cellState(cell: CellLike): CellState {
  if (cell.amount_cents <= 0) return "empty";
  if (cell.missing_cents > 0) return "missing";
  if (cell.unvouchered_cents > 0 && cell.invoice_cents === 0 && cell.allowance_cents === 0) {
    return "unvouchered";
  }
  if (cell.invoice_cents === 0 && cell.allowance_cents > 0) return "allowance";
  if (cell.date_off || cell.invoice_ids.length > 1) return "combo";
  if (cell.unvouchered_cents > 0) return "unvouchered";
  return "matched";
}

/** 含首尾的天数：2026-09-14 到 2026-09-15 是 2 天。日期不全或结束早于开始返回 0 */
export function inclusiveDays(start: string | null, end: string | null): number {
  if (!start || !end) return 0;
  const from = Date.parse(`${start}T00:00:00Z`);
  const to = Date.parse(`${end}T00:00:00Z`);
  if (Number.isNaN(from) || Number.isNaN(to) || to < from) return 0;
  return Math.round((to - from) / 86_400_000) + 1;
}
