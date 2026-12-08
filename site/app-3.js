"use strict";
function buildHeroChartPayload(ev) {
  const c = getChartColors();
  const eq = state.equities.find(e => e.symbol === ev.symbol) || getSelectedEquity();
  let labels = [], priceData = [], sweetUpper = [], sweetLower = [], ma5Data = [], ma20Data = [], stopLine = [], vwapLine = [];

  if (state.timeframe === "1D") {
    const intra = ensureIntradaySeries(eq);
    labels = intra.labels.slice();
    priceData = intra.prices.slice();
    priceData[priceData.length - 1] = Number(ev.price.toFixed(2));
    sweetUpper = labels.map(() => Number((ev.ma5 + 0.48 * ev.atr).toFixed(2)));
    sweetLower = labels.map(() => Number((ev.ma5 - 0.45 * ev.atr).toFixed(2)));
    ma5Data = labels.map(() => Number(ev.ma5.toFixed(2)));
    vwapLine = labels.map(() => Number(ev.vwapPrice.toFixed(2)));
    stopLine = labels.map(() => Number(ev.stopPrice.toFixed(2)));
  } else {
    const sliceCount = state.timeframe === "1M" ? 22 : ev.series.length;
    const startIdx = Math.max(0, ev.series.length - sliceCount);
    const fullMa5 = rollingMeanSeries(ev.series, 5);
    const fullMa20 = rollingMeanSeries(ev.series, 20);
    labels = SESSION_DATES.slice(startIdx, ev.series.length);
    priceData = ev.series.slice(startIdx).map(v => Number(v.toFixed(2)));
    ma5Data = fullMa5.slice(startIdx);
    ma20Data = fullMa20.slice(startIdx);
    sweetUpper = ma5Data.map(m => Number((m + 0.48 * ev.atr).toFixed(2)));
    sweetLower = ma5Data.map(m => Number((m - 0.45 * ev.atr).toFixed(2)));
    stopLine = labels.map(() => Number(ev.stopPrice.toFixed(2)));
  }

  const datasets = [];
  if (state.showSweetRibbon) {
    datasets.push({
      label: "买点绿带上沿", data: sweetUpper, borderColor: c.sweetBorder, borderWidth: 1,
      borderDash: [3, 3], pointRadius: 0, fill: false, tension: 0.22
    });
    datasets.push({
      label: "5日买点绿带", data: sweetLower, borderColor: c.sweetBorder, backgroundColor: c.sweetFill,
      borderWidth: 1, borderDash: [3, 3], pointRadius: 0, fill: "-1", tension: 0.22
    });
  }

  const lastRadius = state.heartbeatMode === "CALM" ? 4.5 : 7.5;
  const lastColor = state.heartbeatMode === "PLUNGE" ? c.stop : (state.heartbeatMode === "SURGE" ? c.ma5 : c.price);

  datasets.push({
    label: `${ev.symbol} 价格`, data: priceData, borderColor: c.price, backgroundColor: c.priceFill,
    fill: !state.showSweetRibbon, borderWidth: 2.7,
    pointRadius: priceData.map((_, i) => i === priceData.length - 1 ? lastRadius : 1.2),
    pointBackgroundColor: priceData.map((_, i) => i === priceData.length - 1 ? lastColor : c.price),
    tension: 0.20
  });

  datasets.push({
    label: "5日均线", data: ma5Data, borderColor: c.ma5, borderWidth: 1.7, pointRadius: 0, tension: 0.20
  });

  if (state.timeframe === "1D") {
    datasets.push({
      label: "分时均价 VWAP", data: vwapLine, borderColor: c.ma20, borderWidth: 1.8, borderDash: [5, 4], pointRadius: 0
    });
  } else {
    datasets.push({
      label: "20日趋势", data: ma20Data, borderColor: c.ma20, borderWidth: 1.8, pointRadius: 0, tension: 0.20
    });
  }

  datasets.push({
    label: "破位止损红线 (1R)", data: stopLine, borderColor: c.stop, borderWidth: 1.5, borderDash: [6, 4], pointRadius: 0
  });

  if (state.showTargetLines) {
    datasets.push({
      label: "1.5R 减半推保本", data: labels.map(() => Number(ev.tp1Price.toFixed(2))),
      borderColor: c.ma5, borderWidth: 1.4, borderDash: [4, 4], pointRadius: 0
    });
    datasets.push({
      label: "2.5R 波段目标位", data: labels.map(() => Number(ev.tp2Price.toFixed(2))),
      borderColor: state.theme === "obsidian" ? "#FFD60A" : "#B87503", borderWidth: 1.5, borderDash: [6, 3], pointRadius: 0
    });
  }

  if (state.overlayBench !== "NONE" && state.benchmarks[state.overlayBench]) {
    const b = state.benchmarks[state.overlayBench];
    let bSlice = [];
    if (state.timeframe === "1D") {
      const bEq = state.equities.find(e => e.symbol === state.overlayBench);
      bSlice = bEq ? ensureIntradaySeries(bEq).prices.slice(-labels.length) : [];
    } else {
      bSlice = b.series.slice(b.series.length - labels.length);
    }
    if (bSlice.length === labels.length && bSlice[0] > 0 && priceData[0] > 0) {
      const rebased = bSlice.map(v => Number(((v / bSlice[0]) * priceData[0]).toFixed(2)));
      datasets.push({
        label: `同起点对比 ${state.overlayBench}`, data: rebased, borderColor: c.overlay,
        borderWidth: 2, borderDash: [4, 3], pointRadius: 0, tension: 0.20
      });
    }
  }

  const sig = `${ev.symbol}|${state.timeframe}|${state.overlayBench}|${state.showSweetRibbon}|${state.showTargetLines}|${state.theme}|${datasets.length}`;
  return { c, labels, datasets, sig };
}

function renderSvgHeroFallback(ev) {
  const svg = document.getElementById("heroFallbackSvg");
  if (!svg) return;
  svg.classList.remove("hidden");
  const pts = ev.series.slice(-22);
  const minV = Math.min(...pts, ev.stopPrice) * 0.992;
  const maxV = Math.max(...pts, ev.ma5 + 0.5 * ev.atr) * 1.008;
  const span = Math.max(0.01, maxV - minV);
  const xy = pts.map((v, i) => {
    const x = (i / Math.max(1, pts.length - 1)) * 760 + 20;
    const y = 395 - ((v - minV) / span) * 370;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  }).join(" ");
  const stopY = (395 - ((ev.stopPrice - minV) / span) * 370).toFixed(1);
  const swTop = (395 - (((ev.ma5 + 0.48 * ev.atr) - minV) / span) * 370).toFixed(1);
  const swBot = (395 - (((ev.ma5 - 0.45 * ev.atr) - minV) / span) * 370).toFixed(1);
  svg.innerHTML = `
    <rect x="20" y="${swTop}" width="760" height="${Math.max(4, swBot - swTop)}" fill="rgba(0,135,90,0.13)"></rect>
    <line x1="20" y1="${stopY}" x2="780" y2="${stopY}" stroke="var(--sig-red)" stroke-width="1.8" stroke-dasharray="6,4"></line>
    <polyline points="${xy}" fill="none" stroke="var(--sig-blue)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"></polyline>
  `;
}

function renderHeroCharts(ev, allowAnimate) {
  if (typeof Chart === "undefined") { renderSvgHeroFallback(ev); return; }
  const { c, labels, datasets, sig } = buildHeroChartPayload(ev);

  // In-place surgical update: ZERO chart destruction, ZERO vertical jump, ZERO flicker!
  if (priceChart && state.chartSignature === sig && priceChart.data.datasets.length === datasets.length) {
    priceChart.data.labels = labels;
    for (let i = 0; i < datasets.length; i++) {
      priceChart.data.datasets[i].data = datasets[i].data;
      priceChart.data.datasets[i].pointRadius = datasets[i].pointRadius;
      priceChart.data.datasets[i].pointBackgroundColor = datasets[i].pointBackgroundColor;
    }
    priceChart.update("none");
  } else {
    state.chartSignature = sig;
    const pCtx = document.getElementById("priceChartCanvas").getContext("2d");
    if (priceChart) priceChart.destroy();
    priceChart = new Chart(pCtx, {
      type: "line",
      data: { labels, datasets },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: allowAnimate ? 180 : 0 },
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { display: false },
          tooltip: {
            backgroundColor: state.theme === "obsidian" ? "rgba(20,22,27,0.94)" : "rgba(255,255,255,0.96)",
            titleColor: c.ink, bodyColor: c.ink, borderColor: c.grid, borderWidth: 1, padding: 10
          }
        },
        scales: {
          x: { ticks: { color: c.muted, maxTicksLimit: 9, font: { size: 11 } }, grid: { color: c.grid } },
          y: {
            position: "right",
            ticks: { color: c.muted, font: { size: 11 }, callback: v => "$" + Number(v).toFixed(Number(v) < 25 ? 2 : 0) },
            grid: { color: c.grid }
          }
        }
      }
    });
  }

  // Wilder RSI-14 sub-chart (also in-place updated!)
  const rSliceCnt = state.timeframe === "1M" ? 22 : ev.rsiSeries.length;
  const rStart = Math.max(0, ev.rsiSeries.length - rSliceCnt);
  const rLabels = SESSION_DATES.slice(rStart, ev.rsiSeries.length);
  const rData = ev.rsiSeries.slice(rStart).map(v => v === null ? null : Number(v.toFixed(1)));
  const rSig = `${ev.symbol}|${state.timeframe}|${state.theme}|${rLabels.length}`;

  if (rsiChart && state.rsiSignature === rSig) {
    rsiChart.data.labels = rLabels;
    rsiChart.data.datasets[0].data = rData;
    rsiChart.update("none");
  } else {
    state.rsiSignature = rSig;
    const rCtx = document.getElementById("rsiChartCanvas").getContext("2d");
    if (rsiChart) rsiChart.destroy();
    rsiChart = new Chart(rCtx, {
      type: "line",
      data: {
        labels: rLabels,
        datasets: [
          { label: "RSI-14", data: rData, borderColor: c.ma5, borderWidth: 2, pointRadius: 0, tension: 0.20 },
          { label: "70 过热线", data: rLabels.map(() => 70), borderColor: c.stop, borderWidth: 1, borderDash: [4, 4], pointRadius: 0 },
          { label: "30 超卖线", data: rLabels.map(() => 30), borderColor: c.price, borderWidth: 1, borderDash: [4, 4], pointRadius: 0 }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 0 },
        plugins: { legend: { display: false } },
        scales: {
          x: { display: false },
          y: { position: "right", min: 15, max: 85, ticks: { stepSize: 25, color: c.muted, font: { size: 10 } }, grid: { color: c.grid } }
        }
      }
    });
  }
}

// ==================== SURGICAL WATCHLIST & COCKPIT RENDERING ====================
function getSelectedEquity() {
  return state.equities.find(e => e.symbol === state.selectedSymbol) || state.equities[0];
}

function selectSymbol(sym, fromUserAction) {
  const found = state.equities.find(e => e.symbol === sym);
  if (!found) return;
  state.selectedSymbol = found.symbol;
  state.watchlistDomOrder = ""; // Highlight newly selected row cleanly
  state.simPricePct = 0;
  state.simVwapAtr = found.baseVwapAtr;
  state.simRvol = found.rvol;
  document.getElementById("sldSimPricePct").value = "0";
  document.getElementById("sldSimVwapAtr").value = String(found.baseVwapAtr);
  document.getElementById("sldSimRvol").value = String(found.rvol);
  setHeartbeatVisualMode("CALM");
  renderAll(true);
  fetchFinnhubFundamentals(found.symbol);
  if (fromUserAction) {
    const ev = evaluateStock(found, true);
    const fd = getFundamentalsFor(found);
    const res = getMaster().evaluate(ev, fd);
    speakMaster(res.text, res.vote === "VETO");
    pollRealtimeQuoteTick(true);
  }
}

function filterAndSortWatchlist(allEvaluations) {
  const q = state.filterSearch.trim().toLowerCase();
  const list = allEvaluations.filter(ev => {
    if (state.filterSector !== "ALL" && ev.sector !== state.filterSector) return false;
    if (state.filterStatus === "ARMED" && !(ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED")) return false;
    if (state.filterStatus === "WATCH" && ev.verdict !== "LEADER_EXTENDED") return false;
    if (state.filterStatus === "GATED" && ["ENTRY_CONFIRMED", "ENTRY_ARMED", "LEADER_EXTENDED"].includes(ev.verdict)) return false;
    if (q) {
      const raw = state.equities.find(x => x.symbol === ev.symbol);
      const hay = [ev.symbol, ev.cn, ev.name, ev.sector, ...(raw?.aliases || [])].join(" ").toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  list.sort((a, b) => {
    if (state.sortBy === "chg_desc") return b.chgPct - a.chgPct;
    if (state.sortBy === "chg_asc") return a.chgPct - b.chgPct;
    if (state.sortBy === "rsi_asc") return a.rsi14 - b.rsi14;
    if (state.sortBy === "mcap_desc") return (b.mcapB || 0) - (a.mcapB || 0);
    const rank = v => (v.verdict === "ENTRY_CONFIRMED" ? 0 : v.verdict === "ENTRY_ARMED" ? 1 : v.verdict === "LEADER_EXTENDED" ? 2 : 3);
    if (rank(a) !== rank(b)) return rank(a) - rank(b);
    return Math.abs(a.d5Atr) - Math.abs(b.d5Atr);
  });
  return list;
}

function renderWatchlist(allEvaluations) {
  document.getElementById("poolCountBadge").textContent = String(allEvaluations.length);
  const box = document.getElementById("watchlistContainer");
  let list;
  if (Array.isArray(state.lockedWatchlistSymbols) && state.lockedWatchlistSymbols.length > 0) {
    const bySym = new Map(allEvaluations.map(e => [e.symbol, e]));
    list = state.lockedWatchlistSymbols.map(sym => bySym.get(sym)).filter(Boolean);
  } else {
    list = filterAndSortWatchlist(allEvaluations);
    state.lockedWatchlistSymbols = list.map(e => e.symbol);
  }

  if (!list.length) {
    state.watchlistDomOrder = "";
    box.innerHTML = `
      <div class="p-4 text-center text-xs rounded-xl border space-y-2" style="border-color: var(--hairline); color: var(--ink-secondary);">
        <div>池内未筛到「${state.filterSearch}」</div>
        <button type="button" id="btnEmptySearchGlobal" class="btn-apple btn-solid text-xs">Finnhub 搜全美股并盯盘</button>
      </div>
    `;
    const b = document.getElementById("btnEmptySearchGlobal");
    if (b) b.addEventListener("click", () => {
      document.getElementById("omniboxInput").value = state.filterSearch.trim();
      openOmnibox();
      triggerOmniboxSearch(state.filterSearch.trim());
    });
    return;
  }

  const orderSig = list.map(e => e.symbol).join(",") + "|" + state.selectedSymbol;
  // Surgical in-place text update if row order hasn't changed — preserves user scroll position 100%!
  if (state.watchlistDomOrder === orderSig && box.children.length === list.length) {
    list.forEach(ev => {
      const row = box.querySelector(`[data-row-sym="${ev.symbol}"]`);
      if (!row) return;
      const pEl = row.querySelector("[data-cell='price']");
      const cEl = row.querySelector("[data-cell='chg']");
      const sEl = row.querySelector("[data-cell='sub']");
      if (pEl) pEl.textContent = formatUsd(ev.price);
      if (cEl) {
        cEl.textContent = `${ev.chgPct >= 0 ? "+" : ""}${ev.chgPct.toFixed(2)}%`;
        cEl.style.color = ev.chgPct >= 0 ? "var(--sig-green)" : "var(--sig-red)";
      }
      if (sEl) sEl.textContent = `${ev.verdictCn} · ${ev.d5Atr >= 0 ? "+" : ""}${ev.d5Atr.toFixed(2)}A`;
    });
    return;
  }

  state.watchlistDomOrder = orderSig;
  box.innerHTML = "";
  list.forEach(ev => {
    const active = ev.symbol === state.selectedSymbol;
    const row = document.createElement("button");
    row.type = "button";
    row.setAttribute("data-row-sym", ev.symbol);
    row.className = "w-full text-left px-3 py-2.5 rounded-xl border transition-colors cursor-pointer flex items-center justify-between gap-2";
    row.style.background = active ? "var(--sig-blue-bg)" : "var(--bg-surface)";
    row.style.borderColor = active ? "var(--sig-blue)" : "var(--hairline)";
    const dotColor = (ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED")
      ? "var(--sig-green)" : (ev.verdict === "LEADER_EXTENDED" ? "var(--sig-amber)" : (ev.badgeClass === "pill-red" ? "var(--sig-red)" : "var(--ink-muted)"));
    row.innerHTML = `
      <div class="min-w-0">
        <div class="flex items-center gap-1.5">
          <span class="w-2 h-2 rounded-full shrink-0" style="background:${dotColor};"></span>
          <strong class="text-xs num">${ev.symbol}</strong>
          <span class="text-xs truncate" style="color: var(--ink-secondary);">${ev.cn}</span>
        </div>
        <div class="text-[11px] num mt-0.5" data-cell="sub" style="color: var(--ink-muted);">
          ${ev.verdictCn} · ${ev.d5Atr >= 0 ? "+" : ""}${ev.d5Atr.toFixed(2)}A
        </div>
      </div>
      <div class="text-right shrink-0">
        <div class="text-xs font-bold num" data-cell="price">$${ev.price.toFixed(2)}</div>
        <div class="text-[11px] font-semibold num" data-cell="chg" style="color:${ev.chgPct >= 0 ? 'var(--sig-green)' : 'var(--sig-red)'};">
          ${ev.chgPct >= 0 ? "+" : ""}${ev.chgPct.toFixed(2)}%
        </div>
      </div>
    `;
    row.addEventListener("click", () => selectSymbol(ev.symbol, true));
    box.appendChild(row);
  });
}

function renderActiveCockpit(ev, allowChartAnimate) {
  document.getElementById("activeSymbol").textContent = ev.symbol;
  document.getElementById("activeCnName").textContent = ev.cn;
  document.getElementById("activeSector").textContent = ev.sector;
  const vb = document.getElementById("activeVerdictBadge");
  vb.className = "pill text-xs " + ev.badgeClass;
  const icon = ev.badgeClass === "pill-green" ? "🟢 " : (ev.badgeClass === "pill-amber" ? "🟠 " : (ev.badgeClass === "pill-red" ? "🔴 " : "⚪ "));
  vb.textContent = icon + ev.verdictCn;
  document.getElementById("activeVerdictReason").textContent = ev.reason;
  const stickyBar = document.getElementById("g1StickyAlertBar");
  if (stickyBar) {
    const isHardHalt = ev.verdict === "EVENT_BLACKOUT" || ev.verdict === "SHOCK_HALT";
    stickyBar.classList.toggle("hidden", !isHardHalt);
    if (isHardHalt) {
      document.getElementById("g1StickyAlertText").textContent = `🔴 常驻风控红灯（${ev.verdictCn}）：${ev.reason} —— 八师会诊已切断旧估值抄底信号`;
    }
  }

  document.getElementById("activePrice").textContent = formatUsd(ev.price);
  const chgEl = document.getElementById("activeChg");
  chgEl.textContent = `${ev.chgPct >= 0 ? "+" : ""}${ev.chgPct.toFixed(2)}% (昨收 ${formatUsd(ev.priorClose)})`;
  chgEl.style.color = ev.chgPct >= 0 ? "var(--sig-green)" : "var(--sig-red)";
  document.getElementById("activeLastTickTime").textContent = state.lastTickLabel;

  const drPill = document.getElementById("metricDayRangePill");
  if (drPill) {
    drPill.textContent = `日内分位 ${ev.dayRangePct.toFixed(0)}%`;
    drPill.className = "pill py-0 px-2 text-[10.5px] " + (ev.dayRangePct >= 70 ? "pill-green" : (ev.dayRangePct < 35 ? "pill-amber" : "pill-neutral"));
  }
  const grPill = document.getElementById("metricGapRvolPill");
  if (grPill) {
    grPill.textContent = `缺口 ${ev.gapPct >= 0 ? "+" : ""}${ev.gapPct.toFixed(2)}% · 量比 ${ev.rvol.toFixed(2)}x`;
  }
  const tsPill = document.getElementById("metricTapeStructurePill");
  if (tsPill) {
    tsPill.textContent = ev.tapeStructureCn;
    tsPill.className = `pill py-0 px-2 text-[10.5px] ${ev.tapePillClass}`;
  }

  document.getElementById("metricMa5").textContent = "$" + ev.ma5.toFixed(2);
  document.getElementById("metricAtr5").textContent = `±$${ev.atr.toFixed(2)}`;
  document.getElementById("metricVwap").textContent = "$" + ev.vwapPrice.toFixed(2);
  const vwEl = document.getElementById("metricVwapAtr");
  vwEl.textContent = `${ev.vwapAtr >= 0 ? "+" : ""}${ev.vwapAtr.toFixed(2)}A`;
  vwEl.style.color = ev.vwapAtr >= 0 ? "var(--sig-green)" : "var(--sig-red)";
  document.getElementById("metricStop").textContent = formatUsd(ev.stopPrice);
  document.getElementById("metricStopBps").textContent = `${ev.stopBps} bps`;

  const acct = clampNum(document.getElementById("inpAccountUsd").value, 1000, 1e9, 100000);
  const riskBps = clampNum(document.getElementById("inpRiskBps").value, 5, 500, 50);
  const riskUsd = acct * (riskBps / 10000);
  const perShareStop = Math.max(0.01, ev.price - ev.stopPrice);
  const capShares = Math.floor((acct * (ev.maxWeightPct / 100)) / ev.price);
  const shares = Math.max(0, Math.min(Math.floor(riskUsd / perShareStop), capShares));
  const tacticalShares = Math.max(0, Math.floor(shares * ev.macroSizeMult));
  document.getElementById("metricQuickShares").textContent = `${shares} 股 ($${Math.round(shares * ev.price).toLocaleString("en-US")})`;

  // Update Pro Short-Term Execution Playbook Bar
  const isBuyReady = ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED";
  const isHardRed = ev.badgeClass === "pill-red";
  const pbTag = document.getElementById("pbActionTag");
  if (pbTag) {
    if (isHardRed) {
      pbTag.className = "pill pill-red text-[10px]";
      pbTag.textContent = `禁入观望 · ${ev.verdictCn}`;
    } else if (ev.isBullTrap) {
      pbTag.className = "pill pill-red text-[10px]";
      pbTag.textContent = "诱多派发 · 严禁追涨接盘";
    } else if (isBuyReady && ev.netRR >= 1.5) {
      pbTag.className = "pill pill-green text-[10px]";
      pbTag.textContent = "买点与赔率共振 · 可按计划低吸";
    } else if (isBuyReady && ev.netRR < 1.5) {
      pbTag.className = "pill pill-amber text-[10px]";
      pbTag.textContent = `买点就绪但上方阻力偏近 (${ev.netRR.toFixed(2)}R) · 轻仓快进快出`;
    } else if (ev.verdict === "LEADER_EXTENDED") {
      pbTag.className = "pill pill-amber text-[10px]";
      pbTag.textContent = "脱离绿带过热 · 持仓止盈 / 空仓等回踩";
    } else {
      pbTag.className = "pill pill-neutral text-[10px]";
      pbTag.textContent = `${ev.verdictCn} · 耐心等回踩站稳均价`;
    }
  }
  document.getElementById("pbEntryBand").textContent = `${formatUsd(ev.sweetLow)} – ${formatUsd(ev.sweetHigh)}`;
  document.getElementById("pbEntryNote").textContent = isHardRed ? "风控红灯期间禁止挂单"
    : (ev.d5Atr > 0.48 ? `现价高出绿带上沿 +${(ev.d5Atr - 0.48).toFixed(2)}A，等回落`
    : (ev.d5Atr < -0.45 ? `跌破绿带下沿，等重回 ${formatUsd(ev.sweetLow)} 上方` : "现价处于 5 日低吸甜区内"));
  document.getElementById("pbStopLevel").textContent = `${formatUsd(ev.stopPrice)} (-${ev.stopBps} bps)`;
  document.getElementById("pbStopNote").textContent = `单笔定损 $${Math.round(riskUsd)} (${riskBps} bps)，破位立即执行`;
  document.getElementById("pbTargetsVal").textContent = `1.5R ${formatUsd(ev.tp1Price)} · 2.5R ${formatUsd(ev.tp2Price)}`;
  document.getElementById("pbTargetToggleHint").textContent = state.showTargetLines ? "✓ 已投射主图" : "点此投射主图";
  const rrEl = document.getElementById("pbNetRrVal");
  if (rrEl) {
    rrEl.textContent = `净赔率 ${ev.netRR.toFixed(2)}R ${ev.netRR >= 1.5 ? "· 空间充足" : "· 阻力偏近"}`;
    rrEl.style.color = ev.netRR >= 1.5 ? "var(--sig-green)" : (ev.netRR >= 1.1 ? "var(--sig-amber)" : "var(--sig-red)");
  }
  document.getElementById("pbResAndSizeNote").textContent =
    `${ev.nearestResLabel} ${formatUsd(ev.nearestResPrice)} · ${ev.macroSizeMult < 1 ? "FOMC半仓" : "标准仓"} ${tacticalShares} 股`;

  const toPct = a => Math.max(2, Math.min(98, ((a + 2.5) / 4.5) * 100));
  const swL = toPct(-0.45), swR = toPct(0.48);
  const swEl = document.getElementById("gaugeSweetZone");
  swEl.style.left = swL + "%";
  swEl.style.width = (swR - swL) + "%";
  document.getElementById("gaugeMa5Line").style.left = toPct(0) + "%";
  document.getElementById("gaugeStopPin").style.left = toPct((ev.stopPrice - ev.ma5) / ev.atr) + "%";
  document.getElementById("gaugeVwapPin").style.left = toPct((ev.vwapPrice - ev.ma5) / ev.atr) + "%";

  const puck = document.getElementById("gaugePricePuck");
  puck.style.left = toPct(ev.d5Atr) + "%";
  puck.style.background = (ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED")
    ? "var(--sig-green)" : (ev.verdict === "LEADER_EXTENDED" ? "var(--sig-amber)" : "var(--sig-red)");
  document.getElementById("gaugeOffsetLabel").textContent =
    `距5日线 ${ev.d5Atr >= 0 ? "+" : ""}${ev.d5Atr.toFixed(2)} ATR`;

  document.getElementById("rsiStatusText").textContent =
    `RSI ${ev.rsi14.toFixed(1)} · 冲至 $${ev.rsi70Price.toFixed(0)} 过热 / 跌至 $${ev.rsi30Price.toFixed(0)} 超卖`;

  document.getElementById("lblSimPricePct").textContent = (state.simPricePct >= 0 ? "+" : "") + state.simPricePct.toFixed(1) + "%";
  document.getElementById("lblSimVwapAtr").textContent = (ev.vwapAtr >= 0 ? "+" : "") + ev.vwapAtr.toFixed(2) + " ATR";
  document.getElementById("lblSimRvol").textContent = ev.rvol.toFixed(2) + "x";
  document.getElementById("lblSimNqPct").textContent = (state.simNqPct >= 0 ? "+" : "") + state.simNqPct.toFixed(2) + "%";

  // 6 Traffic-Light Gates (update in-place if 6 cards already mounted!)
  const gBox = document.getElementById("gatesListContainer");
  if (gBox.children.length !== ev.gates.length) {
    gBox.innerHTML = "";
    ev.gates.forEach(g => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.id = "gateCard-" + g.id;
      btn.className = "text-left p-3 rounded-xl border transition-colors cursor-pointer flex items-center justify-between gap-2";
      btn.innerHTML = `
        <div class="min-w-0">
          <div class="flex items-center gap-1.5">
            <span class="w-2.5 h-2.5 rounded-full shrink-0" data-g="dot"></span>
            <span class="text-xs font-bold" data-g="name"></span>
          </div>
          <div class="text-[11px] truncate mt-0.5" data-g="detail" style="color: var(--ink-secondary);"></div>
        </div>
        <span class="pill text-[10px] shrink-0" data-g="pill"></span>
      `;
      btn.addEventListener("click", () => {
        const curEv = evaluateStock(getSelectedEquity(), true);
        const curG = curEv.gates.find(x => x.id === g.id) || g;
        const m = getMaster();
        hopMasterToElement(btn.id, curG.pass ? `${curG.name}绿灯放行` : `${curG.name}红灯拉闸`);
        speakMaster(`${m.name}看【${curG.name}】：${curG.detail}。${curG.pass ? "这道防线安全过关。" : "亮红灯时坚决停手，绝不侥幸硬闯！"}`, !curG.pass);
      });
      gBox.appendChild(btn);
    });
  }

  ev.gates.forEach(g => {
    const btn = document.getElementById("gateCard-" + g.id);
    if (!btn) return;
    btn.style.background = g.pass ? "var(--bg-elevated)" : "var(--sig-red-bg)";
    btn.style.borderColor = g.pass ? "var(--hairline)" : "var(--sig-red)";
    btn.querySelector("[data-g='dot']").style.background = g.pass ? "var(--sig-green)" : "var(--sig-red)";
    btn.querySelector("[data-g='name']").textContent = g.name;
    btn.querySelector("[data-g='detail']").textContent = g.detail;
    const p = btn.querySelector("[data-g='pill']");
    p.className = `pill ${g.pass ? "pill-green" : "pill-red"} text-[10px] shrink-0`;
    p.textContent = g.pass ? "通过" : "拦截";
  });

  renderFundamentalsStrip(ev);
  renderPantheonBoard(ev);
  renderHeroCharts(ev, allowChartAnimate);
}

// ==================== FINNHUB LIVE QUOTE STREAM (CALM DEADBAND + CARDIAC SHOCK DETECTOR) ====================
function applyRealtimePriceTick(sym, newPrice, extraMeta) {
  if (!(newPrice > 0) || !Number.isFinite(newPrice)) return;
  const eq = state.equities.find(e => e.symbol === sym);
  if (!eq) return;

  const prev = eq.livePrice;
  const deltaPct = prev > 0 ? ((newPrice - prev) / prev) * 100 : 0;
  const meaningfulMove = Math.abs(deltaPct) >= 0.003; // Ignore sub-0.3bps float noise

  eq.livePrice = roundPricePrecision(newPrice);
  eq.series[eq.series.length - 1] = eq.livePrice;
  if (extraMeta?.open && extraMeta.open > 0) eq.open = extraMeta.open;
  if (extraMeta?.priorClose && extraMeta.priorClose > 0) {
    eq.priorClose = extraMeta.priorClose;
    eq.series[eq.series.length - 2] = Number(extraMeta.priorClose.toFixed(2));
  }
  if (extraMeta?.high && extraMeta.high > (eq.high || 0)) eq.high = extraMeta.high;
  if (extraMeta?.low && extraMeta.low > 0 && extraMeta.low < (eq.low || 999999)) eq.low = extraMeta.low;
  if (eq.livePrice > (eq.high || 0)) eq.high = eq.livePrice;
  if (eq.livePrice < (eq.low || 999999)) eq.low = eq.livePrice;
  eq.vwapBase = ((eq.open || eq.priorClose) + (eq.high || eq.livePrice) + (eq.low || eq.livePrice) + eq.livePrice) / 4;

  if (state.benchmarks[sym]) {
    state.benchmarks[sym].livePrice = eq.livePrice;
    state.benchmarks[sym].priorClose = eq.priorClose;
    state.benchmarks[sym].series[state.benchmarks[sym].series.length - 1] = eq.livePrice;
  }

  // Intraday 1D series: update rightmost bar calmly; append a new point ONLY once per minute so X-axis never jitters!
  const intra = ensureIntradaySeries(eq);
  if (Array.isArray(extraMeta?.intradayPrices) && extraMeta.intradayPrices.length >= 8) {
    intra.prices = extraMeta.intradayPrices;
    intra.labels = extraMeta.intradayLabels;
    intra.isReal1m = true;
  } else {
    const minuteBucket = new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
    if (intra.lastMinuteBucket && intra.lastMinuteBucket !== minuteBucket) {
      intra.prices.push(eq.livePrice);
      intra.labels.push(minuteBucket);
      if (intra.prices.length > 48) { intra.prices.shift(); intra.labels.shift(); }
    } else {
      intra.prices[intra.prices.length - 1] = eq.livePrice;
    }
    intra.lastMinuteBucket = minuteBucket;
  }

  const ts = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  eq.knownAt = ts;
  if (extraMeta?.sourceName) eq.sourceName = extraMeta.sourceName;
  state.lastTickLabel = `${extraMeta?.tag || "Finnhub 直连"} · ${ts}`;

  // STRICT PROP-DESK TAIL-SHOCK SENTINEL:
  // Routine fluctuations (0.1% - 2.0%) stay 100% hidden (0 pixels).
  // Wakes ONLY on genuine VIX/ATR-scaled Flash Tape Gap (>=2.17%+), 60s Kaufman ER>=0.72 Waterfall/Squeeze, or 2.2x RVOL Session Extreme!
  evaluateLivePriceTailShock(eq, prev, eq.livePrice, extraMeta?.nowMs || Date.now(), extraMeta);

  if (state.activeTab === "cockpit" && (meaningfulMove || extraMeta?.forceUiSync)) {
    renderAll(false);
  }
}

async function pollRealtimeQuoteTick(forceImmediate) {
  if (state.streamInFlight || (document.hidden && !forceImmediate)) return;
  state.streamInFlight = true;
  state.tickCounter += 1;

  // Rotate: 2 ticks on selectedSymbol, every 3rd tick refreshes one of the 6 Cross-Asset Macro Benchmarks
  const targetSym = (!forceImmediate && state.tickCounter % 3 === 0)
    ? MACRO_SYMBOLS[(state.tickCounter / 3 | 0) % MACRO_SYMBOLS.length]
    : state.selectedSymbol;

  try {
    // Primary: Finnhub Official REST /quote via Token-Bucket Governor
    const q = await finnhubGet(`/quote?symbol=${encodeURIComponent(targetSym)}`, Boolean(forceImmediate), 2400);
    if (q && typeof q.c === "number" && q.c > 0) {
      applyRealtimePriceTick(targetSym, q.c, {
        open: q.o, high: q.h, low: q.l, priorClose: q.pc,
        tag: "Finnhub 直连", sourceName: "Finnhub Real-Time",
        forceUiSync: Boolean(forceImmediate)
      });
      state.streamInFlight = false;
      return;
    }

    // Secondary: TwelveData if configured
    if (state.twelveApiKey) {
      const u = `https://api.twelvedata.com/price?symbol=${encodeURIComponent(targetSym)}&apikey=${encodeURIComponent(state.twelveApiKey)}`;
      const res = await fetch(u, { signal: AbortSignal.timeout(2200) });
      if (res.ok) {
        const td = await res.json();
        const p = Number(td.price);
        if (p > 0) {
          applyRealtimePriceTick(targetSym, p, { tag: "TwelveData 直连", sourceName: "TwelveData Live", forceUiSync: Boolean(forceImmediate) });
          state.streamInFlight = false;
          return;
        }
      }
    }
  } catch (_) {
    // Silent graceful fallback to verified snapshot
  } finally {
    state.streamInFlight = false;
  }
}

function restartRealtimeStream() {
  if (state.streamTimerId) {
    clearInterval(state.streamTimerId);
    state.streamTimerId = null;
  }
  const led = document.getElementById("streamLed");
  if (state.streamRateMs <= 0) {
    led.style.background = "var(--ink-muted)";
    state.lastTickLabel = "已暂停连接";
    updateBusTelemetryDom("已暂停");
    return;
  }
  led.style.background = "var(--sig-green)";
  pollRealtimeQuoteTick(true);
  state.streamTimerId = setInterval(() => pollRealtimeQuoteTick(false), state.streamRateMs);
}

// ==================== SPOTLIGHT ALL-US SEARCH (FINNHUB /SEARCH + 260+ BILINGUAL DIRECTORY) ====================
let omniDebounceTimer = null;

function openOmnibox() { document.getElementById("omniboxDropdown").classList.remove("hidden"); }
function closeOmnibox() { document.getElementById("omniboxDropdown").classList.add("hidden"); }

function searchLocalBilingualIndex(query) {
  const q = (query || "").trim().toLowerCase();
  const results = [];
  const seen = new Set();

  if (q === "甜区" || q === "买点") {
    state.equities.forEach(eq => {
      const ev = evaluateStock(eq, false);
      if ((ev.verdict === "ENTRY_CONFIRMED" || ev.verdict === "ENTRY_ARMED") && !seen.has(eq.symbol)) {
        seen.add(eq.symbol);
        results.push({ symbol: eq.symbol, cn: eq.cn, name: eq.name, tag: "🟢 黄金买点", price: eq.livePrice, inPool: true });
      }
    });
    return results.slice(0, 14);
  }

  state.equities.forEach(eq => {
    const hay = [eq.symbol, eq.cn, eq.name, eq.sector, ...(eq.aliases || [])].join(" ").toLowerCase();
    if (!q || hay.includes(q)) {
      seen.add(eq.symbol);
      results.push({
        symbol: eq.symbol, cn: eq.cn, name: eq.name,
        tag: eq.sector, price: eq.livePrice, inPool: true,
        exact: eq.symbol.toLowerCase() === q || eq.cn.toLowerCase() === q
      });
    }
  });

  US_STOCK_DIRECTORY.forEach(entry => {
    const [sym, cn, en, kw] = entry;
    if (seen.has(sym)) return;
    const hay = `${sym} ${cn} ${en} ${kw}`.toLowerCase();
    if (q && hay.includes(q)) {
      seen.add(sym);
      results.push({
        symbol: sym, cn, name: en, tag: "Finnhub 直连", inPool: false,
        exact: sym.toLowerCase() === q || cn.toLowerCase() === q
      });
    }
  });

  results.sort((a, b) => (b.exact ? 1 : 0) - (a.exact ? 1 : 0));
  return results.slice(0, 12);
}

async function searchGlobalUsMarketHttps(query) {
  const q = (query || "").trim();
  if (!q) return [];
  const out = [];

  // Primary: Direct Finnhub /search?q=...&exchange=US
  const fhData = await finnhubGet(`/search?q=${encodeURIComponent(q)}&exchange=US`, true, 3200);
  if (fhData && Array.isArray(fhData.result)) {
    fhData.result.slice(0, 14).forEach(item => {
      const sym = (item.symbol || "").trim();
      if (sym && !sym.includes(".")) {
        const dir = US_STOCK_DIRECTORY.find(d => d[0] === sym);
        out.push({
          symbol: sym,
          cn: dir ? dir[1] : (item.description || sym),
          name: item.description || "",
          tag: item.type || "US Equity",
          inPool: state.equities.some(e => e.symbol === sym)
        });
      }
    });
    if (out.length) return out;
  }
  return out;
}

function renderOmniboxItems(items, rawQuery) {
  const box = document.getElementById("omniboxResults");
  box.innerHTML = "";
  const cleanCode = (rawQuery || "").trim().toUpperCase().replace(/[^A-Z0-9.-]/g, "");

  items.forEach(item => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "w-full text-left px-3 py-2 rounded-xl flex items-center justify-between gap-2 cursor-pointer transition-colors border-0";
    btn.style.background = "transparent";
    btn.addEventListener("mouseenter", () => { btn.style.background = "var(--bg-subtle)"; });
    btn.addEventListener("mouseleave", () => { btn.style.background = "transparent"; });
    btn.innerHTML = `
      <div class="min-w-0 flex items-center gap-2">
        <strong class="text-xs num px-1.5 py-0.5 rounded" style="background: var(--bg-subtle); color: var(--ink-primary);">${item.symbol}</strong>
        <span class="text-xs font-semibold truncate" style="color: var(--ink-primary);">${item.cn}</span>
        <span class="text-[11px] truncate hidden sm:inline" style="color: var(--ink-muted);">${item.name}</span>
      </div>
      <div class="shrink-0 flex items-center gap-2">
        ${item.price ? `<span class="text-xs font-bold num">$${item.price.toFixed(2)}</span>` : ""}
        <span class="pill ${item.inPool ? 'pill-green' : 'pill-blue'} text-[10px]">${item.inPool ? '池内秒切' : 'Finnhub接入'}</span>
      </div>
    `;
    btn.addEventListener("click", () => {
      closeOmnibox();
      document.getElementById("omniboxInput").value = "";
      if (item.inPool) {
        switchTab("cockpit");
        selectSymbol(item.symbol, true);
      } else {
        fetchAndTrackAnyUsStock(item.symbol, item.cn, item.name);
      }
    });
    box.appendChild(btn);
  });

  if (cleanCode && cleanCode.length <= 8 && !items.some(x => x.symbol === cleanCode)) {
    const directBtn = document.createElement("button");
    directBtn.type = "button";
    directBtn.className = "w-full text-left px-3 py-2 rounded-xl flex items-center justify-between gap-2 cursor-pointer border";
    directBtn.style.borderColor = "var(--sig-blue)";
    directBtn.style.background = "var(--sig-blue-bg)";
    directBtn.innerHTML = `
      <span class="text-xs font-bold">通过 Finnhub 直接抓取美股 <strong class="num">${cleanCode}</strong> 最新报价与财报</span>
      <span class="pill pill-blue">立即接入 →</span>
    `;
    directBtn.addEventListener("click", () => {
      closeOmnibox();
      document.getElementById("omniboxInput").value = "";
      fetchAndTrackAnyUsStock(cleanCode, cleanCode, cleanCode);
    });
    box.appendChild(directBtn);
  }
}

function triggerOmniboxSearch(rawQuery) {
  const q = (rawQuery || "").trim();
  const localMatches = searchLocalBilingualIndex(q);
  const statusEl = document.getElementById("omniboxStatus");
  statusEl.textContent = q ? `本地匹配 ${localMatches.length} 项 · 正在查询 Finnhub 全美股实时代码库...` : "热门概念与股债金秒选（支持任意美股代码、中文名与赛道检索）";
  renderOmniboxItems(localMatches, q);

  if (omniDebounceTimer) clearTimeout(omniDebounceTimer);
  if (!q || q === "甜区") return;

  omniDebounceTimer = setTimeout(async () => {
    const remote = await searchGlobalUsMarketHttps(q);
    const merged = localMatches.slice();
    const seen = new Set(merged.map(x => x.symbol));
    remote.forEach(r => {
      if (!seen.has(r.symbol)) {
        seen.add(r.symbol);
        merged.push(r);
      }
    });
    statusEl.textContent = `Finnhub 全美股检索完成：共匹配 ${merged.length} 只股票 / ETF`;
    renderOmniboxItems(merged.slice(0, 16), q);
  }, 220);
}

async function fetchAndTrackAnyUsStock(rawSym, hintCn, hintEn) {
  const sym = (rawSym || "").trim().toUpperCase().replace(/[^A-Z0-9.-]/g, "");
  if (!sym) return;

  const existing = state.equities.find(e => e.symbol === sym);
  if (existing) {
    switchTab("cockpit");
    selectSymbol(sym, true);
    return;
  }

  const dirMatch = US_STOCK_DIRECTORY.find(d => d[0] === sym);
  const cnTitle = hintCn || (dirMatch ? dirMatch[1] : sym);
  const enTitle = hintEn || (dirMatch ? dirMatch[2] : sym);

  showToast(`正在接入 ${sym} (${cnTitle})`, "正在通过 Finnhub 拉取最新报价与公司基本面...");

  // 1. Direct Finnhub /quote + /stock/profile2 + /stock/metric!
  const [fhQuote, fhProf] = await Promise.all([
    finnhubGet(`/quote?symbol=${encodeURIComponent(sym)}`, true, 3600),
    finnhubGet(`/stock/profile2?symbol=${encodeURIComponent(sym)}`, true, 3600)
  ]);

  // Also try Yahoo 3mo daily closes via relay to pair exact historical trajectory with Finnhub's live price
  let dailyCloses = null;
  try {
    const yUrl = `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(sym)}?range=3mo&interval=1d`;
    const res = await fetch(`https://corsproxy.io/?url=${encodeURIComponent(yUrl)}`, { signal: AbortSignal.timeout(3200) });
    if (res.ok) {
      const json = await res.json();
      const rawC = (json?.chart?.result?.[0]?.indicators?.quote?.[0]?.close || []).filter(v => typeof v === "number" && Number.isFinite(v));
      if (rawC.length >= 18) {
        dailyCloses = rawC.slice(-38);
        while (dailyCloses.length < 38) dailyCloses.unshift(dailyCloses[0]);
      }
    }
  } catch (_) {}

  if (fhQuote && typeof fhQuote.c === "number" && fhQuote.c > 0) {
    const pc = fhQuote.pc > 0 ? fhQuote.pc : fhQuote.c;
    let ser = dailyCloses;
    if (!ser) {
      // Construct smooth 38-session trajectory anchored strictly to Finnhub pc & c and SPY market regime
      const spy = state.benchmarks.SPY.series;
      const spyEnd = spy[spy.length - 2] || 721.14;
      ser = [];
      for (let i = 0; i < 36; i++) {
        const rel = (spy[i] / spyEnd);
        ser.push(Number((pc * rel).toFixed(2)));
      }
      ser.push(Number(pc.toFixed(2)));
      ser.push(Number(fhQuote.c.toFixed(2)));
    } else {
      ser[36] = Number(pc.toFixed(2));
      ser[37] = Number(fhQuote.c.toFixed(2));
    }
    upsertTrackedStock(sym, cnTitle, fhProf?.name || enTitle, ser, {
      open: fhQuote.o || pc,
      high: fhQuote.h || fhQuote.c,
      low: fhQuote.l || fhQuote.c,
      mcapB: fhProf?.marketCapitalization ? Number((fhProf.marketCapitalization / 1000).toFixed(1)) : 45,
      sourceName: "Finnhub Official Live"
    });
    fetchFinnhubFundamentals(sym);
    return;
  }

  if (dailyCloses) {
    upsertTrackedStock(sym, cnTitle, enTitle, dailyCloses, { sourceName: "HTTPS Live" });
    fetchFinnhubFundamentals(sym);
    return;
  }

  document.getElementById("manualSym").value = sym;
  document.getElementById("manualName").value = cnTitle;
  document.getElementById("manualPrice").value = "100.00";
  openModal();
  showToast(`请确认 ${sym} 价格`, "当前网络未返回该代码报价，手动确认后即可加入盯盘池。");
}

function upsertTrackedStock(sym, cnTitle, enTitle, closes38, extra) {
  const idx = state.equities.findIndex(e => e.symbol === sym);
  const item = enrichEquity({
    symbol: sym,
    cn: cnTitle,
    name: enTitle,
    sector: "全市场自选",
    isDefault: false,
    mcapB: extra.mcapB || 45,
    pe: extra.pe || 24,
    eps: Number((closes38[37] / 24).toFixed(2)),
    high52w: extra.high52w || Math.max(...closes38) * 1.08,
    low52w: extra.low52w || Math.min(...closes38) * 0.92,
    open: extra.open || closes38[36],
    high: extra.high || Math.max(closes38[36], closes38[37]),
    low: extra.low || Math.min(closes38[36], closes38[37]),
    rvol: 1.12,
    eventTag: "",
    eventDetail: "",
    aliases: [sym.toLowerCase(), cnTitle.toLowerCase(), enTitle.toLowerCase()],
    series: closes38,
    knownAt: new Date().toLocaleTimeString("zh-CN", { hour12: false }),
    sourceName: extra.sourceName || "Finnhub Live"
  });

  state.watchlistDomOrder = ""; state.lockedWatchlistSymbols = null;
  if (idx >= 0) state.equities[idx] = item;
  else state.equities.unshift(item);

  populateSymbolDropdowns();
  switchTab("cockpit");
  selectSymbol(sym, true);
  showToast(`已接入 ${sym} (${cnTitle})`, `现价 $${item.livePrice.toFixed(2)}，Finnhub 稳态盯盘与八师会诊已就绪。`);
}

// ==================== TAB 2: FINNHUB LIVE NEWS + JIN10 WIRE & BPS SIZER ====================
