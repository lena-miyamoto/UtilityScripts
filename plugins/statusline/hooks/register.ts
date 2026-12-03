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
 * ledger line.
 */
import type { Register } from 'claude-code';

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

function usageColor(percent: number): string {
  if (percent > 80) return SGR.red;
  if (percent > 65) return SGR.orange;
  if (percent > 50) return SGR.yellow;
  if (percent > 15) return SGR.blue;
  return SGR.green;
}

export function formatAgentRow(props: RowProps): string {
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
    usageSection = `  ${usageColor(used)}${used}%${SGR.reset} ${shortCount(props.tokenCount)}/${shortCount(props.contextWindowSize)}`;
  }

  const usd = props.cost?.usd ?? 0;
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
