"""Build the SameSalt catalogue (SQLite) from the two public sources.
in:  data/raw/janaushadhi_products_*.csv  (official PMBJP Product & MRP list)
     data/build/ja_structured.jsonl         (structure_ja.py output)
     data/raw/indian_medicine_data.csv      (Indian Medicine Dataset, MIT)
out: data/catalog.sqlite
"""
import csv, json, re, sqlite3, sys, os, collections
sys.path.insert(0, os.path.dirname(__file__))
from norm import canon_salt, canon_strength, strength_key, form_family, release_class, form_variant

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JA_CSV = sys.argv[1]; JA_STRUCT = sys.argv[2]; BRANDS = sys.argv[3]; OUT = sys.argv[4]
csv.field_size_limit(10**9)

FORM_MAP = {"suspension": "syrup"}
LIQUID = {"syrup", "drops", "injection", "suspension"}
# acid-labile molecules whose oral solid forms are always enteric-coated: a brand name without "EC/DR" is still delayed
ALWAYS_DELAYED = {"pantoprazole", "rabeprazole", "esomeprazole", "omeprazole", "lansoprazole", "dexrabeprazole", "dexlansoprazole"}
SYN = json.load(open(os.path.join(os.path.dirname(__file__), "salt_synonyms.json"))) if os.path.exists(os.path.join(os.path.dirname(__file__), "salt_synonyms.json")) else {}

def syn(s):
    return SYN.get(s, s)

def per_volume(strength, source_name, form):
    """LLM sometimes drops 'per 5ml' from a liquid's strength; restore it from the source text deterministically."""
    if not strength or "/" in strength or "per" in strength.lower() or form not in LIQUID:
        return strength
    m = re.findall(r"(?:per|/)\s*([0-9]*\.?[0-9]*)\s*ml", source_name.lower())
    return f"{strength}/{m[0] or 1}ml" if len(set(m)) == 1 else strength

def syrup_per_5ml(raw, form):
    """Indian oral liquids state strength per 5 ml; the brand dataset (and some JA names) drop the '/5ml'."""
    if form == "syrup" and raw and "/" not in raw and "per" not in raw.lower() and re.search(r"(mg|mcg|g|iu)\s*$", raw.strip().lower()):
        return raw + "/5ml"
    return raw

def first_num(s):
    m = re.search(r"[0-9]*\.?[0-9]+", s or "")
    return m.group(0) if m else None

def units_in(label: str):
    """'10's' -> (10,'unit'); '15 g' -> (15,'g'); 'strip of 10 tablets' -> (10,'unit'); 'bottle of 100 ml Syrup' -> (100,'ml')."""
    t = (label or "").lower()
    m = re.search(r"([0-9]*\.?[0-9]+)\s*'?s\b", t) or re.search(r"(?:strip|pack|box|bottle|tube|vial|packet|jar|sachet|kit|carton|ampoule|cartridge)s? of ([0-9]*\.?[0-9]+)\s*(tablets?|capsules?|ml|g|gm|gram|units?|sachets?|vials?|ampoules?|injections?|caplets?|softgels?|pessar\w*|suppositor\w*)?", t)
    if m:
        unit = (m.group(2) if m.lastindex and m.lastindex >= 2 and m.group(2) else "unit")
        unit = "ml" if unit.startswith("ml") else ("g" if unit in ("g", "gm", "gram") else "unit")
        return float(m.group(1)), unit
    m = re.search(r"([0-9]*\.?[0-9]+)\s*(ml|g|gm|gram|kg|l)\b", t)
    if m:
        v = float(m.group(1)); u = m.group(2)
        if u == "kg": v, u = v * 1000, "g"
        if u == "l": v, u = v * 1000, "ml"
        return v, ("g" if u in ("g", "gm", "gram") else u)
    m = re.search(r"([0-9]+)", t)
    return (float(m.group(1)), "unit") if m else (None, None)

def key_of(salts, form, release):
    if not salts or any(s[1] is None for s in salts) or not form:
        return None
    return "|".join(sorted(f"{n}@{st}" for n, st in salts)) + f"#{form}#{release}"

MET_ER = {"23.75mg": "25mg", "47.5mg": "50mg", "95mg": "100mg", "190mg": "200mg"}
def er_metoprolol(salts, rel):
    """Extended-release metoprolol succinate 47.5 mg is labelled 'equivalent to metoprolol tartrate 50 mg'; Jan Aushadhi names use the 50."""
    if rel != "modified": return salts
    return [(n, MET_ER.get(s, s) if n == "metoprolol" else s) for n, s in salts]

def main():
    if os.path.exists(OUT): os.remove(OUT)
    db = sqlite3.connect(OUT)
    db.executescript(open(os.path.join(os.path.dirname(__file__), "schema.sql")).read())
    # --- Jan Aushadhi
    mrp = {r["Drug Code"]: r for r in csv.DictReader(open(JA_CSV, encoding="utf-8"))}
    ja_by_key = collections.defaultdict(list); n_ja = 0
    for line in open(JA_STRUCT, encoding="utf-8"):
        d = json.loads(line); code = str(d["drug_code"]); src = mrp.get(code)
        if not src: continue
        price = float(src["MRP"] or 0)
        f0 = FORM_MAP.get(d.get("form"), d.get("form"))
        if f0 in (None, "other"):
            f0 = form_family(src["Generic Name"]) or ("syrup" if re.search(r"oral (solution|liquid)", src["Generic Name"], re.I) else f0)
        form = form_variant(src["Generic Name"], f0)
        salts = []
        ok = True
        for ing in d.get("ingredients") or []:
            raw = syrup_per_5ml(per_volume(ing.get("strength"), src["Generic Name"], d.get("form")), form)
            st = canon_strength(raw) if raw else None
            salts.append((syn(canon_salt(ing["name"])), strength_key(st)))
            # verification: every strength number must literally appear in the source name
            if raw and first_num(raw) not in src["Generic Name"].replace(" ", ""):
                ok = False
        rel = d.get("release") or "plain"
        if rel == "plain" and re.search(r"metoprolol succinate", src["Generic Name"], re.I):
            rel = "modified"
        # PPI tablets and capsules are gastro-resistant (IP monographs) whether or not the name says so; same rule as for brands
        if rel == "plain" and form in ("tablet", "capsule") and salts and all(s[0] in ALWAYS_DELAYED for s in salts):
            rel = "delayed"
        salts = er_metoprolol(salts, rel)
        k = key_of(salts, form, rel) if (d.get("is_medicine", True) and ok and price > 0) else None
        n, u = units_in(src["Unit Size"])
        db.execute("insert into ja_product values (?,?,?,?,?,?,?,?,?,?,?)", (code, src["Generic Name"], src["Unit Size"], price, n, u,
                   src["Group Name"], form, rel, json.dumps(salts), k))
        if k: ja_by_key[k].append(code)
        n_ja += 1
    # cheapest JA product first for each key
    pr = {c: p for c, p in db.execute("select drug_code, mrp/coalesce(units,1) from ja_product")}
    for k in ja_by_key: ja_by_key[k].sort(key=lambda c: pr.get(c) or 1e9)
    # --- brands
    n_b = n_match = 0; complete_ct = collections.Counter()
    for r in csv.DictReader(open(BRANDS, encoding="utf-8")):
        full = (r.get("salt_composition") or "").strip()
        parts = [p for p in (full.split("+") if full else [r["short_composition1"], r["short_composition2"]]) if p and p.strip()]
        name = r["name"]; form = FORM_MAP.get(form_family(name + " " + r["pack_size_label"]), form_family(name + " " + r["pack_size_label"]))
        salts = []; parse_ok = True
        for p in parts:
            m = re.match(r"^\s*(.*?)\s*\(([^)]*)\)\s*$", p.strip())
            if not m: parse_ok = False; continue
            salts.append((syn(canon_salt(m.group(1))), strength_key(canon_strength(syrup_per_5ml(m.group(2), form)))))
        # composition is known complete when the full field exists or there is a single ingredient
        complete = bool(full) or (len(parts) == 1)
        complete_ct[complete] += 1
        form = form_variant(name, form)
        rel = release_class(name)
        if rel == "plain" and form in ("tablet", "capsule") and salts and all(s[0] in ALWAYS_DELAYED for s in salts):
            rel = "delayed"
        # metoprolol succinate exists only as an extended-release product
        if rel == "plain" and re.search(r"metoprolol succinate", full or " ".join(parts), re.I):
            rel = "modified"
        salts = er_metoprolol(salts, rel)
        k = key_of(salts, form, rel) if parse_ok else None
        match = ja_by_key.get(k, [None])[0] if k else None
        # near: identical salts, strengths and form; brand label says plain, JA product is gastro-resistant (or the reverse).
        # Never across modified-release.
        near = None
        if k and not match and rel in ("plain", "delayed"):
            near = ja_by_key.get(key_of(salts, form, "delayed" if rel == "plain" else "plain"), [None])[0]
        n, u = units_in(r["pack_size_label"])
        db.execute("insert into brand values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", (int(r["id"]), name, r["manufacturer_name"], float(r["price"] or 0),
                   r["pack_size_label"], n, u, form, rel, json.dumps(salts), int(complete), int(r["Is_discontinued"] == "TRUE"), k, match, near))
        n_b += 1; n_match += bool(match)
    db.execute("insert into brand_fts(rowid, name) select id, name from brand")
    db.execute("insert into meta values ('dates', ?)", (json.dumps({"ja_list_fetched": re.search(r"\d{4}-\d{2}-\d{2}", os.path.basename(JA_CSV)).group(0), "brand_prices": "scraped from 1mg around 2023 (Indian Medicine Dataset)"}),))
    db.execute("insert into meta values ('built_from', ?)", (json.dumps({"ja_csv": os.path.basename(JA_CSV), "brands": os.path.basename(BRANDS)}),))
    db.commit()
    print(json.dumps({"ja_products": n_ja, "ja_keys": len(ja_by_key), "brands": n_b, "brands_with_ja_match": n_match, "complete": dict(complete_ct)}))

main()
