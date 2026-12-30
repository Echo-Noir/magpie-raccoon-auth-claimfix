// 小浣熊一键签到后台观察器：监听 magpie plugins.json 中 raccoon 的 options.checkinTrigger，
// 对 options.checkinTargets 里的账号并发执行 checkin，把进度/结果写回 options.checkinResult。
import fs from "node:fs";
import path from "node:path";
import os from "node:os";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const CFG = path.join(os.homedir(), ".config", "magpie");
const PLUGINS = path.join(CFG, "plugins.json");
const AUTH = path.join(CFG, "plugin-auth.json");
const LOCK = path.join(CFG, "raccoon-checkin-watcher.pid");
const LOG = path.join(CFG, "raccoon-watcher.log");
const DIR = path.dirname(fileURLToPath(import.meta.url));
const CHILD = path.join(DIR, "raccoon-checkin-one.mjs");
const log = (...a) => { try { fs.appendFileSync(LOG, new Date().toISOString() + " " + a.join(" ") + "\n"); } catch {} };

function alive(pid) { try { process.kill(pid, 0); return true; } catch { return false; } }
function acquireLock() {
  for (let i = 0; i < 8; i++) {
    try {
      const fd = fs.openSync(LOCK, "wx");
      fs.writeSync(fd, String(process.pid)); fs.closeSync(fd); return true;
    } catch (e) {
      try { const s = fs.readFileSync(LOCK, "utf8").trim(); const pid = Number(s); if (pid && pid !== process.pid && alive(pid)) return false; } catch {}
      try { fs.unlinkSync(LOCK); } catch {}
      try { Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 80); } catch {}
    }
  }
  return false;
}
if (!acquireLock()) process.exit(0);
process.on("exit", () => { try { if (Number(fs.readFileSync(LOCK, "utf8").trim()) === process.pid) fs.unlinkSync(LOCK); } catch {} });

function readPlugins() { try { return JSON.parse(fs.readFileSync(PLUGINS, "utf8")); } catch { return null; } }
function findEntry(data) {
  if (!data || !Array.isArray(data.plugins)) return null;
  // 优先本地 claimfix fork，其次任何 raccoon 插件
  const hits = data.plugins.filter(p => p && typeof p.spec === "string" && /opencode-raccoon-auth/i.test(p.spec));
  return hits.find(p => /claimfix|local-plugins/i.test(p.spec)) || hits[0] || null;
}
function updateOptions(mutator) {
  for (let i = 0; i < 5; i++) {
    const data = readPlugins(); const entry = findEntry(data);
    if (!entry) return false;
    if (!entry.options || typeof entry.options !== "object" || Array.isArray(entry.options)) entry.options = {};
    const before = JSON.stringify(entry.options);
    mutator(entry.options, entry);
    if (JSON.stringify(entry.options) === before) return true;
    try {
      const tmp = PLUGINS + ".raccoon-tmp-" + process.pid;
      fs.writeFileSync(tmp, JSON.stringify(data, null, 2));
      fs.renameSync(tmp, PLUGINS);
      return true;
    } catch (e) { try { fs.unlinkSync(PLUGINS + ".raccoon-tmp-" + process.pid); } catch {} }
  }
  return false;
}
function readAccounts() {
  try {
    const d = JSON.parse(fs.readFileSync(AUTH, "utf8"));
    return Object.keys(d).filter(k => k.startsWith("raccoon")).map(k => ({ key: k, label: String((d[k] && d[k].phone) || k) }));
  } catch { return []; }
}
let lastTrigger = 0, running = false;
try { const data = readPlugins(); const e = findEntry(data); const o = (e && e.options) || {}; const trig = Number(o.checkinTrigger || 0); const pending = !!(o.checkinResult && o.checkinResult.pending === true); lastTrigger = pending ? 0 : trig; } catch {}
// 如果插件刚被加载，不重放很久以前的 trigger；但允许当前时刻的新 trigger。
let accountsSig = "";
function syncAccounts() {
  const accs = readAccounts();
  const sig = JSON.stringify(accs);
  if (sig === accountsSig) return;
  accountsSig = sig;
  updateOptions(o => { o.checkinAccounts = accs; });
}
function runOne(key) {
  return new Promise(resolve => {
    let out = "", err = "";
    const p = spawn(process.execPath, [CHILD, key], { env: { ...process.env, RACCOON_CLAIM_NO_WATCHER: "1", RACCOON_CLAIM_WATCHER_CHILD: "1" }, windowsHide: true });
    const timer = setTimeout(() => { try { if (process.platform === "win32") spawn("taskkill", ["/PID", String(p.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" }); else p.kill("SIGKILL"); } catch {} }, 90000);
    p.stdout.on("data", d => { out += String(d); });
    p.stderr.on("data", d => { err += String(d); });
    p.on("close", code => {
      clearTimeout(timer);
      let rec = null;
      for (const line of String(out).trim().split(/\r?\n/).reverse()) { try { const j = JSON.parse(line); if (j && j.key) { rec = j; break; } } catch {} }
      if (!rec) rec = { key, outcome: code === 0 ? "failed" : "failed", credit: 0, message: "checkin worker " + (code === 0 ? "no result" : "exited " + code) + (err ? ": " + err.slice(-160) : "") };
      resolve(rec);
    });
    p.on("error", e => { clearTimeout(timer); resolve({ key, outcome: "failed", credit: 0, message: String(e && e.message || e).slice(0, 200) }); });
  });
}
let lastAuthMtime = 0;
async function tick() {
  try {
    const st = fs.statSync(AUTH); if (st.mtimeMs !== lastAuthMtime) { lastAuthMtime = st.mtimeMs; syncAccounts(); }
  } catch {}
  const data = readPlugins(); const entry = findEntry(data); if (!entry || !entry.options) return;
  const opts = entry.options;
  if (!Array.isArray(opts.checkinAccounts) || JSON.stringify(opts.checkinAccounts) !== accountsSig) { accountsSig = JSON.stringify(opts.checkinAccounts || []); if (!accountsSig) syncAccounts(); }
  const trig = Number(opts.checkinTrigger || 0);
  if (!trig || trig === lastTrigger || running) return;
  lastTrigger = trig;
  const all = readAccounts();
  const valid = new Set(all.map(a => a.key));
  const targets = (Array.isArray(opts.checkinTargets) && opts.checkinTargets.length ? opts.checkinTargets : all.map(a => a.key)).filter(k => valid.has(k));
  if (!targets.length) {
    updateOptions(o => { o.checkinResult = { at: new Date().toISOString(), pending: false, total: 0, finished: 0, ok: 0, results: [] }; });
    return;
  }
  running = true;
  log("trigger", trig, "targets", targets.length);
  const labelOf = (k) => String((all.find(a => a.key === k) || {}).label || k);
  const results = [];
  let idx = 0;
  const concurrency = Math.max(1, Math.min(5, Number(opts.checkinConcurrency || 4)));
  async function worker() {
    while (true) {
      const i = idx++; if (i >= targets.length) return;
      const key = targets[i];
      log("start", key);
      const r = await runOne(key);
      r.key = key; r.label = labelOf(key);
      results.push(r);
      log("done", key, r.outcome, r.credit || 0, r.ms || "");
    }
  }
  try { await Promise.all(Array.from({ length: concurrency }, worker)); } catch (e) { log("err", String(e)); }
  updateOptions(o => { o.checkinResult = { ...(o.checkinResult || {}), at: new Date().toISOString(), pending: false, total: targets.length, finished: results.length, ok: results.filter(r => r.outcome === "claimed" || r.outcome === "done").length, results: results.map(r => ({ key: r.key, label: r.label, outcome: r.outcome || "failed", credit: Number(r.credit || 0), message: r.message || "", ms: r.ms || 0 })) }; });
  log("all done", results.length);
  running = false;
}
log("watcher start", process.pid, DIR);
setInterval(() => { tick().catch(e => log("tick err", String(e))); }, 500);
