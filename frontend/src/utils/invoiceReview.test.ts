import { describe, expect, it } from "vitest";

import {
  NON_VAT_TYPES,
  invoiceNumberError,
  isNonVatType,
  sellerTaxNoError,
  sellerTaxNoForSubmit,
} from "@/utils/invoiceReview";

describe("isNonVatType", () => {
  it("火车票 / 行程单 / 定额票是非增值税票，其余不是", () => {
    for (const type of NON_VAT_TYPES) expect(isNonVatType(type)).toBe(true);
    expect(isNonVatType("数电票普票")).toBe(false);
    expect(isNonVatType("增值税专用发票")).toBe(false);
    expect(isNonVatType("")).toBe(false);
  });
});

describe("invoiceNumberError", () => {
  it("非增值税票只查非空，不强制 8 位或 20 位纯数字", () => {
    for (const type of NON_VAT_TYPES) {
      expect(invoiceNumberError(type, "E123456789")).toBeNull();
      expect(invoiceNumberError(type, "123")).toBeNull();
      expect(invoiceNumberError(type, "  ")).toBe("请输入发票号码");
      expect(invoiceNumberError(type, "")).toBe("请输入发票号码");
    }
  });

  it("增值税类仍查 8 位或 20 位纯数字", () => {
    expect(invoiceNumberError("数电票普票", "12345678901234567890")).toBeNull();
    expect(invoiceNumberError("增值税普通发票", "12345678")).toBeNull();
    expect(invoiceNumberError("数电票普票", "12345")).toContain("20 位");
    expect(invoiceNumberError("数电票专票", "1234567890123456789A")).toContain("只能有数字");
    expect(invoiceNumberError("数电票普票", "")).toBe("请输入发票号码");
  });
});

describe("sellerTaxNoError / sellerTaxNoForSubmit", () => {
  it("非增值税票税号不必填，空白提交传 null 而非空串", () => {
    for (const type of NON_VAT_TYPES) {
      expect(sellerTaxNoError(type, "")).toBeNull();
      expect(sellerTaxNoError(type, "  ")).toBeNull();
      expect(sellerTaxNoForSubmit(type, "")).toBeNull();
      expect(sellerTaxNoForSubmit(type, "   ")).toBeNull();
      expect(sellerTaxNoForSubmit(type, " 91310000XXXX ")).toBe("91310000XXXX");
    }
  });

  it("增值税类税号必填，提交传去掉首尾空格的值", () => {
    expect(sellerTaxNoError("数电票普票", "")).toBe("请输入销售方税号");
    expect(sellerTaxNoError("数电票普票", "91310000XXXX")).toBeNull();
    expect(sellerTaxNoForSubmit("数电票普票", " 91310000XXXX ")).toBe("91310000XXXX");
  });
});
