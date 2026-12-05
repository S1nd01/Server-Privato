import test from "node:test";
import assert from "node:assert/strict";
import { analyzeHostingLinks, eligibleHttpLinks, MAX_LINKS, MAX_INPUT } from "../src/hosting-links.js";

test("distinguishes candidate paths, pages, magnet and fragment", () => {
  const rows = analyzeHostingLinks([
    "https://example.org/file.zip?version=1",
    "https://example.org/share#file.rar",
    "https://example.org/share?name=file.rar",
    "magnet:?xt=urn:btih:" + "a".repeat(40),
  ].join("\n")).rows;
  assert.deepEqual(rows.map(r => r.kind), ["file_candidate", "web_page", "web_page", "magnet"]);
  assert.equal(rows[1].host, "example.org");
  assert.equal(eligibleHttpLinks(rows).length, 3);
});
test("rejects other schemes, malformed URLs, credentials and invalid magnets", () => {
  const rows = analyzeHostingLinks([
    "javascript:alert(1)", "file:///tmp/test", "https://", "https://u:p@example.org/file.zip",
    "https://example.org/my file.zip", "magnet:?xt=urn:btih:bad", "https:\\\\example.org",
    "magnet:?xt=urn:btih:"+"a".repeat(40)+"&xt=urn:btih:"+"b".repeat(40)
  ].join("\n")).rows;
  assert.ok(rows.every(r => r.kind === "invalid"));
  assert.deepEqual(eligibleHttpLinks(rows), []);
});
test("preserves exact URLs and order, ignores blank lines and exact duplicates", () => {
  const u = "https://example.org/part.zip?x=1#marker";
  const v = "https://example.org/part.zip?x=2";
  const result = analyzeHostingLinks("  "+u+"\r\n\r\n"+u+"\n"+v);
  assert.deepEqual(result.rows.map(r => r.line), [1,3,4]);
  assert.equal(result.rows[1].duplicate, true);
  assert.deepEqual(eligibleHttpLinks(result.rows), [u,v]);
});
test("bounds input and link count", () => {
  assert.ok(analyzeHostingLinks("a".repeat(MAX_INPUT+1)).error);
  assert.ok(analyzeHostingLinks(Array(MAX_LINKS+1).fill("https://example.org/").join("\n")).error);
  assert.equal(analyzeHostingLinks("https://example.org/"+"x".repeat(4096)).rows[0].kind, "invalid");
  assert.equal(analyzeHostingLinks("").rows.length, 0);
});
