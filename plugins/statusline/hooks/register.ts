/**
 * Statusline mod hooks.
 *
 * The main bar is a `StatusLine` render site, drawn from a snapshot kept in
 * `$.state`. `session.measure`, `session.state` and the turn events feed that
 * snapshot; `session.start` fills it and starts the slow timers. The subagent
 * panel keeps its `<AgentRow>` body.
 *
 * `$` is spelled `$.noun.method(...)` at every call site and never passed to a
 * helper: `session.start` builds the small `StatuslineApi` the snapshot module
 * calls, which is also the form `claude plugin validate` accepts.
 */
import type { Register } from "claude-code";

import { formatAgentRow } from "./agent-row";
import { renderBar } from "./bar";
import {
  applyMeasure,
  applyState,
  attachSurface,
  finishTurn,
  getSessionApi,
  noteStep,
  noteThinking,
  noteTurnStart,
  publish,
  startSession,
  endSession,
  type StatuslineApi,
} from "./snapshot";

export { formatAgentRow } from "./agent-row";
export type { RowProps, TokenUsage } from "./agent-row";

const SNAPSHOT = { plugin: "statusline", key: "snapshot" } as const;

export const register: Register = (on) => {
  on("session.start", async ($, e, next) => {
    const api: StatuslineApi = {
      now: () => $.clock.now(),
      model: () => $.session.model(),
      info: () => $.session.info(),
      turns: () => $.session.turns(),
      agents: () => $.agent.list(),
      usage: () => $.session.usage(),
      budget: () => $.env.get("CLAUDE_CODE_TOTAL_BUDGET"),
      configDir: () => $.env.get("CLAUDE_CONFIG_DIR"),
      home: () => $.env.get("HOME"),
      cwd: () => $.session.cwd(),
      vcs: (path) => $.vcs.detect({ path }),
      stateSet: async (snapshot) => $.state.set(SNAPSHOT, snapshot),
      storeGet: async (key) => {
        const held = await $.store.get(key, { isVersioned: true });
        return { value: held.value, version: held.version };
      },
      storeSet: (key, value, options) =>
        $.store.set(key, value as never, options),
      every: (ms, fn) => $.clock.every(ms, fn),
      fsStat: (path) => $.fs.stat(path),
      fsList: (directory) => $.fs.list(directory),
      fsReadBytes: (path, offset, length) =>
        $.fs.read(path, { as: "bytes", offset, length }) as Promise<{
          base64: string;
        }>,
    };

    await startSession(api, e);
    return next(e);
  });

  on("session.attach", async ($, e, next) => {
    await attachSurface(e.surface);
    return next(e);
  });

  on("session.measure", ($, e, next) => {
    applyMeasure(e);
    const api = getSessionApi();
    if (api !== null) void publish(api);
    return next(e);
  });

  on("session.state", ($, e, next) => {
    applyState(e);
    const api = getSessionApi();
    if (api !== null) void publish(api);
    return next(e);
  });

  on("turn.start", ($, e, next) => {
    if (noteTurnStart(e.agentId)) {
      const api = getSessionApi();
      if (api !== null) void publish(api);
    }
    return next(e);
  });

  on("turn.step", async function* ($, e, next) {
    if (e.agentId === undefined && noteStep(e)) {
      const api = getSessionApi();
      if (api !== null) void publish(api);
    }

    for await (const chunk of next(e)) {
      if (e.agentId === undefined && chunk.kind === "thinking") {
        if (noteThinking()) {
          const api = getSessionApi();
          if (api !== null) void publish(api);
        }
      }
      yield chunk;
    }
  });

  on("turn.complete", ($, e, next) => {
    void finishTurn(e);
    return next(e);
  });

  on("session.end", ($, e, next) => {
    void endSession(e);
    return next(e);
  });

  on("ui.render", { component: "StatusLine" }, async ($, e, next) => {
    const { value } = await $.state.get(SNAPSHOT);
    if (
      value === undefined ||
      value === null ||
      value.version !== 1 ||
      e.props.maxRows < 1
    ) {
      return next(e);
    }
    return renderBar($, e, value);
  });

  on("ui.render", { component: "AgentRow" }, ($, e, next) =>
    next({ ...e, props: { ...e.props, body: formatAgentRow(e.props) } }),
  );
};
