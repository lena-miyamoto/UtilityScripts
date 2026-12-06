/**
 * Gathers the status line's figures into one session value.
 *
 * `session.measure` is the hot path: it copies the engine's payload and asks
 * for one state write. Everything else (model, agents, repository, budget) is
 * refreshed on a timer or at a turn boundary, and the first fills happen in
 * `session.start`. Expensive transcript work runs in the background.
 *
 * `$` never crosses into this module: `session.start` builds a
 * `StatuslineApi` of small closures, and everything here calls that. This is
 * the shape `claude plugin validate` accepts, and it keeps the rest of the
 * code pure enough to unit-test.
 */
import type {
  AgentInfo,
  FsEntry,
  SessionEndInput,
  SessionInfo,
  SessionMeasureInput,
  SessionStartInput,
  SessionState,
  SessionUsage,
  Timer,
  TurnCompleteInput,
  TurnStepInput,
  VcsWorkingCopy,
} from "claude-code";

import type { StatuslineSnapshot } from "../types";
import { agentUsageCost, isDeepSeekModel, modelRates } from "./pricing";
import { joinPath, scanProjects, TranscriptMeter } from "./transcript";

const SLOW_REFRESH_MS = 30_000;
const ALL_TIME_REFRESH_MS = 120_000;
const ALL_TIME_TTL_MS = 120_000;
const ALL_TIME_KEY = "allTimeCost";

/** The small surface of `$` the snapshot needs, closed over by `register.ts`. */
export type StatuslineApi = {
  now(): Promise<number>;
  model(): Promise<string>;
  info(): Promise<SessionInfo>;
  turns(): Promise<number>;
  agents(): Promise<AgentInfo[]>;
  usage(): Promise<SessionUsage>;
  budget(): Promise<string | undefined>;
  configDir(): Promise<string | undefined>;
  home(): Promise<string | undefined>;
  cwd(): Promise<string>;
  vcs(path: string): Promise<VcsWorkingCopy | null>;
  stateSet(snapshot: StatuslineSnapshot): Promise<unknown>;
  storeGet(key: string): Promise<{ value: unknown; version: number }>;
  storeSet(
    key: string,
    value: unknown,
    options: { ifVersion: number },
  ): Promise<unknown>;
  every(ms: number, fn: () => void): Timer;
  fsStat(path: string): Promise<{ size: number }>;
  fsList(directory: string): Promise<FsEntry[]>;
  fsReadBytes(
    path: string,
    offset: number,
    length: number,
  ): Promise<{ base64: string }>;
};

type UsageFields = Pick<
  SessionMeasureInput,
  "context" | "rateLimits" | "cost" | "promptCache"
>;

type StoredAllTime = { usd: number; at: number };

let api: StatuslineApi | null = null;
let usage: UsageFields | null = null;
let startedAt = 0;
let model = "";
let modelId = "";
let agentType: string | undefined;
let effort: string | undefined;
let isThinking = false;
let sessionState: SessionState["status"] = "idle";
let waitingFor: string | undefined;
let turns = 0;
let branch: string | null = null;
let worktree: string | null = null;
let agents = { running: 0, total: 0, costUsd: 0 };
let budgetUsd: number | null = null;
let allTimeCostUsd = 0;
let lastCacheRead = 0;
let cwd = "";

let timerSlow: Timer | undefined;
let timerAllTime: Timer | undefined;
let isScanningAllTime = false;
let meterUpdate: Promise<void> | null = null;
let lastPublished = "";
let publishing: Promise<void> = Promise.resolve();

const meter = new TranscriptMeter();

function parseBudget(value: string | undefined): number | null {
  if (value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) && n > 0 ? n : null;
}

function baseName(path: string): string {
  const cut = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  return cut >= 0 ? path.slice(cut + 1) : path;
}

function causeLabel(cause: string | undefined): string | undefined {
  if (!cause) return undefined;
  return cause.replace(/_/g, " ");
}

function summarizeAgents(list: readonly AgentInfo[]): typeof agents {
  const now = Date.now();
  let running = 0;
  let costUsd = 0;

  for (const agent of list) {
    if (agent.status === "running") running += 1;
    costUsd += agentUsageCost(agent.usage, agent.cost?.usd, now);
  }

  return { running, total: list.length, costUsd };
}

export function currentSnapshot(): StatuslineSnapshot {
  const context = usage?.context ?? { window: 0 };
  const deepseek = isDeepSeekModel(model || modelId);
  const engineCost = usage?.cost?.usd ?? 0;
  const costUsd =
    deepseek && meter.isMeterReady ? meter.totalCost : engineCost;

  let deepseekCeilingUsd: number | null = null;
  if (deepseek && context.window > 0) {
    const rates = modelRates(model || modelId);
    deepseekCeilingUsd =
      (context.window * rates.in + 50_000 * rates.out) / 1e6;
  }

  const cache = usage?.promptCache;

  return {
    version: 1,
    model,
    modelId,
    agentType,
    effort,
    isThinking,
    sessionState,
    waitingFor,
    context: {
      tokens: context.tokens,
      window: context.window,
      percent: context.percent,
    },
    cacheReadTokens:
      lastCacheRead > 0 ? lastCacheRead : meter.cacheReadTokens,
    rateLimits: (usage?.rateLimits ?? []).map((limit) => ({
      kind: limit.kind,
      percentUsed: limit.percentUsed,
      resetsAt: limit.resetsAt,
    })),
    promptCache: cache
      ? {
          isWarm: cache.isWarm,
          expiresAt: cache.expiresAt,
          ttl: cache.ttl,
          recacheTokens: cache.recacheTokens,
          missCause: causeLabel(cache.lastMissCauses?.[0]),
        }
      : undefined,
    costUsd,
    allTimeCostUsd,
    budgetUsd,
    deepseekCeilingUsd,
    agents: { ...agents },
    startedAt,
    turns,
    branch,
    worktree,
    updatedAt: Date.now(),
  };
}

/** Dedupe key: everything but `updatedAt`, which changes on every snapshot. */
function publishKey(snapshot: StatuslineSnapshot): string {
  return JSON.stringify({ ...snapshot, updatedAt: 0 });
}

async function doPublish(engine: StatuslineApi): Promise<void> {
  const snapshot = currentSnapshot();
  const serialized = publishKey(snapshot);
  if (serialized === lastPublished) return;

  try {
    await engine.stateSet(snapshot);
    lastPublished = serialized;
  } catch {
    // A state write can be refused while the plugin unloads; keep the bar.
  }
}

/** Writes the snapshot when it changed; serialized so writes stay ordered. */
export function publish(engine: StatuslineApi): Promise<void> {
  publishing = publishing.then(() => doPublish(engine)).catch(() => undefined);
  return publishing;
}

export function getSessionApi(): StatuslineApi | null {
  return api;
}

/**
 * One meter read at a time. A caller that needs the result (a turn's end)
 * awaits the in-flight read instead of starting a second one.
 */
function ensureMeterUpdate(
  engine: StatuslineApi,
  path: string,
): Promise<void> | null {
  if (path === "") return null;
  if (meterUpdate === null) {
    meterUpdate = meter
      .update(engine, path)
      .catch(() => undefined)
      .finally(() => {
        meterUpdate = null;
      });
  }
  return meterUpdate;
}

function updateMeter(engine: StatuslineApi, path: string): void {
  const update = ensureMeterUpdate(engine, path);
  if (update !== null) {
    void update.then(() => publish(engine)).catch(() => undefined);
  }
}

async function refreshSlow(engine: StatuslineApi): Promise<void> {
  const [modelName, info, turnCount, agentList, budget, usageNow] =
    await Promise.all([
      engine.model().catch(() => ""),
      engine.info().catch(() => undefined),
      engine.turns().catch(() => 0),
      engine.agents().catch(() => [] as AgentInfo[]),
      engine.budget().catch(() => undefined),
      engine.usage().catch(() => undefined),
    ]);

  if (modelName !== "") model = modelName;
  if (info?.agentType !== undefined) agentType = info.agentType;
  if (info?.state) {
    sessionState = info.state.status;
    waitingFor = info.state.waitingFor;
  }
  if (info?.transcriptPath) updateMeter(engine, info.transcriptPath);

  turns = turnCount;
  agents = summarizeAgents(agentList);
  budgetUsd = parseBudget(budget);

  if (usageNow) {
    startedAt = usageNow.startedAt;
    if (usage === null) {
      usage = {
        context: usageNow.context,
        rateLimits: usageNow.rateLimits,
        cost: usageNow.cost,
        promptCache: usageNow.promptCache,
      };
    }
  }

  const directory = (await engine.cwd().catch(() => "")) || cwd;
  if (directory === "") {
    branch = null;
    worktree = null;
    return;
  }

  const copy = await engine.vcs(directory).catch(() => null);
  if (copy === null) {
    branch = null;
    worktree = null;
    return;
  }

  branch = copy.branch;
  worktree =
    copy.mainRoot !== null && copy.root !== copy.mainRoot
      ? baseName(copy.root)
      : null;
}

function asStoredAllTime(value: unknown): StoredAllTime | null {
  if (typeof value !== "object" || value === null) return null;
  const record = value as Record<string, unknown>;
  if (
    !Number.isFinite(Number(record.usd)) ||
    !Number.isFinite(Number(record.at))
  ) {
    return null;
  }
  return { usd: Number(record.usd), at: Number(record.at) };
}

async function refreshAllTime(
  engine: StatuslineApi,
  allowScan: boolean,
): Promise<void> {
  if (isScanningAllTime) return;

  const now = await engine.now().catch(() => Date.now());
  const held = await engine.storeGet(ALL_TIME_KEY).catch(() => undefined);
  const stored = asStoredAllTime(held?.value);

  if (stored !== null && Math.abs(now - stored.at) < ALL_TIME_TTL_MS) {
    allTimeCostUsd = stored.usd;
    await publish(engine);
    return;
  }
  if (!allowScan) return;

  isScanningAllTime = true;
  try {
    const [configDir, home] = await Promise.all([
      engine.configDir().catch(() => undefined),
      engine.home().catch(() => undefined),
    ]);
    const root =
      configDir !== undefined && configDir !== ""
        ? configDir
        : home !== undefined && home !== ""
          ? joinPath(home, ".claude")
          : "";
    if (root === "") return;

    const usd = await scanProjects(engine, joinPath(root, "projects"));
    allTimeCostUsd = Math.max(0, usd);

    const at = await engine.now().catch(() => Date.now());
    await engine
      .storeSet(
        ALL_TIME_KEY,
        { usd: allTimeCostUsd, at },
        { ifVersion: held?.version ?? 0 },
      )
      .catch(() => undefined);
  } finally {
    isScanningAllTime = false;
  }

  await publish(engine);
}

function stopTimers(): void {
  timerSlow?.cancel();
  timerAllTime?.cancel();
  timerSlow = undefined;
  timerAllTime = undefined;
}

function startTimers(engine: StatuslineApi): void {
  stopTimers();
  timerSlow = engine.every(SLOW_REFRESH_MS, () => {
    void refreshSlow(engine)
      .then(() => publish(engine))
      .catch(() => undefined);
  });
  timerAllTime = engine.every(ALL_TIME_REFRESH_MS, () => {
    void refreshAllTime(engine, true).catch(() => undefined);
  });
}

/**
 * The bar is a terminal surface, so a headless run needs no timers or scans.
 * A terminal that attaches later starts them through `session.attach`.
 */
export function ensureTimers(
  engine: StatuslineApi,
  surface: string | null,
): void {
  if (surface !== "terminal") return;
  if (timerSlow !== undefined && timerAllTime !== undefined) return;
  startTimers(engine);
  void refreshAllTime(engine, true).catch(() => undefined);
}

export async function attachSurface(surface: string): Promise<void> {
  if (api === null) return;
  ensureTimers(api, surface);
}

export async function startSession(
  engine: StatuslineApi,
  input: SessionStartInput,
): Promise<void> {
  api = engine;
  cwd = input.cwd;
  await refreshSlow(engine);
  if (input.surface === "terminal") {
    await refreshAllTime(engine, false);
  }
  ensureTimers(engine, input.surface);
  await publish(engine);
}

export function applyMeasure(input: SessionMeasureInput): void {
  usage = {
    context: input.context,
    rateLimits: input.rateLimits,
    cost: input.cost,
    promptCache: input.promptCache,
  };
}

export function applyState(state: SessionState): boolean {
  sessionState = state.status;
  waitingFor = state.waitingFor;
  return true;
}

export function noteTurnStart(agentId?: string): boolean {
  if (agentId !== undefined || !isThinking) return false;
  isThinking = false;
  return true;
}

export function noteStep(step: TurnStepInput): boolean {
  if (step.agentId !== undefined) return false;

  let changed = false;
  if (step.model !== "" && step.model !== modelId) {
    modelId = step.model;
    changed = true;
  }
  if (step.effort !== undefined && String(step.effort) !== effort) {
    effort = String(step.effort);
    changed = true;
  }
  return changed;
}

export function noteThinking(): boolean {
  if (isThinking) return false;
  isThinking = true;
  return true;
}

export function finishTurn(
  turn: TurnCompleteInput,
): Promise<void> | null {
  if (turn.agentId !== undefined) return null;
  if (turn.usage?.model) modelId = turn.usage.model;
  if (turn.usage !== undefined) {
    lastCacheRead = turn.usage.cache_read_input_tokens ?? 0;
  }
  isThinking = false;

  if (api === null) return null;
  const engine = api;

  return (async () => {
    const info = await engine.info().catch(() => undefined);
    if (info?.transcriptPath) {
      const update = ensureMeterUpdate(engine, info.transcriptPath);
      if (update !== null) await update;
    }
    await refreshSlow(engine);
    await publish(engine);
  })().catch(() => undefined);
}

export function endSession(end: SessionEndInput): Promise<void> | null {
  if (end.reason === "unload") {
    stopTimers();
    return null;
  }

  if (end.reason !== "clear" && end.reason !== "resume") return null;

  usage = null;
  startedAt = 0;
  isThinking = false;
  lastCacheRead = 0;
  turns = 0;
  agents = { running: 0, total: 0, costUsd: 0 };
  meter.reset();
  lastPublished = "";

  return api === null ? null : publish(api);
}
