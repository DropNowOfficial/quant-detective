"use strict";
function populateSymbolDropdowns() {
  ["catSymbolSelect", "tmSymbolSelect", "dcfSymbolSelect"].forEach(id => {
    const sel = document.getElementById(id);
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = "";
    state.equities.forEach(eq => {
      const opt = document.createElement("option");
      opt.value = eq.symbol;
      opt.textContent = `${eq.symbol} · ${eq.cn}`;
      sel.appendChild(opt);
    });
    sel.value = state.equities.some(e => e.symbol === prev) ? prev : state.selectedSymbol;
  });
}

function injectCustomFlash(sym, headline, sourceLabel) {
  const cls = classifyHeadline(headline);
  const nowStr = new Date().toLocaleTimeString("zh-CN", { hour12: false }) + " ET";
  state.wireItems.unshift({
    id: "w_" + Date.now(),
    timeEt: nowStr,
    source: sourceLabel || "突发快讯演练",
    symbol: sym,
    headline,
    polarity: cls.polarity,
    impact: cls.impact
  });
  if (cls.polarity !== "NEUTRAL_NOISE") {
    state.customCatalysts[sym] = { polarity: cls.polarity, headline };
  }
  state.selectedSymbol = sym;
  renderAll(true);
  maybeWakeShockFromCatalyst(sym, headline, cls, Math.floor(Date.now() / 1000), true);
  speakMaster(`收到 ${sym} 突发快讯：「${headline}」→ ${cls.impact}！`, cls.polarity === "BEARISH_CRITICAL");
}

async function refreshLiveNewsFeed(fromUserClick) {
  const sym = state.selectedSymbol;
  const isInitialBootSync = !state.newsBootSynced && !fromUserClick;
  let added = 0;

  // 1. Direct Finnhub /company-news + /news?category=general
  const nowObj = new Date();
  const todayIso = nowObj.toISOString().slice(0, 10);
  const weekAgoIso = new Date(nowObj.getTime() - 6 * 86400000).toISOString().slice(0, 10);
  const [compNews, genNews] = await Promise.all([
    finnhubGet(`/company-news?symbol=${encodeURIComponent(sym)}&from=${weekAgoIso}&to=${todayIso}`, true, 4000),
    finnhubGet(`/news?category=general`, false, 4000)
  ]);

  const mergedRaw = [];
  if (Array.isArray(compNews)) compNews.slice(0, 5).forEach(n => mergedRaw.push({ ...n, _sym: sym }));
  if (Array.isArray(genNews)) genNews.slice(0, 3).forEach(n => mergedRaw.push({ ...n, _sym: "SPY" }));

  mergedRaw.forEach(n => {
    const title = (n.headline || n.summary || "").trim();
    const dedupKey = `${n.id || ""}|${title}`;
    if (!title || state.seenWireKeys[dedupKey] || state.wireItems.some(w => w.headline === title)) return;
    state.seenWireKeys[dedupKey] = true;
    const cls = classifyHeadline(title);
    const dt = n.datetime ? new Date(n.datetime * 1000).toLocaleTimeString("zh-CN", { hour12: false }) + " ET" : "刚刚";
    const itemSym = n._sym || sym;
    state.wireItems.unshift({
      id: "fh_" + (n.id || Date.now()) + "_" + Math.random().toString(36).slice(2, 5),
      timeEt: dt,
      source: n.source ? `Finnhub · ${n.source}` : "Finnhub 实时电报",
      symbol: itemSym,
      headline: title,
      polarity: cls.polarity,
      impact: cls.impact
    });
    // Only genuinely fresh (<= 15m) Tier-1 breaking news after boot sync can update active catalyst & wake shock HUD!
    const nowSec = Date.now() / 1000;
    const isFresh15m = n.datetime && (nowSec - Number(n.datetime) >= -60) && (nowSec - Number(n.datetime) <= 900);
    if (!isInitialBootSync && isFresh15m && cls.isTier1Shock) {
      state.customCatalysts[itemSym] = { polarity: cls.polarity, headline: title };
      if (itemSym === state.selectedSymbol) {
        maybeWakeShockFromCatalyst(itemSym, title, cls, Number(n.datetime), false);
      }
    }
    added++;
  });

  // 2. Optional Custom Jin10 HTTPS feed if provided
  if (state.customJin10Url && state.customJin10Url.startsWith("https://")) {
    try {
      const res = await fetch(state.customJin10Url, { signal: AbortSignal.timeout(3500) });
      if (res.ok) {
        const data = await res.json();
        const list = Array.isArray(data?.data) ? data.data : (Array.isArray(data) ? data : []);
        list.slice(0, 4).forEach(n => {
          const title = (n.title || n.content || "").trim();
          if (!title || state.seenWireKeys[title] || state.wireItems.some(w => w.headline === title)) return;
          state.seenWireKeys[title] = true;
          const cls = classifyHeadline(title);
          const pubSec = n.time ? Math.floor(new Date(n.time).getTime() / 1000) : Math.floor(Date.now() / 1000);
          state.wireItems.unshift({
            id: "j10_" + Date.now() + "_" + Math.random().toString(36).slice(2, 5),
            timeEt: new Date().toLocaleTimeString("zh-CN", { hour12: false }) + " ET",
            source: "金十直连",
            symbol: sym,
            headline: title,
            polarity: cls.polarity,
            impact: cls.impact
          });
          if (!isInitialBootSync && cls.isTier1Shock) {
            maybeWakeShockFromCatalyst(sym, title, cls, pubSec, false);
          }
          added++;
        });
      }
    } catch (_) {}
  }

  state.newsBootSynced = true;
  renderWireFeed();
  if (fromUserClick === true) {
    showToast("Finnhub 快讯同步完成", added > 0 ? `已拉取 ${added} 条最新美股与宏观电报` : "快讯流已是最新实时状态");
  }
}

function renderWireFeed() {
  document.getElementById("navFlashBadge").textContent = String(state.wireItems.length);
  const box = document.getElementById("wireFeedList");
  box.innerHTML = "";
  const list = state.wireItems.filter(w => state.wireFilter === "ALL" || w.polarity === state.wireFilter);
  list.forEach(item => {
    const badge = item.polarity === "BEARISH_CRITICAL"
      ? '<span class="pill pill-red">🔴 重大利空</span>'
      : item.polarity === "BEARISH_MODERATE"
      ? '<span class="pill pill-amber">🟠 观察风险</span>'
      : item.polarity === "BULLISH_CATALYST"
      ? '<span class="pill pill-green">🟢 利好催化</span>'
      : '<span class="pill pill-neutral">⚪ 市场资讯</span>';
    const d = document.createElement("div");
    d.className = "p-3.5 rounded-xl border space-y-1.5 text-xs";
    d.style.background = "var(--bg-elevated)";
    d.style.borderColor = item.polarity === "BEARISH_CRITICAL" ? "var(--sig-red)" : "var(--hairline)";
    d.innerHTML = `
      <div class="flex items-center justify-between gap-2">
        <div class="flex items-center gap-1.5 min-w-0">
          ${badge}
          <strong class="num px-1.5 py-0.5 rounded" style="background: var(--bg-subtle);">${item.symbol}</strong>
          <span class="text-[11px] truncate" style="color: var(--ink-muted);">${item.source}</span>
        </div>
        <span class="text-[11px] num shrink-0" style="color: var(--ink-muted);">${item.timeEt}</span>
      </div>
      <div class="font-medium leading-relaxed">${item.headline}</div>
      <div class="flex items-center justify-between text-[11px]" style="color: var(--ink-secondary);">
        <span>${item.impact}</span>
        <button type="button" class="font-semibold cursor-pointer bg-transparent border-0 p-0" style="color: var(--sig-blue);">切到主图看 ${item.symbol} →</button>
      </div>
    `;
    d.querySelector("button").addEventListener("click", () => {
      switchTab("cockpit");
      if (state.equities.some(e => e.symbol === item.symbol)) selectSymbol(item.symbol, true);
      else fetchAndTrackAnyUsStock(item.symbol, item.symbol, item.symbol);
    });
    box.appendChild(d);
  });
}

function renderBpsCalculator() {
  const ev = evaluateStock(getSelectedEquity(), true);
  const acct = clampNum(document.getElementById("inpAccountUsd").value, 1000, 1e9, 100000);
  const riskBps = clampNum(document.getElementById("inpRiskBps").value, 5, 500, 50);
  const fricBps = clampNum(document.getElementById("inpFrictionBps").value, 0, 200, 15);
  const targetMult = clampNum(document.getElementById("inpTargetR").value, 0.5, 10, 2.0);

  const riskUsd = acct * (riskBps / 10000);
  const perShareStop = Math.max(0.01, ev.price - ev.stopPrice);
  const capShares = Math.floor((acct * (ev.maxWeightPct / 100)) / ev.price);
  const shares = Math.max(0, Math.min(Math.floor(riskUsd / perShareStop), capShares));
  const posUsd = shares * ev.price;
  const actualRisk = Math.max(0.01, shares * perShareStop);
  const fricUsd = posUsd * (fricBps / 10000);
  const netGain = Math.max(0, shares * targetMult * ev.atr - fricUsd);
  const netR = shares > 0 ? netGain / (actualRisk + fricUsd) : 0;

  document.getElementById("bpsActiveSym").textContent = `${ev.symbol} · ${ev.cn} ($${ev.price.toFixed(2)})`;
  document.getElementById("bpsStopPrice").textContent = `$${ev.stopPrice.toFixed(2)}`;
  document.getElementById("bpsStopDist").textContent = `${ev.stopBps} bps (${ev.stopDistPct.toFixed(2)}%)`;
  document.getElementById("bpsRiskDollars").textContent = `$${riskUsd.toFixed(2)} (${riskBps} bps)`;
  document.getElementById("bpsShares").textContent = `${shares} 股 ($${Math.round(posUsd).toLocaleString("en-US")})`;
  document.getElementById("bpsFrictionDollars").textContent = `$${fricUsd.toFixed(2)}`;
  const pEl = document.getElementById("bpsNetPayoff");
  pEl.textContent = `${netR.toFixed(2)} R ${netR >= 1.2 ? "· 赔率划算" : "· 赔率偏低"}`;
  pEl.style.color = netR >= 1.2 ? "var(--sig-green)" : "var(--sig-red)";

  document.getElementById("ledgerPreviewBox").textContent = JSON.stringify({
    symbol: ev.symbol, verdict: ev.verdict, price: Number(ev.price.toFixed(2)),
    stop: Number(ev.stopPrice.toFixed(2)), stop_bps: ev.stopBps, shares, cost_bps: fricBps
  });
}

// ==================== TAB 3: TIME MACHINE & COUNTERFACTUAL AUDIT ====================
function populateCutoffOptions() {
  const sel = document.getElementById("tmCutoffSelect");
  sel.innerHTML = "";
  for (let idx = 20; idx <= 32; idx++) {
    const opt = document.createElement("option");
    opt.value = String(idx);
    opt.textContent = `2026-${SESSION_DATES[idx]}`;
    sel.appendChild(opt);
  }
  sel.value = String(state.tmCutoffIdx);
}

async function sha256Hex(text) {
  try {
    if (window.crypto && window.crypto.subtle) {
      const buf = new TextEncoder().encode(text);
      const hash = await window.crypto.subtle.digest("SHA-256", buf);
      return Array.from(new Uint8Array(hash)).map(b => b.toString(16).padStart(2, "0")).join("");
    }
  } catch (_) {}
  let h1 = 0xdeadbeef, h2 = 0x41c6ce57;
  for (let i = 0; i < text.length; i++) {
    const ch = text.charCodeAt(i);
    h1 = Math.imul(h1 ^ ch, 2654435761);
    h2 = Math.imul(h2 ^ ch, 1597334677);
  }
  return (h1 >>> 0).toString(16).padStart(8, "0") + (h2 >>> 0).toString(16).padStart(8, "0") + "a7c91e340b2d8f56";
}

function evaluateHistoricalBar(eq, idx) {
  const sub = eq.series.slice(0, idx + 1);
  const close = sub[sub.length - 1];
  const ma5 = mean(sub.slice(-5));
  const ma20 = mean(sub.slice(-20));
  const ma20Prev = mean(sub.slice(-21, -1));
  const trs = [];
  for (let i = Math.max(1, sub.length - 5); i < sub.length; i++) {
    trs.push(Math.max(Math.abs(sub[i] - sub[i - 1]) * 1.3, sub[i] * 0.015));
  }
  const atr = Math.max(0.01, mean(trs));
  const d5 = (close - ma5) / atr;
  const rsi = computeWilderRsiSeries(sub, 14).series[sub.length - 1] ?? 50;
  const stop = close - 1.15 * atr;
  const ma20Up = ma20 >= ma20Prev * 0.997;
  const armed = close >= ma20 * 0.97 && ma20Up && d5 >= -0.50 && d5 <= 0.55 && rsi < 70;
  return { close, ma5, ma20, ma20Up, atr, d5, rsi, stop, armed };
}

function resetTimeMachineRound() {
  state.tmLockedChoice = null;
  state.tmLockHash = "";
  state.tmRevealed = false;
  document.getElementById("tmSealBox").classList.add("hidden");
  document.getElementById("tmResultBox").classList.add("hidden");
  document.getElementById("tmPhaseBadge").textContent = "待落子";
  renderTimeMachineView();
}

function renderTimeMachineView() {
  const eq = state.equities.find(e => e.symbol === state.tmSymbol) || state.equities[0];
  const t = state.tmCutoffIdx;
  const snap = evaluateHistoricalBar(eq, t);

  document.getElementById("tmSnapClose").textContent = "$" + snap.close.toFixed(2);
  document.getElementById("tmSnapD5").textContent = (snap.d5 >= 0 ? "+" : "") + snap.d5.toFixed(2) + "A";
  document.getElementById("tmSnapRsi").textContent = snap.rsi.toFixed(1);
  document.getElementById("tmSnapMa20").textContent = snap.ma20Up ? "向上" : "下倾";

  const sysEl = document.getElementById("tmSystemCall");
  sysEl.textContent = snap.armed ? "🟢 处于买点绿带" : "🟠 建议空仓观望";
  sysEl.style.color = snap.armed ? "var(--sig-green)" : "var(--sig-amber)";

  document.getElementById("tmKnownAtLabel").textContent = state.tmRevealed
    ? `已揭晓 ${SESSION_DATES[t + 1]} 至 ${SESSION_DATES[t + 5]} 真实走势`
    : `可见截止 2026-${SESSION_DATES[t]} · 右侧未来 5 日已封印`;

  if (typeof Chart === "undefined") return;
  const c = getChartColors();
  const sIdx = Math.max(0, t - 18), eIdx = t + 5;
  const labels = SESSION_DATES.slice(sIdx, eIdx + 1);
  const known = [], future = [];
  for (let i = sIdx; i <= eIdx; i++) {
    if (i <= t) {
      known.push(Number(eq.series[i].toFixed(2)));
      future.push(i === t && state.tmRevealed ? Number(eq.series[i].toFixed(2)) : null);
    } else {
      known.push(null);
      future.push(state.tmRevealed ? Number(eq.series[i].toFixed(2)) : null);
    }
  }
  const ctx = document.getElementById("tmChartCanvas").getContext("2d");
  if (tmChart) tmChart.destroy();
  tmChart = new Chart(ctx, {
    type: "line",
    data: {
      labels,
      datasets: [
        { label: "当时可见走势", data: known, borderColor: c.price, backgroundColor: c.priceFill, fill: true, borderWidth: 2.5, tension: 0.22 },
        { label: "揭晓后5日走势", data: future, borderColor: c.ma5, borderDash: [5, 3], borderWidth: 2.6, pointRadius: 3, tension: 0.22 },
        { label: "止损红线", data: labels.map(() => Number(snap.stop.toFixed(2))), borderColor: c.stop, borderDash: [3, 3], borderWidth: 1.4, pointRadius: 0 }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      animation: { duration: 160 },
      plugins: { legend: { labels: { color: c.ink, boxWidth: 12, font: { size: 11 } } } },
      scales: {
        x: { ticks: { color: c.muted, font: { size: 10 } }, grid: { color: c.grid } },
        y: { position: "right", ticks: { color: c.muted, font: { size: 10 }, callback: v => "$" + v }, grid: { color: c.grid } }
      }
    }
  });
}

async function lockTimeMachineDecision(choice) {
  if (state.tmRevealed) resetTimeMachineRound();
  const eq = state.equities.find(e => e.symbol === state.tmSymbol) || state.equities[0];
  const snap = evaluateHistoricalBar(eq, state.tmCutoffIdx);
  state.tmLockedChoice = choice;
  state.tmLockHash = await sha256Hex(`${eq.symbol}|${SESSION_DATES[state.tmCutoffIdx]}|${choice}|${snap.stop.toFixed(2)}`);
  document.getElementById("tmPhaseBadge").textContent = "封条已锁";
  document.getElementById("tmLockChoiceBadge").textContent = choice === "BUY" ? "买进" : "空仓";
  document.getElementById("tmLockHashText").textContent = "SHA-256: " + state.tmLockHash.slice(0, 36) + "...";
  document.getElementById("tmSealBox").classList.remove("hidden");
  speakMaster(`已盖上防篡改哈希封条（${choice === "BUY" ? "买进" : "空仓"}），点「揭晓未来 5 日真账」看结果！`);
}

function revealTimeMachineDecision() {
  if (!state.tmLockedChoice || state.tmRevealed) return;
  state.tmRevealed = true;
  const eq = state.equities.find(e => e.symbol === state.tmSymbol) || state.equities[0];
  const t = state.tmCutoffIdx;
  const snap = evaluateHistoricalBar(eq, t);
  const entry = (eq.series[t] + eq.series[t + 1]) / 2;
  let exit = eq.series[t + 5], stopped = false;
  for (let k = t + 1; k <= t + 5; k++) {
    if (eq.series[k] <= snap.stop) { exit = Math.min(snap.stop, eq.series[k]); stopped = true; break; }
  }
  const netBuyRet = ((exit / entry) - 1) * 100 - 0.15;
  const good = (state.tmLockedChoice === "BUY" && netBuyRet > 0) || (state.tmLockedChoice === "PASS" && netBuyRet <= 0);
  state.tmRounds += 1;
  if (good) state.tmWins += 1;

  document.getElementById("tmRoundsPlayed").textContent = String(state.tmRounds);
  document.getElementById("tmUserWinRate").textContent = Math.round((state.tmWins / state.tmRounds) * 100) + "%";
  document.getElementById("tmPhaseBadge").textContent = "已揭晓";

  const resBox = document.getElementById("tmResultBox");
  resBox.classList.remove("hidden");
  const hl = document.getElementById("tmScoreHeadline");
  hl.textContent = good ? "✅ 决策精准，赢下本局" : "⚠️ 复盘教训：本局判断失误";
  hl.style.color = good ? "var(--sig-green)" : "var(--sig-red)";
  document.getElementById("tmScoreDetail").textContent =
    `次日开盘 $${entry.toFixed(2)} → ${stopped ? "触及止损线" : "5日后"} $${exit.toFixed(2)}，扣 15 bps 摩擦后买进净收益 ${netBuyRet >= 0 ? "+" : ""}${netBuyRet.toFixed(2)}%。`;

  renderTimeMachineView();
  state.completedMissions.m8 = true;
  renderMissionMenu();
  speakMaster(good ? `漂亮！扣费后买进真实收益 ${netBuyRet.toFixed(2)}%，你的盲测纪律完全正确！` : `遮住右半边图才知道实盘不容易吧？买进扣费净得 ${netBuyRet.toFixed(2)}%，好在有止损线护体！`, !good);
}

function runWalkForwardBatchAudit() {
  const era = document.getElementById("auditEraSelect").value;
  const horizon = Number(document.getElementById("auditHorizonSelect").value) || 5;
  const costPct = (Number(document.getElementById("auditCostSelect").value) || 15) / 100;
  let startT = 20, endT = 37 - horizon;
  if (era === "DEV") { startT = 15; endT = 21; }
  else if (era === "WF") { startT = 22; endT = 27; }
  else if (era === "FINAL") { startT = 28; endT = Math.max(28, 37 - horizon); }

  const pool = state.equities.filter(e => e.isDefault);
  const issued = [], excess = [], blocked = [];
  let wSum = 0, wCnt = 0, lSum = 0, lCnt = 0, maeCnt = 0;

  pool.forEach(eq => {
    let lastT = -99;
    for (let t = startT; t <= endT; t++) {
      const snap = evaluateHistoricalBar(eq, t);
      const entry = (eq.series[t] + eq.series[t + 1]) / 2;
      let exit = eq.series[t + horizon], minP = entry;
      for (let k = t + 1; k <= t + horizon; k++) {
        if (eq.series[k] < minP) minP = eq.series[k];
        if (eq.series[k] <= snap.stop) { exit = Math.min(snap.stop, eq.series[k]); break; }
      }
      const net = ((exit / entry) - 1) * 100 - costPct;
      const soxx = ((state.benchmarks.SOXX.series[t + horizon] / state.benchmarks.SOXX.series[t + 1]) - 1) * 100;
      if (snap.armed) {
        if (t - lastT < 5) continue;
        lastT = t;
        issued.push(net);
        excess.push(net - soxx);
        if (net > 0) { wSum += net; wCnt++; } else if (net < 0) { lSum += Math.abs(net); lCnt++; }
        if ((entry - minP) > 1.5 * snap.atr && exit >= snap.stop) maeCnt++;
      } else {
        blocked.push(net);
      }
    }
  });

  const mIss = mean(issued), mExc = mean(excess), mBlk = mean(blocked);
  const gateAdd = mIss - mBlk;
  const payoff = (lCnt ? lSum / lCnt : 0.5) > 0 ? (wCnt ? wSum / wCnt : 0) / (lCnt ? lSum / lCnt : 0.5) : 2.0;
  const maeRate = issued.length ? (maeCnt / issued.length) * 100 : 0;

  const elIss = document.getElementById("audIssuedRet");
  elIss.textContent = (mIss >= 0 ? "+" : "") + mIss.toFixed(2) + "%";
  elIss.style.color = mIss >= 0 ? "var(--sig-green)" : "var(--sig-red)";
  document.getElementById("audIssuedCount").textContent = `${issued.length} 笔有效信号`;

  const elExc = document.getElementById("audNetExcess");
  elExc.textContent = (mExc >= 0 ? "+" : "") + mExc.toFixed(2) + "%";
  elExc.style.color = mExc >= 0 ? "var(--sig-green)" : "var(--sig-red)";

  const elGate = document.getElementById("audGateAdd");
  elGate.textContent = (gateAdd >= 0 ? "+" : "") + gateAdd.toFixed(2) + "%";
  elGate.style.color = gateAdd >= 0 ? "var(--sig-green)" : "var(--sig-red)";
  document.getElementById("audBlockedCount").textContent = `拦下 ${blocked.length} 笔均值 ${mBlk.toFixed(2)}%`;

  document.getElementById("audPayoff").textContent = payoff.toFixed(2) + "x";
  document.getElementById("audMaeRate").textContent = `深套率 ${maeRate.toFixed(1)}%`;

  const vLbl = document.getElementById("audVerdictLabel");
  const vSub = document.getElementById("audVerdictSub");
  if (issued.length < 10) {
    vLbl.textContent = "积累样本中"; vLbl.style.color = "var(--sig-amber)"; vSub.textContent = `当前 ${issued.length} 笔 (<10)`;
  } else if (mExc > 0 && gateAdd > 0 && payoff >= 1.2) {
    vLbl.textContent = "风控合格"; vLbl.style.color = "var(--sig-green)"; vSub.textContent = "超额与排雷双正";
  } else {
    vLbl.textContent = "需收紧参数"; vLbl.style.color = "var(--sig-red)"; vSub.textContent = "赔率未达门槛";
  }
}

// ==================== TAB 4: REVERSE-DCF (ANCHORED TO 5.02% 10Y TREASURY) & FAILURE MUSEUM ====================
function renderDcfAndMuseum() {
  const sym = document.getElementById("dcfSymbolSelect").value || state.selectedSymbol;
  const eq = state.equities.find(e => e.symbol === sym) || state.equities[0];
  const fd = getFundamentalsFor(eq);
  const hurdlePct = Number(document.getElementById("sldDcfHurdle").value) || 10;
  const fcfConvPct = Number(document.getElementById("sldDcfFcfConv").value) || 90;
  const termMult = Number(document.getElementById("sldDcfTermMult").value) || 18;

  document.getElementById("lblDcfHurdle").textContent = hurdlePct.toFixed(1) + "%";
  document.getElementById("lblDcfFcfConv").textContent = fcfConvPct + "%";
  document.getElementById("lblDcfTermMult").textContent = termMult + "x";
  document.getElementById("dcfReqLabel").textContent = hurdlePct.toFixed(1) + "%";

  const epsTxt = fd.eps !== null && fd.eps !== undefined ? `$${fd.eps.toFixed(2)}` : "无/亏损";
  const peTxt = fd.pe ? `${fd.pe.toFixed(1)}x` : "亏损/ETF";
  document.getElementById("dcfReportedSummary").textContent =
    `${eq.symbol} (${eq.cn}) · 现价 $${eq.livePrice.toFixed(2)} · 市值 $${(fd.mcapB || 0).toFixed(1)}B · EPS ${epsTxt} · PE ${peTxt} · 10Y美债锚 ${MACRO_ECON_DEC2026.us10yYield}%`;

  document.getElementById("dcfEarnYield").textContent = fd.earnYield.toFixed(2) + "%";
  document.getElementById("dcfRepSub").textContent =
    `股权风险溢价 ERP ${fd.erpVs10y >= 0 ? "+" : ""}${fd.erpVs10y.toFixed(2)}%`;

  const baseFcf = fd.eps && fd.eps > 0 ? fd.eps * (fcfConvPct / 100) : Math.max(0.25, eq.livePrice * 0.012);
  const impG = solveImpliedGrowth(eq.livePrice, baseFcf, hurdlePct / 100, termMult);
  const impEl = document.getElementById("dcfImpliedGrowth");
  impEl.textContent = (impG >= 0 ? "+" : "") + impG.toFixed(1) + "%/年";
  impEl.style.color = impG > 28 ? "var(--sig-red)" : (impG > 16 ? "var(--sig-amber)" : "var(--sig-green)");
  document.getElementById("dcfImpliedTag").textContent = impG > 28 ? "预期紧绷 (>28%)" : (impG > 16 ? "成长预期适中" : "具备安全垫");

  document.getElementById("dcfVerdictText").textContent =
    `在 10Y 美债无风险收益率 5.02%、要求年化回报 ${hurdlePct.toFixed(1)}% 的门槛下，${eq.symbol}（${eq.cn}）现价 $${eq.livePrice.toFixed(2)} 隐含未来 10 年自由现金流每年需复合增长 ${impG.toFixed(1)}%。` +
    (impG > 28 ? " 市场预期打得极满，切忌在偏离绿带的高位追涨。" : " 估值尚未透支泡沫，回踩主图绿带时具备良好安全边际。");

  if (typeof Chart !== "undefined") {
    const c = getChartColors();
    const rates = [0, 8, 15, 22, 30, 38];
    const vals = rates.map(r => {
      let pv = 0, f = baseFcf;
      for (let y = 1; y <= 10; y++) { f *= (1 + r / 100); pv += f / Math.pow(1 + hurdlePct / 100, y); }
      pv += (f * termMult) / Math.pow(1 + hurdlePct / 100, 10);
      return Number(pv.toFixed(2));
    });
    const ctx = document.getElementById("dcfChartCanvas").getContext("2d");
    if (dcfChart) dcfChart.destroy();
    dcfChart = new Chart(ctx, {
      type: "bar",
      data: {
        labels: rates.map(r => `年增 ${r}%`),
        datasets: [
          { type: "bar", label: "对应每股合理现值 ($)", data: vals, backgroundColor: c.priceFill, borderColor: c.price, borderWidth: 1.6, borderRadius: 6 },
          { type: "line", label: `当前股价 ($${eq.livePrice.toFixed(2)})`, data: rates.map(() => Number(eq.livePrice.toFixed(2))), borderColor: c.stop, borderDash: [5, 4], borderWidth: 2, pointRadius: 0 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 160 },
        plugins: { legend: { labels: { color: c.ink, font: { size: 11 } } } },
        scales: {
          x: { ticks: { color: c.muted, font: { size: 10 } }, grid: { display: false } },
          y: { position: "right", ticks: { color: c.muted, font: { size: 10 }, callback: v => "$" + v }, grid: { color: c.grid } }
        }
      }
    });
  }

  const mBox = document.getElementById("museumList");
  if (!mBox.childElementCount) {
    FAILURE_EXHIBITS.forEach(ex => {
      const d = document.createElement("div");
      d.className = "p-3.5 rounded-xl border space-y-1.5 text-xs";
      d.style.background = "var(--bg-elevated)";
      d.style.borderColor = "var(--hairline)";
      d.innerHTML = `
        <div class="flex items-center justify-between">
          <strong class="num" style="color: var(--sig-red);">${ex.code}</strong>
          <span class="pill pill-neutral">${ex.tag}</span>
        </div>
        <div class="font-bold">${ex.title}</div>
        <p class="m-0 leading-relaxed" style="color: var(--ink-secondary);">${ex.desc}</p>
        <button type="button" class="font-semibold cursor-pointer bg-transparent border-0 p-0 pt-1" style="color: var(--sig-blue);">调出 ${ex.replaySymbol} 现场复盘 →</button>
      `;
      d.querySelector("button").addEventListener("click", () => {
        switchTab("cockpit");
        selectSymbol(ex.replaySymbol, false);
        hopMasterToElement("heroChartCard", ex.tip);
        speakMaster(ex.tip, true);
      });
      mBox.appendChild(d);
    });
  }
}

// ==================== GLOBAL UI WIRING & KEYBOARD SHORTCUTS ====================
let toastTimer = null;
function showToast(title, msg) {
  const box = document.getElementById("toastBox");
  document.getElementById("toastTitle").textContent = title;
  document.getElementById("toastMsg").textContent = msg;
  box.classList.remove("hidden");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.add("hidden"), 3600);
}

function syncTimeframeButtons() {
  document.querySelectorAll(".tf-btn").forEach(b => b.classList.toggle("active", b.dataset.tf === state.timeframe));
}
function syncOverlayButtons() {
  document.querySelectorAll(".ov-btn").forEach(b => b.classList.toggle("active", b.dataset.ov === state.overlayBench));
}

function switchTab(tabName) {
  state.activeTab = tabName;
  clearHoppingPointer();
  document.querySelectorAll(".main-tab").forEach(b => b.classList.toggle("active", b.dataset.tab === tabName));
  ["cockpit", "catalyst", "timemachine", "valuation"].forEach(t => {
    document.getElementById("view-" + t).classList.toggle("hidden", t !== tabName);
  });
  if (tabName === "catalyst") { renderWireFeed(); renderBpsCalculator(); }
  else if (tabName === "timemachine") { renderTimeMachineView(); runWalkForwardBatchAudit(); }
  else if (tabName === "valuation") { renderDcfAndMuseum(); }
  else { renderAll(true); }
}

function openModal() {
  updateBusTelemetryDom();
  const m = document.getElementById("dataModal");
  m.classList.remove("hidden");
  m.classList.add("flex");
}
function closeModal() {
  const m = document.getElementById("dataModal");
  m.classList.add("hidden");
  m.classList.remove("flex");
}

function renderAll(allowChartAnimate) {
  const allEvals = state.equities.map(eq => evaluateStock(eq, eq.symbol === state.selectedSymbol));
  const activeEv = allEvals.find(e => e.symbol === state.selectedSymbol) || allEvals[0];
  renderMacroStrip(allEvals);
  renderMacroIndicatorsBar();
  renderWatchlist(allEvals);
  renderActiveCockpit(activeEv, Boolean(allowChartAnimate));
  if (state.activeTab === "catalyst") { renderBpsCalculator(); renderWireFeed(); }
}

// Navigation & Macro Cards
document.getElementById("btnBrandHome").addEventListener("click", () => switchTab("cockpit"));
document.querySelectorAll(".main-tab").forEach(b => b.addEventListener("click", () => switchTab(b.dataset.tab)));

MACRO_SYMBOLS.forEach(sym => {
  const el = document.getElementById("macroCard-" + sym);
  if (el) el.addEventListener("click", () => {
    state.overlayBench = "NONE";
    syncOverlayButtons();
    selectSymbol(sym, true);
  });
});

document.querySelectorAll(".macro-rate-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    state.macro10yYield = Number(btn.dataset.y10) || 5.02;
    document.querySelectorAll(".macro-rate-btn").forEach(b => b.classList.toggle("active", b === btn));
    renderAll(false);
    if (state.activeTab === "valuation") renderDcfAndMuseum();
    const eq = getSelectedEquity();
    const fd = getFundamentalsFor(eq);
    speakMaster(`宏观压力推演：若 10Y 美债无风险锚变至 ${state.macro10yYield.toFixed(2)}%，${eq.symbol} 股权风险溢价 ERP 为 ${fd.erpVs10y >= 0 ? "+" : ""}${fd.erpVs10y.toFixed(2)}%，隐含10年增速要求变为 ${fd.impliedGrowth10y}%。`, state.macro10yYield >= 5.4);
  });
});

document.getElementById("btnToggleMacroDetail").addEventListener("click", () => {
  state.macroDrawerOpen = !state.macroDrawerOpen;
  document.getElementById("macroDeepDrawer").classList.toggle("hidden", !state.macroDrawerOpen);
  document.getElementById("macroDetailBtnLabel").textContent = state.macroDrawerOpen ? "▴ 收起透视" : "▾ 宏观透视";
});

// Timeframe, Overlay, Green Ribbon & Cardiac Shock Test Controls
document.querySelectorAll(".tf-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    state.timeframe = btn.dataset.tf;
    syncTimeframeButtons();
    renderAll(true);
  });
});
document.querySelectorAll(".ov-btn").forEach(btn => {
  btn.addEventListener("click", () => {
    state.overlayBench = btn.dataset.ov;
    syncOverlayButtons();
    renderAll(true);
  });
});
document.getElementById("chkSweetRibbon").addEventListener("change", e => {
  state.showSweetRibbon = e.target.checked;
  renderAll(true);
});
document.getElementById("chkTargetLines").addEventListener("change", e => {
  state.showTargetLines = e.target.checked;
  renderAll(true);
});
document.getElementById("btnPlaybookToggleTargets").addEventListener("click", () => {
  state.showTargetLines = !state.showTargetLines;
  const chk = document.getElementById("chkTargetLines");
  if (chk) chk.checked = state.showTargetLines;
  renderAll(true);
});
document.getElementById("btnTestSurgeBeat").addEventListener("click", () => triggerSimulatedShock("SURGE"));
document.getElementById("btnTestPlungeBeat").addEventListener("click", () => triggerSimulatedShock("PLUNGE"));
document.getElementById("btnCalmResetBeat").addEventListener("click", calmResetHeartbeat);
document.getElementById("btnDismissCardiacHud").addEventListener("click", () => setHeartbeatVisualMode("CALM"));
const cardiacBoxEl = document.getElementById("cardiacMonitorBox");
cardiacBoxEl.addEventListener("mouseenter", () => { state.heartbeatHoverPaused = true; });
cardiacBoxEl.addEventListener("mouseleave", () => {
  state.heartbeatHoverPaused = false;
  if (state.heartbeatMode !== "CALM") scheduleShockAutoDismiss(3500);
});

// Spotlight Omnibox
const omniInput = document.getElementById("omniboxInput");
omniInput.addEventListener("focus", () => { openOmnibox(); triggerOmniboxSearch(omniInput.value); });
omniInput.addEventListener("input", e => { openOmnibox(); triggerOmniboxSearch(e.target.value); });
omniInput.addEventListener("keydown", e => {
  if (e.key === "Escape") { closeOmnibox(); omniInput.blur(); }
  else if (e.key === "Enter") {
    const q = omniInput.value.trim();
    if (!q) return;
    const local = searchLocalBilingualIndex(q);
    closeOmnibox();
    omniInput.value = "";
    if (local.length) {
      if (local[0].inPool) { switchTab("cockpit"); selectSymbol(local[0].symbol, true); }
      else fetchAndTrackAnyUsStock(local[0].symbol, local[0].cn, local[0].name);
    } else {
      fetchAndTrackAnyUsStock(q, q.toUpperCase(), q.toUpperCase());
    }
  }
});
document.querySelectorAll(".omni-tag").forEach(tag => {
  tag.addEventListener("click", () => {
    omniInput.value = tag.dataset.q;
    triggerOmniboxSearch(tag.dataset.q);
  });
});
document.addEventListener("click", e => {
  if (!e.target.closest("#omniboxWrap")) closeOmnibox();
});

// Live Stream Cadence
document.getElementById("streamRateSelect").addEventListener("change", e => {
  state.streamRateMs = Number(e.target.value) || 0;
  restartRealtimeStream();
});

// Theme & Point-and-Read Explain Mode
document.getElementById("btnTheme").addEventListener("click", () => {
  state.theme = state.theme === "paper" ? "obsidian" : "paper";
  document.documentElement.setAttribute("data-theme", state.theme);
  document.getElementById("themeIcon").textContent = state.theme === "paper" ? "深色" : "浅色";
  state.chartSignature = "";
  state.rsiSignature = "";
  renderAll(false);
  if (state.activeTab === "timemachine") renderTimeMachineView();
  if (state.activeTab === "valuation") renderDcfAndMuseum();
});

document.getElementById("btnExplainMode").addEventListener("click", () => {
  state.explainMode = !state.explainMode;
  document.body.classList.toggle("explainable-on", state.explainMode);
  document.getElementById("btnExplainMode").style.background = state.explainMode ? "var(--sig-amber-bg)" : "";
  if (state.explainMode && state.masterVisibility === "HIDDEN") setMasterVisibility("CARD");
  speakMaster(state.explainMode ? "点读已开启！现在点页面上虚线框住的任意模块，我直接跳过去给你讲透。" : "点读已关闭。");
});

document.querySelectorAll("[data-explain]").forEach(el => {
  el.addEventListener("click", e => {
    if (!state.explainMode) return;
    e.stopPropagation();
    const key = el.getAttribute("data-explain");
    if (EXPLAIN_TOPICS[key]) {
      if (!el.id) el.id = "exp_" + key;
      hopMasterToElement(el.id, "点读拆解");
      speakMaster(EXPLAIN_TOPICS[key]);
    }
  });
});
document.getElementById("hoppingPointer").addEventListener("click", clearHoppingPointer);

// Watchlist filters
document.getElementById("sortSelect").addEventListener("change", e => { state.sortBy = e.target.value; state.watchlistDomOrder = ""; state.lockedWatchlistSymbols = null; renderAll(false); });
document.getElementById("sectorSelect").addEventListener("change", e => { state.filterSector = e.target.value; state.watchlistDomOrder = ""; state.lockedWatchlistSymbols = null; renderAll(false); });
document.getElementById("filterSearch").addEventListener("input", e => { state.filterSearch = e.target.value; state.watchlistDomOrder = ""; state.lockedWatchlistSymbols = null; renderAll(false); });
document.getElementById("filterSearch").addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.value.trim()) {
    fetchAndTrackAnyUsStock(e.target.value.trim(), e.target.value.trim().toUpperCase(), e.target.value.trim().toUpperCase());
  }
});
document.querySelectorAll(".filter-pill").forEach(btn => {
  btn.addEventListener("click", () => {
    state.filterStatus = btn.dataset.filter;
    state.watchlistDomOrder = "";
    state.lockedWatchlistSymbols = null;
    document.querySelectorAll(".filter-pill").forEach(b => {
      b.className = "filter-pill pill cursor-pointer border-0 " + (b === btn ? "pill-blue" : "pill-neutral");
    });
    renderAll(false);
  });
});

// Collapsible What-If Sandbox
document.getElementById("btnToggleSandbox").addEventListener("click", () => {
  const dr = document.getElementById("whatIfDrawer");
  const hidden = dr.classList.toggle("hidden");
  document.getElementById("sandboxToggleText").textContent = hidden ? "✦ 展开盘中推演滑块" : "▾ 收起盘中推演滑块";
});
document.getElementById("sldSimPricePct").addEventListener("input", e => {
  state.simPricePct = Number(e.target.value);
  renderAll(false);
  if (Math.abs(state.simPricePct) >= 8.5) {
    setHeartbeatVisualMode(
      state.simPricePct > 0 ? "SURGE" : "PLUNGE",
      state.simPricePct > 0 ? `⚡ [沙盘推演] 极端暴拉 +${state.simPricePct.toFixed(1)}%` : `⚡ [沙盘推演] 极端暴挫 ${state.simPricePct.toFixed(1)}%`,
      "沙盘滑块突破 ±8.5% 尾部断层线触发警报"
    );
  } else if (state.heartbeatMode !== "CALM") {
    setHeartbeatVisualMode("CALM");
  }
});
document.getElementById("sldSimVwapAtr").addEventListener("input", e => { state.simVwapAtr = Number(e.target.value); renderAll(false); });
document.getElementById("sldSimRvol").addEventListener("input", e => { state.simRvol = Number(e.target.value); renderAll(false); });
document.getElementById("sldSimNqPct").addEventListener("input", e => { state.simNqPct = Number(e.target.value); renderAll(false); });
document.getElementById("chkTwoBars").addEventListener("change", e => { state.simTwoBars = e.target.checked; renderAll(false); });
document.getElementById("btnResetWhatIf").addEventListener("click", () => {
  const eq = getSelectedEquity();
  state.simPricePct = 0; state.simVwapAtr = eq.baseVwapAtr; state.simRvol = eq.rvol; state.simNqPct = 0.45; state.simTwoBars = true;
  document.getElementById("sldSimPricePct").value = "0";
  document.getElementById("sldSimVwapAtr").value = String(eq.baseVwapAtr);
  document.getElementById("sldSimRvol").value = String(eq.rvol);
  document.getElementById("sldSimNqPct").value = "0.45";
  document.getElementById("chkTwoBars").checked = true;
  setHeartbeatVisualMode("CALM");
  renderAll(false);
});

// Catalyst & BPS controls
document.getElementById("btnPollNewsNow").addEventListener("click", () => refreshLiveNewsFeed(true));
document.querySelectorAll(".preset-flash").forEach(btn => {
  btn.addEventListener("click", () => {
    const sym = document.getElementById("catSymbolSelect").value || state.selectedSymbol;
    injectCustomFlash(sym, btn.dataset.headline, "突发压力测试");
  });
});
document.getElementById("btnInjectFlash").addEventListener("click", () => {
  const txt = document.getElementById("customFlashInput").value.trim();
  if (!txt) { showToast("请输入快讯标题", "例如：上调全年营收指引"); return; }
  const sym = document.getElementById("catSymbolSelect").value || state.selectedSymbol;
  injectCustomFlash(sym, txt, "自定义演练");
  document.getElementById("customFlashInput").value = "";
});
document.getElementById("btnClearCustomFlashes").addEventListener("click", () => {
  state.customCatalysts = {};
  state.wireItems = JSON.parse(JSON.stringify(INITIAL_WIRE_ITEMS));
  setHeartbeatVisualMode("CALM");
  renderAll(false);
  showToast("已恢复初始快讯", "所有演练消息已清除");
});
document.querySelectorAll(".wire-pill").forEach(btn => {
  btn.addEventListener("click", () => {
    state.wireFilter = btn.dataset.wfilter;
    document.querySelectorAll(".wire-pill").forEach(b => {
      b.className = "wire-pill pill cursor-pointer border-0 " + (b === btn ? "pill-blue" : "pill-neutral");
    });
    renderWireFeed();
  });
});
["inpAccountUsd", "inpRiskBps", "inpFrictionBps", "inpTargetR"].forEach(id => {
  document.getElementById(id).addEventListener("input", () => { renderBpsCalculator(); renderAll(false); });
});
document.getElementById("btnCopyLedgerRow").addEventListener("click", async () => {
  const txt = document.getElementById("ledgerPreviewBox").textContent;
  let ok = false;
  try { if (navigator.clipboard) { await navigator.clipboard.writeText(txt); ok = true; } } catch (_) {}
  if (!ok) {
    const ta = document.createElement("textarea");
    ta.value = txt; document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } catch (_) {}
    document.body.removeChild(ta);
  }
  showToast("已复制风控记录", "JSON 已复制到剪贴板");
});

// Time Machine & DCF controls
document.getElementById("tmSymbolSelect").addEventListener("change", e => { state.tmSymbol = e.target.value; resetTimeMachineRound(); });
document.getElementById("tmCutoffSelect").addEventListener("change", e => { state.tmCutoffIdx = Number(e.target.value); resetTimeMachineRound(); });
document.getElementById("btnTmRandom").addEventListener("click", () => {
  const pool = state.equities.filter(e => !e.isMacro);
  const eq = pool[Math.floor(Math.random() * pool.length)];
  const idx = 20 + Math.floor(Math.random() * 13);
  state.tmSymbol = eq.symbol; state.tmCutoffIdx = idx;
  document.getElementById("tmSymbolSelect").value = eq.symbol;
  document.getElementById("tmCutoffSelect").value = String(idx);
  resetTimeMachineRound();
});
document.getElementById("btnTmLockBuy").addEventListener("click", () => lockTimeMachineDecision("BUY"));
document.getElementById("btnTmLockPass").addEventListener("click", () => lockTimeMachineDecision("PASS"));
document.getElementById("btnTmReveal").addEventListener("click", revealTimeMachineDecision);
["auditEraSelect", "auditHorizonSelect", "auditCostSelect"].forEach(id => {
  document.getElementById(id).addEventListener("change", runWalkForwardBatchAudit);
});
document.getElementById("dcfSymbolSelect").addEventListener("change", renderDcfAndMuseum);
["sldDcfHurdle", "sldDcfFcfConv", "sldDcfTermMult"].forEach(id => {
  document.getElementById(id).addEventListener("input", renderDcfAndMuseum);
});

// Floating 8-Master Companion Controls (Zero Hide/Clip Bugs!)
document.getElementById("btnToggleMasterPicker").addEventListener("click", () => {
  const grp = document.getElementById("masterSwitcherGroup");
  const hidden = grp.classList.toggle("hidden");
  document.getElementById("btnToggleMasterPicker").textContent = hidden ? "八师 ▾" : "八师 ▴";
  requestAnimationFrame(clampMasterCardToViewport);
});
document.querySelectorAll(".master-tab").forEach(btn => {
  btn.addEventListener("click", () => switchMaster(btn.dataset.master, false));
});
document.getElementById("masterAvatarTap").addEventListener("click", () => {
  const eq = getSelectedEquity();
  const ev = evaluateStock(eq, true);
  const fd = getFundamentalsFor(eq);
  const res = getMaster().evaluate(ev, fd);
  speakMaster(res.text, res.vote === "VETO");
});
document.getElementById("btnToggleMissionDrawer").addEventListener("click", () => {
  state.missionDrawerOpen = !state.missionDrawerOpen;
  document.getElementById("missionMenuDrawer").classList.toggle("hidden", !state.missionDrawerOpen);
  requestAnimationFrame(clampMasterCardToViewport);
});
document.getElementById("btnMasterHopDemo").addEventListener("click", () => {
  const nextIdx = MISSIONS.findIndex(m => !state.completedMissions[m.id]);
  runMission(nextIdx >= 0 ? nextIdx : (state.currentMissionIdx + 1) % MISSIONS.length);
});
document.getElementById("btnMasterSwapSide").addEventListener("click", () => {
  state.masterDockSide = state.masterDockSide === "right" ? "left" : "right";
  const card = document.getElementById("floatingMasterCard");
  const orbW = document.getElementById("floatingMasterOrbWrap");
  card.style.top = "";
  card.style.bottom = "16px";
  if (state.masterDockSide === "right") {
    card.style.left = "auto"; card.style.right = "16px";
    orbW.style.left = "auto"; orbW.style.right = "16px";
  } else {
    card.style.right = "auto"; card.style.left = "16px";
    orbW.style.right = "auto"; orbW.style.left = "16px";
  }
});
document.getElementById("btnMasterMinimize").addEventListener("click", () => setMasterVisibility("ORB"));
document.getElementById("btnMasterFullHide").addEventListener("click", () => setMasterVisibility("HIDDEN"));
document.getElementById("floatingMasterOrb").addEventListener("click", () => setMasterVisibility("CARD"));
document.getElementById("btnOrbFullHide").addEventListener("click", () => setMasterVisibility("HIDDEN"));
document.getElementById("btnToggleMasterVisibility").addEventListener("click", () => {
  if (state.masterVisibility === "CARD") setMasterVisibility("ORB");
  else setMasterVisibility("CARD");
});
document.getElementById("chkShockSentinelEnabled").addEventListener("change", e => {
  state.shockSentinelEnabled = e.target.checked;
  if (!state.shockSentinelEnabled) setHeartbeatVisualMode("CALM");
  showToast(state.shockSentinelEnabled ? "极端异动后台哨兵已启用" : "极端异动哨兵已彻底静默", "平时 0 像素隐藏，仅极端断层或一级重磅快讯闪现");
});
document.getElementById("chkShockAudioEnabled").addEventListener("change", e => {
  state.heartbeatAudioEnabled = e.target.checked;
  if (state.heartbeatAudioEnabled) playLubDubThump(false);
});
document.getElementById("btnMasterSpeak").addEventListener("click", () => {
  state.speechEnabled = !state.speechEnabled;
  const b = document.getElementById("btnMasterSpeak");
  b.style.background = state.speechEnabled ? "var(--sig-amber-bg)" : "var(--bg-surface)";
  if (state.speechEnabled) speakMaster(document.getElementById("masterSpeechText").textContent, false);
  else if (typeof window.speechSynthesis !== "undefined") { try { window.speechSynthesis.cancel(); } catch (_) {} }
});

// Data Bus Modal & Local Import
document.getElementById("btnDataModal").addEventListener("click", openModal);
document.getElementById("btnCloseModal").addEventListener("click", closeModal);
document.getElementById("btnSaveApiConfig").addEventListener("click", () => {
  state.finnhubApiKey = document.getElementById("inpFinnhubKey").value.trim() || EMBEDDED_FINNHUB_KEY;
  state.twelveApiKey = document.getElementById("inpTwelveKey").value.trim();
  state.customJin10Url = document.getElementById("inpCustomJin10Url").value.trim();
  try {
    localStorage.setItem("qd_finnhub_key_v4", state.finnhubApiKey);
    localStorage.setItem("qd_twelve_key", state.twelveApiKey);
    localStorage.setItem("qd_jin10_url", state.customJin10Url);
  } catch (_) {}
  closeModal();
  restartRealtimeStream();
  fetchFinnhubFundamentals(state.selectedSymbol);
  showToast("Finnhub 实时总线已同步", "正在拉取最新报价与财报基本面");
});
document.getElementById("btnResetDefaultKey").addEventListener("click", () => {
  state.finnhubApiKey = EMBEDDED_FINNHUB_KEY;
  document.getElementById("inpFinnhubKey").value = EMBEDDED_FINNHUB_KEY;
  try { localStorage.setItem("qd_finnhub_key_v4", EMBEDDED_FINNHUB_KEY); } catch (_) {}
  updateBusTelemetryDom();
  showToast("已恢复内置 Finnhub 密钥", "官方实时通道已激活");
});

document.getElementById("btnManualAddStock").addEventListener("click", () => {
  const sym = document.getElementById("manualSym").value.trim().toUpperCase().replace(/[^A-Z0-9.-]/g, "");
  const name = document.getElementById("manualName").value.trim() || sym;
  const p = Number(document.getElementById("manualPrice").value);
  if (!sym || !(p > 0)) { showToast("请输入有效代码和正数价格", "例如 RKLB 与 28.50"); return; }
  const ser = [];
  for (let i = 0; i < 37; i++) ser.push(Number((p * (1 + Math.sin(i * 0.35) * 0.024 - (36 - i) * 0.001)).toFixed(2)));
  ser.push(Number(p.toFixed(2)));
  upsertTrackedStock(sym, name, name, ser, { sourceName: "自选快照" });
  closeModal();
});

document.getElementById("fileImportInput").addEventListener("change", e => {
  const file = e.target.files && e.target.files[0];
  if (!file) return;
  const reader = new FileReader();
  reader.onload = ev => {
    try {
      const text = String(ev.target.result || "").trim();
      let cnt = 0;
      if (file.name.endsWith(".jsonl")) {
        text.split(/\r?\n/).forEach(line => {
          if (!line.trim()) return;
          const r = JSON.parse(line);
          if (r.symbol && r.price > 0) {
            const ex = state.equities.find(x => x.symbol === r.symbol);
            const ser = ex ? ex.series.slice(0, 37).concat([r.price]) : new Array(38).fill(r.price);
            upsertTrackedStock(r.symbol, r.symbol, r.symbol, ser, { sourceName: file.name });
            cnt++;
          }
        });
      } else {
        const data = JSON.parse(text);
        const rows = Array.isArray(data) ? data : (data.rows || data.results || []);
        rows.forEach(r => {
          if (r.symbol && r.price > 0) {
            const ex = state.equities.find(x => x.symbol === r.symbol);
            const ser = ex ? ex.series.slice(0, 37).concat([r.price]) : new Array(38).fill(r.price);
            upsertTrackedStock(r.symbol, r.name || r.symbol, r.name || r.symbol, ser, { sourceName: file.name });
            cnt++;
          }
        });
      }
      closeModal();
      showToast("导入完成", `已更新 ${cnt} 只股票快照`);
    } catch (_) {
      showToast("文件格式有误", "请导入有效的 JSON 或 JSONL 文件");
    }
  };
  reader.readAsText(file);
});

// Global Keyboard Shortcuts: Cmd/Ctrl+K or '/' opens Spotlight, Esc clears pointer/modals, J/K switches stock
document.addEventListener("keydown", e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    omniInput.focus();
    openOmnibox();
    return;
  }
  if (e.key === "Escape") {
    clearHoppingPointer();
    closeOmnibox();
    closeModal();
    return;
  }
  if (["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement?.tagName)) return;
  if (e.key === "/") {
    e.preventDefault();
    omniInput.focus();
    openOmnibox();
  } else if (e.key === "j" || e.key === "J" || e.key === "k" || e.key === "K") {
    const idx = state.equities.findIndex(x => x.symbol === state.selectedSymbol);
    const next = e.key.toLowerCase() === "j" ? (idx + 1) % state.equities.length : (idx - 1 + state.equities.length) % state.equities.length;
    selectSymbol(state.equities[next].symbol, true);
  }
});

// Boot Initialization with Embedded Finnhub Key Active Out-of-the-Box!
try {
  const savedFh = localStorage.getItem("qd_finnhub_key_v4");
  state.finnhubApiKey = (savedFh && savedFh.trim()) ? savedFh.trim() : EMBEDDED_FINNHUB_KEY;
  state.twelveApiKey = localStorage.getItem("qd_twelve_key") || "";
  state.customJin10Url = localStorage.getItem("qd_jin10_url") || "";
} catch (_) {
  state.finnhubApiKey = EMBEDDED_FINNHUB_KEY;
}
document.getElementById("inpFinnhubKey").value = state.finnhubApiKey;
document.getElementById("inpTwelveKey").value = state.twelveApiKey;
document.getElementById("inpCustomJin10Url").value = state.customJin10Url;

document.getElementById("masterAvatarImg").setAttribute("src", LOCAL_AVATARS.buffett);
document.getElementById("masterOrbImg").setAttribute("src", LOCAL_AVATARS.buffett);
document.getElementById("hoppingPointerImg").setAttribute("src", LOCAL_AVATARS.buffett);
syncMasterTabsUi();
setMasterVisibility("CARD");
populateSymbolDropdowns();
populateCutoffOptions();
renderMissionMenu();
selectSymbol("ANET", false);
restartRealtimeStream();
// Pre-fetch live Finnhub breaking news once gently after 1.5s boot
setTimeout(() => { if (state.finnhubApiKey) refreshLiveNewsFeed(false); }, 1500);

// Expose internal test harness hook strictly for automated Chaos / Multi-Tier Investor RSI testing
window.__QD_TEST_API__ = {
  state,
  MASTER_PROFILES,
  evaluateStock,
  getFundamentalsFor,
  applyRealtimePriceTick,
  evaluateLivePriceTailShock,
  classifyHeadline,
  maybeWakeShockFromCatalyst,
  injectCustomFlash,
  triggerSimulatedShock,
  calmResetHeartbeat,
  setMasterVisibility,
  switchMaster,
  hopMasterToElement,
  clearHoppingPointer,
  clampMasterCardToViewport,
  canSpendFinnhubToken,
  solveImpliedGrowth,
  computeWilderRsiSeries,
  solveRsiTargetPrice,
  selectSymbol,
  switchTab
};
