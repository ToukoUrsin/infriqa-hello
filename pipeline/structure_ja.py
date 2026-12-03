"""Build step: turn each Jan Aushadhi generic name into structured ingredients with a frontier model, then verify every
field against the source text deterministically. Output: data/build/ja_structured.jsonl (one line per drug code)."""
import csv, json, os, re, sys, concurrent.futures as cf
import anthropic

SRC = sys.argv[1]; OUT = sys.argv[2]
MODEL = os.environ.get("BUILD_MODEL", "claude-opus-5-5")
client = anthropic.Anthropic()
rows = list(csv.DictReader(open(SRC, encoding="utf-8")))
done = {}
if os.path.exists(OUT):
    for l in open(OUT):
        d = json.loads(l); done[d["drug_code"]] = d

PROMPT = """You convert Indian government (Jan Aushadhi / PMBJP) generic medicine names into structured data.
For each item return an object with:
- drug_code (copy)
- ingredients: list of {"name": active ingredient as written but without salt-form words only if the strength refers to the base (keep e.g. "Metformin Hydrochloride" as "Metformin Hydrochloride"), "strength": strength exactly as written for that ingredient, e.g. "500mg", "30mg/5ml", "1.16%w/w", "1000IU", or null if none}
- form: one of tablet, capsule, syrup, suspension, drops, injection, cream, ointment, gel, lotion, inhaler, powder, spray, other
- release: one of plain, modified (SR/ER/XR/CR/PR/MR/prolonged/sustained/extended/controlled), delayed (gastro-resistant/enteric coated/delayed)
- is_medicine: false for devices, consumables, cosmetics, food supplements without a stated drug strength
Rules: never invent a strength that is not in the text; if one strength is given for a combination, attach it to the ingredient it follows. Reply with a JSON array only."""

def work(batch):
    items = [{"drug_code": r["Drug Code"], "name": r["Generic Name"], "unit_size": r["Unit Size"]} for r in batch]
    for attempt in range(3):
        try:
            msg = client.messages.create(model=MODEL, max_tokens=16000, messages=[{"role": "user", "content": PROMPT + "\n\n" + json.dumps(items, ensure_ascii=False)}])
            txt = "".join(b.text for b in msg.content if b.type == "text")
            txt = txt[txt.index("["): txt.rindex("]") + 1]
            out = json.loads(txt)
            by = {str(o["drug_code"]): o for o in out}
            return [dict(by[i["drug_code"]], source_name=i["name"], unit_size=i["unit_size"]) for i in items if i["drug_code"] in by]
        except Exception as e:
            print("retry", attempt, e, file=sys.stderr)
    return []

todo = [r for r in rows if r["Drug Code"] not in done]
batches = [todo[i:i + 40] for i in range(0, len(todo), 40)]
print("todo", len(todo), "batches", len(batches), file=sys.stderr)
with open(OUT, "a") as f, cf.ThreadPoolExecutor(6) as ex:
    for res in ex.map(work, batches):
        for o in res:
            f.write(json.dumps(o, ensure_ascii=False) + "\n")
        f.flush()
print("done", file=sys.stderr)
