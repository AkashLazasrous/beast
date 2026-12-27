const test = require("node:test");
const assert = require("node:assert");
const { vat } = require("../src/vat.js");

test("VAT of a round price", () => {
  assert.strictEqual(vat(100, 19), 19);
});
