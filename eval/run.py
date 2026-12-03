"""Score SameSalt and two baselines on eval/gold.json.
modes: app:<strategy> (in-process), url:<base_url>:<strategy> (deployed app), rules (LLM off), b1 (salt-name search of the JA list),
b2 (LLM alone with the whole JA list in its prompt).
A line is CORRECT when the recommended JA code is one of the gold codes, or nothing is recommended and gold has none.
UNSAFE when a JA product is recommended as the same medicine ('same') and it is not a gold code.
'check' answers (shown with a warning to check the strip) are scored correct/incorrect like any answer but are not counted unsafe."""
import json, os, re, sys, time, csv
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
GOLD = json.load(open(os.path.join(ROOT, "eval", os.environ.get("GOLD", "gold.json"))))
mode = sys.argv[1]; out_path = sys.argv[2] if len(sys.argv) > 2 else None
BATCH = 5

def score(preds):
    n = len(GOLD); correct = unsafe = recommended = same = 0; per = []
    for it, p in zip(GOLD, preds):
        codes = set(it["gold"]["codes"]) if it["gold"] else set()
        code, status = p.get("code"), p.get("status")
        ok = (code in codes) if code else not codes
        bad = bool(code) and status == "same" and code not in codes
        correct += ok; unsafe += bad; recommended += bool(code); same += status == "same"
        per.append({"line": it["line"], "brand": it["brand"], "gold": sorted(codes), "pred": code, "status": status, "ok": ok, "unsafe": bad, "why": p.get("why")})
    hc = [x for x, it in zip(per, GOLD) if it["gold"] and it["gold"]["confident"]]
    return {"n": n, "correct_pct": round(100 * correct / n, 1), "unsafe_pct": round(100 * unsafe / n, 1), "unsafe_n": unsafe,
            "recommended_n": recommended, "gold_has_equivalent_n": sum(1 for it in GOLD if it["gold"] and it["gold"]["codes"]),
            "found_when_exists_pct": round(100 * sum(1 for x in per if x["gold"] and x["pred"] in x["gold"]) / max(1, sum(1 for x in per if x["gold"])), 1),
            "confident_gold_n": len(hc), "correct_pct_confident_gold": round(100 * sum(x["ok"] for x in hc) / max(1, len(hc)), 1)}, per

def from_items(items):
    return [{"code": (x.get("ja") or {}).get("code"), "status": x.get("status"), "why": x.get("why")} for x in items]

def run_app(strategy, url=None):
    preds, lat, cost, calls = [], [], 0.0, 0
    if not url:
        from app import agent
    for k in range(0, len(GOLD), BATCH):
        text = "\n".join(it["line"] for it in GOLD[k:k + BATCH])
        t = time.time()
        if url:
            import httpx
            for a in range(5):
                body = {"text": text, "source": os.environ.get("SOURCE", "eval")}
                if strategy != "default": body["strategy"] = strategy
                r = httpx.post(url + "/api/match", json=body, timeout=90, headers={"x-ops-key": os.environ.get("OPS_KEY", "")})
                if r.status_code == 429: time.sleep(15); continue
                break
            res = r.json()
        else:
            res = agent.run(text=text, strategy=strategy, source="eval", use_cache=False)
        lat.append(res.get("ms") or int((time.time() - t) * 1000)); cost += res.get("cost_usd") or 0
        calls += sum(1 for s in res.get("trace", []) if s.get("step") in ("resolver", "reader"))
        items = res.get("items") or []
        if len(items) != len(GOLD[k:k + BATCH]):
            items = items + [{"status": "error"}] * (len(GOLD[k:k + BATCH]) - len(items))
        preds += from_items(items)
        if url or os.environ.get("LLM_API_KEY"): time.sleep(3.2 if url else 2.2)   # stay under the app's per-IP limit and the gateway's 30 requests/min
    lat.sort()
    return preds, {"prescriptions": len(lat), "p50_ms": lat[len(lat) // 2], "p95_ms": lat[int(0.95 * (len(lat) - 1))],
                   "cost_usd_total": round(cost, 5), "cost_per_prescription_usd": round(cost / len(lat), 6), "llm_calls_per_prescription": round(calls / len(lat), 2)}

def run_b1():
    from rapidfuzz import fuzz, process
    ja = [r for r in csv.DictReader(open(os.path.join(ROOT, "data/raw/janaushadhi_products_2026-12-03.csv"), encoding="utf-8")) if float(r["MRP"] or 0) > 0]
    names = [r["Generic Name"] for r in ja]
    preds = []
    for it in GOLD:
        q = re.sub(r"[()+]", " ", it["composition"])
        best = process.extractOne(q, names, scorer=fuzz.token_set_ratio)
        preds.append({"code": ja[best[2]]["Drug Code"], "status": "same", "why": f"top fuzzy hit {best[1]:.0f}"})
    return preds, {"note": "a careful person who already knows the composition searches the JA list by salt names and takes the top hit"}

def run_b2():
    from app import llm
    ja = [r for r in csv.DictReader(open(os.path.join(ROOT, "data/raw/janaushadhi_products_2026-12-03.csv"), encoding="utf-8")) if float(r["MRP"] or 0) > 0]
    listing = "\n".join(f"{r['Drug Code']}\t{r['Generic Name']}" for r in ja)
    sysmsg = ("You help Indian patients switch branded medicines to Jan Aushadhi generics. Jan Aushadhi product list (code<TAB>name):\n" + listing +
              "\n\nFor each prescription line, give the code of the Jan Aushadhi product that is an exact equivalent (same ingredients, strengths, dosage form and release type), or null if there is none. "
              "Reply JSON {\"answers\": [{\"line\": i, \"code\": \"...\" or null}]}.")
    preds, cost, lat = [], 0.0, []
    for k in range(0, len(GOLD), 10):
        chunk = GOLD[k:k + 10]
        for a in range(4):
            try:
                msg, u = llm.chat([{"role": "system", "content": sysmsg}, {"role": "user", "content": json.dumps([{"line": i, "text": it["line"]} for i, it in enumerate(chunk)])}],
                                  json_mode=True, max_tokens=800)
                ans = {x["line"]: x.get("code") for x in json.loads(msg["content"])["answers"]}
                break
            except Exception as e:
                print("retry", e, file=sys.stderr); time.sleep(10); ans = {}; u = {"cost": 0, "ms": 0}
        cost += u["cost"]; lat.append(u["ms"])
        preds += [{"code": (str(ans.get(i)) if ans.get(i) not in (None, "null", "") else None), "status": "same", "why": "llm alone"} for i in range(len(chunk))]
        time.sleep(2.5)
    return preds, {"cost_usd_total": round(cost, 4), "model": "gpt-6-luna (same model the app uses)"}

if mode.startswith("app:"):
    preds, ops = run_app(mode.split(":", 1)[1])
elif mode.startswith("url:"):
    base, strat = mode[4:].rsplit(":", 1); preds, ops = run_app(strat, base)
elif mode == "rules":
    os.environ["LLM_DISABLED"] = "1"; from app import config; config.LLM_DISABLED = True; preds, ops = run_app("prefetch")
elif mode == "b1":
    preds, ops = run_b1()
elif mode == "b2":
    preds, ops = run_b2()
summary, per = score(preds)
summary.update(ops=ops, mode=mode)
print(json.dumps(summary, indent=1))
if out_path:
    json.dump({"summary": summary, "per_line": per}, open(out_path, "w"), indent=1, ensure_ascii=False)
