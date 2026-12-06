/**
 * Per-model pricing and display helpers shared by the main bar and the
 * subagent rows.
 *
 * Rates are US dollars per million tokens: input, output, cache write and
 * cache read. DeepSeek switches between peak and off-peak by request time.
 */

export type ModelRates = { in: number; out: number; cw: number; cr: number };

export type TokenUsage = {
  model?: string;
  input_tokens?: number;
  output_tokens?: number;
  cache_creation_input_tokens?: number;
  cache_read_input_tokens?: number;
};

export type ContextColor = "green" | "blue" | "yellow" | "orange" | "red";

/**
 * A `ContextColor` as a color string the engine's `Text` accepts.
 *
 * A bare ANSI name such as `"green"` is not a theme key, so the engine
 * resolves it to no color and the run draws in the terminal's default color.
 * Hex is the portable form every surface and renderer understands; the values
 * match the engine's own red/blue/green/yellow/orange accents.
 */
export const CONTEXT_COLOR: Record<ContextColor, string> = {
  green: "#16a34a",
  blue: "#6a9bcc",
  yellow: "#ca8a04",
  orange: "#d97757",
  red: "#dc2626",
};

const ZERO: ModelRates = { in: 0, out: 0, cw: 0, cr: 0 };

// Source: https://platform.claude.com/docs/en/about-claude/pricing
const FABLE5_2: ModelRates = { in: 8, out: 40, cw: 10, cr: 0.2 };
const FABLE5_1: ModelRates = { in: 10, out: 50, cw: 12.5, cr: 0.25 };
const FABLE5: ModelRates = { in: 10, out: 50, cw: 12.5, cr: 1 };
const OPUS5_5: ModelRates = { in: 4, out: 20, cw: 5, cr: 0.2 };
const OPUS5: ModelRates = { in: 5, out: 25, cw: 6.25, cr: 0.5 };
const OPUS4_LEGACY: ModelRates = { in: 15, out: 75, cw: 18.75, cr: 1.5 };
const SONNET5_5: ModelRates = { in: 2, out: 10, cw: 2.5, cr: 0.1 };
const SONNET5: ModelRates = { in: 2, out: 10, cw: 2.5, cr: 0.2 };
const SONNET4: ModelRates = { in: 3, out: 15, cw: 3.75, cr: 0.3 };
// Haiku 5.5: the >100k-token tier is not modeled.
const HAIKU5: ModelRates = { in: 0.1, out: 0.5, cw: 0.125, cr: 0.01 };
const HAIKU4: ModelRates = { in: 1, out: 5, cw: 1.25, cr: 0.1 };
const HAIKU3: ModelRates = { in: 0.8, out: 4, cw: 1, cr: 0.08 };

// Source: https://api-docs.deepseek.com/quick_start/pricing
const DEEPSEEK_FLASH_PEAK: ModelRates = { in: 0.3, out: 1.2, cw: 0.3, cr: 0.006 };
const DEEPSEEK_FLASH_OFF: ModelRates = { in: 0.15, out: 0.6, cw: 0.15, cr: 0.003 };
const DEEPSEEK_PRO_PEAK: ModelRates = { in: 1.32, out: 3.96, cw: 1.32, cr: 0.044 };
const DEEPSEEK_PRO_OFF: ModelRates = { in: 0.66, out: 1.98, cw: 0.66, cr: 0.022 };

/**
 * DeepSeek peak: 01:00-04:00 and 06:00-10:00 UTC, Monday through Friday.
 * Chinese public holidays are off-peak; they are not modeled.
 */
export function isDeepSeekPeak(tsMs?: number | null, now = Date.now()): boolean {
  const ms = tsMs ?? now;
  const date = new Date(ms);
  if (Number.isNaN(date.getTime())) return false;

  const weekday = date.getUTCDay();
  if (weekday === 0 || weekday === 6) return false;

  const hour =
    date.getUTCHours() + date.getUTCMinutes() / 60 + date.getUTCSeconds() / 3600;
  return (hour >= 1 && hour < 4) || (hour >= 6 && hour < 10);
}

function deepSeekRates(tsMs: number | null | undefined, pro: boolean): ModelRates {
  const peak = isDeepSeekPeak(tsMs);
  if (pro) return peak ? DEEPSEEK_PRO_PEAK : DEEPSEEK_PRO_OFF;
  return peak ? DEEPSEEK_FLASH_PEAK : DEEPSEEK_FLASH_OFF;
}

/** Parses an ISO-8601 timestamp to epoch ms; a timezone-less value is UTC. */
export function parseTimestampMs(value: unknown): number | null {
  if (typeof value !== "string" || value === "") return null;
  const text = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(value) ? value : `${value}Z`;
  const ms = Date.parse(text);
  return Number.isNaN(ms) ? null : ms;
}

export function isDeepSeekModel(model: unknown): boolean {
  return String(model ?? "").toLowerCase().includes("deepseek");
}

/** Per-model rates; `tsMs` selects the DeepSeek peak or off-peak window. */
export function modelRates(rawModel: unknown, tsMs?: number | null): ModelRates {
  const model = String(rawModel ?? "").toLowerCase();
  if (model === "" || model === "<synthetic>") return ZERO;

  if (
    model.startsWith("claude-fable-5.2") ||
    model.startsWith("claude-fable-5-2") ||
    model.startsWith("claude-mythos-5.2") ||
    model.startsWith("claude-mythos-5-2")
  ) {
    return FABLE5_2;
  }
  if (
    model.startsWith("claude-fable-5.1") ||
    model.startsWith("claude-fable-5-1") ||
    model.startsWith("claude-mythos-5.1") ||
    model.startsWith("claude-mythos-5-1")
  ) {
    return FABLE5_1;
  }
  if (model.startsWith("claude-fable-5") || model.startsWith("claude-mythos-5")) {
    return FABLE5;
  }
  if (model.startsWith("claude-opus-5.5") || model.startsWith("claude-opus-5-5")) {
    return OPUS5_5;
  }
  if (model.startsWith("claude-opus-5")) return OPUS5;

  // Retired Opus 4.0/4.1: bare `claude-opus-4`, dotted/dashed 4.1, and the
  // date-suffixed 2025 build. Current 4.5-4.8 fall through to OPUS5.
  if (
    model === "claude-opus-4" ||
    model.startsWith("claude-opus-4.1") ||
    model.startsWith("claude-opus-4-1") ||
    model.startsWith("claude-opus-4-2")
  ) {
    return OPUS4_LEGACY;
  }
  if (model.startsWith("claude-opus-4")) return OPUS5;
  if (model.startsWith("claude-sonnet-5.5") || model.startsWith("claude-sonnet-5-5")) {
    return SONNET5_5;
  }
  if (model.startsWith("claude-sonnet-5")) return SONNET5;
  if (model.startsWith("claude-sonnet-4")) return SONNET4;
  if (model.startsWith("claude-haiku-5")) return HAIKU5;
  if (model.startsWith("claude-haiku-4")) return HAIKU4;
  if (model.startsWith("claude-haiku-3")) return HAIKU3;
  if (model.startsWith("deepseek-v4-pro") || /deepseek.*pro/.test(model)) {
    return deepSeekRates(tsMs, true);
  }
  if (model.startsWith("deepseek")) return deepSeekRates(tsMs, false);
  return SONNET4;
}

/** Coerce a possibly-garbage count to a finite number, defaulting to 0. */
export function finite(value: unknown): number {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
}

/** Cost in USD of one usage record at the given timestamp. */
export function usageCost(usage: TokenUsage, tsMs?: number | null): number {
  const rates = modelRates(usage.model, tsMs);
  return (
    (finite(usage.input_tokens) * rates.in +
      finite(usage.output_tokens) * rates.out +
      finite(usage.cache_creation_input_tokens) * rates.cw +
      finite(usage.cache_read_input_tokens) * rates.cr) *
    1e-6
  );
}

/**
 * Re-prices a DeepSeek-only usage list entry by entry. Peak or off-peak is
 * chosen at the call, because a usage list carries no per-request timestamp.
 */
export function deepSeekUsageCost(
  usage: readonly TokenUsage[],
  now: Date | number = new Date(),
): number {
  const tsMs = now instanceof Date ? now.getTime() : now;
  let total = 0;
  for (const entry of usage) total += usageCost(entry, tsMs);
  return total;
}

/**
 * An agent's spend: re-priced from `usage` when every entry is DeepSeek, else
 * the engine's `cost.usd`. A mixed list keeps the engine total, so its DeepSeek
 * entries are not re-priced. Peak or off-peak is chosen at the call because an
 * agent's usage carries no per-request timestamp, so a finished agent near a
 * window boundary may use the wrong rate.
 */
export function agentUsageCost(
  usage: readonly TokenUsage[] | undefined,
  engineCostUsd: number | undefined,
  now: Date | number = new Date(),
): number {
  const entries = usage ?? [];
  if (
    entries.length > 0 &&
    entries.every((entry) => isDeepSeekModel(entry.model))
  ) {
    return deepSeekUsageCost(entries, now);
  }
  return engineCostUsd ?? 0;
}

// Context-usage color limits in tokens: each color covers usage up to its
// limit; usage beyond the last limit is red. DeepSeek uses its own limits.
const CLAUDE_CONTEXT_TOKEN_LIMITS: ReadonlyArray<readonly [number, ContextColor]> = [
  [100_000, "green"],
  [150_000, "blue"],
  [250_000, "yellow"],
  [300_000, "orange"],
];
const DEEPSEEK_CONTEXT_TOKEN_LIMITS: ReadonlyArray<readonly [number, ContextColor]> = [
  [128_000, "green"],
  [150_000, "blue"],
  [200_000, "yellow"],
  [350_000, "orange"],
];

/** Usage color by absolute token count; unparseable counts as 0. */
export function contextColor(tokens: unknown, deepseek: boolean): ContextColor {
  let n = 0;
  if (tokens !== null && tokens !== undefined && tokens !== "") {
    n = Number(tokens);
    if (Number.isNaN(n)) n = 0;
  }
  const limits = deepseek
    ? DEEPSEEK_CONTEXT_TOKEN_LIMITS
    : CLAUDE_CONTEXT_TOKEN_LIMITS;
  for (const [limit, color] of limits) {
    if (n <= limit) return color;
  }
  return "red";
}

/** `floor(x + 0.5)`: half away from zero for non-negative input. */
export function roundHalfUp(value: number): number {
  return Math.floor(value + 0.5);
}

/** Humanizes a token count; empty, missing or non-numeric becomes `--`. */
export function fmt(value: unknown): string {
  if (value === "" || value === null || value === undefined) return "--";
  const n = Number(value);
  if (!Number.isFinite(n)) return "--";
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`;
  if (n >= 1_000) return `${roundHalfUp(n / 1_000)}k`;
  if (n === Math.trunc(n)) return String(Math.trunc(n));
  return String(n);
}

/** Renders a number without a trailing `.0`. */
export function numStr(value: number): string {
  return String(value);
}

export type ContextBar = {
  color: ContextColor;
  filled: string;
  empty: string;
  percent: number;
};

/**
 * A 16-cell context bar: fill follows the used percentage, color follows the
 * absolute token count, and usage at or above 90% is red regardless.
 */
export function contextBar(
  used: unknown,
  length: number,
  tokens: unknown,
  deepseek: boolean,
): ContextBar {
  const usedInt = roundHalfUp(finite(used));
  const color: ContextColor = usedInt >= 90 ? "red" : contextColor(tokens, deepseek);
  const filledCells = Math.max(
    0,
    Math.min(length, roundHalfUp((usedInt * length) / 100)),
  );
  return {
    color,
    filled: "█".repeat(filledCells),
    empty: "░".repeat(length - filledCells),
    percent: usedInt,
  };
}
