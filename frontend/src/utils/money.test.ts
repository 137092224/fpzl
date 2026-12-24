import { describe, expect, it } from "vitest";

import { centsToYuan, formatCents, isNonNegativeYuan, yuanToCents } from "@/utils/money";

describe("yuanToCents", () => {
  it("元换成分，按字符串处理不走浮点", () => {
    expect(yuanToCents("27.31")).toBe(2731);
    expect(yuanToCents("27")).toBe(2700);
    expect(yuanToCents("27.3")).toBe(2730);
    expect(yuanToCents("0.1")).toBe(10);
    expect(yuanToCents("0.2")).toBe(20);
    expect(yuanToCents("1234.56")).toBe(123456);
  });

  it("允许首尾空格和千分位逗号", () => {
    expect(yuanToCents("  1,234.56 ")).toBe(123456);
  });

  it("负数可以换，是否允许由调用方决定", () => {
    expect(yuanToCents("-3.05")).toBe(-305);
    expect(yuanToCents("-0.01")).toBe(-1);
  });

  it("写得不对的返回 null", () => {
    expect(yuanToCents("")).toBeNull();
    expect(yuanToCents("abc")).toBeNull();
    expect(yuanToCents("1.234")).toBeNull(); // 超过两位小数
    expect(yuanToCents(".5")).toBeNull();
    expect(yuanToCents("1.")).toBeNull();
    expect(yuanToCents("12 34")).toBeNull();
    expect(yuanToCents("--1")).toBeNull();
  });
});

describe("centsToYuan", () => {
  it("分换成两位小数的元", () => {
    expect(centsToYuan(2731)).toBe("27.31");
    expect(centsToYuan(2700)).toBe("27.00");
    expect(centsToYuan(5)).toBe("0.05");
    expect(centsToYuan(0)).toBe("0.00");
    expect(centsToYuan(-305)).toBe("-3.05");
  });

  it("没有值给空串", () => {
    expect(centsToYuan(null)).toBe("");
    expect(centsToYuan(undefined)).toBe("");
  });

  it("和 yuanToCents 互为逆运算", () => {
    for (const cents of [0, 1, 99, 100, 2731, -305, 123456789]) {
      expect(yuanToCents(centsToYuan(cents))).toBe(cents);
    }
  });
});

describe("formatCents", () => {
  it("保留两位小数并加千分位", () => {
    expect(formatCents(0)).toBe("0.00");
    expect(formatCents(5)).toBe("0.05");
    expect(formatCents(123456)).toBe("1,234.56");
    expect(formatCents(123456789)).toBe("1,234,567.89");
    expect(formatCents(-123456)).toBe("-1,234.56");
  });

  it("没有值显示破折号", () => {
    expect(formatCents(null)).toBe("—");
    expect(formatCents(undefined)).toBe("—");
  });
});

describe("isNonNegativeYuan", () => {
  it("只认可不小于零的合法金额", () => {
    expect(isNonNegativeYuan("0")).toBe(true);
    expect(isNonNegativeYuan("60.00")).toBe(true);
    expect(isNonNegativeYuan("-0.01")).toBe(false);
    expect(isNonNegativeYuan("")).toBe(false);
    expect(isNonNegativeYuan("1.234")).toBe(false);
  });
});
