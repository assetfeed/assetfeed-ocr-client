import { readFile } from "node:fs/promises";

export const BASE_URL = "https://api.assetfeed.com/api/v1/models";
export const MODEL = "assetfeed/assetfeed-ocr-v1";
export const MAX_IMAGE_BYTES = 15 * 1024 * 1024;
/** The API answers 413 to a larger request body. */
export const MAX_BODY_BYTES = 4 * 1024 * 1024;
/** Seconds; a longer wait (hourly limit) is thrown to the caller. */
const MAX_RETRY_AFTER = 60;
const VERSION = "0.1.0";

/** A file path, an http(s) URL, or the image bytes. */
export type ImageInput = string | Uint8Array | ArrayBuffer | Blob;

export interface ClientOptions {
  /** Defaults to the ASSETFEED_API_KEY environment variable. */
  apiKey?: string;
  baseUrl?: string;
  /** Milliseconds per request, 60000 by default. */
  timeout?: number;
}

/** Any failed call: `status` is the HTTP status (undefined before sending), `code` the API error code. */
export class AssetFeedOCRError extends Error {
  constructor(message: string, readonly status?: number, readonly code?: string) {
    super(status === undefined ? message : `${status}: ${message}`);
    this.name = "AssetFeedOCRError";
  }
}

function mime(b: Uint8Array): string {
  const ascii = (from: number, to: number) => String.fromCharCode(...b.subarray(from, to));
  if (b[0] === 0x89 && ascii(1, 8) === "PNG\r\n\x1a\n") return "image/png";
  if (b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "image/jpeg";
  if (ascii(0, 4) === "RIFF" && ascii(8, 12) === "WEBP") return "image/webp";
  if (ascii(0, 6) === "GIF87a" || ascii(0, 6) === "GIF89a") return "image/gif";
  throw new AssetFeedOCRError("unsupported image format: use PNG, JPEG, WebP or GIF");
}

/** An http(s) URL as is, anything else as a base64 data URL. */
async function imageUrl(image: ImageInput): Promise<string> {
  if (typeof image === "string" && /^https?:\/\//i.test(image)) return image;
  let bytes: Uint8Array;
  if (typeof image === "string") bytes = await readFile(image);
  else if (image instanceof Uint8Array) bytes = image;
  else if (image instanceof ArrayBuffer) bytes = new Uint8Array(image);
  else if (typeof Blob !== "undefined" && image instanceof Blob) bytes = new Uint8Array(await image.arrayBuffer());
  else throw new TypeError(`unsupported image type: ${Object.prototype.toString.call(image)}`);
  if (bytes.length > MAX_IMAGE_BYTES) {
    throw new AssetFeedOCRError(`image is ${bytes.length} bytes, the limit is ${MAX_IMAGE_BYTES}`);
  }
  return `data:${mime(bytes)};base64,${Buffer.from(bytes.buffer, bytes.byteOffset, bytes.length).toString("base64")}`;
}

/** Seconds to wait before the one retry of a 429, or undefined to throw it now (credits spent, long limit). */
function retryAfter(header: string | null, code?: string): number | undefined {
  if (header === null) return code === "busy" ? 1 : undefined; // "busy" is a momentary refusal that carries no Retry-After
  const delay = Number(header);
  return header.trim() !== "" && delay >= 0 && delay <= MAX_RETRY_AFTER ? delay : undefined;
}

export class Client {
  readonly apiKey: string;
  readonly baseUrl: string;
  readonly timeout: number;

  constructor(options: ClientOptions = {}) {
    const apiKey = options.apiKey || process.env.ASSETFEED_API_KEY;
    if (!apiKey) throw new AssetFeedOCRError("no API key: pass apiKey or set ASSETFEED_API_KEY");
    this.apiKey = apiKey;
    this.baseUrl = (options.baseUrl ?? BASE_URL).replace(/\/+$/, "");
    this.timeout = options.timeout ?? 60_000;
  }

  /** The text found in one image, in the shape tesseract.js returns. */
  async recognize(image: ImageInput): Promise<{ data: { text: string } }> {
    const part = { type: "image_url", image_url: { url: await imageUrl(image) } };
    const body = JSON.stringify({ model: MODEL, messages: [{ role: "user", content: [part] }] });
    const size = Buffer.byteLength(body);
    if (size > MAX_BODY_BYTES) {
      throw new AssetFeedOCRError(
        `request is ${size} bytes, the limit is ${MAX_BODY_BYTES}: send a smaller image or an http(s) URL`,
      );
    }
    const answer = await this.post(body);
    return { data: { text: answer.choices[0].message.content ?? "" } };
  }

  /** The text of each image, in order. */
  async read(images: Iterable<ImageInput>): Promise<string[]> {
    // One request per image: a request with several images returns their texts joined into one string.
    const texts: string[] = [];
    for (const image of images) texts.push((await this.recognize(image)).data.text);
    return texts;
  }

  private async post(body: string): Promise<any> {
    for (let attempt = 0; ; attempt++) {
      let response: Response;
      try {
        response = await fetch(`${this.baseUrl}/chat/completions`, {
          method: "POST",
          body,
          headers: {
            Authorization: `Bearer ${this.apiKey}`,
            "Content-Type": "application/json",
            Accept: "application/json",
            "User-Agent": `assetfeed-ocr-js/${VERSION}`,
          },
          signal: AbortSignal.timeout(this.timeout),
        });
      } catch (e) {
        throw new AssetFeedOCRError(`connection failed: ${(e as Error).message}`);
      }
      if (response.ok) return response.json();
      const raw = await response.text();
      let error: unknown;
      try {
        error = JSON.parse(raw).error;
      } catch {}
      let code: string | undefined;
      let message: string | undefined;
      if (typeof error === "string") code = message = error;
      else if (error && typeof error === "object") ({ code, message } = error as { code?: string; message?: string });
      message ||= raw.slice(0, 200).trim() || response.statusText;
      const delay = retryAfter(response.headers.get("Retry-After"), code);
      if (response.status === 429 && attempt === 0 && delay !== undefined) {
        await new Promise((resolve) => setTimeout(resolve, delay * 1000));
        continue;
      }
      throw new AssetFeedOCRError(message, response.status, code ?? undefined);
    }
  }
}

/**
 * The text found in one image: `const { data: { text } } = await recognize(image)`.
 * A tesseract.js language string as the second argument is accepted and ignored.
 */
export function recognize(image: ImageInput, langsOrOptions?: string | ClientOptions, options?: ClientOptions) {
  const opts = typeof langsOrOptions === "string" ? options : langsOrOptions;
  return new Client(opts).recognize(image);
}

/** The text of each image, in order. */
export function read(images: Iterable<ImageInput>, options?: ClientOptions): Promise<string[]> {
  return new Client(options).read(images);
}
