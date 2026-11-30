import assert from "node:assert/strict";
import { mkdtempSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, beforeEach, describe, it } from "node:test";

import { AssetFeedOCRError, Client, read, recognize } from "../dist/esm/index.js";

// A 1x1 PNG.
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII=", "base64");
const SIG = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const png = (text) => Buffer.concat([SIG, Buffer.from(text)]);

// Records each request; `replies` are [status, headers, body] answered in turn, then a 200 echoing the image.
let requests = [];
let replies = [];
let server;
let baseUrl;

before(async () => {
  server = createServer((req, res) => {
    let raw = "";
    req.on("data", (chunk) => (raw += chunk));
    req.on("end", () => {
      const body = JSON.parse(raw);
      requests.push({ path: req.url, headers: req.headers, body });
      let [status, headers, payload] = replies.shift() ?? [200, {}, null];
      if (!payload) {
        const url = body.messages.at(-1).content[0].image_url.url;
        const text = url.startsWith("data:") ? Buffer.from(url.split(",")[1], "base64").subarray(8).toString() : url;
        payload = { choices: [{ message: { role: "assistant", content: text } }] };
      }
      res.writeHead(status, { "Content-Type": "application/json", ...headers });
      res.end(JSON.stringify(payload));
    });
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  baseUrl = `http://127.0.0.1:${server.address().port}/api/v1/models`;
});

after(() => server.close());

describe("client", () => {
  let client;
  beforeEach(() => {
    requests = [];
    replies = [];
    client = new Client({ apiKey: "key-1", baseUrl });
  });

  it("sends the key as a Bearer token and the image as a data URL", async () => {
    await client.recognize(PNG);
    const { path, headers, body } = requests[0];
    assert.equal(path, "/api/v1/models/chat/completions");
    assert.equal(headers.authorization, "Bearer key-1");
    assert.equal(body.model, "assetfeed/assetfeed-ocr-v1");
    assert.deepEqual(body.messages[0].content[0], {
      type: "image_url",
      image_url: { url: "data:image/png;base64," + PNG.toString("base64") },
    });
  });

  it("reads the key from ASSETFEED_API_KEY", async () => {
    process.env.ASSETFEED_API_KEY = "env-key";
    try {
      await new Client({ baseUrl }).recognize(PNG);
    } finally {
      delete process.env.ASSETFEED_API_KEY;
    }
    assert.equal(requests[0].headers.authorization, "Bearer env-key");
    assert.throws(() => new Client(), AssetFeedOCRError);
  });

  it("reads many images in order, one request each", async () => {
    const images = Array.from({ length: 10 }, (_, i) => png(`img${i}`));
    assert.deepEqual(await client.read(images), images.map((_, i) => `img${i}`));
    assert.equal(requests.length, 10);
    assert.ok(requests.every((r) => r.body.messages[0].content.length === 1));
  });

  it("accepts a path, a Uint8Array, a Blob and a URL", async () => {
    const file = join(mkdtempSync(join(tmpdir(), "afocr-")), "a.png");
    writeFileSync(file, png("file"));
    assert.equal((await client.recognize(file)).data.text, "file");
    assert.equal((await client.recognize(new Uint8Array(png("u8")))).data.text, "u8");
    assert.equal((await client.recognize(new Blob([png("blob")]))).data.text, "blob");
    assert.equal((await client.recognize("https://example.com/a.jpg")).data.text, "https://example.com/a.jpg");
    assert.equal(requests.at(-1).body.messages[0].content[0].image_url.url, "https://example.com/a.jpg");
    for (const [bytes, type] of [
      [Buffer.from([0xff, 0xd8, 0xff, 0xe0]), "jpeg"],
      [Buffer.from("RIFF0000WEBPVP8 "), "webp"],
      [Buffer.from("GIF89a.."), "gif"],
    ]) {
      await client.recognize(bytes);
      assert.ok(requests.at(-1).body.messages[0].content[0].image_url.url.startsWith(`data:image/${type};`));
    }
  });

  it("rejects unsupported formats and oversized images before sending", async () => {
    await assert.rejects(client.recognize(Buffer.from("%PDF-1.7")), /unsupported image format/);
    await assert.rejects(client.recognize(Buffer.concat([SIG, Buffer.alloc(15 * 1024 * 1024)])), /limit is 15728640/);
    await assert.rejects(client.recognize(Buffer.concat([SIG, Buffer.alloc(3 * 1024 * 1024 + 200 * 1024)])), /limit is 4194304/);
    await assert.rejects(client.recognize(42), TypeError);
    assert.equal(requests.length, 0);
  });

  it("maps 401 to AssetFeedOCRError", async () => {
    replies = [[401, {}, { success: false, error: { code: "invalid_api_key", message: "Invalid or revoked API key." } }]];
    await assert.rejects(client.recognize(PNG), (e) => {
      assert.ok(e instanceof AssetFeedOCRError);
      assert.equal(e.status, 401);
      assert.equal(e.code, "invalid_api_key");
      assert.match(e.message, /Invalid or revoked API key\./);
      return true;
    });
  });

  it("does not retry a 429 for spent credits", async () => {
    replies = [[429, {}, { success: false, error: { code: "insufficient_credits", message: "This call costs 1 credits" } }]];
    await assert.rejects(client.recognize(PNG), { status: 429, code: "insufficient_credits" });
    assert.equal(requests.length, 1);
  });

  it("honours Retry-After once", async () => {
    const limited = [429, { "Retry-After": "0" }, { success: false, error: { code: "rate_limited", message: "slow down" } }];
    replies = [limited];
    assert.equal((await client.recognize(png("ok"))).data.text, "ok");
    assert.equal(requests.length, 2);
    requests = [];
    replies = [limited, limited];
    await assert.rejects(client.recognize(PNG), { status: 429 });
    assert.equal(requests.length, 2);
    requests = [];
    replies = [[429, { "Retry-After": "3600" }, { error: { code: "rate_limited", message: "hourly" } }]];
    await assert.rejects(client.recognize(PNG), { status: 429 });
    assert.equal(requests.length, 1);
  });

  it("reads the error shapes of the model service", async () => {
    replies = [
      [400, {}, { error: { message: "image rejected (400)", type: "invalid_request_error", code: null } }],
      [403, {}, { error: "age_review_required" }],
    ];
    await assert.rejects(client.recognize(PNG), /400: image rejected/);
    await assert.rejects(client.recognize(PNG), { status: 403, code: "age_review_required" });
  });

  it("module functions accept a tesseract.js language argument", async () => {
    const { data: { text } } = await recognize(png("hi"), "eng", { apiKey: "k", baseUrl });
    assert.equal(text, "hi");
    assert.deepEqual(await read([png("a"), png("b")], { apiKey: "k", baseUrl }), ["a", "b"]);
  });
});

describe("live", { skip: !process.env.ASSETFEED_API_KEY && "set ASSETFEED_API_KEY to run the live test" }, () => {
  it("reads an image", async () => {
    const { data } = await recognize(PNG);
    assert.equal(typeof data.text, "string");
  });
});
