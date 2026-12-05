const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

const html = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
const match = html.match(/function parseCsv\(text\)\{[\s\S]*?\r?\n\}/);
if (!match) throw new Error("parseCsv was not found in frontend/index.html");
const parseCsv = vm.runInNewContext(`${match[0]}; parseCsv`);
const inlineScripts = [...html.matchAll(/<script(?:\s[^>]*)?>([\s\S]*?)<\/script>/gi)]
  .map((script) => script[1])
  .filter((script) => script.trim());

test("CSV parser handles quoted commas, escaped quotes, and multiline fields", () => {
  const actual = parseCsv('\uFEFFname,description\r\n"Capacitor, 10uF","Says ""premium""\nand reliable"\r\n');
  assert.deepEqual(JSON.parse(JSON.stringify(actual)), [
    ["name", "description"],
    ["Capacitor, 10uF", 'Says "premium"\nand reliable'],
  ]);
});

test("CSV parser ignores blank lines and rejects an unclosed quoted field", () => {
  assert.deepEqual(JSON.parse(JSON.stringify(parseCsv("name,sku\n\nPart A,A1\n\n"))), [
    ["name", "sku"],
    ["Part A", "A1"],
  ]);
  assert.throws(() => parseCsv('name\n"unfinished'), /unclosed quoted field/i);
});

test("the active frontend inline JavaScript parses", () => {
  assert.equal(inlineScripts.length, 1);
  assert.doesNotThrow(() => new vm.Script(inlineScripts[0]));
});
