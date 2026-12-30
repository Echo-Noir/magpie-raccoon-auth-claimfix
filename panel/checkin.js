// 小浣熊一键签到面板（magpie.panels slot: provider）
// 面板只能通过 magpie.options.get/set 与宿主通信；raccoon-watcher.mjs
// 监听 options.checkinTrigger，执行真实 checkin 并把结果写回 options.checkinResult。
(async () => {
  const $ = (id) => document.getElementById(id);
  if (typeof magpie === "undefined") return;
  await magpie.ready;
  const listEl = $("rc-list"), allEl = $("rc-all"), runEl = $("rc-run"), msgEl = $("rc-msg"), resEl = $("rc-results");
  let opts = {};
  let accounts = [];
  let selected = new Set();
  let busy = false;
  let initialized = false;
  let pollTimer = null;

  const outcomeText = (r) => {
    if (!r) return "";
    const out = String(r.outcome || "");
    if (out === "claimed") return "已签到" + (r.credit ? " +" + r.credit : "");
    if (out === "done") return "已签到（今日已完成）" + (r.credit ? " +" + r.credit : "");
    if (out === "action_required" || out === "captcha") return "待领取/需验证";
    if (out === "inactive") return "暂不可领";
    if (out === "failed") return "失败" + (r.message ? "：" + String(r.message).slice(0, 80) : "");
    return out || "处理中";
  };
  const outcomeClass = (r) => {
    if (!r) return "muted";
    const out = String(r.outcome || "");
    if (out === "claimed" || out === "done") return "ok";
    if (out === "action_required" || out === "captcha" || out === "inactive") return "warn";
    if (out === "failed") return "err";
    return "muted";
  };
  const resultMap = () => {
    const m = new Map();
    const res = (opts.checkinResult && Array.isArray(opts.checkinResult.results)) ? opts.checkinResult.results : [];
    for (const r of res) if (r && r.key) m.set(r.key, r);
    return m;
  };
  const render = () => {
    const rm = resultMap();
    const pending = !!(opts.checkinResult && opts.checkinResult.pending);
    if (!accounts.length) {
      listEl.innerHTML = '<p class="rc-muted">还没有读到账号。请确认插件已启用；若刚启动，稍等 1 秒后点刷新。</p>';
    } else {
      listEl.innerHTML = "";
      for (const a of accounts) {
        const row = document.createElement("div"); row.className = "rc-row";
        const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = selected.has(a.key); cb.dataset.key = a.key;
        cb.addEventListener("change", () => { if (cb.checked) selected.add(a.key); else selected.delete(a.key); syncAll(); render(); });
        const label = document.createElement("span"); label.className = "rc-label"; label.textContent = a.label || a.key;
        const key = document.createElement("span"); key.className = "rc-key"; key.textContent = a.key;
        const st = document.createElement("span"); const r = rm.get(a.key);
        st.className = "rc-state " + outcomeClass(r);
        if (!r && pending && selected.has(a.key)) st.textContent = "执行中…";
        else if (!r && opts.checkinResult && opts.checkinResult.started && pending) st.textContent = "";
        else st.textContent = r ? outcomeText(r) : "";
        row.append(cb, label, key, st); listEl.appendChild(row);
      }
    }
    syncAll();
    const count = selected.size;
    runEl.textContent = busy ? "签到中…" : "一键签到（" + count + "）";
    runEl.disabled = busy || !count;
    const rr = opts.checkinResult;
    if (rr && rr.pending === true) {
      const started = Date.parse(rr.at || "") || Date.now();
      const sec = Math.max(0, Math.floor((Date.now() - started) / 1000));
      msgEl.textContent = "正在签到，已用时 " + sec + " 秒（后台并发执行，完成后自动显示结果）";
    } else if (rr && rr.pending === false) {
      msgEl.textContent = "签到完成：成功 " + (Number(rr.ok) || 0) + " / " + (Number(rr.total) || 0);
    }
    if (rr && Array.isArray(rr.results) && rr.results.length) {
      resEl.innerHTML = "";
      for (const r of rr.results) {
        const line = document.createElement("div"); line.className = "rc-resline " + outcomeClass(r);
        const lbl = document.createElement("span"); lbl.className = "lbl"; lbl.textContent = r.label || r.key || "";
        const tag = document.createElement("span"); tag.className = "tag"; tag.textContent = outcomeText(r);
        const msg = document.createElement("span"); msg.className = "msg";
        if (r.message && (r.outcome === "action_required" || r.outcome === "captcha" || r.outcome === "failed")) msg.textContent = r.message;
        line.append(lbl, tag, msg); resEl.appendChild(line);
      }
    } else resEl.innerHTML = "";
  };
  function syncAll() {
    allEl.checked = accounts.length > 0 && accounts.every(a => selected.has(a.key));
    allEl.indeterminate = selected.size > 0 && selected.size < accounts.length;
  }
  async function readOpts() {
    try { const got = await magpie.options.get(); if (got && typeof got === "object" && !Array.isArray(got)) opts = got; } catch (e) {}
    const arr = Array.isArray(opts.checkinAccounts) ? opts.checkinAccounts.filter(a => a && a.key) : [];
    const prev = new Set(accounts.map(a=>a.key));
    accounts = arr.map(a => ({ key: String(a.key), label: String(a.label || a.key) }));
    if (!initialized && accounts.length) { selected = new Set(accounts.map(a => a.key)); initialized = true; }
    // 如果 watcher 把本次签到的目标写回来了，就沿用
    if (Array.isArray(opts.checkinTargets) && opts.checkinTargets.length && !initialized) { selected = new Set(opts.checkinTargets); initialized = true; }
    const rr = opts.checkinResult;
    if (rr && rr.pending === true) { busy = true; } else if (rr && rr.pending === false) { busy = false; }
    // 保持已选账号在列表变化后不丢
    for (const k of [...selected]) if (!accounts.some(a => a.key === k)) selected.delete(k);
    return opts;
  }
  function startPolling() {
    if (pollTimer) return;
    pollTimer = setInterval(async () => { await readOpts(); render(); if (!busy && !(opts.checkinResult && opts.checkinResult.pending)) { clearInterval(pollTimer); pollTimer = null; } }, 1000);
  }
  allEl.addEventListener("change", () => { if (allEl.checked) selected = new Set(accounts.map(a => a.key)); else selected = new Set(); render(); });
  $("rc-refresh").addEventListener("click", async () => { await readOpts(); render(); msgEl.textContent = "已刷新"; });
  runEl.addEventListener("click", async () => {
    if (busy) return;
    const targets = accounts.filter(a => selected.has(a.key)).map(a => a.key);
    if (!targets.length) return;
    await readOpts();
    const next = { ...opts, checkinTargets: targets, checkinTrigger: Date.now(), checkinResult: { at: new Date().toISOString(), pending: true, total: targets.length, finished: 0, results: [] } };
    try {
      await magpie.options.set(next);
      opts = next; busy = true; msgEl.textContent = "已触发，共 " + targets.length + " 个账号，正在执行…"; render(); startPolling();
    } catch (e) { msgEl.textContent = "触发失败：" + (e && e.message || e); }
  });
  await readOpts(); render();
  // 首次打开时 watcher 可能还没写入账号，短暂轮询几次
  let tries = 0;
  const quick = setInterval(async () => { tries++; await readOpts(); render(); if (accounts.length || tries > 15) clearInterval(quick); }, 400);
  if (opts.checkinResult && opts.checkinResult.pending) startPolling();
})();
