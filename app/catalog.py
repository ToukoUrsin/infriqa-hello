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

STOP = {"tab", "tabs", "cap", "caps", "syp", "syr", "inj", "mg", "the", "of", "and", "rx"}
FORM_WORDS = {"tablet": "tablet", "tablets": "tablet", "capsule": "capsule", "capsules": "capsule", "softgel": "capsule", "syrup": "syrup",
              "suspension": "syrup", "injection": "injection", "drops": "drops", "drop": "drops", "cream": "cream", "gel": "gel",
              "ointment": "ointment", "lotion": "lotion", "inhaler": "inhaler", "spray": "spray"}
IGNORABLE_EXTRAS = set(FORM_WORDS) | {"sr", "er", "xr", "pr", "cr", "mr", "xl", "oral", "dry", "strip", "kid", "kids", "paediatric", "pediatric", "ip", "mg"}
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
    qt = [t for t in toks_of(q) if t not in STOP]
    form_hint = next((FORM_WORDS[t] for t in qt if t in FORM_WORDS), None)
    qt = [t for t in qt if t not in FORM_WORDS]
    if not qt:
        return []
    words = [t for t in qt if not re.match(r"^\d", t)]
    rows = {r["id"]: r for r in _fts(qt)}
    if len(rows) < 3 and words:
        rows.update({r["id"]: r for r in _fts(words)})
    fixes = []
    if words and len(words[0]) >= 3:
        fixes = [w for w, s, _ in process.extract(words[0], first_words(), scorer=fuzz.ratio, limit=5, score_cutoff=66) if w != words[0]]
        for w in fixes:
            rows.update({r["id"]: r for r in _fts([w] + qt[1:])} or {r["id"]: r for r in _fts([w] + words[1:])})
    scored = []
    for r in rows.values():
        nt = toks_of(r["name"])
        if not nt: continue
        cov = sum(1 for t in qt if t in nt or (len(t) >= 4 and any(n.startswith(t) for n in nt))) / len(qt)
        first_sim = fuzz.ratio(qt[0], nt[0]) / 100
        if first_sim < 1 and cov < 1:
            # typo in the first word: score it by the corrected word
            cov = (sum(1 for t in qt[1:] if t in nt) + first_sim) / len(qt)
        extras = [n for n in nt[1:] if n not in qt and n not in IGNORABLE_EXTRAS]
        form_ok = form_hint is None or r["form"] == form_hint or (form_hint == "tablet" and (r["form"] or "").startswith("tablet"))
        score = 2 * cov + 0.6 * first_sim - 0.25 * len(extras) - (0 if form_ok else 1.5) - 2 * r["discontinued"]
        scored.append((score, -len(r["name"]), r, cov, first_sim, extras, form_ok))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    seen, out = set(), []
    for s, _, r, cov, fs, ex, fo in scored:
        key = (r["name"].lower(), r["pack_label"])
        if key in seen: continue
        seen.add(key)
        b = brief(r)
        if with_fit:
            b["fit"] = {"coverage": round(cov, 2), "first_word_similarity": round(fs, 2), "extra_words": ex, "form_ok": fo, "score": round(s, 3)}
        out.append(b)
        if len(out) >= limit: break
    return out

def brief(r):
    salts = json.loads(r["salts"])
    return {"id": r["id"], "name": r["name"], "composition": " + ".join(f"{n.title()} {s or '?'}" for n, s in salts),
            "pack": r["pack_label"], "price_inr": r["price"], "discontinued": bool(r["discontinued"])}

def brand(i: int):
    return db().execute("select * from brand where id = ?", (i,)).fetchone()

def ja(code):
    return db().execute("select * from ja_product where drug_code = ?", (code,)).fetchone() if code else None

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
