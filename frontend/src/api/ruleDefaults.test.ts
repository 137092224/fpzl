import { describe, expect, it } from "vitest";

import { FALLBACK_RULE_DEFAULTS, loadRuleDefaults, parseRuleDefaults } from "@/api";

describe("parseRuleDefaults", () => {
  it("后端 snake_case 字段逐个映射到页面形状", () => {
    expect(
      parseRuleDefaults({ meal_rate_cents: 8000, meal_strategy: "B", travel_rate_cents: 12000 }),
    ).toEqual({ mealRateCents: 8000, mealStrategy: "B", travelRateCents: 12000 });
  });

  it("字段不合法时逐项退回兜底，不静默用错值", () => {
    expect(
      parseRuleDefaults({
        meal_rate_cents: Number.NaN,
        meal_strategy: "B",
        travel_rate_cents: -1,
      }),
    ).toEqual({
      mealRateCents: FALLBACK_RULE_DEFAULTS.mealRateCents,
      mealStrategy: "B",
      travelRateCents: FALLBACK_RULE_DEFAULTS.travelRateCents,
    });
  });
});

describe("loadRuleDefaults", () => {
  it("统一读后端默认值（不按角色跳过），返回实时值", async () => {
    const defaults = await loadRuleDefaults(async () => ({
      meal_rate_cents: 7000,
      meal_strategy: "A",
      travel_rate_cents: 9000,
    }));
    expect(defaults).toEqual({ mealRateCents: 7000, mealStrategy: "A", travelRateCents: 9000 });
  });

  it("请求失败时退回内置兜底，不抛错卡页面", async () => {
    const defaults = await loadRuleDefaults(async () => {
      throw new Error("断网");
    });
    expect(defaults).toEqual(FALLBACK_RULE_DEFAULTS);
  });
});
