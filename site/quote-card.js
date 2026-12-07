/* Shared display only; Pages never starts a connection. */
(function () {
  "use strict";
  const labels = {
    PUBLIC: "公开快照 · 未接实时行情", WAITING: "读取报价", LIVE_SNAPSHOT: "IBKR 实时快照",
    DISCONNECTED: "未连接 IBKR", DELAYED: "非实时或无报价权限",
    STALE: "报价已过期", MISSING: "缺少可用买卖报价", HALTED: "暂停交易",
    CLOSED: "不在本面板支持的时段", UNSUPPORTED: "不支持该标的"
  };
  const sessionLabels = { PRE: "盘前", RTH: "常规时段", POST: "盘后" };
  const pending = (symbol, status) => ({ symbol, status });
  const valid = x => typeof x === "number" && Number.isFinite(x) && x > 0;
  const integer = x => valid(x) && Number.isSafeInteger(x);

  function quoteAt(raw, symbol, elapsed) {
    if (!raw || raw.symbol !== symbol) return pending(symbol, "MISSING");
    if (!Object.hasOwn(labels, raw.status) || raw.status === "PUBLIC") return pending(symbol, "MISSING");
    if (raw.status !== "LIVE_SNAPSHOT") return pending(symbol, raw.status);
    const { provider_updated_ms: updated, received_at_ms: received } = raw;
    if (!integer(updated) || updated < 1000000000000 || !integer(received)
      || !Object.hasOwn(sessionLabels, raw.session) || !valid(raw.bid) || !valid(raw.ask)
      || raw.bid > raw.ask || !integer(raw.bid_size) || !integer(raw.ask_size)
      || !(elapsed >= 0)) {
      return pending(symbol, "MISSING");
    }
    if (received < updated || received - updated + elapsed > 5000) return pending(symbol, "STALE");
    return raw;
  }

  function createMonitor({read, paint, now}) {
    let generation = 0, symbol = "", value = null, fetched = 0, inflight = null;
    function repaint() {
      if (!symbol) return;
      paint(value ? quoteAt(value, symbol, Math.max(0, now() - fetched)) : pending(symbol, "WAITING"));
    }
    function refresh() {
      if (!symbol || inflight === generation) return Promise.resolve();
      const current = generation, selected = symbol;
      const sent = now();
      inflight = current;
      return Promise.resolve(read(selected)).then(data => {
        if (current === generation) {
          value = data;
          fetched = sent;  // Conservative: include round-trip time since requesting.
        }
      }, () => {
        if (current === generation) value = pending(selected, "DISCONNECTED");
      }).finally(() => {
        if (current !== generation) return;
        inflight = null;
        repaint();
      });
    }
    function select(next) {
      if (next === symbol) return Promise.resolve();
      generation++;
      symbol = next;
      value = null;
      repaint();
      return refresh();
    }
    return { refresh, repaint, select };
  }

  function markup(el) {
    function append(parent, tag, text) {
      const child = document.createElement(tag);
      if (text) child.textContent = text;
      parent.appendChild(child);
      return child;
    }
    const status = append(el, "p", "");
    status.style.cssText = "margin:0 0 .55rem;font-size:.75rem;font-weight:600";
    status.setAttribute("role", "status");
    const list = append(el, "dl", "");
    list.style.cssText = "display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.5rem;margin:0";
    const fields = ["最佳买价 / 股数", "最佳卖价 / 股数", "买卖价差"].map(title => {
      const item = append(list, "div", "");
      append(item, "dt", title).style.cssText = "font-size:.7rem;opacity:.72";
      const field = append(item, "dd", "—");
      field.style.cssText = "margin:.2rem 0 0;font-weight:600;font-variant-numeric:tabular-nums";
      return field;
    });
    const help = append(el, "p", "");
    help.style.cssText = "margin:.65rem 0 0;font-size:.7rem;opacity:.75";
    const etTime = new Intl.DateTimeFormat("zh-CN", { timeZone: "America/New_York",
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" });
    const textPrice = x => "$" + x.toFixed(x < 1 ? 4 : 2);
    return function paint(quote) {
      const heading = (quote.symbol ? quote.symbol + " · " : "") + labels[quote.status];
      if (status.textContent !== heading) status.textContent = heading;
      if (quote.status === "LIVE_SNAPSHOT") {
        fields[0].textContent = textPrice(quote.bid) + " × " + quote.bid_size.toLocaleString("en-US");
        fields[1].textContent = textPrice(quote.ask) + " × " + quote.ask_size.toLocaleString("en-US");
        const spread = quote.ask - quote.bid;
        fields[2].textContent = "$" + (spread > 0 && spread < .01 ? spread.toFixed(4) : spread.toFixed(2));
        help.textContent = sessionLabels[quote.session] + " · IBKR 快照更新 " + etTime.format(quote.provider_updated_ms) + " ET";
      } else {
        fields.forEach(field => { field.textContent = "—"; });
        help.textContent = quote.status === "PUBLIC" ? "下方研究数字为历史快照或模拟，不代表现在能成交的价格。" : "未显示报价，不拿最后成交价补位。";
      }
    };
  }

  function mount(el) {
    const paint = markup(el);
    const selector = document.getElementById("qd-symbol");
    // Static Pages cannot enable this branch through a parameter, storage, or URL.
    if (el.dataset.quoteMode !== "private" || !selector || window.location.protocol !== "http:"
      || !["127.0.0.1", "localhost"].includes(window.location.hostname)) {
      const update = () => paint(pending(document.getElementById("activeSymbol")?.textContent.trim() || "", "PUBLIC"));
      update();
      const active = document.getElementById("activeSymbol");
      if (active) new MutationObserver(update).observe(active, {childList: true, characterData: true, subtree: true});
      return;
    }
    const monitor = createMonitor({
      paint, now: () => performance.now(),
      read: async symbol => {
        const response = await fetch("./api/quote?symbol=" + encodeURIComponent(symbol), {
          cache: "no-store", redirect: "error", credentials: "same-origin", signal: AbortSignal.timeout(4500)
        });
        if (!response.ok) throw Error("Quote unavailable");
        return response.json();
      }
    });
    const update = () => monitor.select(selector.value);
    selector.addEventListener("change", update);
    update();
    setInterval(() => {
      if (!document.hidden) monitor.refresh();
    }, 2000);
    setInterval(monitor.repaint, 250);
    document.addEventListener("visibilitychange", () => {
      monitor.repaint();
      if (!document.hidden) monitor.refresh();
    });
  }

  if (typeof module === "object" && module.exports) module.exports = {quoteAt, createMonitor};
  if (typeof document !== "undefined") {
    const el = document.querySelector("[data-quote-card]");
    if (el) mount(el);
  }
})();
