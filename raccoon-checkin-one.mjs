// 对单个小浣熊账号执行一次与 magpie 相同的 plugin.auth.checkin（供 watcher 子进程调用）
import { pathToFileURL, fileURLToPath } from "node:url";
import fs from "node:fs";
import path from "node:path";
const key = process.argv[2];
const dir = path.dirname(fileURLToPath(import.meta.url));
const t0 = Date.now();
const m = await import(pathToFileURL(path.join(dir, "index.mjs")).href);
const cfg = path.join(process.env.USERPROFILE || process.env.HOME || "", ".config", "magpie");
const readAuth = () => JSON.parse(fs.readFileSync(path.join(cfg, "plugin-auth.json"), "utf8"))[key];
const auth0 = readAuth();
if (!auth0) { console.log(JSON.stringify({ key, outcome: "missing_auth", credit: 0, message: "账号不存在" })); process.exit(0); }
const getAuth = async () => readAuth();
const plugin = await m.RaccoonAuthPlugin({ client: {}, magpie: { cardActions: true, checkinActionRequired: true, account: () => "", option: () => undefined, options: () => ({}) } });
try {
  const ck = await plugin.auth.checkin(getAuth);
  console.log(JSON.stringify({ key, ms: Date.now() - t0, ...ck }));
} catch (e) {
  console.log(JSON.stringify({ key, ms: Date.now() - t0, outcome: "failed", credit: 0, message: String(e && e.message || e).slice(0, 300) }));
}
