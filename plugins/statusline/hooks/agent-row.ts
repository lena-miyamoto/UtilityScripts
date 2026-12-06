/**
 * Sub-agent row renderer for the agent panel.
 *
 * Replaces Claude Code's stock `AgentRow` line with a compact, color-coded one:
 *
 *   <name> (<type>)  <glyph> <status>  <label>  <model> ⚡<effort>  <used%> <used>/<cap>  💳 <cost>
 *
 * Every field is read straight from the row's `props`; no transcript is
 * touched. `effort` is the engine-assigned value (`⚡?` when the agent follows
 * the session), and `cost` is that agent's `/cost` ledger line, re-priced from
 * `usage` for DeepSeek.
 */
import {
  agentUsageCost,
  contextColor,
  fmt,
  isDeepSeekModel,
  roundHalfUp,
  type ContextColor,
  type TokenUsage,
} from "./pricing";

export type { TokenUsage } from "./pricing";

export type RowProps = {
  name?: string;
  type?: string;
  status?: string;
  label?: string;
  description?: string;
  model?: string;
  effort?: string | number;
  contextWindowSize?: number;
  tokenCount?: number;
  cost?: { usd?: number };
  usage?: TokenUsage[];
};

// SGR escape sequences for the styled pieces of the line.
const SGR = {
  dim: "\x1b[2m",
  reset: "\x1b[0m",
  green: "\x1b[32m",
  blue: "\x1b[94m",
  yellow: "\x1b[93m",
  orange: "\x1b[38;5;208m",
  red: "\x1b[91m",
} as const;

const SGR_BY_COLOR: Record<ContextColor, string> = {
  green: SGR.green,
  blue: SGR.blue,
  yellow: SGR.yellow,
  orange: SGR.orange,
  red: SGR.red,
};

// Glyph shown next to each lifecycle state; unknown states use a mid dot.
const STATUS_GLYPH: Record<string, string> = {
  running: "▶",
  completed: "✓",
  failed: "✗",
  pending: "…",
};
const UNKNOWN_GLYPH = "·";

const asText = (value: unknown): string =>
  value === null || value === undefined ? "" : String(value);

// Model id prefix → human family name. Anything else renders "[unknown model]".
const FAMILY_NAMES: Record<string, string> = {
  claude: "Claude",
  deepseek: "DeepSeek",
};

/**
 * "claude-sonnet-5-5" → "Claude Sonnet 5.5"; "deepseek-v4-pro" → "DeepSeek V4 Pro".
 */
function modelLabel(rawModel: unknown): string {
  const pieces = asText(rawModel).toLowerCase().split("-");
  const first = pieces[0] ?? "";
  const familyName = FAMILY_NAMES[first];
  if (familyName === undefined) return "[unknown model]";

  // Drop a trailing build/date stamp such as "20250915".
  const trailing = pieces[pieces.length - 1];
  if (
    trailing !== undefined &&
    trailing !== "" &&
    trailing.length >= 6 &&
    /^[0-9]+$/.test(trailing)
  ) {
    pieces.pop();
  }

  const words: string[] = [];
  for (const piece of pieces.slice(1)) {
    const numeric = /^[0-9]+$/.test(piece);
    const previous = words[words.length - 1];
    if (
      numeric &&
      previous !== undefined &&
      /^[0-9]+(\.[0-9]+)*$/.test(previous)
    ) {
      words[words.length - 1] = `${previous}.${piece}`;
    } else if (numeric) {
      words.push(piece);
    } else {
      words.push(piece.slice(0, 1).toUpperCase() + piece.slice(1));
    }
  }

  return [familyName, ...words].join(" ");
}

export function formatAgentRow(
  props: RowProps,
  now: Date = new Date(),
): string {
  const name = asText(props.name) || asText(props.type) || "agent";
  const status = asText(props.status).toLowerCase();
  const glyph = STATUS_GLYPH[status] ?? UNKNOWN_GLYPH;
  const caption = asText(props.label) || asText(props.description);

  let leading = name;
  if (props.type && props.name !== props.type) {
    leading += ` ${SGR.dim}(${props.type})${SGR.reset}`;
  }
  leading += `  ${glyph} ${status || "unknown"}`;
  if (caption) leading += `  ${SGR.dim}${caption}${SGR.reset}`;

  const effort = `⚡${asText(props.effort) || "?"}`;
  const modelAndEffort = props.model
    ? `  ${modelLabel(props.model)} ${effort}`
    : `  ${effort}`;

  let usageSection = "";
  if (
    typeof props.tokenCount === "number" &&
    typeof props.contextWindowSize === "number" &&
    props.contextWindowSize > 0
  ) {
    const used = roundHalfUp(
      (props.tokenCount / props.contextWindowSize) * 100,
    );
    const deepseek = isDeepSeekModel(props.model);
    const color =
      used >= 90
        ? SGR.red
        : SGR_BY_COLOR[contextColor(props.tokenCount, deepseek)];
    usageSection = `  ${color}${used}%${SGR.reset} ${fmt(props.tokenCount)}/${fmt(props.contextWindowSize)}`;
  }

  const usd = agentUsageCost(props.usage, props.cost?.usd, now);
  const costSection = usd > 0 ? `  💳 $${usd.toFixed(2)}` : "";

  return `${leading}${modelAndEffort}${usageSection}${costSection}`;
}
