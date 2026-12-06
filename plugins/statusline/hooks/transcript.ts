/**
 * Ranged JSONL cost readers.
 *
 * Only usage arithmetic crosses into the plugin: a line's timestamp, its
 * request id, its model and its token counts. Prompt and response text is
 * parsed and immediately dropped; nothing here logs, stores or sends it.
 *
 * Reads are made in bytes and split at newline bytes before decoding, so a
 * chunk boundary never cuts a multi-byte character.
 */
import type { FsEntry } from "claude-code";

import { finite, parseTimestampMs, usageCost } from "./pricing";

const CHUNK_BYTES = 1024 * 1024;
const MAX_CARRY = 8 * 1024 * 1024;
const MAX_SEEN = 100_000;
const NEWLINE = 0x0a;

/** The file-system calls the readers need, closed over `$` in `register.ts`. */
export type CostReaderApi = {
  fsStat(path: string): Promise<{ size: number }>;
  fsList(directory: string): Promise<FsEntry[]>;
  fsReadBytes(
    path: string,
    offset: number,
    length: number,
  ): Promise<{ base64: string }>;
};

export type PricedLine = {
  cost: number;
  cacheRead: number;
  model: string;
  hasUsage: boolean;
};

type JsonObject = Record<string, unknown>;

function asObject(value: unknown): JsonObject | null {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as JsonObject)
    : null;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** Parses one JSONL line; `null` for a blank or malformed line. */
export function parseJsonObject(line: string): JsonObject | null {
  if (line.trim() === "") return null;
  try {
    return asObject(JSON.parse(line));
  } catch {
    return null;
  }
}

/**
 * Prices one already-parsed line. `seen` deduplicates the same API call
 * logged under more than one uuid; the cache-read figure still updates.
 */
export function priceParsedLine(
  obj: JsonObject,
  seen: Set<string>,
): PricedLine {
  const message = asObject(obj.message);
  const usage = asObject(message?.usage) ?? asObject(obj.usage);

  if (!usage) {
    return { cost: 0, cacheRead: 0, model: "", hasUsage: false };
  }

  const tsMs = parseTimestampMs(obj.timestamp);
  const requestId = text(obj.requestId) || text(message?.id);
  const model = text(message?.model) || text(obj.model);

  let cost = 0;
  if (!(requestId !== "" && seen.has(requestId))) {
    if (requestId !== "") {
      seen.add(requestId);
      if (seen.size > MAX_SEEN) seen.clear();
    }
    cost = usageCost(
      {
        model,
        input_tokens: finite(usage.input_tokens),
        output_tokens: finite(usage.output_tokens),
        cache_creation_input_tokens: finite(usage.cache_creation_input_tokens),
        cache_read_input_tokens: finite(usage.cache_read_input_tokens),
      },
      tsMs,
    );
  }

  return {
    cost,
    cacheRead: finite(usage.cache_read_input_tokens),
    model,
    hasUsage: true,
  };
}

/** Prices one JSONL line; zero for a blank or malformed line. */
export function priceLine(line: string, seen: Set<string>): PricedLine {
  const obj = parseJsonObject(line);
  return obj
    ? priceParsedLine(obj, seen)
    : { cost: 0, cacheRead: 0, model: "", hasUsage: false };
}

export function joinPath(directory: string, name: string): string {
  if (directory.endsWith("/") || directory.endsWith("\\")) {
    return directory + name;
  }
  const separator =
    directory.includes("\\") && !directory.includes("/") ? "\\" : "/";
  return directory + separator + name;
}

function bytesFromBase64(base64: string): Uint8Array {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes;
}

function concatBytes(left: Uint8Array, right: Uint8Array): Uint8Array {
  if (left.length === 0) return right;
  if (right.length === 0) return left;
  const joined = new Uint8Array(left.length + right.length);
  joined.set(left, 0);
  joined.set(right, left.length);
  return joined;
}

/**
 * Splits `carried + chunk` at its last newline byte and decodes only the
 * complete lines before it. The tail stays bytes until the next chunk, so a
 * cut UTF-8 sequence is never decoded alone.
 */
function takeCompleteLines(
  carried: Uint8Array,
  chunk: Uint8Array,
): { text: string; carry: Uint8Array<ArrayBufferLike> } {
  const joined = concatBytes(carried, chunk);
  let lastNewline = -1;
  for (let index = joined.length - 1; index >= 0; index -= 1) {
    if (joined[index] === NEWLINE) {
      lastNewline = index;
      break;
    }
  }
  if (lastNewline < 0) return { text: "", carry: joined };

  const text = new TextDecoder("utf-8").decode(
    joined.subarray(0, lastNewline + 1),
  );
  const tail = new Uint8Array(joined.length - lastNewline - 1);
  tail.set(joined.subarray(lastNewline + 1));
  return { text, carry: tail };
}

async function readBytes(
  api: CostReaderApi,
  path: string,
  offset: number,
  length: number,
): Promise<Uint8Array | null> {
  try {
    const answer = await api.fsReadBytes(path, offset, length);
    return bytesFromBase64(answer.base64);
  } catch {
    return null;
  }
}

/**
 * Reads appended bytes of the session transcript and keeps a running cost.
 *
 * The first update of a long transcript reads it in chunks; later updates
 * read only what was appended.
 */
export class TranscriptMeter {
  private path = "";
  private offset = 0;
  private carryBytes: Uint8Array<ArrayBufferLike> = new Uint8Array(0);
  private seen = new Set<string>();
  private cost = 0;
  private cacheRead = 0;
  private isReady = false;

  get isMeterReady(): boolean {
    return this.isReady;
  }

  get totalCost(): number {
    return this.cost;
  }

  get cacheReadTokens(): number {
    return this.cacheRead;
  }

  reset(): void {
    this.resetPath("");
  }

  async update(api: CostReaderApi, path: string): Promise<void> {
    if (path !== this.path) this.resetPath(path);
    if (this.path === "") {
      this.isReady = false;
      return;
    }

    let size: number;
    try {
      size = (await api.fsStat(this.path)).size;
    } catch {
      this.isReady = false;
      return;
    }

    if (size < this.offset) this.resetPath(this.path);
    if (size === this.offset) {
      this.isReady = true;
      return;
    }

    while (this.offset < size) {
      const length = Math.min(CHUNK_BYTES, size - this.offset);
      const bytes = await readBytes(api, this.path, this.offset, length);
      if (bytes === null) {
        this.isReady = false;
        return;
      }
      this.offset += length;
      this.consume(bytes);
    }

    if (this.carryBytes.length > 0) {
      const tail = new TextDecoder("utf-8").decode(this.carryBytes);
      const obj = parseJsonObject(tail);
      if (obj) {
        this.consumeObject(obj);
        this.carryBytes = new Uint8Array(0);
      } else if (this.carryBytes.length > MAX_CARRY) {
        this.carryBytes = new Uint8Array(0);
      }
    }

    this.isReady = true;
  }

  private resetPath(path: string): void {
    this.path = path;
    this.offset = 0;
    this.carryBytes = new Uint8Array(0);
    this.seen.clear();
    this.cost = 0;
    this.cacheRead = 0;
    this.isReady = false;
  }

  private consume(bytes: Uint8Array): void {
    const { text: chunk, carry } = takeCompleteLines(this.carryBytes, bytes);
    this.carryBytes = carry;

    for (const line of chunk.split("\n")) {
      const obj = parseJsonObject(line);
      if (obj) this.consumeObject(obj);
    }

    if (this.carryBytes.length > MAX_CARRY) {
      this.carryBytes = new Uint8Array(0);
    }
  }

  private consumeObject(obj: JsonObject): void {
    const priced = priceParsedLine(obj, this.seen);
    this.cost += priced.cost;
    if (priced.hasUsage) this.cacheRead = priced.cacheRead;
  }
}

async function fileCost(
  api: CostReaderApi,
  path: string,
  seen: Set<string>,
): Promise<number> {
  let size: number;
  try {
    size = (await api.fsStat(path)).size;
  } catch {
    return 0;
  }

  let total = 0;
  let offset = 0;
  let carry: Uint8Array<ArrayBufferLike> = new Uint8Array(0);

  while (offset < size) {
    const length = Math.min(CHUNK_BYTES, size - offset);
    const bytes = await readBytes(api, path, offset, length);
    if (bytes === null) return total;
    offset += length;

    const taken = takeCompleteLines(carry, bytes);
    carry = taken.carry;
    for (const line of taken.text.split("\n")) {
      total += priceLine(line, seen).cost;
    }
    if (carry.length > MAX_CARRY) carry = new Uint8Array(0);
  }

  if (carry.length > 0) {
    total += priceLine(new TextDecoder("utf-8").decode(carry), seen).cost;
  }
  return total;
}

/** Total spend under every `.jsonl` beneath `root`, deduplicated by request. */
export async function scanProjects(
  api: CostReaderApi,
  root: string,
): Promise<number> {
  const seen = new Set<string>();
  const stack = [root];
  let total = 0;

  while (stack.length > 0) {
    const directory = stack.pop();
    if (directory === undefined) break;

    let entries;
    try {
      entries = await api.fsList(directory);
    } catch {
      continue;
    }

    for (const entry of entries) {
      if (entry.kind === "dir" && entry.isLink !== true) {
        stack.push(joinPath(directory, entry.name));
      } else if (entry.kind === "file" && entry.name.endsWith(".jsonl")) {
        total += await fileCost(api, joinPath(directory, entry.name), seen);
      }
      if (seen.size > MAX_SEEN) seen.clear();
    }
  }

  return total;
}
