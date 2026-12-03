"""Eval set: 300 brands sampled (seed 7) from non-discontinued oral tablets/capsules/syrups whose composition shares a word with
at least one Jan Aushadhi product; each becomes one typed prescription line with realistic noise (synthetic, labelled as such).
Gold candidates are picked lexically from the raw JA names (independent of the app's normaliser)."""
import csv, json, random, re, sys
csv.field_size_limit(10**9)
BR, JA, OUT = sys.argv[1:4]; SEED = int(sys.argv[4]) if len(sys.argv) > 4 else 7; SKIP = sys.argv[5] if len(sys.argv) > 5 else None
ja = [r for r in csv.DictReader(open(JA, encoding="utf-8")) if float(r["MRP"] or 0) > 0]
def stems(s):
    return {w[:6] for w in re.findall(r"[a-z]{5,}", s.lower()) if w not in {"tablets", "tablet", "capsules", "capsule", "hydrochloride", "sodium",
            "potassium", "calcium", "release", "prolonged", "sustained", "extended", "resistant", "gastro", "coated", "enteric", "syrup", "suspension", "injection", "magnesium"}}
ja_st = [(stems(r["Generic Name"]), r) for r in ja]
from rapidfuzz import fuzz
def words(s):
    return {w for w in re.findall(r"[a-z]{5,}", s.lower())}
ja_w = [(words(r["Generic Name"]), r) for r in ja]
def related(comp_words, jw):
    return any(fuzz.ratio(a, b) >= 85 for a in comp_words for b in jw)
rows = [r for r in csv.DictReader(open(BR, encoding="utf-8")) if r["Is_discontinued"] != "TRUE" and re.search(r"\b(tablet|capsule|syrup|suspension)\b", r["name"].lower())]
rnd = random.Random(SEED); rnd.shuffle(rows)
if SKIP:  # held-out test set: no brand that is in the dev set
    used = {x["brand_id"] for x in json.load(open(SKIP))}; rows = [r for r in rows if int(r["id"]) not in used]
DOSES = ["1-0-1", "1-0-0", "0-0-1", "OD", "BD", "1-1-1", "TDS", "HS", "", ""]
def noisy(name, rng):
    base = re.sub(r"\s+(tablet|capsule|syrup|oral suspension|suspension)\b.*$", lambda m: (" " + m.group(1).split()[0] + m.group(0)[len(m.group(1)) + 1:]) if rng.random() < 0.3 else m.group(0)[len(m.group(1)) + 1:], name, flags=re.I).strip()
    v = rng.random()
    if v < 0.2: base = base.lower()
    elif v < 0.35: base = base.upper()
    if rng.random() < 0.3: base = re.sub(r"[-\s](?=\d)", "", base, count=1)          # 'Telma 40' -> 'Telma40'
    if rng.random() < 0.15 and len(base) > 6:                                          # one-letter typo inside the first word
        w = base.split()[0]
        if len(w) > 4:
            i = rng.randrange(1, len(w) - 1); w2 = w[:i] + w[i + 1] + w[i] + w[i + 2:]
            base = w2 + base[len(w):]
    low = name.lower()
    pre = rng.choice(["", "Syp. "]) if ("syrup" in low or "suspension" in low) else rng.choice(["", "Cap. ", "C. ", "Rx "]) if "capsule" in low else rng.choice(["", "", "Tab. ", "T. ", "Rx "])
    d = rng.choice(DOSES); dur = rng.choice(["", "", " x 30 days", " x 1 month", " for 5 days"])
    return (pre + base + (" " + d if d else "") + dur).strip()
out = []
for r in rows:
    comp = r["salt_composition"] or " + ".join(x for x in (r["short_composition1"], r["short_composition2"]) if x.strip())
    s = stems(comp)
    cw = {w for w in words(comp) if w[:6] in s}
    cands = [j for (st, j), (jw, _) in zip(ja_st, ja_w) if (st & s) or related(cw, jw)]
    if not cands: continue
    out.append({"brand_id": int(r["id"]), "brand": r["name"], "composition": comp, "composition_complete": bool(r["salt_composition"]),
                "pack": r["pack_size_label"], "line": noisy(r["name"], rnd),
                "ja_candidates": [{"code": j["Drug Code"], "name": j["Generic Name"]} for j in cands][:150]})
    if len(out) >= 300: break
json.dump(out, open(OUT, "w"), indent=1, ensure_ascii=False)
print(len(out), sum(len(o["ja_candidates"]) for o in out) / len(out))
for o in out[:12]: print(o["line"], "|", o["brand"], "|", o["composition"])
