import { describe, expect, it } from "vitest";
import {
  budgetColor,
  buildDetailRow,
  buildMainRow,
  fitSegments,
  formatDuration,
  segmentsText,
} from "../../../plugins/statusline/hooks/bar";
import type { StatuslineSnapshot } from "../../../plugins/statusline/types";

function snapshot(
  overrides: Partial<StatuslineSnapshot> = {},
): StatuslineSnapshot {
  return {
    version: 1,
    model: "DeepSeek V4 Flash",
    modelId: "deepseek-flash",
    isThinking: false,
    sessionState: "idle",
    context: { tokens: 120_000, window: 400_000, percent: 30 },
    cacheReadTokens: 0,
    rateLimits: [],
    costUsd: 1.23,
    allTimeCostUsd: 4.56,
    budgetUsd: null,
    deepseekCeilingUsd: null,
    agents: { running: 0, total: 0, costUsd: 0 },
    startedAt: 0,
    turns: 0,
    branch: null,
    worktree: null,
    updatedAt: 0,
    ...overrides,
  };
}

describe("buildMainRow", () => {
  it("renders the model, context, and cost", () => {
    const text = segmentsText(buildMainRow(snapshot(), false));
    expect(text).toContain("DeepSeek V4 Flash");
    expect(text).toContain("30%");
    expect(text).toContain("120k/400k");
    expect(text).toContain("💳 $1.23 | $4.56");
  });

  it("colors the context bar by absolute tokens", () => {
    const row = buildMainRow(
      snapshot({ context: { tokens: 130_000, window: 400_000, percent: 32 } }),
      false,
    );
    expect(row.find((segment) => segment.text.includes("█"))?.color).toBe(
      "blue",
    );
  });

  it("forces a red bar at 90%", () => {
    const row = buildMainRow(
      snapshot({ context: { tokens: 10_000, window: 400_000, percent: 90 } }),
      false,
    );
    expect(row.find((segment) => segment.text.includes("█"))?.color).toBe(
      "red",
    );
  });

  it("shows --/-- before the first response", () => {
    const text = segmentsText(
      buildMainRow(snapshot({ context: { window: 0 } }), false),
    );
    expect(text).toContain("--%");
    expect(text).toContain("--/--");
  });

  it("adds effort, thinking, branch, worktree, and cache read", () => {
    const text = segmentsText(
      buildMainRow(
        snapshot({
          effort: "high",
          isThinking: true,
          branch: "main",
          worktree: "feature",
          cacheReadTokens: 12_000,
        }),
        false,
      ),
    );
    expect(text).toContain("⚡high");
    expect(text).toContain("🧠");
    expect(text).toContain("⑂ feature");
    expect(text).toContain("⎇ main");
    expect(text).toContain("♻️ 12k");
  });

  it("shows rate-limit warnings at their thresholds", () => {
    const text = segmentsText(
      buildMainRow(
        snapshot({
          rateLimits: [
            { kind: "five_hour", percentUsed: 72 },
            { kind: "seven_day", percentUsed: 42 },
          ],
        }),
        false,
      ),
    );
    expect(text).toContain("5h72%");
    expect(text).not.toContain("7d42%");
  });

  it("shows the budget and its left percentage", () => {
    const text = segmentsText(
      buildMainRow(snapshot({ budgetUsd: 10 }), false),
    );
    expect(text).toContain("/ $10 · ");
    // 10 - max(1.23, 4.56) = 5.44 of 10, rounded half up.
    expect(text).toContain("/ $10 · 54%");
  });

  it("shows the DeepSeek ceiling", () => {
    const text = segmentsText(
      buildMainRow(snapshot({ deepseekCeilingUsd: 0.42 }), false),
    );
    expect(text).toContain("⇧$0.42");
  });
});

describe("buildDetailRow", () => {
  it("shows agents, duration, turns, and the prompt cache", () => {
    const now = 4_000_000;
    const text = segmentsText(
      buildDetailRow(
        snapshot({
          agents: { running: 1, total: 2, costUsd: 0.25 },
          startedAt: now - 3_600_000,
          turns: 7,
          promptCache: { isWarm: true, expiresAt: now + 120_000, ttl: "5m" },
        }),
        now,
      ),
    );
    expect(text).toContain("🤖 1/2 $0.25");
    expect(text).toContain("⏱ 1h 0m");
    expect(text).toContain("🔄 7 turns");
    expect(text).toContain("💾 warm");
    expect(text).toContain("2m left");
  });

  it("shows a cold cache and its miss cause", () => {
    const text = segmentsText(
      buildDetailRow(
        snapshot({
          promptCache: {
            isWarm: false,
            ttl: "1h",
            missCause: "model changed",
          },
        }),
        1_000_000,
      ),
    );
    expect(text).toContain("💾 cold (model changed)");
  });

  it("shows every rate window with a reset", () => {
    const now = 1_000_000;
    const text = segmentsText(
      buildDetailRow(
        snapshot({
          rateLimits: [
            {
              kind: "five_hour",
              percentUsed: 72,
              resetsAt: new Date(now + 600_000).toISOString(),
            },
            { kind: "seven_day", percentUsed: 31 },
          ],
        }),
        now,
      ),
    );
    expect(text).toContain("⏰ 5h 72% (reset 10m)");
    expect(text).toContain("📅 7d 31%");
  });

  it("shows what the session waits on", () => {
    const text = segmentsText(
      buildDetailRow(
        snapshot({
          sessionState: "waiting",
          waitingFor: "permission prompt",
        }),
        1_000_000,
      ),
    );
    expect(text).toContain("⏸ permission prompt");
  });
});

describe("fitSegments", () => {
  it("drops optional runs from the end", () => {
    const result = fitSegments(
      [
        { text: "required" },
        { text: " optional-one", optional: true },
        { text: " optional-two", optional: true },
      ],
      // 34 chars total; dropping only the last optional leaves 21.
      25,
    );
    expect(segmentsText(result)).toBe("required optional-one");
    expect(segmentsText(result)).not.toContain("optional-two");
    expect(result).toHaveLength(2);
  });

  it("keeps required runs even when they overflow", () => {
    expect(fitSegments([{ text: "a".repeat(100) }], 10)).toHaveLength(1);
  });
});

describe("budgetColor", () => {
  it("maps remaining percent to a color", () => {
    expect(budgetColor(5)).toBe("red");
    expect(budgetColor(20)).toBe("orange");
    expect(budgetColor(40)).toBe("yellow");
    expect(budgetColor(80)).toBe("green");
  });
});

describe("formatDuration", () => {
  it("formats seconds, minutes, and hours", () => {
    expect(formatDuration(9_000)).toBe("9s");
    expect(formatDuration(120_000)).toBe("2m");
    expect(formatDuration(3_720_000)).toBe("1h 2m");
  });
});
