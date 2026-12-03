"""Independent gold labels: a frontier model (Claude Opus 5.5, via the build-time pool) decides, for each eval brand, which Jan
Aushadhi products are exact equivalents. It sees the raw brand record and the raw JA names only (never the app's output)."""
import json, sys, os, concurrent.futures as cf, anthropic
SET, OUT = sys.argv[1], sys.argv[2]
items = json.load(open(SET))
client = anthropic.Anthropic()
P = """You are a careful Indian community pharmacist. For each branded medicine below, list the Jan Aushadhi (PMBJP) products from the full product list that are an EXACT generic equivalent a pharmacist could dispense instead without a new prescription:
- the same active ingredients, all of them and no others (salt forms such as hydrochloride/sodium do not matter; ignore whether 'IP' is written)
- the same strength of each ingredient per tablet/capsule, or the same concentration per ml for liquids
- the same dosage form (tablet vs capsule vs dispersible/mouth-dissolving tablet vs syrup/suspension are different)
- the same release type: conventional vs modified-release (SR/ER/XR/CR/PR/MR/OD) vs gastro-resistant/enteric-coated/DR are different
The brand composition comes from a scraped database; if 'composition_complete' is false it lists at most two ingredients and may omit others. Use your own knowledge of the brand when you are confident (real composition, whether it is enteric-coated, sustained-release, dispersible); otherwise trust the record and the name.
Look through the WHOLE list (names vary: Cetrizine/Cetirizine, Cholecalciferol/Vitamin D3, Amoxycillin/Amoxicillin, Paracetamol/Acetaminophen).
Return a JSON array: [{"i": <index>, "codes": [<all exact-equivalent drug codes, possibly empty>], "confident": true|false, "note": "<under 15 words>"}] only.

Jan Aushadhi product list (code<TAB>name):
%s

Medicines:
%s"""
import csv
JA_LIST = "\n".join(f"{r['Drug Code']}\t{r['Generic Name']}" for r in csv.DictReader(open(sys.argv[3], encoding="utf-8")) if float(r["MRP"] or 0) > 0)
def work(chunk):
    payload = [{"i": i, "brand": it["brand"], "composition": it["composition"], "composition_complete": it["composition_complete"],
                "pack": it["pack"]} for i, it in chunk]
    for a in range(3):
        try:
            m = client.messages.create(model="claude-opus-5-5", max_tokens=8000, messages=[{"role": "user", "content": P % (JA_LIST, json.dumps(payload, ensure_ascii=False))}])
            t = "".join(b.text for b in m.content if b.type == "text"); t = t[t.index("["): t.rindex("]") + 1]
            return json.loads(t)
        except Exception as e:
            print("retry", a, e, file=sys.stderr)
    return []
idx = list(enumerate(items)); chunks = [idx[k:k + 10] for k in range(0, len(idx), 10)]
gold = {}
with cf.ThreadPoolExecutor(6) as ex:
    for res in ex.map(work, chunks):
        for g in res: gold[g["i"]] = g
for i, it in enumerate(items):
    g = gold.get(i)
    it["gold"] = None if g is None else {"codes": [str(c) for c in g.get("codes") or []], "confident": bool(g.get("confident")), "note": g.get("note")}
json.dump(items, open(OUT, "w"), indent=1, ensure_ascii=False)
print("labelled", sum(1 for it in items if it["gold"]), "of", len(items), "with_equivalent", sum(1 for it in items if it["gold"] and it["gold"]["codes"]))
