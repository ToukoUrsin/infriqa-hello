"""Read-only access to the baked SQLite catalogue."""
import json, re, sqlite3, threading
from .config import CATALOG

_local = threading.local()

def db():
    c = getattr(_local, "db", None)
    if c is None:
        c = sqlite3.connect(f"file:{CATALOG}?mode=ro&immutable=1", uri=True, check_same_thread=False)
        c.row_factory = sqlite3.Row
        _local.db = c
    return c

STOP = {"tab", "tabs", "cap", "caps", "syp", "syr", "inj", "mg", "mcg", "iu", "ml", "gm", "the", "of", "and", "rx"}
# release markers: ignorable as 'extra words' (a brand that only exists as SR may be written without it) but scored, and
# checked again after resolution (agent.guard) so a plain line never silently becomes a modified-release product
REL = {"sr", "er", "xr", "pr", "cr", "mr", "xl", "cd"}
FORM_WORDS = {"tablet": "tablet", "tablets": "tablet", "capsule": "capsule", "capsules": "capsule", "softgel": "capsule", "syrup": "syrup",
              "suspension": "syrup", "injection": "injection", "drops": "drops", "drop": "drops", "cream": "cream", "gel": "gel",
              "ointment": "ointment", "lotion": "lotion", "inhaler": "inhaler", "spray": "spray"}
IGNORABLE_EXTRAS = set(FORM_WORDS) | REL | {"oral", "dry", "strip", "kid", "kids", "paediatric", "pediatric", "ip", "mg", "mcg", "iu", "ml", "solution", "for", "w", "v"}
UNIT = re.compile(r"^(\d+(?:\.\d+)?)(mg|mcg|g|gm|iu|ml|%)$")

def toks_of(s: str):
    s = s.lower().replace("‐", "-")
    # split letters glued to numbers: 'telma40' -> 'telma 40', 'f160mg' -> 'f 160mg' (but keep 'd3', 'g1', 'b12')
    s = re.sub(r"\b([a-z]{3,}|[a-z]+(?=\d+(?:\.\d+)?(?:mg|mcg|gm|g|iu|ml)\b))(\d)", r"\1 \2", s)
    out = []
    for t in re.findall(r"[a-z0-9]+(?:\.[0-9]+)?%?", s):
        m = UNIT.match(t)
        out.append(m.group(1) if m else t)
    return out

_first = None
def first_words():
    global _first
    if _first is None:
        _first = sorted({toks_of(r[0])[0] for r in db().execute("select name from brand where discontinued = 0") if toks_of(r[0])})
    return _first

def _fts(tt):
    tt = [t for t in tt if t not in STOP]
    if not tt: return []
    expr = " AND ".join('"' + t.replace('"', "") + '"*' for t in tt)
    return db().execute("select b.* from brand_fts join brand b on b.id = brand_fts.rowid where brand_fts match ? limit 400", (expr,)).fetchall()

def search_brand(q: str, limit: int = 8, with_fit: bool = False):
    """Brand search over 253,973 Indian brand names: FTS5 prefix match, typo-tolerant first word, ranked by how well the
    name covers the typed words (variant letters such as M, D, GP, LC, Plus and strengths must agree)."""
    from rapidfuzz import fuzz, process
    qt, form_hint = query_tokens(q)
    if not qt:
        return []
    words = [t for t in qt if not re.match(r"^\d", t)]
    rows = {r["id"]: r for r in _fts(qt)}
    if words and (len(rows) < 3 or len(words) < len(qt)):
        # also the name words alone: many names leave out the base strength ('Amlong Tablet' = amlodipine 5 mg)
        rows.update({r["id"]: r for r in _fts(words)})
    fixes = []
    if words and len(words[0]) >= 3:
        fixes = [w for w, s, _ in process.extract(words[0], first_words(), scorer=fuzz.ratio, limit=5, score_cutoff=66) if w != words[0]]
        for w in fixes:
            rows.update({r["id"]: r for r in _fts([w] + qt[1:])} or {r["id"]: r for r in _fts([w] + words[1:])})
    scored = []
    for r in rows.values():
        f = _fit(qt, form_hint, r)
        if f: scored.append((f["score"], -len(r["name"]), r, f))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    seen, out = set(), []
    for s, _, r, f in scored:
        key = (r["name"].lower(), r["pack_label"])
        if key in seen: continue
        seen.add(key)
        b = brief(r)
        if with_fit:
            b["fit"] = f
        out.append(b)
        if len(out) >= limit: break
    return out

def query_tokens(q: str):
    qt = [t for t in toks_of(q) if t not in STOP]
    form_hint = next((FORM_WORDS[t] for t in qt if t in FORM_WORDS), None)
    return [t for t in qt if t not in FORM_WORDS], form_hint

def comp_numbers(salts_json):
    """Strength numbers of a brand's salts ('5mg' -> '5'): many brand names leave out their base strength
    ('Amlong Tablet' is amlodipine 5 mg), so a typed '5' may match the composition instead of the name."""
    out = set()
    for _, s in json.loads(salts_json):
        m = re.match(r"\s*(\d+(?:\.\d+)?)", s or "")
        if m: out.add(m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1))
    return out

def _fit(qt, form_hint, r):
    from rapidfuzz import fuzz
    nt = toks_of(r["name"])
    if not nt or not qt: return None
    cn = comp_numbers(r["salts"])
    name_nums = {n for n in nt if re.match(r"^\d", n)}
    def has(t):
        if t in nt or (len(t) >= 4 and any(n.startswith(t) for n in nt)): return True
        return bool(re.match(r"^\d", t)) and not name_nums and t in cn     # strength only in the composition
    cov = sum(1 for t in qt if has(t)) / len(qt)
    first_sim = fuzz.ratio(qt[0], nt[0]) / 100
    if first_sim < 1 and cov < 1:
        # typo in the first word: score it by the corrected word
        cov = (sum(1 for t in qt[1:] if has(t)) + first_sim) / len(qt)
    extras = [n for n in nt[1:] if n not in qt and n not in IGNORABLE_EXTRAS]
    rel_extra = [n for n in nt if n in REL and n not in qt]
    form_ok = form_hint is None or r["form"] == form_hint or (form_hint == "tablet" and (r["form"] or "").startswith("tablet"))
    score = 2 * cov + 0.6 * first_sim - 0.25 * len(extras) - 0.05 * len(rel_extra) - (0 if form_ok else 1.5) - 2 * r["discontinued"]
    return {"coverage": round(cov, 2), "first_word_similarity": round(first_sim, 2), "extra_words": extras, "release_words_not_typed": rel_extra,
            "form_ok": form_ok, "score": round(score, 3)}

def fit_of(q: str, r):
    qt, form_hint = query_tokens(q)
    return _fit(qt, form_hint, r)

def other_strength(r):
    """True when a current brand with the same first name word has the same salts at a different strength ('Amlong' 5 mg vs 'Amlong 10')."""
    nt = toks_of(r["name"]); mine = json.loads(r["salts"])
    if not nt: return False
    names = sorted(n for n, _ in mine)
    for s in db().execute("select salts from brand where name like ? and discontinued = 0 and id != ? limit 300", (nt[0] + "%", r["id"])):
        o = json.loads(s["salts"])
        if sorted(n for n, _ in o) == names and sorted(o) != sorted(mine):
            return True
    return False

def plain_sibling(r):
    """Another current brand with the same first name word and the same salts and strengths, as a plain tablet/capsule."""
    nt = toks_of(r["name"])
    if not nt: return None
    for s in db().execute("select * from brand where name like ? and discontinued = 0 and release = 'plain' and id != ? limit 200", (nt[0] + "%", r["id"])):
        st = toks_of(s["name"])
        extra = [t for t in st if t not in nt and t not in IGNORABLE_EXTRAS and t not in FORM_WORDS]   # 'Gemer V2' is not a plain 'Gemer 2'
        if st and st[0] == nt[0] and not extra and json.loads(s["salts"]) == json.loads(r["salts"]) and s["form"] == r["form"]:
            return s
    return None

# ---- generic names typed by the doctor ('Atorvastatin 10', 'Paracetamol 500')
SYNONYMS = {"paracetamol": "acetaminophen", "pcm": "acetaminophen", "amoxycillin": "amoxicillin", "frusemide": "furosemide",
            "salbutamol": "albuterol", "glibenclamide": "glyburide"}
_salts = None
def salt_names():
    global _salts
    if _salts is None:
        _salts = {n for r in db().execute("select salts from ja_product where mrp > 0") for n, _ in json.loads(r[0])}
    return _salts

def ja_generic(q: str):
    """If the line is a generic name with strengths (e.g. 'Atorvastatin 10', 'Telmisartan 40 + Amlodipine 5'), return the one
    Jan Aushadhi product with exactly those salts and strengths (plain tablet unless the line says otherwise), else None."""
    tt = [SYNONYMS.get(t, t) for t in toks_of(q) if t not in STOP and t not in {"and", "with"}]
    names = salt_names()
    if not tt or tt[0] not in names and " ".join(tt[:2]) not in names: return None
    form = next((FORM_WORDS[t] for t in tt if t in FORM_WORDS), "tablet")
    want_rel = "modified" if any(t in REL for t in tt) else "plain"
    salts, i = [], 0
    while i < len(tt):
        two = " ".join(tt[i:i + 2])
        if two in names: salts.append([two, None]); i += 2; continue
        if tt[i] in names: salts.append([tt[i], None]); i += 1; continue
        if re.match(r"^\d", tt[i]) and salts and salts[-1][1] is None: salts[-1][1] = tt[i]
        i += 1
    if not salts or any(s is None for _, s in salts): return None
    want = sorted((n, s) for n, s in salts)
    hits = []
    for r in db().execute("select * from ja_product where mrp > 0 and release = ?", (want_rel,)):
        js = json.loads(r["salts"])
        if not (r["form"] or "").startswith(form): continue
        got = sorted((n, (re.match(r"\s*(\d+(?:\.\d+)?)", s or "") or [None, None])[1]) for n, s in js)
        if [(n, (s.rstrip("0").rstrip(".") if s and "." in s else s)) for n, s in got] == want: hits.append(r)
    codes = {r["drug_code"] for r in hits}
    return hits[0] if len(codes) == 1 else None

def brief(r):
    salts = json.loads(r["salts"])
    return {"id": r["id"], "name": r["name"], "composition": " + ".join(f"{n.title()} {s or '?'}" for n, s in salts),
            "pack": r["pack_label"], "price_inr": r["price"], "discontinued": bool(r["discontinued"])}

def brand(i: int):
    return db().execute("select * from brand where id = ?", (i,)).fetchone()

def ja(code):
    return db().execute("select * from ja_product where drug_code = ?", (code,)).fetchone() if code else None

def salt_typo(q: str):
    """'Metfromin 500' -> ('metformin 500', ('metfromin', 'metformin')) when the first word is a near-miss of a Jan Aushadhi salt name
    and is not the first word of any brand. The row is then shown as CHECK with what we read."""
    from rapidfuzz import fuzz, process
    tt = [t for t in toks_of(q) if t not in STOP]
    if not tt or len(tt[0]) < 5 or tt[0] in salt_names(): return None
    fw = first_words(); import bisect
    i = bisect.bisect_left(fw, tt[0])
    if i < len(fw) and fw[i] == tt[0]: return None
    best = process.extractOne(tt[0], [n for n in salt_names() if " " not in n], scorer=fuzz.ratio, score_cutoff=85)
    if not best: return None
    return " ".join([best[0]] + tt[1:]), (tt[0], best[0])

def ja_same_salts(salts):
    """JA products with the same set of salts at any strength (shown as 'other strengths exist', never suggested)."""
    names = sorted(n for n, _ in salts)
    out = []
    for r in db().execute("select * from ja_product where match_key is not null and mrp > 0"):
        if sorted(n for n, _ in json.loads(r["salts"])) == names:
            out.append(r)
    return out

def meta():
    return {r["k"]: r["v"] for r in db().execute("select k, v from meta")}
