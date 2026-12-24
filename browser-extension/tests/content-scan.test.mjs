import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../content.js", import.meta.url), "utf8");
const media = name => ({
  nodeType: 1, matches: selector => selector === "img", querySelectorAll: () => [],
  currentSrc: "https://fixture.invalid/" + name + ".png", srcset: "", alt: name,
  naturalWidth: 240, naturalHeight: 160,
});
const root = (...images) => ({
  nodeType: 1,
  querySelectorAll(selector) { return selector === "img" ? images : []; },
});
function harness() {
  let observe;
  let serial = 0;
  const timers = new Map(), messages = [];
  const images = [media("initial")];
  const element = () => ({
    ...root(), style: {}, attachShadow: () => ({ append() {} }), addEventListener() {}, appendChild() {},
  });
  const document = {
    querySelectorAll(selector) { return selector === "img" ? images : []; },
    getElementById() { return null; },
    documentElement: { appendChild() {} },
    createElement: element,
  };
  const window = {
    clearTimeout(id) { timers.delete(id); },
    setTimeout(fn) { const id = ++serial; timers.set(id, fn); return id; },
    setInterval() {}, addEventListener() {},
  };
  runInNewContext(source, {
    document, window, URL, location: { href: "https://fixture.invalid/" },
    Node: { ELEMENT_NODE: 1 },
    MutationObserver: class { constructor(fn) { observe = fn; } observe() {} },
    chrome: { runtime: { async sendMessage(message) { messages.push(message); return {ok: true, count: 0}; } } },
  });
  return {
    change(...nodes) { observe([{addedNodes: nodes}]); },
    images,
    flush() { for (const [id,fn] of timers) { timers.delete(id); fn(); } },
    urls: () => messages.filter(m => m.type === "galaxy:candidate-batch").flatMap(m => Array.from(m.candidates, c => c.url)),
  };
}

test("initial page scan survives the adjacent content script injecting an empty UI host", () => {
  const h = harness();
  h.change(root()); // element-actions.js installs its shadow host at document_idle.
  h.flush();
  assert.deepEqual(h.urls(), ["https://fixture.invalid/initial.png"]);
});

test("coalesced mutations on distinct roots cannot discard an earlier gallery", () => {
  const h = harness();
  h.flush();
  const a = media("first"), b = media("second");
  h.images.push(a, b);
  h.change(root(a));
  h.change(root(b));
  h.flush();
  assert.deepEqual(h.urls(), ["https://fixture.invalid/initial.png", "https://fixture.invalid/first.png", "https://fixture.invalid/second.png"]);
});


test("a single mutation record with multiple added siblings retains each image", () => {
  const h = harness();
  h.flush();
  const a = media("one"), b = media("two");
  h.images.push(a,b);
  h.change(root(a), root(b));
  h.flush();
  assert.deepEqual(h.urls(), ["https://fixture.invalid/initial.png", "https://fixture.invalid/one.png", "https://fixture.invalid/two.png"]);
});

test("a directly inserted image is scanned as the root itself", () => {
  const h = harness();
  h.flush();
  const appended = media("direct");
  h.images.push(appended);
  h.change(appended);
  h.flush();
  assert.deepEqual(h.urls(), ["https://fixture.invalid/initial.png", "https://fixture.invalid/direct.png"]);
});
