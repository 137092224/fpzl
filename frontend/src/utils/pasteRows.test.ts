import { describe, expect, it } from "vitest";

import {
  cellState,
  inclusiveDays,
  parseAmountCell,
  parseDateCell,
  parsePasteRows,
  rowSubtotalCents,
} from "@/utils/pasteRows";

describe("parsePasteRows", () => {
  it("解析带表头和序号的 Excel 粘贴（TSV）", () => {
    const text = [
      "序号\t日期\t项目\t餐饮\t住宿\t加油\t交通\t其他\t小计",
      "1\t2026-09-14\t杭州方案评审\t150.00\t140\t\t211\t\t501",
      "2\t2026/9/15\t返程\t60\t\t\t201.50\t10",
    ].join("\n");
    const { rows, errors } = parsePasteRows(text, 2026);
    expect(errors).toEqual([]);
    expect(rows).toHaveLength(2);
    expect(rows[0]).toEqual({
      expense_date: "2026-09-14",
      project: "杭州方案评审",
      meal_cents: 15000,
      lodging_cents: 14000,
      fuel_cents: 0,
      transport_cents: 21100,
      other_cents: 0,
    });
    expect(rows[1]?.expense_date).toBe("2026-09-15");
    expect(rows[1]?.transport_cents).toBe(20150);
    expect(rows[1]?.other_cents).toBe(1000);
  });

  it("没有序号列、金额带千分位和货币符号也能解析", () => {
    const { rows, errors } = parsePasteRows("2026年9月14日\t出差\t¥1,234.56\t—\t-\t88元", 2026);
    expect(errors).toEqual([]);
    expect(rows[0]?.meal_cents).toBe(123456);
    expect(rows[0]?.lodging_cents).toBe(0);
    expect(rows[0]?.fuel_cents).toBe(0);
    expect(rows[0]?.transport_cents).toBe(8800);
  });

  it("只有月日时用参考年份补齐；全空行跳过", () => {
    const { rows } = parsePasteRows("\n9月14日\t评审\t60\n\n09-15\t返程\t60\n", 2026);
    expect(rows.map((row) => row.expense_date)).toEqual(["2026-09-14", "2026-09-15"]);
  });

  it("认不出的金额报错并按 0 处理，不丢整行", () => {
    const { rows, errors } = parsePasteRows("2026-09-14\t评审\tabc\t100", 2026);
    expect(rows).toHaveLength(1);
    expect(rows[0]?.meal_cents).toBe(0);
    expect(rows[0]?.lodging_cents).toBe(10000);
    expect(errors).toHaveLength(1);
    expect(errors[0]).toContain("餐饮");
  });

  it("负数金额报错并按 0 处理", () => {
    const { rows, errors } = parsePasteRows("2026-09-14\t评审\t-50", 2026);
    expect(rows[0]?.meal_cents).toBe(0);
    expect(errors[0]).toContain("负数");
  });

  it("空文本返回空结果", () => {
    expect(parsePasteRows("", 2026)).toEqual({ rows: [], errors: [] });
    expect(parsePasteRows("  \n\t\n", 2026)).toEqual({ rows: [], errors: [] });
  });
});

describe("parseDateCell", () => {
  it("认各种日期写法", () => {
    expect(parseDateCell("2026-09-14", 2026)).toBe("2026-09-14");
    expect(parseDateCell("2026/9/4", 2026)).toBe("2026-09-04");
    expect(parseDateCell("2026.9.14", 2026)).toBe("2026-09-14");
    expect(parseDateCell("9月14日", 2025)).toBe("2025-09-14");
  });

  it("认 Excel 日期序列号", () => {
    // 46279 = 2026-09-14（Excel 序列号，1899-12-30 起算）
    expect(parseDateCell("46279", 2026)).toBe("2026-09-14");
  });

  it("不合法日期返回 null", () => {
    expect(parseDateCell("2026-02-30", 2026)).toBeNull();
    expect(parseDateCell("评审", 2026)).toBeNull();
    expect(parseDateCell("", 2026)).toBeNull();
  });
});

describe("parseAmountCell", () => {
  it("空和横线当 0", () => {
    expect(parseAmountCell("")).toBe(0);
    expect(parseAmountCell("-")).toBe(0);
    expect(parseAmountCell("—")).toBe(0);
  });

  it("括号是负数，认不出的返回 null", () => {
    expect(parseAmountCell("(12.30)")).toBe(-1230);
    expect(parseAmountCell("12.345")).toBeNull();
    expect(parseAmountCell("abc")).toBeNull();
  });
});

describe("rowSubtotalCents / inclusiveDays", () => {
  it("小计是五类之和", () => {
    expect(
      rowSubtotalCents({
        expense_date: null,
        project: "",
        meal_cents: 100,
        lodging_cents: 200,
        fuel_cents: 300,
        transport_cents: 400,
        other_cents: 500,
      }),
    ).toBe(1500);
  });

  it("天数含首尾", () => {
    expect(inclusiveDays("2026-09-14", "2026-09-14")).toBe(1);
    expect(inclusiveDays("2026-09-14", "2026-09-15")).toBe(2);
    expect(inclusiveDays("2026-09-15", "2026-09-14")).toBe(0);
    expect(inclusiveDays(null, "2026-09-14")).toBe(0);
  });
});

describe("cellState", () => {
  const base = {
    amount_cents: 10000,
    allowance_cents: 0,
    invoice_cents: 0,
    missing_cents: 0,
    unvouchered_cents: 0,
    invoice_ids: [] as number[],
    date_off: false,
  };

  it("五种颜色判定", () => {
    expect(cellState({ ...base, invoice_cents: 10000, invoice_ids: [1] })).toBe("matched");
    expect(cellState({ ...base, invoice_cents: 10000, invoice_ids: [1, 2] })).toBe("combo");
    expect(cellState({ ...base, invoice_cents: 10000, invoice_ids: [1], date_off: true })).toBe("combo");
    expect(cellState({ ...base, allowance_cents: 10000 })).toBe("allowance");
    expect(cellState({ ...base, invoice_cents: 4000, missing_cents: 6000, invoice_ids: [1] })).toBe(
      "missing",
    );
    expect(cellState({ ...base, unvouchered_cents: 10000 })).toBe("unvouchered");
    expect(cellState({ ...base, amount_cents: 0 })).toBe("empty");
  });
});
