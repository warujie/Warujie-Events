"""Counts events per shop, per month, and Machida's, in a published events.json and a fresh one."""
import json, sys, collections, datetime
def load(p):
    try: d = json.load(open(p))
    except Exception as e: print(p, "unreadable", e); return []
    return d.get("events", d) if isinstance(d, dict) else d
for p in sys.argv[1:]:
    ev = load(p)
    print(f"===== {p}: {len(ev)} events")
    if isinstance(json.load(open(p)), dict): print("keys:", list(json.load(open(p)).keys())[:10], "built:", json.load(open(p)).get("built") or json.load(open(p)).get("updated"))
    if ev: print("sample:", json.dumps(ev[0], ensure_ascii=False)[:400])
    months = collections.Counter((e.get("d") or e.get("date") or "")[:7] for e in ev)
    print("by month:", sorted(months.items()))
    shops = collections.defaultdict(collections.Counter)
    for e in ev: shops[e.get("shop","?")][(e.get("d") or e.get("date") or "")[:7]] += 1
    for s, c in sorted(shops.items()): print(f"  {s}: {sorted(c.items())}")
    m = [e for e in ev if "町田" in json.dumps(e, ensure_ascii=False)]
    print(f"町田: {len(m)}")
    for e in m[:60]:
        d = e.get("d") or e.get("date"); wd = datetime.date.fromisoformat(d).strftime("%a") if d else ""
        print("  ", d, wd, e.get("t"), e.get("shop"), e.get("store"), e.get("city"), (e.get("name") or e.get("n") or "")[:40])
