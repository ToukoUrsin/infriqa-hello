import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import agent
RX = "Glycomet GP 2  1-0-1 x 30 days\nTelma 40  1-0-0\nRosuvas 10  0-0-1\nEcosprin 75  0-1-0\nPan 40 OD before breakfast"
for strat in sys.argv[1:] or ["prefetch"]:
    r = agent.run(text=RX, strategy=strat, source="eval", use_cache=False)
    print(strat, r["mode"], r["ms"], "ms", r["cost_usd"], "usd", json.dumps(r["total"]))
    for it in r["items"]:
        print("  ", it["status"], "|", it["line"], "->", (it.get("brand") or {}).get("name"), "->", (it.get("ja") or {}).get("name"), it.get("monthly_saving_inr"), "|", it["why"])
    print("  trace", json.dumps(r["trace"])[:600])
