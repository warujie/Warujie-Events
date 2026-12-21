import json, os, sys, time, urllib.request, urllib.error
def call(name, url, headers, body=None):
    try:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body else "GET")
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
            extra = ""
            try:
                j = json.loads(data)
                extra = f" items={len(j) if isinstance(j, list) else len(j.get('data', []))}"
            except Exception: pass
            return f"{name}: OK {r.status}{extra}"
    except urllib.error.HTTPError as e:
        return f"{name}: FAIL {e.code} {e.read()[:200].decode('utf-8','replace')}"
    except Exception as e:
        return f"{name}: ERROR {type(e).__name__}"
out = [time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime())]
ua = {"User-Agent": "warujie.jp key check"}
a = os.environ.get("ANTHROPIC_API_KEY", "").strip()
out.append("ANTHROPIC_API_KEY: not set" if not a else call("ANTHROPIC_API_KEY", "https://api.anthropic.com/v1/models?limit=1", dict(ua, **{"x-api-key": a, "anthropic-version": "2023-06-01"})))
if "check_topdeck" in sys.argv:
    t = os.environ.get("TOPDECK_API_KEY", "").strip()
    now = int(time.time())
    body = json.dumps({"game": "Magic: The Gathering", "format": "Modern", "start": now - 7*86400, "end": now, "columns": ["name"]}).encode()
    out.append("TOPDECK_API_KEY: not set" if not t else call("TOPDECK_API_KEY", "https://topdeck.gg/api/v2/tournaments", dict(ua, **{"Authorization": t, "Content-Type": "application/json"}), body))
open("keycheck.log", "w").write("\n".join(out) + "\n")
print("\n".join(out))
# re-run 2026-12-21T12:36:24Z
