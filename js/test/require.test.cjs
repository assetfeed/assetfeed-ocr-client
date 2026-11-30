const assert = require("node:assert/strict");
const { it } = require("node:test");

it("loads the CommonJS build", () => {
  const ocr = require("assetfeed-ocr");
  assert.equal(typeof ocr.recognize, "function");
  assert.equal(typeof ocr.read, "function");
  assert.equal(typeof ocr.Client, "function");
  assert.throws(() => new ocr.Client({ apiKey: "" }), ocr.AssetFeedOCRError);
});
