import { describe, expect, it, vi } from "vitest";
import {
  formatAgentRow,
  register,
} from "../../../../plugins/statusline/hooks/register";
import type {
  RowProps,
  TokenUsage,
} from "../../../../plugins/statusline/hooks/register";

// These escape sequences are part of `formatAgentRow`'s observable contract.
// A rewrite must emit byte-identical output, colors included — hence they are
// pinned here as literals rather than imported from the module.
const RED = "\x1b[91m";
const ORANGE = "\x1b[38;5;208m";
const YELLOW = "\x1b[93m";
const BLUE = "\x1b[94m";
const GREEN = "\x1b[32m";
const DIM = "\x1b[2m";
const RST = "\x1b[0m";

describe("formatAgentRow — name, type, status, label", () => {
  it("renders the bare minimum for an empty props object", () => {
    expect(formatAgentRow({})).toBe("agent  · unknown  ⚡?");
  });

  it("renders only the name", () => {
    expect(formatAgentRow({ name: "bob" })).toBe("bob  · unknown  ⚡?");
  });

  it("appends a dimmed type when it differs from the name", () => {
    expect(formatAgentRow({ name: "bob", type: "general-purpose" })).toBe(
      `bob ${DIM}(general-purpose)${RST}  · unknown  ⚡?`,
    );
  });

  it("omits the type when it equals the name", () => {
    expect(formatAgentRow({ name: "x", type: "x" })).toBe(
      "x  · unknown  ⚡?",
    );
  });

  // Documents current behavior: the type-suffix check compares against the raw
  // `props.name`, so a type without a name renders the type twice.
  it("renders type twice when name is absent", () => {
    expect(formatAgentRow({ type: "general-purpose" })).toBe(
      `general-purpose ${DIM}(general-purpose)${RST}  · unknown  ⚡?`,
    );
  });

  it("renders type twice when name is an empty string", () => {
    expect(formatAgentRow({ name: "", type: "general-purpose" })).toBe(
      `general-purpose ${DIM}(general-purpose)${RST}  · unknown  ⚡?`,
    );
  });

  it("maps running status to ▶", () => {
    expect(formatAgentRow({ name: "a", status: "running" })).toBe(
      "a  ▶ running  ⚡?",
    );
  });

  it("maps completed status to ✓", () => {
    expect(formatAgentRow({ name: "a", status: "completed" })).toBe(
      "a  ✓ completed  ⚡?",
    );
  });

  it("maps failed status to ✗", () => {
    expect(formatAgentRow({ name: "a", status: "failed" })).toBe(
      "a  ✗ failed  ⚡?",
    );
  });

  it("maps pending status to …", () => {
    expect(formatAgentRow({ name: "a", status: "pending" })).toBe(
      "a  … pending  ⚡?",
    );
  });

  it("falls back to · for unknown status and echoes the text", () => {
    expect(formatAgentRow({ name: "a", status: "idle" })).toBe(
      "a  · idle  ⚡?",
    );
  });

  it("lowercases the status text", () => {
    expect(formatAgentRow({ name: "a", status: "RUNNING" })).toBe(
      "a  ▶ running  ⚡?",
    );
  });

  it("treats an empty status as unknown", () => {
    expect(formatAgentRow({ name: "a", status: "" })).toBe(
      "a  · unknown  ⚡?",
    );
  });

  it("renders a dimmed label", () => {
    expect(formatAgentRow({ name: "a", label: "review" })).toBe(
      `a  · unknown  ${DIM}review${RST}  ⚡?`,
    );
  });

  it("falls back to description when label is absent", () => {
    expect(formatAgentRow({ name: "a", description: "desc text" })).toBe(
      `a  · unknown  ${DIM}desc text${RST}  ⚡?`,
    );
  });

  it("prefers label over description", () => {
    expect(
      formatAgentRow({ name: "a", label: "L", description: "D" }),
    ).toBe(`a  · unknown  ${DIM}L${RST}  ⚡?`);
  });

  it("falls back to description when label is an empty string", () => {
    expect(formatAgentRow({ name: "a", label: "", description: "D" })).toBe(
      `a  · unknown  ${DIM}D${RST}  ⚡?`,
    );
  });
});

describe("formatAgentRow — effort and model", () => {
  it("renders a given effort", () => {
    expect(formatAgentRow({ name: "a", effort: "high" })).toBe(
      "a  · unknown  ⚡high",
    );
  });

  it("renders ? for an empty effort", () => {
    expect(formatAgentRow({ name: "a", effort: "" })).toBe(
      "a  · unknown  ⚡?",
    );
  });

  it("renders 0 for a numeric zero effort", () => {
    expect(formatAgentRow({ name: "a", effort: 0 })).toBe(
      "a  · unknown  ⚡0",
    );
  });

  it("renders a numeric effort", () => {
    expect(formatAgentRow({ name: "a", effort: 2 })).toBe(
      "a  · unknown  ⚡2",
    );
  });

  it("labels claude-sonnet-5-5", () => {
    expect(formatAgentRow({ name: "a", model: "claude-sonnet-5-5" })).toBe(
      "a  · unknown  Claude Sonnet 5.5 ⚡?",
    );
  });

  it("labels claude-opus-5-5", () => {
    expect(formatAgentRow({ name: "a", model: "claude-opus-5-5" })).toBe(
      "a  · unknown  Claude Opus 5.5 ⚡?",
    );
  });

  it("labels claude-haiku-5-5", () => {
    expect(formatAgentRow({ name: "a", model: "claude-haiku-5-5" })).toBe(
      "a  · unknown  Claude Haiku 5.5 ⚡?",
    );
  });

  it("joins dotted numeric segments", () => {
    expect(formatAgentRow({ name: "a", model: "claude-3-5-sonnet" })).toBe(
      "a  · unknown  Claude 3.5 Sonnet ⚡?",
    );
  });

  it("drops a trailing build/date suffix", () => {
    expect(
      formatAgentRow({ name: "a", model: "claude-sonnet-5-5-20250915" }),
    ).toBe("a  · unknown  Claude Sonnet 5.5 ⚡?");
  });

  it("drops a trailing date suffix on a dotted name", () => {
    expect(
      formatAgentRow({ name: "a", model: "claude-3-7-sonnet-20250219" }),
    ).toBe("a  · unknown  Claude 3.7 Sonnet ⚡?");
  });

  it("drops a trailing date suffix leaving only the family", () => {
    expect(formatAgentRow({ name: "a", model: "claude-opus-20250219" })).toBe(
      "a  · unknown  Claude Opus ⚡?",
    );
  });

  it("labels claude-opus-4-1", () => {
    expect(formatAgentRow({ name: "a", model: "claude-opus-4-1" })).toBe(
      "a  · unknown  Claude Opus 4.1 ⚡?",
    );
  });

  it("is case-insensitive on the model id", () => {
    expect(formatAgentRow({ name: "a", model: "CLAUDE-SONNET-5-5" })).toBe(
      "a  · unknown  Claude Sonnet 5.5 ⚡?",
    );
  });

  it("labels a bare claude id", () => {
    expect(formatAgentRow({ name: "a", model: "claude" })).toBe(
      "a  · unknown  Claude ⚡?",
    );
  });

  it("labels claude-5", () => {
    expect(formatAgentRow({ name: "a", model: "claude-5" })).toBe(
      "a  · unknown  Claude 5 ⚡?",
    );
  });

  it("labels claude-5-1", () => {
    expect(formatAgentRow({ name: "a", model: "claude-5-1" })).toBe(
      "a  · unknown  Claude 5.1 ⚡?",
    );
  });

  it("falls back to [unknown model] for a non-claude id", () => {
    expect(formatAgentRow({ name: "a", model: "gpt-4o" })).toBe(
      "a  · unknown  [unknown model] ⚡?",
    );
  });

  it("falls back to [unknown model] for a numeric id", () => {
    expect(formatAgentRow({ name: "a", model: "123" })).toBe(
      "a  · unknown  [unknown model] ⚡?",
    );
  });
});

describe("formatAgentRow — deepseek models", () => {
  it("labels deepseek-v4-pro", () => {
    expect(formatAgentRow({ name: "a", model: "deepseek-v4-pro" })).toBe(
      "a  · unknown  DeepSeek V4 Pro ⚡?",
    );
  });

  it("labels deepseek-flash", () => {
    expect(formatAgentRow({ name: "a", model: "deepseek-flash" })).toBe(
      "a  · unknown  DeepSeek Flash ⚡?",
    );
  });

  it("labels the legacy deepseek-chat alias", () => {
    expect(formatAgentRow({ name: "a", model: "deepseek-chat" })).toBe(
      "a  · unknown  DeepSeek Chat ⚡?",
    );
  });

  it("labels the legacy deepseek-reasoner alias", () => {
    expect(formatAgentRow({ name: "a", model: "deepseek-reasoner" })).toBe(
      "a  · unknown  DeepSeek Reasoner ⚡?",
    );
  });

  it("labels a bare deepseek id", () => {
    expect(formatAgentRow({ name: "a", model: "deepseek" })).toBe(
      "a  · unknown  DeepSeek ⚡?",
    );
  });

  it("is case-insensitive on the deepseek id", () => {
    expect(formatAgentRow({ name: "a", model: "DEEPSEEK-V4-PRO" })).toBe(
      "a  · unknown  DeepSeek V4 Pro ⚡?",
    );
  });
});

describe("formatAgentRow — context usage", () => {
  it("omits the context part when tokenCount is missing", () => {
    expect(formatAgentRow({ name: "a", contextWindowSize: 100 })).toBe(
      "a  · unknown  ⚡?",
    );
  });

  it("omits the context part when contextWindowSize is missing", () => {
    expect(formatAgentRow({ name: "a", tokenCount: 5 })).toBe(
      "a  · unknown  ⚡?",
    );
  });

  it("omits the context part when contextWindowSize is zero", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 5, contextWindowSize: 0 }),
    ).toBe("a  · unknown  ⚡?");
  });

  it("omits the context part when contextWindowSize is negative", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 5, contextWindowSize: -100 }),
    ).toBe("a  · unknown  ⚡?");
  });

  it("omits the context part when tokenCount is not a number", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: "5" as unknown as number,
        contextWindowSize: 100,
      }),
    ).toBe("a  · unknown  ⚡?");
  });

  it("colors 0 tokens green", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 0, contextWindowSize: 1_000_000 }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}0%${RST} 0/1.0M`);
  });

  it("colors 100k tokens green", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 100_000,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}10%${RST} 100k/1.0M`);
  });

  it("colors 100001 tokens blue", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 100_001,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${BLUE}10%${RST} 100k/1.0M`);
  });

  it("colors 150k tokens blue", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 150_000,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${BLUE}15%${RST} 150k/1.0M`);
  });

  it("colors 150001 tokens yellow", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 150_001,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${YELLOW}15%${RST} 150k/1.0M`);
  });

  it("colors 250k tokens yellow", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 250_000,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${YELLOW}25%${RST} 250k/1.0M`);
  });

  it("colors 250001 tokens orange", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 250_001,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${ORANGE}25%${RST} 250k/1.0M`);
  });

  it("colors 300k tokens orange", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 300_000,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${ORANGE}30%${RST} 300k/1.0M`);
  });

  it("colors 300001 tokens red", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 300_001,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${RED}30%${RST} 300k/1.0M`);
  });

  it("colors by absolute tokens, not percentage", () => {
    // 16% of 1M is 160k tokens: yellow, though the percentage is low.
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 160_000,
        contextWindowSize: 1_000_000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${YELLOW}16%${RST} 160k/1.0M`);
  });

  it("rounds a fractional percentage half up", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 1, contextWindowSize: 200 }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}1%${RST} 1/200`);
  });

  it("formats 1000 tokens as 1k", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 1000,
        contextWindowSize: 1000000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}0%${RST} 1k/1.0M`);
  });

  it("rounds 1499 tokens down to 1k", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 1499,
        contextWindowSize: 1000000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}0%${RST} 1k/1.0M`);
  });

  it("rounds 1500 tokens up to 2k", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 1500,
        contextWindowSize: 1000000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}0%${RST} 2k/1.0M`);
  });

  it("formats 999999 tokens as 1000k", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 999999,
        contextWindowSize: 1000000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${RED}100%${RST} 1000k/1.0M`);
  });

  it("formats 1000000 tokens as 1.0M", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 1000000,
        contextWindowSize: 1000000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${RED}100%${RST} 1.0M/1.0M`);
  });

  it("formats 1500000 tokens as 1.5M", () => {
    expect(
      formatAgentRow({
        name: "a",
        tokenCount: 1500000,
        contextWindowSize: 1000000,
      }),
    ).toBe(`a  · unknown  ⚡?  ${RED}150%${RST} 1.5M/1.0M`);
  });
});

describe("formatAgentRow — deepseek context thresholds", () => {
  const deepseekRow = (tokenCount: number): RowProps => ({
    name: "a",
    model: "deepseek-flash",
    tokenCount,
    contextWindowSize: 1_000_000,
  });

  it("colors 128k tokens green", () => {
    expect(formatAgentRow(deepseekRow(128_000))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${GREEN}13%${RST} 128k/1.0M`,
    );
  });

  it("colors 128001 tokens blue", () => {
    expect(formatAgentRow(deepseekRow(128_001))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${BLUE}13%${RST} 128k/1.0M`,
    );
  });

  it("colors 150k tokens blue", () => {
    expect(formatAgentRow(deepseekRow(150_000))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${BLUE}15%${RST} 150k/1.0M`,
    );
  });

  it("colors 150001 tokens yellow", () => {
    expect(formatAgentRow(deepseekRow(150_001))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${YELLOW}15%${RST} 150k/1.0M`,
    );
  });

  it("colors 200k tokens yellow", () => {
    expect(formatAgentRow(deepseekRow(200_000))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${YELLOW}20%${RST} 200k/1.0M`,
    );
  });

  it("colors 200001 tokens orange", () => {
    expect(formatAgentRow(deepseekRow(200_001))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${ORANGE}20%${RST} 200k/1.0M`,
    );
  });

  it("colors 350k tokens orange", () => {
    expect(formatAgentRow(deepseekRow(350_000))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${ORANGE}35%${RST} 350k/1.0M`,
    );
  });

  it("colors 350001 tokens red", () => {
    expect(formatAgentRow(deepseekRow(350_001))).toBe(
      `a  · unknown  DeepSeek Flash ⚡?  ${RED}35%${RST} 350k/1.0M`,
    );
  });

  it("picks thresholds by model family", () => {
    const claudeRow: RowProps = {
      name: "a",
      model: "claude-sonnet-5-5",
      tokenCount: 110_000,
      contextWindowSize: 1_000_000,
    };
    expect(formatAgentRow(claudeRow)).toContain(`${BLUE}11%`);
    expect(formatAgentRow({ ...claudeRow, model: "deepseek-flash" })).toContain(
      `${GREEN}11%`,
    );
  });
});

describe("formatAgentRow — cost", () => {
  it("omits cost when absent", () => {
    expect(formatAgentRow({ name: "a" })).toBe("a  · unknown  ⚡?");
  });

  it("omits cost when usd is zero", () => {
    expect(formatAgentRow({ name: "a", cost: { usd: 0 } })).toBe(
      "a  · unknown  ⚡?",
    );
  });

  it("omits cost when usd is negative", () => {
    expect(formatAgentRow({ name: "a", cost: { usd: -1 } })).toBe(
      "a  · unknown  ⚡?",
    );
  });

  it("omits cost when the usd field is missing", () => {
    expect(formatAgentRow({ name: "a", cost: {} })).toBe(
      "a  · unknown  ⚡?",
    );
  });

  it("renders a half-dollar cost", () => {
    expect(formatAgentRow({ name: "a", cost: { usd: 0.5 } })).toBe(
      "a  · unknown  ⚡?  💳 $0.50",
    );
  });

  it("rounds a cost to two decimals", () => {
    expect(formatAgentRow({ name: "a", cost: { usd: 1.234 } })).toBe(
      "a  · unknown  ⚡?  💳 $1.23",
    );
  });

  it("renders a whole-dollar cost with two decimals", () => {
    expect(formatAgentRow({ name: "a", cost: { usd: 5 } })).toBe(
      "a  · unknown  ⚡?  💳 $5.00",
    );
  });

  it("renders a sub-cent cost as $0.00", () => {
    expect(formatAgentRow({ name: "a", cost: { usd: 0.004 } })).toBe(
      "a  · unknown  ⚡?  💳 $0.00",
    );
  });
});

describe("formatAgentRow — deepseek pricing", () => {
  // 2026-09-15 is a Tuesday; 02:00Z is in the 01:00–04:00 peak window.
  const PEAK = new Date("2026-09-15T02:00:00Z");
  const OFF_PEAK = new Date("2026-09-15T12:00:00Z");

  const tokenUsage = (overrides: Partial<TokenUsage> = {}): TokenUsage => ({
    model: "deepseek-flash",
    input_tokens: 0,
    output_tokens: 0,
    cache_read_input_tokens: 0,
    cache_creation_input_tokens: 0,
    ...overrides,
  });

  it("prices flash input at the peak rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ input_tokens: 1_000_000 })],
          cost: { usd: 99 },
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.30");
  });

  it("halves the flash price off-peak", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ input_tokens: 1_000_000 })],
        },
        OFF_PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.15");
  });

  it("prices flash output at the peak rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ output_tokens: 1_000_000 })],
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $1.20");
  });

  it("prices flash cache reads at the peak cache-hit rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ cache_read_input_tokens: 10_000_000 })],
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.06");
  });

  it("prices flash cache reads at the off-peak cache-hit rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ cache_read_input_tokens: 10_000_000 })],
        },
        OFF_PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.03");
  });

  it("prices pro cache reads at the peak cache-hit rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-v4-pro",
          usage: [
            tokenUsage({
              model: "deepseek-v4-pro",
              cache_read_input_tokens: 10_000_000,
            }),
          ],
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek V4 Pro ⚡?  💳 $0.44");
  });

  it("prices pro cache reads at the off-peak cache-hit rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-v4-pro",
          usage: [
            tokenUsage({
              model: "deepseek-v4-pro",
              cache_read_input_tokens: 10_000_000,
            }),
          ],
        },
        OFF_PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek V4 Pro ⚡?  💳 $0.22");
  });

  it("prices flash output at the off-peak rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ output_tokens: 1_000_000 })],
        },
        OFF_PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.60");
  });

  it("prices pro output at the peak rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-v4-pro",
          usage: [
            tokenUsage({ model: "deepseek-v4-pro", output_tokens: 1_000_000 }),
          ],
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek V4 Pro ⚡?  💳 $3.96");
  });

  it("prices pro input at the off-peak rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-v4-pro",
          usage: [
            tokenUsage({ model: "deepseek-v4-pro", input_tokens: 1_000_000 }),
          ],
        },
        OFF_PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek V4 Pro ⚡?  💳 $0.66");
  });

  it("prices pro input at the peak rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-v4-pro",
          usage: [tokenUsage({ model: "deepseek-v4-pro", input_tokens: 1_000_000 })],
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek V4 Pro ⚡?  💳 $1.32");
  });

  it("prices pro output at the off-peak rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-v4-pro",
          usage: [tokenUsage({ model: "deepseek-v4-pro", output_tokens: 1_000_000 })],
        },
        OFF_PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek V4 Pro ⚡?  💳 $1.98");
  });

  it("bills cache writes at the cache-miss rate", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-v4-pro",
          usage: [
            tokenUsage({
              model: "deepseek-v4-pro",
              cache_creation_input_tokens: 1_000_000,
            }),
          ],
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek V4 Pro ⚡?  💳 $1.32");
  });

  it("sums entries and prices each by its own model", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [
            tokenUsage({ input_tokens: 1_000_000 }),
            tokenUsage({ model: "deepseek-v4-pro", input_tokens: 1_000_000 }),
          ],
        },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $1.62");
  });

  it("treats weekends as off-peak", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ input_tokens: 1_000_000 })],
        },
        new Date("2026-09-20T02:00:00Z"), // Sunday
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.15");
  });

  it("treats the 04:00 boundary as off-peak", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ input_tokens: 1_000_000 })],
        },
        new Date("2026-09-15T04:00:00Z"),
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.15");
  });

  it("treats 08:00 as peak", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ input_tokens: 1_000_000 })],
        },
        new Date("2026-09-15T08:00:00Z"),
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.30");
  });

  it("treats the 10:00 boundary as off-peak", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ input_tokens: 1_000_000 })],
        },
        new Date("2026-09-15T10:00:00Z"),
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.15");
  });

  it("treats Saturday as off-peak", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "deepseek-flash",
          usage: [tokenUsage({ input_tokens: 1_000_000 })],
        },
        new Date("2026-09-19T02:00:00Z"), // Saturday
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $0.15");
  });

  it("keeps the engine cost for non-deepseek usage", () => {
    expect(
      formatAgentRow(
        {
          name: "a",
          model: "claude-sonnet-5-5",
          usage: [tokenUsage({ model: "claude-sonnet-5-5", input_tokens: 1_000_000 })],
          cost: { usd: 1.25 },
        },
        PEAK,
      ),
    ).toBe("a  · unknown  Claude Sonnet 5.5 ⚡?  💳 $1.25");
  });

  it("keeps the engine cost when usage is empty", () => {
    expect(
      formatAgentRow(
        { name: "a", model: "deepseek-flash", usage: [], cost: { usd: 1.25 } },
        PEAK,
      ),
    ).toBe("a  · unknown  DeepSeek Flash ⚡?  💳 $1.25");
  });
});

describe("formatAgentRow — full output", () => {
  it("combines every section in order", () => {
    expect(
      formatAgentRow({
        name: "Code reviewer",
        type: "general-purpose",
        status: "completed",
        label: "review",
        model: "claude-sonnet-5-5",
        effort: "medium",
        tokenCount: 123456,
        contextWindowSize: 200000,
        cost: { usd: 1.25 },
      }),
    ).toBe(
      `Code reviewer ${DIM}(general-purpose)${RST}  ✓ completed  ${DIM}review${RST}  Claude Sonnet 5.5 ⚡medium  ${BLUE}62%${RST} 123k/200k  💳 $1.25`,
    );
  });

  it("combines pending status, context, and cost", () => {
    expect(
      formatAgentRow({
        name: "agent",
        status: "pending",
        tokenCount: 900,
        contextWindowSize: 1000,
        cost: { usd: 2.5 },
      }),
    ).toBe(
      `agent  … pending  ⚡?  ${RED}90%${RST} 900/1k  💳 $2.50`,
    );
  });
});

describe("register", () => {
  function agentRowHandler(): (
    $: unknown,
    e: { props: RowProps; [k: string]: unknown },
    next: (result: unknown) => void,
  ) => void {
    const on = vi.fn();
    (register as unknown as (on: (...args: unknown[]) => unknown) => void)(on);

    const call = on.mock.calls.find(
      ([event, matcher]) =>
        event === "ui.render" &&
        (matcher as { component?: string } | undefined)?.component === "AgentRow",
    );
    expect(call).toBeDefined();
    return call?.[2] as (
      $: unknown,
      e: { props: RowProps; [k: string]: unknown },
      next: (result: unknown) => void,
    ) => void;
  }

  it("registers a ui.render hook for the AgentRow component", () => {
    const on = vi.fn();
    (register as unknown as (on: (...args: unknown[]) => unknown) => void)(on);

    expect(on).toHaveBeenCalledWith(
      "ui.render",
      { component: "AgentRow" },
      expect.any(Function),
    );
  });

  it("derives body from row props and preserves other event fields", () => {
    const handler = agentRowHandler();
    const props: RowProps = { name: "bob", status: "running" };
    const next = vi.fn();
    handler({}, { props, extra: "keep" }, next);

    expect(next).toHaveBeenCalledTimes(1);
    expect(next).toHaveBeenCalledWith({
      extra: "keep",
      props: { ...props, body: formatAgentRow(props) },
    });
  });
});
