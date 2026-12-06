import { describe, expect, it } from "vitest";
import {
  contextBar,
  contextColor,
  deepSeekUsageCost,
  fmt,
  isDeepSeekPeak,
  modelRates,
  numStr,
  roundHalfUp,
  usageCost,
} from "../../../plugins/statusline/hooks/pricing";

// 2026-09-15 is a Tuesday; 02:00Z is in the 01:00-04:00 peak window.
const PEAK = Date.parse("2026-09-15T02:00:00Z");
const OFF_PEAK = Date.parse("2026-09-15T12:00:00Z");

describe("fmt / roundHalfUp / numStr", () => {
  it("formats missing and non-numeric counts as --", () => {
    expect(fmt(undefined)).toBe("--");
    expect(fmt(null)).toBe("--");
    expect(fmt("")).toBe("--");
    expect(fmt("nope")).toBe("--");
  });

  it("formats millions with one decimal", () => {
    expect(fmt(1_000_000)).toBe("1.0M");
    expect(fmt(1_500_000)).toBe("1.5M");
  });

  it("rounds thousands half up", () => {
    expect(fmt(1_499)).toBe("1k");
    expect(fmt(1_500)).toBe("2k");
    expect(fmt(999_999)).toBe("1000k");
  });

  it("leaves small integers alone", () => {
    expect(fmt(0)).toBe("0");
    expect(fmt(42)).toBe("42");
  });

  it("rounds half up for non-negative input", () => {
    expect(roundHalfUp(0.5)).toBe(1);
    expect(roundHalfUp(1.5)).toBe(2);
  });

  it("drops a trailing .0", () => {
    expect(numStr(200)).toBe("200");
    expect(numStr(200.5)).toBe("200.5");
  });
});

describe("contextColor", () => {
  it("uses Claude token thresholds", () => {
    expect(contextColor(100_000, false)).toBe("green");
    expect(contextColor(100_001, false)).toBe("blue");
    expect(contextColor(250_001, false)).toBe("orange");
    expect(contextColor(300_001, false)).toBe("red");
  });

  it("uses DeepSeek token thresholds", () => {
    expect(contextColor(128_000, true)).toBe("green");
    expect(contextColor(128_001, true)).toBe("blue");
    expect(contextColor(200_001, true)).toBe("orange");
    expect(contextColor(350_001, true)).toBe("red");
  });

  it("colors by tokens, not percentage", () => {
    expect(contextColor(160_000, false)).toBe("yellow");
  });

  it("treats an unparseable count as zero", () => {
    expect(contextColor("nope", false)).toBe("green");
    expect(contextColor(undefined, false)).toBe("green");
  });
});

describe("contextBar", () => {
  it("fills by percent and colors by tokens", () => {
    const bar = contextBar(50, 16, 120_000, false);
    expect(bar.percent).toBe(50);
    expect(bar.filled).toBe("█".repeat(8));
    expect(bar.empty).toBe("░".repeat(8));
    expect(bar.color).toBe("blue");
  });

  it("forces red at 90% regardless of tokens", () => {
    const bar = contextBar(90, 16, 10_000, false);
    expect(bar.color).toBe("red");
    expect(bar.filled).toHaveLength(14);
  });

  it("never fills more than the bar", () => {
    expect(contextBar(150, 4, 10_000, false).filled).toBe("████");
  });
});

describe("modelRates", () => {
  it("returns zero for unknown and synthetic models", () => {
    expect(modelRates("<synthetic>")).toEqual({ in: 0, out: 0, cw: 0, cr: 0 });
    expect(modelRates("")).toEqual({ in: 0, out: 0, cw: 0, cr: 0 });
  });

  it("recognizes Claude families", () => {
    expect(modelRates("claude-sonnet-5-5").in).toBe(2);
    expect(modelRates("claude-sonnet-5-5").cr).toBe(0.1);
    expect(modelRates("claude-opus-5-5").in).toBe(4);
    expect(modelRates("claude-fable-5-2").in).toBe(8);
    expect(modelRates("claude-fable-5-1").cr).toBe(0.25);
    expect(modelRates("claude-opus-4-1").in).toBe(15);
    expect(modelRates("claude-opus-4-20250514").in).toBe(15);
    expect(modelRates("claude-opus-4-5").in).toBe(5);
    expect(modelRates("claude-haiku-5-5").in).toBe(0.1);
    expect(modelRates("claude-haiku-4-5").in).toBe(1);
  });

  it("is case-insensitive", () => {
    expect(modelRates("CLAUDE-SONNET-5-5").in).toBe(2);
  });

  it("switches DeepSeek rates by peak window", () => {
    expect(modelRates("deepseek-flash", PEAK).in).toBe(0.3);
    expect(modelRates("deepseek-flash", OFF_PEAK).in).toBe(0.15);
    expect(modelRates("deepseek-v4-pro", PEAK).in).toBe(1.32);
    expect(modelRates("deepseek-v4-pro", OFF_PEAK).in).toBe(0.66);
  });

  it("bills DeepSeek cache writes at the input rate", () => {
    expect(modelRates("deepseek-flash", PEAK).cw).toBe(0.3);
    expect(modelRates("deepseek-v4-pro", PEAK).cw).toBe(1.32);
  });
});

describe("isDeepSeekPeak", () => {
  it("covers the two weekday windows", () => {
    expect(isDeepSeekPeak(Date.parse("2026-09-15T01:00:00Z"))).toBe(true);
    expect(isDeepSeekPeak(Date.parse("2026-09-15T04:00:00Z"))).toBe(false);
    expect(isDeepSeekPeak(Date.parse("2026-09-15T08:00:00Z"))).toBe(true);
    expect(isDeepSeekPeak(Date.parse("2026-09-15T10:00:00Z"))).toBe(false);
  });

  it("treats weekends as off-peak", () => {
    expect(isDeepSeekPeak(Date.parse("2026-09-19T02:00:00Z"))).toBe(false);
  });
});

describe("usageCost", () => {
  it("prices each token class", () => {
    expect(
      usageCost({ model: "deepseek-flash", input_tokens: 1_000_000 }, PEAK),
    ).toBeCloseTo(0.3);
    expect(
      usageCost({ model: "deepseek-flash", output_tokens: 1_000_000 }, PEAK),
    ).toBeCloseTo(1.2);
    expect(
      usageCost(
        { model: "deepseek-flash", cache_read_input_tokens: 10_000_000 },
        PEAK,
      ),
    ).toBeCloseTo(0.06);
    expect(
      usageCost(
        { model: "deepseek-flash", cache_creation_input_tokens: 1_000_000 },
        PEAK,
      ),
    ).toBeCloseTo(0.3);
  });
});

describe("deepSeekUsageCost", () => {
  it("prices each entry by its own model family", () => {
    const cost = deepSeekUsageCost(
      [
        { model: "deepseek-flash", input_tokens: 1_000_000 },
        { model: "deepseek-v4-pro", input_tokens: 1_000_000 },
      ],
      new Date(PEAK),
    );
    expect(cost).toBeCloseTo(1.62);
  });

  it("halves the rate off-peak", () => {
    const cost = deepSeekUsageCost(
      [{ model: "deepseek-flash", input_tokens: 1_000_000 }],
      new Date(OFF_PEAK),
    );
    expect(cost).toBeCloseTo(0.15);
  });
});
