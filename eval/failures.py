import json,sys
d=json.load(open(sys.argv[1]))
g={x["line"]:x for x in json.load(open("eval/gold.json"))}
for p in d["per_line"]:
    if not p["ok"]:
        it=g[p["line"]]
        print(("UNSAFE " if p["unsafe"] else "miss   ")+p["line"]+" | "+p["brand"]+" | "+it["composition"][:70]+" | gold="+",".join(p["gold"])+" pred="+str(p["pred"])+"/"+str(p["status"])+" | "+str(p["why"])[:60]+" | "+str((it["gold"] or {}).get("note")))
