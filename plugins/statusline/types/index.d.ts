export type StatuslineContext = {
  tokens?: number;
  window: number;
  percent?: number;
};

export type StatuslineRateLimit = {
  kind: string;
  percentUsed: number;
  resetsAt?: string;
};

export type StatuslinePromptCache = {
  isWarm: boolean;
  expiresAt?: number;
  ttl: "5m" | "1h";
  recacheTokens?: number;
  missCause?: string;
};

export type StatuslineAgents = {
  running: number;
  total: number;
  costUsd: number;
};

/**
 * One published status line reading. `version` is the shape tag: a renderer
 * that sees another value treats the stored snapshot as absent after a
 * plugin reload across a version change.
 */
export type StatuslineSnapshot = {
  version: 1;
  model: string;
  modelId: string;
  agentType?: string;
  effort?: string;
  isThinking: boolean;
  sessionState: "busy" | "waiting" | "idle";
  waitingFor?: string;
  context: StatuslineContext;
  cacheReadTokens: number;
  rateLimits: StatuslineRateLimit[];
  promptCache?: StatuslinePromptCache;
  costUsd: number;
  allTimeCostUsd: number;
  budgetUsd: number | null;
  deepseekCeilingUsd: number | null;
  agents: StatuslineAgents;
  startedAt: number;
  turns: number;
  branch: string | null;
  worktree: string | null;
  updatedAt: number;
};

declare module "claude-code" {
  interface PluginState {
    statusline: { snapshot: StatuslineSnapshot | null };
  }
}
