/**
 * The main status line.
 *
 * `buildMainRow` and `buildDetailRow` are pure: they turn a snapshot into
 * colored text runs, so the layout is testable without an engine. `renderBar`
 * is the only part that touches the surface, and it uses the engine's global
 * `h` so no JSX transform is needed anywhere in the import graph.
 */
import type {
  ElementConstructor,
  EngineInterface,
  RenderElement,
  RenderInput,
  TextProps,
} from "claude-code";

import type { StatuslineSnapshot } from "../types";
import {
  CONTEXT_COLOR,
  contextBar,
  fmt,
  isDeepSeekModel,
  numStr,
  parseTimestampMs,
  roundHalfUp,
  type ContextColor,
} from "./pricing";

type StatusLineRender = RenderInput<"StatusLine">;
type TerminalStatusLine = RenderInput<"StatusLine", "terminal">;

export type Segment = {
  text: string;
  color?: string;
  dim?: boolean;
  bold?: boolean;
  optional?: boolean;
};

export function segmentsText(segments: readonly Segment[]): string {
  return segments.map((segment) => segment.text).join("");
}

/**
 * Drops optional runs, last first, until the row fits the status line's
 * columns. Required runs always stay; `Text` truncates anything still long.
 */
export function fitSegments(
  segments: readonly Segment[],
  columns: number,
): Segment[] {
  const limit = Math.max(20, columns);
  const result = [...segments];

  while (segmentsText(result).length > limit) {
    let dropAt = -1;
    for (let index = result.length - 1; index >= 0; index -= 1) {
      if (result[index]?.optional === true) {
        dropAt = index;
        break;
      }
    }
    if (dropAt < 0) break;
    result.splice(dropAt, 1);
  }

  return result;
}

export function budgetColor(percentLeft: number): ContextColor {
  if (percentLeft <= 10) return "red";
  if (percentLeft <= 25) return "orange";
  if (percentLeft <= 50) return "yellow";
  return "green";
}

function rateLabel(kind: string): string {
  if (kind === "five_hour") return "5h";
  if (kind === "seven_day") return "7d";
  if (kind === "spend_limit") return "spend";
  return kind;
}

function rateIcon(kind: string): string {
  if (kind === "seven_day") return "📅";
  if (kind === "spend_limit") return "💵";
  return "⏰";
}

function rateThreshold(kind: string): number {
  return kind === "five_hour" ? 70 : 90;
}

/** "1h 12m", "42m", "9s". */
export function formatDuration(ms: number): string {
  const seconds = Math.max(0, Math.round(ms / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

function formatReset(iso: string, now: number): string {
  const at = parseTimestampMs(iso);
  if (at === null) return "?";
  if (at <= now) return "now";
  return formatDuration(at - now);
}

function stateGlyph(
  snapshot: StatuslineSnapshot,
  working: boolean,
): Segment {
  if (working || snapshot.sessionState === "busy") {
    return { text: "✳", color: CONTEXT_COLOR.yellow };
  }
  if (snapshot.sessionState === "waiting") {
    return { text: "⏸", color: CONTEXT_COLOR.yellow };
  }
  return { text: "∘", dim: true };
}

export function buildMainRow(
  snapshot: StatuslineSnapshot,
  working: boolean,
): Segment[] {
  const segments: Segment[] = [];
  const deepseek = isDeepSeekModel(snapshot.modelId || snapshot.model);

  segments.push(stateGlyph(snapshot, working), { text: " " });
  segments.push({ text: snapshot.model || "unknown" });

  if (snapshot.agentType) {
    segments.push({ text: ` [${snapshot.agentType}]`, dim: true });
  }
  if (snapshot.effort) {
    segments.push({ text: ` ⚡${snapshot.effort}` });
  }
  if (snapshot.isThinking) {
    segments.push({ text: " 🧠" });
  }

  segments.push({ text: "  " });

  const used = snapshot.context.percent;
  if (typeof used === "number" && Number.isFinite(used)) {
    const tokens =
      typeof snapshot.context.tokens === "number"
        ? snapshot.context.tokens
        : (used * snapshot.context.window) / 100;
    const bar = contextBar(used, 16, tokens, deepseek);
    segments.push(
      { text: "[" },
      { text: bar.filled, color: CONTEXT_COLOR[bar.color] },
      { text: bar.empty, dim: true },
      { text: "] " },
      { text: `${bar.percent}%`, color: CONTEXT_COLOR[bar.color] },
      {
        text: `  ${fmt(tokens)}/${fmt(snapshot.context.window)}`,
      },
    );
    if (snapshot.cacheReadTokens > 0) {
      segments.push({
        text: `  ♻️ ${fmt(snapshot.cacheReadTokens)}`,
        optional: true,
      });
    }
  } else {
    segments.push({
      text: `[${"░".repeat(16)}] --%  --/--`,
      dim: true,
    });
  }

  if (snapshot.worktree) {
    segments.push({ text: `  ⑂ ${snapshot.worktree}`, optional: true });
  }
  if (snapshot.branch) {
    segments.push({ text: `  ⎇ ${snapshot.branch}`, optional: true });
  }

  for (const limit of snapshot.rateLimits) {
    if (limit.percentUsed < rateThreshold(limit.kind)) continue;
    segments.push({
      text: `  ${rateIcon(limit.kind)} ${rateLabel(limit.kind)}${roundHalfUp(limit.percentUsed)}%`,
      color: CONTEXT_COLOR[limit.percentUsed >= 90 ? "red" : "yellow"],
      optional: true,
    });
  }

  const displayCost = Math.max(snapshot.costUsd, snapshot.allTimeCostUsd);
  segments.push({
    text: `  💳 $${snapshot.costUsd.toFixed(2)} | $${displayCost.toFixed(2)}`,
  });

  if (snapshot.budgetUsd !== null) {
    const left = Math.max(
      0,
      roundHalfUp(((snapshot.budgetUsd - displayCost) / snapshot.budgetUsd) * 100),
    );
    segments.push(
      { text: ` / $${numStr(snapshot.budgetUsd)} · ` },
      { text: `${left}%`, color: CONTEXT_COLOR[budgetColor(left)] },
    );
  }

  return segments;
}

export function buildDetailRow(
  snapshot: StatuslineSnapshot,
  now: number,
): Segment[] {
  const parts: Segment[] = [];

  if (snapshot.agents.total > 0) {
    const cost =
      snapshot.agents.costUsd > 0
        ? ` $${snapshot.agents.costUsd.toFixed(2)}`
        : "";
    parts.push({
      text: `🤖 ${snapshot.agents.running}/${snapshot.agents.total}${cost}`,
    });
  }

  if (snapshot.startedAt > 0 && now > snapshot.startedAt) {
    parts.push({ text: `⏱ ${formatDuration(now - snapshot.startedAt)}` });
  }

  if (snapshot.turns > 0) {
    parts.push({ text: `🔄 ${snapshot.turns} turns` });
  }

  if (snapshot.promptCache) {
    const cache = snapshot.promptCache;
    let text = `💾 ${cache.isWarm ? "warm" : "cold"}`;
    if (cache.isWarm && typeof cache.expiresAt === "number") {
      text += ` ${formatDuration(Math.max(0, cache.expiresAt - now))} left`;
    } else if (cache.missCause) {
      text += ` (${cache.missCause})`;
    } else if (
      typeof cache.recacheTokens === "number" &&
      cache.recacheTokens > 0
    ) {
      text += ` recache ${fmt(cache.recacheTokens)}`;
    }
    parts.push({ text, optional: true });
  }

  for (const limit of snapshot.rateLimits) {
    const reset =
      typeof limit.resetsAt === "string"
        ? ` (reset ${formatReset(limit.resetsAt, now)})`
        : "";
    parts.push({
      text: `${rateIcon(limit.kind)} ${rateLabel(limit.kind)} ${roundHalfUp(limit.percentUsed)}%${reset}`,
      color: limit.percentUsed >= 90 ? CONTEXT_COLOR.red : undefined,
      optional: true,
    });
  }

  if (snapshot.sessionState === "waiting" && snapshot.waitingFor) {
    parts.push({
      text: `⏸ ${snapshot.waitingFor}`,
      color: CONTEXT_COLOR.yellow,
    });
  }

  const joined: Segment[] = [];
  for (const part of parts) {
    // The separator travels with its part, so dropping an optional part in
    // `fitSegments` never leaves a doubled or trailing one behind.
    joined.push(
      joined.length === 0 ? part : { ...part, text: ` · ${part.text}` },
    );
  }
  return joined;
}

function textRow(
  Text: ElementConstructor<TextProps>,
  segments: readonly Segment[],
): RenderElement {
  const children = segments.map((segment) => {
    const props: Record<string, unknown> = {};
    if (segment.color !== undefined) props.color = segment.color;
    if (segment.dim === true) props.dimColor = true;
    if (segment.bold === true) props.bold = true;
    return h(Text, props, segment.text);
  });
  return h(Text, { wrap: "truncate-end" }, ...children) as RenderElement;
}

export function renderBar(
  $: EngineInterface,
  e: StatusLineRender,
  snapshot: StatuslineSnapshot,
): RenderElement {
  const { Box, Text } = $.ui.resolve(e as TerminalStatusLine);
  // Read at draw time, so the duration and cache TTL tick on every redraw
  // rather than freezing at the last published snapshot.
  const now = Date.now();

  const rows: RenderElement[] = [
    textRow(
      Text,
      fitSegments(buildMainRow(snapshot, e.props.isWorking), e.props.columns),
    ),
  ];

  if (e.props.maxRows >= 2) {
    const detail = fitSegments(
      buildDetailRow(snapshot, now),
      e.props.columns,
    );
    if (segmentsText(detail).trim() !== "") {
      rows.push(textRow(Text, detail));
    }
  }

  return h(Box, { flexDirection: "column" }, ...rows) as RenderElement;
}
