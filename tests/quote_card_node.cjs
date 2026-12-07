const assert = require("node:assert/strict");
const { resolve } = require("node:path");
const fs = require("node:fs");
const test = async () => {
  const { quoteAt, createMonitor } = require("../site/quote-card.js");
  const now = 1796644800000;
  const base = { status: "LIVE_SNAPSHOT", symbol: "TSLA", session: "PRE", provider_updated_ms: now - 150,
    received_at_ms: now, bid: 100.10, ask: 100.14, bid_size: 300, ask_size: 200 };
  assert.equal(quoteAt(base, "TSLA", 4999).status, "STALE");
  assert.equal(quoteAt(base, "TSLA", 10).bid, 100.10);
  assert.equal(quoteAt(base, "SPCX", 10).status, "MISSING");
  assert.equal(quoteAt({ ...base, ask_size: null }, "TSLA", 10).status, "MISSING");
  let resolveFirst;
  let secondStarted = false;
  let clock = 50;
  const frames = [];
  const desk = createMonitor({now: () => clock, paint: frame => frames.push(frame),
    read: symbol => symbol === "TSLA" ? new Promise(r => { resolveFirst = r; })
      : (secondStarted = true, Promise.resolve({ ...base, symbol: "SPCX" }))});
  const old = desk.select("TSLA");
  await desk.select("SPCX");
  assert.equal(secondStarted, true);
  assert.equal(frames.at(-1).symbol, "SPCX");
  assert.equal(frames.at(-1).status, "LIVE_SNAPSHOT");
  resolveFirst(base);
  await old;
  assert.equal(frames.at(-1).symbol, "SPCX");
  clock += 6000;
  desk.repaint();
  assert.equal(frames.at(-1).status, "STALE");
  assert.equal(frames.at(-1).bid, undefined);
  const site = fs.readFileSync(resolve(__dirname, "../site/index.html"), "utf8");
  assert.match(site, /公开快照[^<]*未接实时行情/);
  assert.match(site, /data-quote-mode="public"/);
  assert.doesNotMatch(site, /data-quote-mode="private"|\/api\/quote|127\.0\.0\.1/);
};
test().then(() => console.log("quote card live, stale, race, public isolation checks passed"),
  error => { console.error(error); process.exitCode = 1; });
