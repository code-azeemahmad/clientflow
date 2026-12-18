/**
 * Sending a file from the browser straight to storage (docs/architecture.md §7). XHR, not
 * fetch: only XHR reports upload progress. The presigned URL is used here and never kept.
 */
import type { UploadCreate } from "@/lib/api/generated";

export type UploadType = UploadCreate["content_type"];

const UPLOAD_TYPES: readonly string[] = [
  "application/pdf",
  "image/jpeg",
  "image/png",
] satisfies UploadType[];
export const ACCEPT = UPLOAD_TYPES.join(",");

const MB = 1024 * 1024;
const MAX_MB = 25;
const DEMO_MAX_MB = 5;
const MAX_NAME = 255; // the API's limit on `filename`

export type CheckedFile = {
  name: string;
  type: UploadType;
  size: number;
};

/** What the API would refuse anyway, said before anything is sent. The server still decides. */
export function checkFile(
  file: File,
  isDemo: boolean,
): { file: CheckedFile } | { problem: string } {
  if (!isUploadType(file.type))
    return { problem: "Please choose a PDF, JPG or PNG file." };
  if (file.size === 0)
    return { problem: "This file is empty. Please choose another one." };
  const maxMb = isDemo ? DEMO_MAX_MB : MAX_MB;
  if (file.size > maxMb * MB)
    return {
      problem: `This file is larger than ${maxMb} MB. Please choose a smaller one.`,
    };
  return {
    file: { name: shortName(file.name), type: file.type, size: file.size },
  };
}

function isUploadType(type: string): type is UploadType {
  return UPLOAD_TYPES.includes(type);
}

/** Keeps the end of a very long name, where the extension is. */
function shortName(name: string): string {
  return name.length > MAX_NAME ? name.slice(-MAX_NAME) : name;
}

export class PutFailedError extends Error {}

/** PUT `file` to a presigned URL; `onProgress` gets whole percents. */
export function putFile({
  url,
  headers,
  file,
  onProgress,
  signal,
}: {
  url: string;
  headers: Record<string, string>;
  file: File;
  onProgress: (percent: number) => void;
  signal: AbortSignal;
}): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const abort = () => xhr.abort();
    const settle = (done: () => void) => {
      signal.removeEventListener("abort", abort);
      done();
    };
    // Never the URL or the response in an error: both can end up in a log.
    const fail = () =>
      settle(() => reject(new PutFailedError("The upload did not finish")));

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable)
        onProgress(Math.floor((event.loaded * 100) / event.total));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) settle(resolve);
      else fail();
    };
    xhr.onerror = fail;
    xhr.onabort = fail;
    if (signal.aborted) {
      fail();
      return;
    }
    signal.addEventListener("abort", abort);
    xhr.open("PUT", url);
    for (const [name, value] of Object.entries(headers))
      xhr.setRequestHeader(name, value);
    xhr.send(file);
  });
}
