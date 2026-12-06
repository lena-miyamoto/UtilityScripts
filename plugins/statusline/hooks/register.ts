/**
 * Sub-agent row renderer for the agent panel.
 *
 * Replaces Claude Code's stock `AgentRow` line with a compact, color-coded one:
 *
 *   <name> (<type>)  <glyph> <status>  <label>  <model> ⚡<effort>  <used%> <used>/<cap>  💳 <cost>
 *
 * Every field is read straight from the row's `props`; no transcript is touched,
 * so the module never asks for `$.fs`. `effort` is the engine-assigned value
 * (`⚡?` when the agent follows the session), and `cost` is that agent's `/cost`
 * ledger line, re-priced from `usage` for DeepSeek.
 */
import type { Register } from 'claude-code';

export type TokenUsage = {
  model: string;
  input_tokens: number;
  output_tokens: number;
  cache_read_input_tokens: number;
  cache_creation_input_tokens: number;
};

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
  dim: '\x1b[2m',
  reset: '\x1b[0m',
  green: '\x1b[32m',
  blue: '\x1b[94m',
  yellow: '\x1b[93m',
  orange: '\x1b[38;5;208m',
  red: '\x1b[91m',
};

// Glyph shown next to each lifecycle state; unknown states use a mid dot.
const STATUS_GLYPH: Record<string, string> = {
  running: '▶',
  completed: '✓',
  failed: '✗',
  pending: '…',
};
const UNKNOWN_GLYPH = '·';

const asText = (value: unknown): string =>
  value === null || value === undefined ? '' : String(value);

const nearestWhole = (value: number): number => Math.floor(value + 0.5);

/** Coerce a possibly-garbage count to a finite number, defaulting to 0. */
const finiteNumber = (value: unknown): number => {
  const n = Number(value);
  return Number.isFinite(n) ? n : 0;
};

/** "1234" → "1k", "1500000" → "1.5M". */
function shortCount(n: number): string {
  if (n >= 1000000) return `${(n / 1000000).toFixed(1)}M`;
  if (n >= 1000) return `${nearestWhole(n / 1000)}k`;
  return String(n);
}

// Model id prefix → human family name. Anything else renders "[unknown model]".
const FAMILY_NAMES: Record<string, string> = {
  claude: 'Claude',
  deepseek: 'DeepSeek',
};

/** "claude-sonnet-5-5" → "Claude Sonnet 5.5"; "deepseek-v4-pro" → "DeepSeek V4 Pro". */
function modelLabel(rawModel: unknown): string {
  const pieces = asText(rawModel).toLowerCase().split('-');
  const familyName = FAMILY_NAMES[pieces[0]];
  if (familyName === undefined) return '[unknown model]';

  // Drop a trailing build/date stamp such as "20250915".
  const trailing = pieces[pieces.length - 1];
  if (trailing !== '' && trailing.length >= 6 && /^[0-9]+$/.test(trailing)) {
    pieces.pop();
  }

  const rest = pieces.slice(1);
  const words: string[] = [];
  for (const piece of rest) {
    const numeric = /^[0-9]+$/.test(piece);
    const previous = words[words.length - 1];
    if (numeric && previous !== undefined && /^[0-9]+(\.[0-9]+)*$/.test(previous)) {
      words[words.length - 1] = `${previous}.${piece}`;
    } else if (numeric) {
      words.push(piece);
    } else {
      words.push(piece.slice(0, 1).toUpperCase() + piece.slice(1));
    }
  }

  return [familyName, ...words].join(' ');
}

// Context-usage color limits in tokens: each color covers usage up to its
// limit; usage beyond the last limit is red. DeepSeek models use their own
// limits; the color sequence is the same.
const CLAUDE_CONTEXT_TOKEN_LIMITS: ReadonlyArray<readonly [number, string]> = [
  [100_000, SGR.green],
  [150_000, SGR.blue],
  [250_000, SGR.yellow],
  [300_000, SGR.orange],
];
const DEEPSEEK_CONTEXT_TOKEN_LIMITS: ReadonlyArray<readonly [number, string]> = [
  [128_000, SGR.green],
  [150_000, SGR.blue],
  [200_000, SGR.yellow],
  [350_000, SGR.orange],
];

function usageColor(tokens: number, deepseek: boolean): string {
  const limits = deepseek
    ? DEEPSEEK_CONTEXT_TOKEN_LIMITS
    : CLAUDE_CONTEXT_TOKEN_LIMITS;
  for (const [limit, color] of limits) {
    if (tokens <= limit) return color;
  }
  return SGR.red;
}

// DeepSeek $/1M tokens from https://api-docs.deepseek.com/quick_start/pricing;
// cache writes are billed at the cache-miss (input) rate.
const DEEPSEEK_RATES = {
  flash: {
    peak: { input: 0.3, output: 1.2, cacheRead: 0.006 },
    offPeak: { input: 0.15, output: 0.6, cacheRead: 0.003 },
  },
  pro: {
    peak: { input: 1.32, output: 3.96, cacheRead: 0.044 },
    offPeak: { input: 0.66, output: 1.98, cacheRead: 0.022 },
  },
} as const;

/**
 * DeepSeek peak: 01:00–04:00 and 06:00–10:00 UTC, Mon–Fri. Chinese public
 * holidays are off-peak; not modeled here.
 */
function isDeepSeekPeak(now: Date): boolean {
  const weekday = now.getUTCDay();
  if (weekday === 0 || weekday === 6) return false;
  const hour =
    now.getUTCHours() + now.getUTCMinutes() / 60 + now.getUTCSeconds() / 3600;
  return (hour >= 1 && hour < 4) || (hour >= 6 && hour < 10);
}

/**
 * Re-price a DeepSeek agent from its token usage. The engine's `cost.usd`
 * prices unrecognized gateway models at Anthropic rates (~7× high).
 */
function deepSeekCost(usage: readonly TokenUsage[], now: Date): number {
  const window = isDeepSeekPeak(now) ? 'peak' : 'offPeak';
  let total = 0;
  for (const entry of usage) {
    const family = asText(entry.model).toLowerCase().startsWith('deepseek-v4-pro')
      ? 'pro'
      : 'flash';
    const rates = DEEPSEEK_RATES[family][window];
    total +=
      finiteNumber(entry.input_tokens) * rates.input +
      finiteNumber(entry.output_tokens) * rates.output +
      finiteNumber(entry.cache_creation_input_tokens) * rates.input +
      finiteNumber(entry.cache_read_input_tokens) * rates.cacheRead;
  }
  return total / 1e6;
}

/**
 * An agent's spend: re-priced from `usage` for DeepSeek, else the engine's
 * `cost.usd`. Peak/off-peak is chosen at render time because row props carry
 * no per-request timestamp, so a finished agent near a window boundary may
 * use the wrong rate.
 */
function agentCost(props: RowProps, now: Date): number {
  const usage = props.usage ?? [];
  // `every` demands a wholly-DeepSeek array; a mixed array keeps the engine
  // total, so its DeepSeek entries are not re-priced.
  if (
    usage.length > 0 &&
    usage.every((u) => asText(u.model).toLowerCase().startsWith('deepseek'))
  ) {
    return deepSeekCost(usage, now);
  }
  return props.cost?.usd ?? 0;
}

export function formatAgentRow(props: RowProps, now: Date = new Date()): string {
  const name = asText(props.name) || asText(props.type) || 'agent';
  const status = asText(props.status).toLowerCase();
  const glyph = STATUS_GLYPH[status] ?? UNKNOWN_GLYPH;
  const caption = asText(props.label) || asText(props.description);

  let leading = name;
  if (props.type && props.name !== props.type) {
    leading += ` ${SGR.dim}(${props.type})${SGR.reset}`;
  }
  leading += `  ${glyph} ${status || 'unknown'}`;
  if (caption) leading += `  ${SGR.dim}${caption}${SGR.reset}`;

  const effort = `⚡${asText(props.effort) || '?'}`;
  const modelAndEffort = props.model
    ? `  ${modelLabel(props.model)} ${effort}`
    : `  ${effort}`;

  let usageSection = '';
  if (
    typeof props.tokenCount === 'number' &&
    typeof props.contextWindowSize === 'number' &&
    props.contextWindowSize > 0
  ) {
    const used = nearestWhole((props.tokenCount / props.contextWindowSize) * 100);
    const deepseek = asText(props.model).toLowerCase().startsWith('deepseek');
    const color = used >= 90 ? SGR.red : usageColor(props.tokenCount, deepseek);
    usageSection = `  ${color}${used}%${SGR.reset} ${shortCount(props.tokenCount)}/${shortCount(props.contextWindowSize)}`;
  }

  const usd = agentCost(props, now);
  const costSection = usd > 0 ? `  💳 $${usd.toFixed(2)}` : '';

  return `${leading}${modelAndEffort}${usageSection}${costSection}`;
}

export const register: Register = (on) => {
  on('ui.render', { component: 'AgentRow' }, ($, event, next) => {
    next({
      ...event,
      props: { ...event.props, body: formatAgentRow(event.props) },
    });
  });
};
