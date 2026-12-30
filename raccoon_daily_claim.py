#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Small Raccoon daily credits auto-claim helper for magpie.

Ported from Agent2API Providers wasm-raccoon v0.1.5+ (daily_point_claim flow):
  bills -> setting_info -> daily-claim/prepare -> Aliyun V2 captcha
  (SceneId 1pkmy0x3, prefix hk1r5l) -> daily-claim -> bills reconciliation.
It drives xiaohuanxiong.com's own 领取积分 button in a local Chromium
(Playwright), so the vendor page itself calls prepare, runs its official
Aliyun V2 widget (SceneId 1pkmy0x3, prefix hk1r5l) and submits daily-claim.
When the first traceless pass returns 1000201 the official widget shows its
slide-to-right slider; this helper drags it with a human-like trajectory
(and refreshes/retries on 验证失败). Using the real page widget matters: on a
stricter second account a self-injected copy of the same SDK was rejected by
Aliyun risk control every time, while the official UI flow passed at once.

Input (stdin JSON, optional): {"token": "...", "org": "...", "accountId": "..."}
Without stdin JSON the token is read from magpie's plugin-auth.json (raccoon).
Output: one JSON line on stdout. Exit code 0 whenever a JSON result is printed.
"""
import json, os, sys, time, math, random, urllib.request, urllib.error, urllib.parse, datetime

SITE = "https://www.xiaohuanxiong.com"
CLIENT_VERSION = "v1.2.9"
CAPTCHA_SCENE_ID = "1pkmy0x3"
CAPTCHA_PREFIX = "hk1r5l"
CAPTCHA_SDK = "https://o.alicdn.com/captcha-frontend/aliyunCaptcha/AliyunCaptcha.js"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
HOME = os.path.expanduser("~")
MAGPIE_DIR = os.path.join(os.environ.get("USERPROFILE", HOME), ".config", "magpie")
LOG_FILE = os.path.join(MAGPIE_DIR, "raccoon-claim.log")
FORCE_BROWSER = "--force-browser" in sys.argv


def beijing_today():
    return datetime.datetime.now(datetime.timezone.utc).astimezone(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d")


def log(msg, **kw):
    try:
        rec = {"at": datetime.datetime.now(datetime.timezone.utc).astimezone().isoformat(timespec="seconds"), "msg": msg}
        rec.update(kw)
        os.makedirs(MAGPIE_DIR, exist_ok=True)
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def load_input():
    token = org = account_id = ""
    try:
        if not sys.stdin.isatty():
            raw = sys.stdin.read()
            if raw.strip():
                obj = json.loads(raw)
                token = str(obj.get("token") or "")
                org = str(obj.get("org") or "")
                account_id = str(obj.get("accountId") or "")
    except Exception:
        pass
    if not token:
        try:
            with open(os.path.join(MAGPIE_DIR, "plugin-auth.json"), "r", encoding="utf-8") as f:
                auth = (json.load(f) or {}).get("raccoon") or {}
            token = str(auth.get("access") or auth.get("token") or "")
            account_id = account_id or str(auth.get("accountId") or "")
        except Exception:
            pass
    return token.strip(), org.strip(), account_id.strip()


def api(method, path, token, org, body=None, timeout=25):
    headers = {
        "Accept": "application/json",
        "X-Raccoon-Language": "zh",
        "X-Client-Name": "raccoon-work",
        "X-Client-Platform": "desktop-windows",
        "X-Client-Version": CLIENT_VERSION,
        "Authorization": "Bearer " + token,
        "User-Agent": UA,
    }
    if org and org != "personal":
        headers["X-Org-Code"] = org
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(SITE + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", "replace")
            try:
                return r.status, json.loads(raw)
            except Exception:
                return r.status, {"_raw": raw[:300]}
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8", "replace")
        try:
            return e.code, json.loads(raw)
        except Exception:
            return e.code, {"_raw": raw[:300]}


def bill_day(item):
    raw = item.get("grant_at") or item.get("created_at") or ""
    if not isinstance(raw, str) or len(raw) < 10:
        return ""
    try:
        s = raw.replace("Z", "+00:00")
        dt = datetime.datetime.fromisoformat(s)
        if dt.tzinfo is not None:
            dt = dt.astimezone(datetime.timezone(datetime.timedelta(hours=8)))
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return raw[:10]


class AuthError(Exception):
    pass


def grant_points(token, org, today):
    """Sum today's daily_grant bills from /points/v2/bills (all pages, up to 5)."""
    total = 0
    cursor = ""
    seen = set()
    for _ in range(5):
        path = "/api/web/points/v2/bills?paging.limit=100&type=all" + (("&cursor=" + urllib.parse.quote(cursor)) if cursor else "")
        status, resp = api("GET", path, token, org, timeout=25)
        if status == 401:
            raise AuthError("登录态已失效（HTTP 401）")
        if status != 200 or not isinstance(resp, dict) or resp.get("code") not in (0, None):
            raise RuntimeError("bills HTTP %s code=%s" % (status, (resp or {}).get("code")))
        data = resp.get("data") or {}
        items = data.get("items")
        if not isinstance(items, list):
            raise RuntimeError("bills missing items")
        past = False
        for it in items:
            d = bill_day(it)
            if d and d < today:
                past = True
            kind = it.get("biz_type")
            name = it.get("event_name") or ""
            pts = it.get("points")
            is_grant = kind == "daily_grant" or (kind is None and name == "每日积分发放")
            if is_grant and d == today:
                try:
                    p = int(pts or 0)
                except Exception:
                    p = 0
                if p > 0:
                    total += p
        if past or not items:
            break
        nxt = data.get("next_cursor") or data.get("cursor") or (data.get("paging") or {}).get("next_cursor") or (data.get("paging") or {}).get("cursor") or ""
        has_more = data.get("has_more")
        if has_more is None:
            has_more = (data.get("paging") or {}).get("has_more")
        if has_more is None:
            has_more = bool(nxt)
        if not has_more or not nxt or nxt in seen:
            break
        seen.add(nxt)
        cursor = nxt
    return total


JS_SETUP = r"""
async ({token, claimToken, org}) => {
  window.__claimState = { submissions: [], dragging: false, done: false, error: null, phase: "init" };
  const st = window.__claimState;
  if (!window.initAliyunCaptcha) {
    window.AliyunCaptchaConfig = { region: "cn", prefix: "hk1r5l" };
    await new Promise((resolve, reject) => {
      const s = document.createElement("script");
      s.src = "https://o.alicdn.com/captcha-frontend/aliyunCaptcha/AliyunCaptcha.js";
      s.onload = resolve;
      s.onerror = () => reject(new Error("AliyunCaptcha.js load error"));
      document.head.appendChild(s);
    });
  }
  const wait = ms => new Promise(r => setTimeout(r, ms));
  for (let i = 0; i < 60 && typeof window.initAliyunCaptcha !== "function"; i++) await wait(200);
  if (typeof window.initAliyunCaptcha !== "function") throw new Error("AliyunCaptcha SDK unavailable");
  document.querySelectorAll("#captcha-element,#captcha-trigger").forEach(e => e.remove());
  const el = document.createElement("div"); el.id = "captcha-element"; document.body.appendChild(el);
  const btn = document.createElement("button"); btn.id = "captcha-trigger"; btn.textContent = "trigger";
  btn.style = "position:fixed;left:10px;top:10px;z-index:2147483647;width:80px;height:40px";
  document.body.appendChild(btn);
  const headers = {
    "Content-Type": "application/json",
    "Authorization": "Bearer " + token,
    "X-Client-Name": "raccoon-work", "X-Client-Platform": "desktop-windows",
    "X-Client-Version": "v1.2.9", "X-Raccoon-Language": "zh"
  };
  if (org && org !== "personal") headers["X-Org-Code"] = org;
  const submit = async (param) => {
    const rec = { t: Date.now(), paramLen: param.length };
    try {
      const res = await fetch("/api/web/points/v2/daily-claim", {
        method: "POST", headers, body: JSON.stringify({ claim_token: claimToken, captcha_param: param })
      });
      let j = {};
      try { j = await res.json(); } catch (e) {}
      rec.http = res.status; rec.code = j.code; rec.biz = j.biz_code; rec.message = j.message;
      if (j.data && typeof j.data === "object") rec.data = { status: j.data.status, granted_points: j.data.granted_points, available_points: j.data.available_points };
      st.last = j;
      st.submissions.push(rec);
      const code = Number(j.code);
      if (code === 0) { st.done = true; return { captchaResult: true, bizResult: true }; }
      if (code === 1000204) { rec.already = true; st.done = true; return { captchaResult: true, bizResult: true }; }
      if (code === 1000205) { st.done = true; return { captchaResult: true, bizResult: false }; }
      if (code === 1000201) { return { captchaResult: false, bizResult: false }; }
      if (code === 1000206) { return { captchaResult: true, bizResult: false }; }
      st.done = true; return { captchaResult: true, bizResult: false };
    } catch (e) {
      rec.error = String(e).slice(0, 200); st.submissions.push(rec); st.error = rec.error;
      return { captchaResult: false, bizResult: false };
    }
  };
  window.__claimSubmit = submit;
  try {
    const ret = window.initAliyunCaptcha({
      SceneId: "1pkmy0x3", prefix: "hk1r5l", mode: "popup", element: "#captcha-element", button: "#captcha-trigger",
      language: "cn", slideStyle: { width: 320, height: 40 },
      getInstance: () => { st.phase = "ready"; },
      captchaVerifyCallback: (param) => submit(param),
      onBizResultCallback: () => {},
      onError: (e) => { st.error = "sdk:" + JSON.stringify(e).slice(0, 200); },
      onClose: (e) => { st.closed = true; }
    });
    if (ret && ret.catch) ret.catch(e => { st.error = "init:" + String(e).slice(0, 200); });
  } catch (e) { st.error = "throw:" + String(e).slice(0, 200); }
  return { ok: !st.error };
}
"""


def drag_slider(page, rect):
    """Drag the Aliyun slide-to-the-right-edge slider like a hand would.

    The handle must travel the exact full track distance (wrapper width minus
    handle width); a few pixels short makes the SDK silently reject the slide.
    Trajectory: moderate speed, ease-in-out, small vertical wobble, a short
    hold at the right edge before release.
    """
    sx = rect["sx"] + rect["sw"] * random.uniform(0.50, 0.58)
    sy = rect["sy"] + rect["sh"] * random.uniform(0.50, 0.58)
    total = (rect["wx"] + rect["ww"] - rect["sw"]) - rect["sx"]
    page.mouse.move(sx, sy)
    time.sleep(random.uniform(0.14, 0.25))
    page.mouse.down()
    time.sleep(random.uniform(0.07, 0.12))
    steps = random.randint(52, 68)
    dur = random.uniform(0.90, 1.25)
    for i in range(1, steps + 1):
        u = i / steps
        e = 0.5 - 0.5 * math.cos(math.pi * u)
        x = sx + total * e + random.uniform(-0.8, 0.8)
        y = sy + math.sin(u * math.pi * 3) * 1.1 + random.uniform(-0.7, 0.7)
        page.mouse.move(x, y)
        time.sleep(dur / steps * random.uniform(0.55, 1.55))
    for _ in range(random.randint(2, 4)):
        page.mouse.move(sx + total + random.uniform(-0.3, 0.3), sy + random.uniform(-0.3, 0.3))
        time.sleep(random.uniform(0.02, 0.05))
    time.sleep(random.uniform(0.15, 0.28))
    page.mouse.up()


def _slider_rect(page):
    return page.evaluate("() => { const s = document.getElementById('aliyunCaptcha-sliding-slider'); const w = document.getElementById('aliyunCaptcha-sliding-wrapper'); if (!s || !w) return null; const a = s.getBoundingClientRect(), b = w.getBoundingClientRect(); if (a.width <= 0 || b.width <= 0) return null; return {sx:a.x, sy:a.y, sw:a.width, sh:a.height, wx:b.x, wy:b.y, ww:b.width, wh:b.height}; }")


def _popup_text(page):
    try:
        return page.evaluate("(document.getElementById('aliyunCaptcha-window-popup')||{}).innerText||''")
    except Exception:
        return ""


def run_browser_claim(token, org):
    """Use xiaohuanxiong.com's own 领取积分 button and official Aliyun widget.

    The vendor page calls daily-claim/prepare itself, runs the official captcha
    (traceless pass -> slide-to-right-edge), submits daily-claim with the
    captcha_param it receives, and only needs the slider dragged. Driving the
    page's real button/widget also passed the Aliyun risk check on a stricter
    second account where a self-injected copy of the SDK kept being rejected.
    """
    from playwright.sync_api import sync_playwright
    result = {"browser": True, "mode": "official-ui", "drags": 0, "claim_responses": []}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--lang=zh-CN"])
        try:
            ctx = browser.new_context(locale="zh-CN", viewport={"width": 1366, "height": 900}, user_agent=UA)
            ctx.add_cookies([{"name": "raccoon_token", "value": token, "domain": ".xiaohuanxiong.com", "path": "/", "secure": True, "sameSite": "Lax"}])
            page = ctx.new_page()

            def on_response(r):
                if "daily-claim" not in r.url:
                    return
                try:
                    j = r.json()
                except Exception:
                    return
                kind = "prepare" if r.url.split("?")[0].rstrip("/").endswith("/prepare") else "claim"
                d = j.get("data") if isinstance(j.get("data"), dict) else None
                rec = {"kind": kind, "http": r.status, "code": j.get("code"), "biz": j.get("biz_code"), "message": j.get("message")}
                if d is not None:
                    rec["data"] = {"status": d.get("status"), "granted_points": d.get("granted_points"), "available_points": d.get("available_points"), "points": d.get("points")}
                result["claim_responses"].append(rec)

            page.on("response", on_response)
            page.goto(SITE + "/work", wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(2300)
            # the site sometimes shows a 常用功能已整合到能力面板 notice
            try:
                page.get_by_text("我知道了", exact=True).click(timeout=1200)
            except Exception:
                pass
            btn = page.get_by_text("领取积分", exact=True)
            found = False
            for _ in range(20):
                if btn.count() > 0:
                    found = True
                    break
                page.wait_for_timeout(300)
            if not found:
                result["error"] = "official page has no claim button"
                return result
            btn.first.click(timeout=5000, force=True)
            deadline = time.time() + 24
            refresh_used = 0
            last_drag_at = 0.0
            while time.time() < deadline:
                page.wait_for_timeout(350)
                claims = [c for c in result["claim_responses"] if c["kind"] == "claim"]
                if any(c["code"] in (0, 1000204, 1000205) for c in claims):
                    break
                rect = _slider_rect(page)
                if rect and time.time() - last_drag_at > 2.5 and result["drags"] <= 2 + refresh_used:
                    page.wait_for_timeout(650)
                    rect = _slider_rect(page) or rect
                    drag_slider(page, rect)
                    result["drags"] += 1
                    last_drag_at = time.time()
                    for _ in range(10):
                        page.wait_for_timeout(500)
                        claims = [c for c in result["claim_responses"] if c["kind"] == "claim"]
                        if any(c["code"] in (0, 1000204, 1000205) for c in claims):
                            break
                        if "验证失败" in _popup_text(page):
                            break
                    claims = [c for c in result["claim_responses"] if c["kind"] == "claim"]
                    if any(c["code"] in (0, 1000204, 1000205) for c in claims):
                        break
                    if "验证失败" in _popup_text(page) and refresh_used < 1:
                        try:
                            page.click("#aliyunCaptcha-sliding-refresh", timeout=2000)
                            refresh_used += 1
                            page.wait_for_timeout(600)
                        except Exception:
                            pass
                    continue
                if not rect:
                    claims = [c for c in result["claim_responses"] if c["kind"] == "claim"]
                    if claims and claims[-1]["code"] not in (1000201, 1000206):
                        break
            claims = [c for c in result["claim_responses"] if c["kind"] == "claim"]
            if claims:
                last = claims[-1]
                result["last"] = {"code": last["code"], "biz": last["biz"], "message": last["message"], "data": last.get("data")}
            result["claims"] = [{"code": c["code"], "biz": c["biz"]} for c in claims]
            result["phase"] = "done"
            return result
        finally:
            try:
                browser.close()
            except Exception:
                pass


def ensure_work_agreement(token, org):
    """Accept the RaccoonWork additional terms when a new account has not yet. NEW in 2026-12 accounts."""
    try:
        st, j = api("GET", "/api/iam/v1/products/work/access", token, org, timeout=20)
        data = (j.get("data") or {}) if isinstance(j, dict) else {}
        if st == 200 and isinstance(j, dict) and j.get("code") == "OK" and data.get("allowed") is True:
            return True
        needs = st == 403 or (isinstance(j, dict) and j.get("code") == "AGREEMENT_REQUIRED") or data.get("allowed") is False
        if needs:
            st2, j2 = api("POST", "/api/iam/v1/products/work/agreements/confirm", token, org, {}, timeout=20)
            ok = st2 == 200 and isinstance(j2, dict) and j2.get("code") == "OK"
            log("work-agreement-confirm", http=st2, ok=ok)
            return ok
    except Exception as e:
        log("work-agreement-error", error=str(e)[:160])
    return False


def run_direct_claim(token, org):
    """Agent2API-style direct flow: API prepare -> injected official Aliyun V2 widget -> API daily-claim."""
    status, prep = api("POST", "/api/web/points/v2/daily-claim/prepare", token, org, {}, timeout=25)
    if status == 401:
        raise AuthError("登录态已失效（HTTP 401）")
    pdata = prep.get("data") if isinstance(prep, dict) else None
    if status != 200 or (isinstance(prep, dict) and prep.get("code") not in (0, None)) or not isinstance(pdata, dict) or not pdata.get("claim_token"):
        raise RuntimeError("prepare failed: HTTP %s code=%s message=%s" % (status, (prep or {}).get("code"), (prep or {}).get("message")))
    claim_token = str(pdata["claim_token"])
    expected = int(pdata.get("points") or 300)
    from playwright.sync_api import sync_playwright
    result = {"browser": True, "mode": "direct-api", "drags": 0, "params": 0, "claims": [], "expected": expected}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-blink-features=AutomationControlled", "--lang=zh-CN"])
        try:
            ctx = browser.new_context(locale="zh-CN", viewport={"width": 1366, "height": 900}, user_agent=UA)
            page = ctx.new_page()
            page.goto(SITE + "/", wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(1200)
            setup = page.evaluate(JS_SETUP, {"token": token, "claimToken": claim_token, "org": org})
            if not setup or not setup.get("ok"):
                result["error"] = "captcha widget setup failed"
                return result
            for _ in range(40):
                page.wait_for_timeout(250)
                if page.evaluate("window.__claimState.phase === 'ready'"): break
            page.wait_for_timeout(300)
            page.click("#captcha-trigger", timeout=5000)
            deadline = time.time() + 32
            last_drag_for = -1
            while time.time() < deadline:
                page.wait_for_timeout(400)
                st = page.evaluate("() => { const s = window.__claimState || {}; return { subs: s.submissions || [], done: !!s.done, error: s.error || null, closed: !!s.closed }; }")
                subs = st.get("subs") or []
                result["params"] = len(subs)
                if subs:
                    last = subs[-1]; result["last"] = last
                    code = last.get("code")
                    if code == 0 or code == 1000204 or code == 1000205 or st.get("done") or st.get("closed"):
                        break
                rect = _slider_rect(page)
                if rect and len(subs) != last_drag_for:
                    page.wait_for_timeout(650)
                    rect = _slider_rect(page) or rect
                    drag_slider(page, rect)
                    result["drags"] += 1; last_drag_for = len(subs)
                    page.wait_for_timeout(700)
                    continue
                if not rect and subs:
                    last = subs[-1]
                    if last.get("code") not in (1000201, 1000206): break
            st = page.evaluate("window.__claimState || {}")
            result["claims"] = [{"code": x.get("code"), "biz": x.get("biz")} for x in (st.get("submissions") or [])]
            if not result.get("last") and result["claims"]: result["last"] = (st.get("submissions") or [])[-1]
            if st.get("error") and not result.get("last"): result["error"] = st.get("error")
            return result
        finally:
            try: browser.close()
            except Exception: pass

def main():
    started = time.time()
    token, org, account_id = load_input()
    today = beijing_today()
    if not token:
        print(json.dumps({"ok": False, "outcome": "failed", "message": "no raccoon token in magpie plugin-auth.json"}, ensure_ascii=True))
        return
    try:
        ensure_work_agreement(token, org)
        before = 0
        try:
            before = grant_points(token, org, today)
        except AuthError:
            raise
        except Exception as e:
            log("bills-unavailable-before", error=str(e)[:120])
        if before > 0 and not FORCE_BROWSER:
            res = {"ok": True, "outcome": "done", "already": True, "credit": before, "bill_points": before,
                   "message": "今日积分 +%d（账单已入账）" % before}
            log("done-before", credit=before)
            print(json.dumps(res, ensure_ascii=True)); return
        path = "/api/web/office/v3/setting_info" if not org or org == "personal" else "/api/web/org/user/office/v1/setting_info"
        status, info = api("GET", path, token, org, timeout=25)
        if status == 401:
            raise AuthError("登录态已失效（HTTP 401）")
        if status != 200 or not isinstance(info, dict) or info.get("code") not in (0, None):
            raise RuntimeError("setting_info HTTP %s code=%s" % (status, (info or {}).get("code")))
        data = info.get("data") or {}
        dpc = data.get("daily_point_claim") or {}
        claim_status = dpc.get("status") if dpc.get("enabled") is True else ""
        if not FORCE_BROWSER:
            if not dpc.get("enabled"):
                try: after = grant_points(token, org, today)
                except Exception: after = 0
                res = {"ok": True, "outcome": "claimed" if after else "inactive", "credit": after, "bill_points": after,
                       "message": ("今日积分 +%d" % after) if after else "今日未见积分入账，尚未确认领取"}
                log("legacy-path", outcome=res["outcome"], credit=after)
                print(json.dumps(res, ensure_ascii=True)); return
            if claim_status == "claimed":
                try: after = grant_points(token, org, today)
                except Exception: after = 0
                res = {"ok": True, "outcome": "done", "already": True, "credit": after or int(dpc.get("points") or 0),
                       "bill_points": after, "message": "今日每日积分已领取" + (("（今日积分 +%d）" % after) if after else "")}
                log("done-setting", credit=res["credit"])
                print(json.dumps(res, ensure_ascii=True)); return
            if claim_status != "claimable":
                res = {"ok": True, "outcome": "inactive", "credit": 0, "message": "今日当前不可领取每日积分（状态：%s）" % (claim_status or "空")}
                log("inactive", status=claim_status)
                print(json.dumps(res, ensure_ascii=True)); return
        expected = int(dpc.get("points") or 300)
        br = run_direct_claim(token, org)
        last = br.get("last") or {}
        code = last.get("code")
        bcode = last.get("biz")
        after = 0
        for i in range(4):
            try:
                after = grant_points(token, org, today)
            except Exception:
                after = 0
            if after > 0 or code not in (0, 1000204, 1000205):
                break
            time.sleep(1.2)
        res = {"ok": True, "browser": {"mode": br.get("mode"), "drags": br.get("drags"), "claims": br.get("claims"), "error": br.get("error")}, "code": code, "biz": bcode, "bill_points": after, "before": before}
        if code == 0:
            dd = last.get("data") or {}
            credit = int(dd.get("granted_points") or after or expected)
            res.update({"outcome": "claimed", "credit": credit, "message": "今日积分 +%d" % credit})
        elif code == 1000204 or last.get("already"):
            res.update({"outcome": "done", "already": True, "credit": after or expected, "message": "今日每日积分已领取" + (("（今日积分 +%d）" % after) if after else "")})
        elif code == 1000205:
            res.update({"outcome": "done" if after else "inactive", "credit": after, "message": "每日积分领取处理中，请稍后核对" + (("（今日积分 +%d）" % after) if after else "")})
        elif after > 0:
            res.update({"outcome": "claimed", "credit": after, "message": "今日积分 +%d" % after})
        elif code == 1000201:
            res.update({"outcome": "captcha", "credit": 0, "message": "阿里云滑块验证未通过，请稍后重试或手动领取"})
        else:
            res.update({"outcome": "failed", "credit": 0, "message": "每日积分领取失败：%s %s" % (bcode or "", (last.get("message") or last.get("error") or ""))})
        res["elapsed_ms"] = int((time.time() - started) * 1000)
        log("result", outcome=res["outcome"], code=code, biz=bcode, credit=res.get("credit"), ms=res["elapsed_ms"])
        print(json.dumps(res, ensure_ascii=True))
    except AuthError as e:
        log("auth-error", error=str(e))
        print(json.dumps({"ok": False, "outcome": "failed", "auth": True, "message": str(e)}, ensure_ascii=True))
    except Exception as e:
        log("error", error=repr(e)[:300])
        print(json.dumps({"ok": False, "outcome": "failed", "message": "小浣熊自动领取异常：%s" % str(e)[:250]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
