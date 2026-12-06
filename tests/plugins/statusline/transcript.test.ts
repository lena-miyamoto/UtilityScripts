import { describe, expect, it } from "vitest";
import type { FsEntry } from "claude-code";
import {
  priceLine,
  scanProjects,
  TranscriptMeter,
  type CostReaderApi,
} from "../../../plugins/statusline/hooks/transcript";

const PEAK = "2026-09-15T02:00:00Z";

function usageLine(options: {
  requestId: string;
  messageId?: string;
  input?: number;
  output?: number;
  cacheRead?: number;
  model?: string;
}): string {
  return JSON.stringify({
    timestamp: PEAK,
    requestId: options.requestId,
    message: {
      id: options.messageId ?? `${options.requestId}-message`,
      model: options.model ?? "deepseek-flash",
      usage: {
        input_tokens: options.input ?? 0,
        output_tokens: options.output ?? 0,
        cache_creation_input_tokens: 0,
        cache_read_input_tokens: options.cacheRead ?? 0,
      },
    },
  });
}

function entry(
  name: string,
  kind: FsEntry["kind"],
  size = 0,
): FsEntry {
  return { name, kind, size, mtimeMs: 0, isLink: false };
}

function fakeApi(
  files: Map<string, string>,
  directories: Map<string, FsEntry[]>,
): CostReaderApi {
  return {
    fsStat: async (path) => ({ size: Buffer.byteLength(files.get(path) ?? "") }),
    fsList: async (directory) => directories.get(directory) ?? [],
    fsReadBytes: async (path, offset, length) => {
      const bytes = Buffer.from(files.get(path) ?? "");
      return { base64: bytes.subarray(offset, offset + length).toString("base64") };
    },
  };
}

describe("priceLine", () => {
  it("prices a DeepSeek line at its timestamp's rate", () => {
    const priced = priceLine(usageLine({ requestId: "r1", input: 1_000_000 }), new Set());
    expect(priced.cost).toBeCloseTo(0.3);
    expect(priced.cacheRead).toBe(0);
    expect(priced.hasUsage).toBe(true);
  });

  it("returns the cache-read count", () => {
    const priced = priceLine(
      usageLine({ requestId: "r1", cacheRead: 12_345 }),
      new Set(),
    );
    expect(priced.cacheRead).toBe(12_345);
  });

  it("deduplicates by request id", () => {
    const seen = new Set<string>();
    const line = usageLine({ requestId: "r1", input: 1_000_000 });
    expect(priceLine(line, seen).cost).toBeCloseTo(0.3);
    expect(priceLine(line, seen).cost).toBe(0);
  });

  it("falls back to the message id", () => {
    const line = JSON.stringify({
      timestamp: PEAK,
      message: {
        id: "m1",
        model: "deepseek-flash",
        usage: { input_tokens: 1_000_000 },
      },
    });
    const seen = new Set<string>();
    expect(priceLine(line, seen).cost).toBeCloseTo(0.3);
    expect(priceLine(line, seen).cost).toBe(0);
  });

  it("ignores malformed and blank lines", () => {
    expect(priceLine("not json", new Set()).cost).toBe(0);
    expect(priceLine("", new Set()).cost).toBe(0);
    expect(priceLine("[]", new Set()).cost).toBe(0);
  });
});

describe("TranscriptMeter", () => {
  it("reads a transcript once and then only its appended bytes", async () => {
    const first = usageLine({ requestId: "r1", input: 1_000_000 });
    const second = usageLine({ requestId: "r2", input: 500_000 });
    let text = `${first}\n`;
    const firstSize = Buffer.byteLength(text);
    const secondSize = Buffer.byteLength(`${second}\n`);
    const reads: Array<{ offset: number; length: number }> = [];
    const api: CostReaderApi = {
      fsStat: async () => ({ size: Buffer.byteLength(text) }),
      fsList: async () => [],
      fsReadBytes: async (_path, offset, length) => {
        reads.push({ offset, length });
        return {
          base64: Buffer.from(text)
            .subarray(offset, offset + length)
            .toString("base64"),
        };
      },
    };

    const meter = new TranscriptMeter();
    await meter.update(api, "/session.jsonl");
    expect(meter.isMeterReady).toBe(true);
    expect(meter.totalCost).toBeCloseTo(0.3);
    expect(reads).toEqual([{ offset: 0, length: firstSize }]);

    text += `${second}\n`;
    await meter.update(api, "/session.jsonl");
    expect(meter.totalCost).toBeCloseTo(0.45);
    // The appended read starts where the first one stopped; a re-read from 0
    // would be hidden by the request-id dedupe but still shows here.
    expect(reads).toEqual([
      { offset: 0, length: firstSize },
      { offset: firstSize, length: secondSize },
    ]);
  });

  it("does not double count the same request logged twice", async () => {
    // Same API call under two message ids: the request-id dedupe must charge it
    // once. Passing a fresh Set to `priceParsedLine` per line breaks this.
    const first = usageLine({ requestId: "r1", input: 1_000_000 });
    const second = usageLine({
      requestId: "r1",
      messageId: "r1-second-message",
      input: 1_000_000,
    });
    const file = `${first}\n${second}\n`;
    const api: CostReaderApi = {
      fsStat: async () => ({ size: Buffer.byteLength(file) }),
      fsList: async () => [],
      fsReadBytes: async (_path, offset, length) => ({
        base64: Buffer.from(file)
          .subarray(offset, offset + length)
          .toString("base64"),
      }),
    };

    const meter = new TranscriptMeter();
    await meter.update(api, "/session.jsonl");
    expect(meter.totalCost).toBeCloseTo(0.3);
  });

  it("resets when the path changes", async () => {
    const first = usageLine({ requestId: "r1", input: 1_000_000 });
    const second = usageLine({ requestId: "r2", input: 500_000 });
    const files = new Map([
      ["/one.jsonl", `${first}\n`],
      ["/two.jsonl", `${second}\n`],
    ]);
    const api: CostReaderApi = {
      fsStat: async (path) => ({
        size: Buffer.byteLength(files.get(path) ?? ""),
      }),
      fsList: async () => [],
      fsReadBytes: async (path, offset, length) => {
        const text = files.get(path) ?? "";
        return {
          base64: Buffer.from(text)
            .subarray(offset, offset + length)
            .toString("base64"),
        };
      },
    };

    const meter = new TranscriptMeter();
    await meter.update(api, "/one.jsonl");
    expect(meter.totalCost).toBeCloseTo(0.3);
    // The second file has its own request id and smaller size, so only a real
    // reset drops the first file's cost instead of reusing its offset.
    await meter.update(api, "/two.jsonl");
    expect(meter.totalCost).toBeCloseTo(0.15);
  });

  it("is not ready when the file cannot be read", async () => {
    const line = usageLine({ requestId: "r1", input: 1_000_000 });
    let fail = false;
    const api: CostReaderApi = {
      fsStat: async () => {
        if (fail) throw new Error("ENOENT");
        return { size: Buffer.byteLength(`${line}\n`) };
      },
      fsList: async () => [],
      fsReadBytes: async () => ({
        base64: Buffer.from(`${line}\n`).toString("base64"),
      }),
    };

    const meter = new TranscriptMeter();
    await meter.update(api, "/session.jsonl");
    expect(meter.isMeterReady).toBe(true);
    expect(meter.totalCost).toBeCloseTo(0.3);

    // A later unreadable stat must flip the meter back to not-ready.
    fail = true;
    await meter.update(api, "/session.jsonl");
    expect(meter.isMeterReady).toBe(false);
  });
});

describe("scanProjects", () => {
  it("walks nested project directories and sums their JSONL cost", async () => {
    const line = usageLine({ requestId: "r1", input: 1_000_000 });
    const files = new Map([["/root/project/session.jsonl", `${line}\n`]]);
    const directories = new Map<string, FsEntry[]>([
      ["/root", [entry("project", "dir")]],
      ["/root/project", [entry("session.jsonl", "file")]],
    ]);

    expect(await scanProjects(fakeApi(files, directories), "/root")).toBeCloseTo(
      0.3,
    );
  });

  it("skips unreadable directories", async () => {
    const api: CostReaderApi = {
      fsStat: async () => ({ size: 0 }),
      fsList: async () => {
        throw new Error("EACCES");
      },
      fsReadBytes: async () => ({ base64: "" }),
    };

    expect(await scanProjects(api, "/root")).toBe(0);
  });
});
