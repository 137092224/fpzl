import { describe, expect, it } from "vitest";

import { allowancesToInput, newAllowanceEdit } from "@/utils/allowanceEdit";
import { today } from "@/utils/format";

describe("newAllowanceEdit", () => {
  it("新建补贴默认起止日期都是今天", () => {
    const row = newAllowanceEdit("travel", 10000);
    expect(row.start_date).toBe(today());
    expect(row.end_date).toBe(today());
  });
});

describe("allowancesToInput", () => {
  it("开始或结束日期为空时拦截并指出行号", () => {
    const row = newAllowanceEdit("meal", 6000);
    expect(allowancesToInput([{ ...row, start_date: null }])).toContain("第 1 行补贴的开始日期不能为空");
    expect(allowancesToInput([{ ...row, end_date: null }])).toContain("第 1 行补贴的结束日期不能为空");
  });

  it("日期齐全时正常换成接口入参", () => {
    const row = newAllowanceEdit("travel", 10000);
    expect(allowancesToInput([row])).toEqual([
      {
        kind: "travel",
        start_date: today(),
        end_date: today(),
        place: "",
        days: 1,
        rate_cents: 10000,
      },
    ]);
  });
});
