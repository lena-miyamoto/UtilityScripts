import { describe, expect, it, vi } from "vitest";
import {
  formatAgentRow,
  register,
} from "../../../../plugins/statusline/hooks/register";
import type { RowProps } from "../../../../plugins/statusline/hooks/register";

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

  it("colors 100% usage red", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 100, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${RED}100%${RST} 100/100`);
  });

  it("colors 81% usage red", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 81, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${RED}81%${RST} 81/100`);
  });

  it("colors 80% usage orange (threshold is exclusive)", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 80, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${ORANGE}80%${RST} 80/100`);
  });

  it("colors 66% usage orange", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 66, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${ORANGE}66%${RST} 66/100`);
  });

  it("colors 65% usage yellow", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 65, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${YELLOW}65%${RST} 65/100`);
  });

  it("colors 51% usage yellow", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 51, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${YELLOW}51%${RST} 51/100`);
  });

  it("colors 50% usage blue", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 50, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${BLUE}50%${RST} 50/100`);
  });

  it("colors 16% usage blue", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 16, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${BLUE}16%${RST} 16/100`);
  });

  it("colors 15% usage green", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 15, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}15%${RST} 15/100`);
  });

  it("colors 0% usage green", () => {
    expect(
      formatAgentRow({ name: "a", tokenCount: 0, contextWindowSize: 100 }),
    ).toBe(`a  · unknown  ⚡?  ${GREEN}0%${RST} 0/100`);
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
      `Code reviewer ${DIM}(general-purpose)${RST}  ✓ completed  ${DIM}review${RST}  Claude Sonnet 5.5 ⚡medium  ${YELLOW}62%${RST} 123k/200k  💳 $1.25`,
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
  it("registers a ui.render hook for the AgentRow component", () => {
    const on = vi.fn();
    (register as unknown as (on: (...args: unknown[]) => unknown) => void)(on);

    expect(on).toHaveBeenCalledTimes(1);
    expect(on).toHaveBeenCalledWith(
      "ui.render",
      { component: "AgentRow" },
      expect.any(Function),
    );
  });

  it("derives body from row props and preserves other event fields", () => {
    const on = vi.fn();
    (register as unknown as (on: (...args: unknown[]) => unknown) => void)(on);

    const handler = on.mock.calls[0][2] as (
      $: unknown,
      e: { props: RowProps; [k: string]: unknown },
      next: (result: unknown) => void,
    ) => void;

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
