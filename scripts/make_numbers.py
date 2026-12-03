"""Write numbers.json from the eval result files and the built catalogue. Every number in the README, /ops and the video comes from here.
Run: python3 scripts/make_numbers.py   (after eval/run.py has written eval/results/*.json and data/catalog.sqlite exists)"""
import json, os, sqlite3, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
R = lambda f: json.load(open(os.path.join(ROOT, "eval", "results", f)))["summary"]

def row(label, f, version=None):
    s = R(f); o = s.get("ops") or {}
    return {"method": label, "file": "eval/results/" + f, "version": version, "n": s["n"], "correct_pct": s["correct_pct"], "unsafe_pct": s["unsafe_pct"],
            "unsafe_n": s["unsafe_n"], "found_when_exists_pct": s["found_when_exists_pct"], "cost_per_prescription_usd": o.get("cost_per_prescription_usd", round(o["cost_usd_total"] / (s["n"] / 5), 6) if o.get("cost_usd_total") is not None else None),
            "p50_ms": o.get("p50_ms"), "p95_ms": o.get("p95_ms"), "llm_calls_per_prescription": o.get("llm_calls_per_prescription")}

test = [row("B1: fuzzy salt-name search of the JA list", "test_b1.json"),
        row("B2: LLM alone, whole JA list in the prompt (gpt-6-luna)", "test_b2.json"),
        row("SameSalt v2, rules only (LLM off, in-process, no network)", "test_rules.json", "v2"),
        row("SameSalt v3, rules only (LLM off, in-process, no network)", "test_rules_v3.json", "v3"),
        row("SameSalt v3.1, rules only (LLM off, in-process, no network)", "test_rules_v3_1.json", "v3.1"),
        row("SameSalt v3.2, rules only (LLM off, in-process, no network)", "test_rules_v3_2.json", "v3.2"),
        row("v1 on Fly.io: tool loop", "test_live_v1.json", "v1"),
        row("v2 on Fly.io: prefetch", "test_live_v2.json", "v2"),
        row("Drill, v2 on Fly.io: LLM switched off", "test_drill_llm_off.json", "v2"),
        row("v2 on Infriqa: prefetch", "test_live_v2_infriqa.json", "v2"),
        row("v3 on Infriqa: tool loop", "test_live_v3_loop_infriqa.json", "v3"),
        row("v3 on Infriqa: prefetch", "test_live_v3_infriqa.json", "v3"),
        row("Drill, v3 on Infriqa: LLM switched off", "test_drill_infriqa.json", "v3"),
        row("v3.1 on Infriqa: prefetch (current, primary host)", "test_live_v3_1_infriqa.json", "v3.1")]
dev = [row("B1", "b1.json"), row("B2", "b2.json"), row("Rules only", "rules.json"),
       row("v1 live: tool loop", "live_v1_loop.json", "v1"), row("v2 live: prefetch", "live_v2_prefetch.json", "v2")]
g = {r["file"].split("/")[-1]: r for r in test}
v1, v2, off = g["test_live_v1.json"], g["test_live_v2.json"], g["test_drill_llm_off.json"]
v3, v3l, off3, r2, r3 = g["test_live_v3_infriqa.json"], g["test_live_v3_loop_infriqa.json"], g["test_drill_infriqa.json"], g["test_rules.json"], g["test_rules_v3.json"]
v31, r31, r32 = g["test_live_v3_1_infriqa.json"], g["test_rules_v3_1.json"], g["test_rules_v3_2.json"]
pct = lambda a, b: round(100 * (b - a) / a, 1)

db = sqlite3.connect(os.path.join(ROOT, "data", "catalog.sqlite"))
q = lambda s: db.execute(s).fetchone()[0]
cat = {"ja_products": q("select count(*) from ja_product"), "ja_products_with_key": q("select count(*) from ja_product where match_key is not null and match_key!=''"),
       "ja_distinct_keys": q("select count(distinct match_key) from ja_product where match_key is not null and match_key!=''"),
       "brands": q("select count(*) from brand"), "brands_same_ja": q("select count(*) from brand where ja_code is not null"),
       "brands_check_only": q("select count(*) from brand where ja_code is null and near_code is not null"),
       "brands_composition_complete": q("select count(*) from brand where composition_complete=1")}

from app import agent, config
config.LLM_DISABLED = True
flag_text = open(os.path.join(ROOT, "app", "static", "index.html")).read().split('<textarea')[1].split('>', 1)[1].split('</textarea>')[0]
import html
res = agent.run(text=html.unescape(flag_text), strategy="prefetch", source="eval", use_cache=False)
flag = {"lines": [{"line": i.get("line"), "status": i["status"], "ja_code": (i.get("ja") or {}).get("code")} for i in res["items"]], "total": res["total"]}

out = {"description": "Held-out test set: 300 synthetic, noisy typed prescription lines (60 prescriptions of 5 lines), brands disjoint from the dev set. Gold labels: Claude Opus 5.5 given the full Jan Aushadhi list, blind to every method. correct = recommended JA code is a gold code, or nothing recommended and gold has none. unsafe = shown as SAME with a wrong code. found = SAME/CHECK with a gold code when gold has one. Latency and cost measured against the deployed app, including network from Helsinki: Infriqa Managed (Azure Container Apps, eastus) is the primary host; rows marked Fly.io ran on the backup host (Fly.io, sin).",
       "rows": test, "dev_rows": dev,
       "v1_to_v2": {"p50_ms": [v1["p50_ms"], v2["p50_ms"], pct(v1["p50_ms"], v2["p50_ms"])], "p95_ms": [v1["p95_ms"], v2["p95_ms"], pct(v1["p95_ms"], v2["p95_ms"])],
                    "cost_per_prescription_usd": [v1["cost_per_prescription_usd"], v2["cost_per_prescription_usd"], pct(v1["cost_per_prescription_usd"], v2["cost_per_prescription_usd"])],
                    "llm_calls_per_prescription": [v1["llm_calls_per_prescription"], v2["llm_calls_per_prescription"]], "correct_pct": [v1["correct_pct"], v2["correct_pct"]]},
       "drill_llm_off": {"correct_pct": off["correct_pct"], "unsafe_pct": off["unsafe_pct"], "p50_ms": off["p50_ms"], "cost_per_prescription_usd": 0.0},
       "current": {k: v31[k] for k in ("correct_pct", "unsafe_pct", "unsafe_n", "n", "found_when_exists_pct", "p50_ms", "p95_ms", "cost_per_prescription_usd", "llm_calls_per_prescription")},
       "loop_vs_prefetch_infriqa": {"p50_ms": [v3l["p50_ms"], v3["p50_ms"], pct(v3l["p50_ms"], v3["p50_ms"])], "p95_ms": [v3l["p95_ms"], v3["p95_ms"], pct(v3l["p95_ms"], v3["p95_ms"])],
                    "cost_per_prescription_usd": [v3l["cost_per_prescription_usd"], v3["cost_per_prescription_usd"], pct(v3l["cost_per_prescription_usd"], v3["cost_per_prescription_usd"])],
                    "llm_calls_per_prescription": [v3l["llm_calls_per_prescription"], v3["llm_calls_per_prescription"]], "correct_pct": [v3l["correct_pct"], v3["correct_pct"]]},
       "drill_infriqa": {"correct_pct": off3["correct_pct"], "unsafe_pct": off3["unsafe_pct"], "p50_ms": off3["p50_ms"], "p95_ms": off3["p95_ms"], "cost_per_prescription_usd": 0.0},
       "rules_v2_to_v3": {"correct_pct": [r2["correct_pct"], r3["correct_pct"]], "unsafe_pct": [r2["unsafe_pct"], r3["unsafe_pct"]], "found_when_exists_pct": [r2["found_when_exists_pct"], r3["found_when_exists_pct"]]},
       "catalog": cat, "flagship": flag}
json.dump(out, open(os.path.join(ROOT, "numbers.json"), "w"), indent=1)

d = R("live_v1_loop.json")  # dev-set replay right after the v1 deploy
log = [
 {"when": "2026-12-03 (before v1)", "what": "Diagnosis from eval failures: the resolver picked look-alike brands with an extra ingredient (a brand vs the same brand + 'Spas' or + 'M'). Search results now carry a fit score (word coverage, extra variant words, form) and the rules resolver refuses a pick with extra words.", "effect": "Unsafe (shown as SAME with a wrong product) on the held-out set, v2: %s%% (%d of %d lines)." % (v2["unsafe_pct"], v2["unsafe_n"], v2["n"])},
 {"when": "2026-12-03 (before v1)", "what": "Diagnosis: the LLM gateway returned 429 under replay load and those lines fell back to rules. Added one paced retry on 429 and a 30 req/min-aware replay.", "effect": "LLM calls per prescription in replay: %s (v1), %s (v2)." % (v1["llm_calls_per_prescription"], v2["llm_calls_per_prescription"])},
 {"when": "2026-12-03 v1", "what": "Deployed v1: resolver agent runs a pure tool loop (model decides every search).", "effect": "Held-out replay: %s%% correct, p50 %d ms, p95 %d ms, $%s per prescription, %s LLM calls per prescription." % (v1["correct_pct"], v1["p50_ms"], v1["p95_ms"], v1["cost_per_prescription_usd"], v1["llm_calls_per_prescription"])},
 {"when": "2026-12-03 v2", "what": "Cost/latency fix: the first search_brand call for every line now runs before the model call and its results go into the first prompt (prefetch), so most prescriptions need one model round instead of two.", "effect": "Held-out replay: p50 %d -> %d ms (%s%%), cost $%s -> $%s per prescription (%s%%), accuracy %s%% -> %s%%." % (v1["p50_ms"], v2["p50_ms"], out["v1_to_v2"]["p50_ms"][2], v1["cost_per_prescription_usd"], v2["cost_per_prescription_usd"], out["v1_to_v2"]["cost_per_prescription_usd"][2], v1["correct_pct"], v2["correct_pct"])},
 {"when": "2026-12-03 07:04-07:09 UTC", "what": "Chaos drill: LLM switched off in production (LLM_DISABLED=1), held-out set replayed, switch restored, canary re-run.", "effect": "Degraded mode stayed safe: %s%% correct, unsafe %s%%, p50 %d ms, $0. After restore the canary matched all three codes." % (off["correct_pct"], off["unsafe_pct"], off["p50_ms"])},
 {"when": "2026-12-03 07:33", "what": "Second deployment of the same v2 image on Infriqa Managed (Azure Container Apps, eastus), with Infriqa's managed Postgres as the telemetry store. Held-out test replayed against it.", "effect": "Correct %s%%, unsafe %s%%, p50 %d ms, $%s per prescription, against %s%% / %s%% / %d ms on Fly.io." % (g["test_live_v2_infriqa.json"]["correct_pct"], g["test_live_v2_infriqa.json"]["unsafe_pct"], g["test_live_v2_infriqa.json"]["p50_ms"], g["test_live_v2_infriqa.json"]["cost_per_prescription_usd"], v2["correct_pct"], v2["unsafe_pct"], v2["p50_ms"])},
 {"when": "2026-12-03 v3", "what": "Fixes from a fresh-tester pass: a guard (Checker) turns SAME into CHECK when the typed first word is not the brand's, when the brand has words the line lacks, or when the release type (SR, ER, CR...) differs from what was typed; strengths are read from the composition when the brand name has no number; generic-name lines (a salt and strength, no brand) map straight to the JA product; course length (x 5 days) and SOS lines are priced for the course, not a 30-day month; the rate limit keys on the edge IP, not X-Forwarded-For.", "effect": "Rules-only on the held-out set: correct %s%% -> %s%%, found %s%% -> %s%%, unsafe %s%% -> %s%%. The fixed cases are rare in the synthetic set; each has a unit test (tests/test_core.py)." % (r2["correct_pct"], r3["correct_pct"], r2["found_when_exists_pct"], r3["found_when_exists_pct"], r2["unsafe_pct"], r3["unsafe_pct"])},
 {"when": "2026-12-03 v3 on Infriqa", "what": "Re-measured the v1 -> v2 optimisation on the primary host: same v3 image on Infriqa, resolver strategy switched between the tool loop and prefetch, held-out set replayed for each.", "effect": "Prefetch vs loop: p50 %d -> %d ms (%s%%), cost $%s -> $%s per prescription (%s%%), %s -> %s model calls per prescription, correct %s%% -> %s%%." % (v3l["p50_ms"], v3["p50_ms"], out["loop_vs_prefetch_infriqa"]["p50_ms"][2], v3l["cost_per_prescription_usd"], v3["cost_per_prescription_usd"], out["loop_vs_prefetch_infriqa"]["cost_per_prescription_usd"][2], v3l["llm_calls_per_prescription"], v3["llm_calls_per_prescription"], v3l["correct_pct"], v3["correct_pct"])},
 {"when": "2026-12-03 10:27-10:49 UTC", "what": "Chaos drill on Infriqa: redeployed with LLM_DISABLED=1 through Infriqa's deploy API, replayed the held-out set, redeployed. Finding: Infriqa keeps environment variables from earlier deploys, so the restore deploy left the model off. Fixed by scripts/release.sh, which now sets LLM_DISABLED=0 on every deploy, and by the canary, which now fails when the answer came from the fallback path.", "effect": "Degraded mode stayed safe: %s%% correct, unsafe %s%%, p50 %d ms, $0. Release v3 at 10:49 UTC: canary PASS on both hosts, model path back on (ops/releases.jsonl)." % (off3["correct_pct"], off3["unsafe_pct"], off3["p50_ms"])},
 {"when": "2026-12-03 v3.1 (11:43 UTC)", "what": "Fixes from an outside review: PPI tablets are gastro-resistant on the Jan Aushadhi side too (Nexpro 40 was CHECK with a backwards note); metoprolol succinate ER 47.5 mg is matched as the 50 mg it is labelled equivalent to (Met XL 50); the dose parser reads 'Stamlo 5 - 1-0-0' as one a day (was six), 'AC' and 'half tab'; a misspelt salt name ('Metfromin') goes to the generic path as CHECK; narrow-therapeutic-index medicines (warfarin, levothyroxine, phenytoin...) are CHECK; the error objective no longer counts unreadable photos; replay, drill and canary tags need a key, so web traffic cannot be relabelled; the objectives use this version's web traffic only. The app reported its version as v3 during the replay below (the image default was not bumped; fixed in the next release).", "effect": "Held-out replay on Infriqa: %s%% correct, %s%% unsafe, found %s%%, p50 %d ms, $%s per prescription. Rules only: %s%% correct, %s%% unsafe." % (v31["correct_pct"], v31["unsafe_pct"], v31["found_when_exists_pct"], v31["p50_ms"], v31["cost_per_prescription_usd"], r31["correct_pct"], r31["unsafe_pct"])},
 {"when": "2026-12-03 v3.2", "what": "Fixes from a second outside review: 'Tab ... AC/PC/HS' lines lost the brand (the timing note was searched as part of the name); a brand typed with no strength is CHECK when the brand comes in other strengths ('Amlong' alone); a typed generic warfarin, levothyroxine or other narrow-therapeutic-index name is CHECK, not SAME; 'GP2' typed without a space no longer triggers a 'you did not type' note; half a tablet a day is labelled ½ a day (was 'once a week'); photo lines are labelled 'read:'; an over-long request gets a plain message instead of echoing the input.", "effect": "Rules only on the held-out set: %s%% correct, %s%% unsafe (unchanged); the fixed cases are not in the synthetic set and have unit tests." % (r32["correct_pct"], r32["unsafe_pct"])},
]
json.dump(log, open(os.path.join(ROOT, "app", "static", "changelog.json"), "w"), indent=1)
print(json.dumps({k: out[k] for k in ("v1_to_v2", "drill_llm_off", "catalog", "flagship")}, indent=1))
