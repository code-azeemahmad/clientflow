import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { checkFile, PutFailedError, putFile } from "@/lib/upload";

const MB = 1024 * 1024;

function file(type: string, size: number, name = "march.pdf"): File {
  const made = new File(["x"], name, { type });
  Object.defineProperty(made, "size", { value: size });
  return made;
}

describe("checkFile", () => {
  it("accepts a PDF up to 25 MB", () => {
    expect(checkFile(file("application/pdf", 25 * MB), false)).toEqual({
      file: { name: "march.pdf", type: "application/pdf", size: 25 * MB },
    });
  });

  it.each([
    ["another type", "text/html", 10, false, /PDF, JPG or PNG/],
    ["an unknown type", "", 10, false, /PDF, JPG or PNG/],
    ["an empty file", "application/pdf", 0, false, /empty/],
    ["over 25 MB", "application/pdf", 25 * MB + 1, false, /25 MB/],
    ["over 5 MB on a demo", "image/png", 5 * MB + 1, true, /5 MB/],
  ])("refuses %s", (_case, type, size, isDemo, message) => {
    expect(checkFile(file(type, size), isDemo)).toEqual({
      problem: expect.stringMatching(message) as string,
    });
  });

  it("keeps the extension of a name that is too long", () => {
    const checked = checkFile(
      file("application/pdf", 10, `${"a".repeat(300)}.pdf`),
      false,
    );
    if (!("file" in checked)) throw new Error("refused");
    expect(checked.file.name).toHaveLength(255);
    expect(checked.file.name.endsWith(".pdf")).toBe(true);
  });
});

/** The parts of XMLHttpRequest that putFile uses, driven by the test. */
class FakeXhr {
  static last: FakeXhr;
  status = 0;
  headers: Record<string, string> = {};
  opened: string[] = [];
  body: unknown;
  upload: { onprogress?: (event: Partial<ProgressEvent>) => void } = {};
  onload?: () => void;
  onerror?: () => void;
  onabort?: () => void;
  constructor() {
    FakeXhr.last = this;
  }
  open(...args: string[]) {
    this.opened = args;
  }
  setRequestHeader(name: string, value: string) {
    this.headers[name] = value;
  }
  send(body: unknown) {
    this.body = body;
  }
  abort() {
    this.onabort?.();
  }
}

describe("putFile", () => {
  const URL_ = "https://storage.example/key?X-Amz-Signature=secret";
  beforeEach(() => vi.stubGlobal("XMLHttpRequest", FakeXhr));
  afterEach(() => vi.unstubAllGlobals());

  function start() {
    const percents: number[] = [];
    const abort = new AbortController();
    const body = file("application/pdf", 10);
    const result = putFile({
      url: URL_,
      headers: { "Content-Type": "application/pdf" },
      file: body,
      onProgress: (percent) => percents.push(percent),
      signal: abort.signal,
    });
    return { percents, abort, body, result, xhr: FakeXhr.last };
  }

  it("PUTs the file with the signed headers and reports progress", async () => {
    const { percents, body, result, xhr } = start();
    xhr.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 3 });
    xhr.status = 200;
    xhr.onload?.();

    await expect(result).resolves.toBeUndefined();
    expect(xhr.opened).toEqual(["PUT", URL_]);
    expect(xhr.headers).toEqual({ "Content-Type": "application/pdf" });
    expect(xhr.body).toBe(body);
    expect(percents).toEqual([33]);
  });

  it("fails on a refused PUT without leaking the signed URL", async () => {
    const { result, xhr } = start();
    xhr.status = 403;
    xhr.onload?.();

    const error: unknown = await result.catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(PutFailedError);
    expect(String(error)).not.toContain("storage.example");
  });

  it("stops the transfer when aborted", async () => {
    const { abort, result } = start();
    abort.abort();
    await expect(result).rejects.toBeInstanceOf(PutFailedError);
  });
});
