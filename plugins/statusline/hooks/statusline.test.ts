import { expect, mock, test, type TestBody } from "claude-code/testing";

const USAGE = {
  startedAt: 0,
  context: { tokens: 120_000, window: 400_000, percent: 30 },
  rateLimits: [
    {
      kind: "five_hour",
      percentUsed: 72,
      resetsAt: "2026-09-15T03:00:00Z",
    },
    { kind: "seven_day", percentUsed: 31 },
  ],
  cost: { usd: 1.23 },
  promptCache: {
    isWarm: true,
    expiresAt: 600_000,
    ttl: "5m" as const,
  },
};

async function startTerminalSession(
  $: Parameters<TestBody>[0],
  on: Parameters<TestBody>[1],
  usage = USAGE,
): Promise<void> {
  mock.clock(on);
  mock.env(on, {
    HOME: "/home/u",
    CLAUDE_CONFIG_DIR: "/home/u/.claude",
    CLAUDE_CODE_TOTAL_BUDGET: "10",
  });
  mock.store(on, { allTimeCost: { usd: 4.56, at: 0 } });

  on("session.model", () => ({ value: "DeepSeek V4 Flash" }));
  on("session.info", () => ({
    value: {
      transcriptPath: "",
      state: { status: "idle" },
    },
  }));
  on("session.turns", () => ({ value: 3 }));
  on("session.usage", () => ({ value: usage }));
  on("session.cwd", () => ({ value: "/repo" }));
  on("agent.list", () => ({ value: [] }));
  on("vcs.detect", () => ({
    vcs: "git",
    root: "/repo",
    mainRoot: "/repo",
    revision: "abc123",
    branch: "main",
    defaultBranch: "main",
    remote: null,
  }));
  on("session.start", (_, e) => ({ cwd: e.cwd }));

  await $.session.start({
    cwd: "/repo",
    surface: "terminal",
    isInteractive: true,
  });
}

test("draws the main row and the detail row", async ($, on) => {
  await startTerminalSession($, on);

  const ui = await $.ui.mount({
    plugin: "statusline",
    component: "StatusLine",
    surface: "terminal",
    requestId: "statusline-two-rows",
    props: {
      text: null,
      isManaged: false,
      isWorking: false,
      maxRows: 2,
      columns: 200,
    },
  });

  const main = await ui.find({ type: "Text", text: /DeepSeek V4 Flash/ });
  const detail = await ui.find({ type: "Text", text: /turns/ });

  expect(main?.text).toContain("DeepSeek V4 Flash");
  expect(main?.text).toContain("30%");
  expect(main?.text).toContain("120k/400k");
  expect(main?.text).toContain("⎇ main");
  expect(main?.text).toContain("💳 $1.23 | $4.56");
  expect(main?.text).toContain("/ $10");

  expect(detail?.text).toContain("🔄 3 turns");
  expect(detail?.text).toContain("💾 warm");
  expect(detail?.text).toContain("⏰ 5h 72%");
  expect(await ui.keepsBeneath()).toBe(false);

  await ui.unmount();
});

test("colors a DeepSeek bar orange above 200k tokens", async ($, on) => {
  await startTerminalSession($, on, {
    ...USAGE,
    context: { tokens: 308_000, window: 400_000, percent: 77 },
  });

  const ui = await $.ui.mount({
    plugin: "statusline",
    component: "StatusLine",
    surface: "terminal",
    requestId: "statusline-orange",
    props: {
      text: null,
      isManaged: false,
      isWorking: false,
      maxRows: 1,
      columns: 200,
    },
  });

  const texts = await ui.findAll({ type: "Text" });
  expect(texts.find((el) => el.text === "█".repeat(12))?.props.color).toBe(
    "#d97757",
  );
  expect(texts.find((el) => el.text === "77%")?.props.color).toBe("#d97757");

  await ui.unmount();
});

test("keeps one row when maxRows is 1", async ($, on) => {
  await startTerminalSession($, on);

  const ui = await $.ui.mount({
    plugin: "statusline",
    component: "StatusLine",
    surface: "terminal",
    requestId: "statusline-one-row",
    props: {
      text: null,
      isManaged: false,
      isWorking: false,
      maxRows: 1,
      columns: 200,
    },
  });

  expect(await ui.find({ type: "Text", text: /DeepSeek V4 Flash/ })).toBeDefined();
  expect(await ui.find({ type: "Text", text: /turns/ })).toBeUndefined();
  expect(await ui.keepsBeneath()).toBe(false);

  await ui.unmount();
});

