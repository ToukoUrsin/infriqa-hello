"""SameSalt agent: Reader -> Resolver -> Matcher -> Checker -> Pricer.
Only the Reader (photos) and the Resolver use the LLM; matching, safety checks and prices are deterministic."""
import json, re, time, uuid
from . import catalog, config, dose, llm, telemetry

# ---------------------------------------------------------------- Reader
def read_photo(image_data_url: str, trace, usage):
    msg, u = llm.chat([
        {"role": "system", "content": "You read photos of Indian prescriptions. Return JSON {\"lines\": [..]} with one string per medicine line, "
                                      "copied as written (brand name, strength, dose pattern like 1-0-1 or BD, duration). Omit patient and doctor names, "
                                      "dates, addresses and anything that is not a medicine line. If nothing is legible return {\"lines\": []}."},
        {"role": "user", "content": [{"type": "text", "text": "Medicine lines from this prescription:"},
                                      {"type": "image_url", "image_url": {"url": image_data_url}}]}], json_mode=True, max_tokens=600)
    _acc(usage, u); trace.append({"step": "reader", "ms": u["ms"]})
    lines = json.loads(msg.get("content") or "{}").get("lines") or []
    return [str(l)[:120] for l in lines][: config.MAX_LINES]

def split_text(text: str):
    """Returns (lines to match, skipped lines). A line without two Latin letters in a row has no brand name we can read."""
    parts = [p.strip() for p in re.split(r"[\n;]+", text or "") if p.strip()]
    keep = [p[:120] for p in parts if re.search(r"[A-Za-z]{2,}", p)]
    skipped = [p[:60] for p in parts if not re.search(r"[A-Za-z]{2,}", p)]
    return keep[: config.MAX_LINES], skipped + keep[config.MAX_LINES:]

# ---------------------------------------------------------------- Resolver
TOOLS = [
    {"type": "function", "function": {"name": "search_brand", "description": "Search 253,973 Indian medicine brand names. Returns up to 8 candidates with id, name, composition and pack.",
     "parameters": {"type": "object", "properties": {"q": {"type": "string", "description": "brand name and strength, e.g. 'Glycomet GP 2'"}}, "required": ["q"]}}},
    {"type": "function", "function": {"name": "answer", "description": "Final answer: one item per prescription line.",
     "parameters": {"type": "object", "properties": {"items": {"type": "array", "items": {"type": "object", "properties": {
         "line": {"type": "integer"}, "brand_id": {"type": ["integer", "null"]}, "why": {"type": "string"}}, "required": ["line", "brand_id", "why"]}}},
                    "required": ["items"]}}},
]
SYSTEM = """You map lines of an Indian prescription to brand records. Each line names a branded medicine, often abbreviated or misspelt (e.g. 'T. Glycomet GP2' = 'Glycomet-GP 2 Tablet PR').
Use search_brand (several calls are fine, e.g. other spellings) and then call answer exactly once.
Each candidate has 'fit': coverage of the typed words, extra variant words in the brand name, and whether the dosage form agrees.
Rules: choose only ids returned by search_brand. If the line has no release word (SR, ER, XR, PR, CR, MR, XL) and a plain candidate fits as well, choose the plain one. The strength and the variant letters (GP, MV, XR, LC, Plus, Forte, 40/20 ...) in the line must agree with the candidate's name; if no candidate agrees, answer brand_id null. Prefer tablets for tablet-like lines unless the line says syrup, injection, drops, cream etc. Never guess a strength. 'why' is under 12 words."""

def _acc(usage, u):
    usage["llm_calls"] += 1; usage["llm_ms"] += u["ms"]; usage["tok_in"] += u["tok_in"]; usage["tok_out"] += u["tok_out"]; usage["cost"] += u["cost"]

def resolve_llm(queries, trace, usage, strategy):
    seen_ids = set()
    if strategy == "prefetch":
        # optimisation (v2): run the obvious search for every line before the first model call
        blocks = []
        for i, q in enumerate(queries):
            c = catalog.search_brand(q, 6, with_fit=True); seen_ids.update(x["id"] for x in c)
            blocks.append({"line": i, "text": q, "candidates": c})
        user = "Prescription lines with first-pass search results (search again only if none fit):\n" + json.dumps(blocks, ensure_ascii=False)
    else:
        user = "Prescription lines:\n" + json.dumps([{"line": i, "text": q} for i, q in enumerate(queries)], ensure_ascii=False)
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}]
    for rnd in range(4):
        msg, u = llm.chat(messages, tools=TOOLS, max_tokens=900)
        _acc(usage, u)
        calls = msg.get("tool_calls") or []
        trace.append({"step": "resolver", "round": rnd + 1, "ms": u["ms"], "calls": [f"{c['function']['name']}({c['function']['arguments'][:80]})" for c in calls]})
        if not calls:
            messages.append({"role": "assistant", "content": msg.get("content") or ""})
            messages.append({"role": "user", "content": "Call answer now."})
            continue
        messages.append({"role": "assistant", "content": msg.get("content"), "tool_calls": calls})
        final = None
        for c in calls:
            try:
                args = json.loads(c["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            if c["function"]["name"] == "search_brand":
                res = catalog.search_brand(str(args.get("q", ""))[:80], 8, with_fit=True); seen_ids.update(x["id"] for x in res)
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": json.dumps(res, ensure_ascii=False)})
            elif c["function"]["name"] == "answer":
                final = args.get("items") or []
                messages.append({"role": "tool", "tool_call_id": c["id"], "content": "ok"})
        if final is not None:
            out = {}
            for it in final:
                i, b = it.get("line"), it.get("brand_id")
                if isinstance(i, int) and 0 <= i < len(queries):
                    # Checker rule 0: an id the model did not get from search is rejected (no invented records)
                    out[i] = (b if b in seen_ids else None, str(it.get("why") or "")[:120] + ("" if b in seen_ids or b is None else " [rejected: id not from search]"))
            return out
    raise llm.LLMError("no answer in 4 rounds")

def resolve_rule(q):
    """Deterministic resolver: accept the top hit only when it covers every typed word and number, adds no variant words
    (M, D, Plus, Forte ...), agrees with a stated dosage form, and no other hit with a different composition fits as well."""
    c = catalog.search_brand(q, 5, with_fit=True)
    if not c: return None, "no search hit"
    top = c[0]; f = top["fit"]
    if f["coverage"] >= 0.999 and not f["extra_words"] and f["form_ok"]:
        rivals = [x for x in c[1:] if x["fit"]["score"] >= f["score"] - 1e-9 and x["composition"] != top["composition"]]
        if not rivals:
            return top["id"], "every typed word and strength matches one brand"
        return None, "two brands fit equally: " + ", ".join(x["name"] for x in [top] + rivals[:1])
    return None, f"unsure (closest: {top['name']})"

def norm_key(q):
    return "v3 " + re.sub(r"[^a-z0-9]+", " ", q.lower()).strip()     # v3: resolutions cached before the v3 guards are not reused

# ---------------------------------------------------------------- Matcher + Checker + Pricer
def unit_price(price, units):
    return round(price / units, 2) if price and units else None

def match(brand_id, per_day, days):
    b = catalog.brand(brand_id)
    salts = json.loads(b["salts"])
    res = {"brand": {"id": b["id"], "name": b["name"], "manufacturer": b["manufacturer"], "pack": b["pack_label"], "price_inr": b["price"],
                     "unit_price_inr": unit_price(b["price"], b["units"]), "composition": " + ".join(f"{n.title()} {s or '?'}" for n, s in salts),
                     "form": b["form"], "release": b["release"], "discontinued": bool(b["discontinued"])},
           "checks": []}
    code = b["ja_code"] or b["near_code"]
    if b["ja_code"]:
        res["status"] = "same"
        res["checks"].append("Same salts, strengths, dosage form and release type as the Jan Aushadhi product.")
    elif b["near_code"]:
        res["status"] = "check"
        j = catalog.ja(b["near_code"])
        if j["release"] == "delayed":
            res["checks"].append("Jan Aushadhi's version is gastro-resistant (enteric-coated); our brand record does not say so. "
                                 "Show the strip to the pharmacist: if it says gastro-resistant / enteric-coated / EC, it is the same.")
        else:
            res["checks"].append("Your brand is gastro-resistant (enteric-coated); the Jan Aushadhi product's name does not say so. "
                                 "Ask the pharmacist whether the Jan Aushadhi pack is gastro-resistant: only then is it the same.")
    else:
        res["status"] = "none"
        other = catalog.ja_same_salts(salts)
        if other:
            names = sorted({o["generic_name"] for o in other}, key=lambda n: (len(n), n))
            res["checks"].append("Jan Aushadhi sells these salts as: " + "; ".join(names[:5]) + (f" (and {len(names) - 5} more)" if len(names) > 5 else "")
                                 + ". A different strength, form or release is not a switch without your doctor.")
        else:
            res["checks"].append("No Jan Aushadhi product with these salts at this strength, form and release.")
    if code and not b["composition_complete"]:
        res["status"] = "check"
        res["checks"] = [c for c in res["checks"] if not c.startswith("Same salts")]
        res["checks"].append("Our brand record lists two ingredients and may be cut short. Check the strip lists only: " + res["brand"]["composition"] + ".")
    if b["discontinued"]:
        res["checks"].append("This brand is marked discontinued in the brand dataset.")
    if code:
        j = catalog.ja(code)
        res["ja"] = {"code": j["drug_code"], "name": j["generic_name"], "pack": j["unit_size"], "mrp_inr": j["mrp"],
                     "unit_price_inr": unit_price(j["mrp"], j["units"]), "group": j["group_name"]}
        bu, ju = res["brand"]["unit_price_inr"], res["ja"]["unit_price_inr"]
        if bu and ju and b["unit"] == j["unit"] == "unit":
            price(res, bu, ju, per_day, days)
    return res

def price(res, bu, ju, per_day, days):
    """Cost over the period: the course length when the line gives one ('x 5 days'), else 30 days.
    'SOS' lines (as needed) and lines where Jan Aushadhi is not cheaper are shown but not added to the total."""
    period = days if days else 30
    res["period_days"] = period
    if per_day == 0:
        res["as_needed"] = True
        noun = {"tablet": "tablet", "capsule": "capsule"}.get(((res.get("brand") or {}).get("form") or "").split(" ")[0], "unit")
        res["checks"].append(f"Taken only when needed, so it is not in the total. Per {noun}: {bu:.2f} \u2192 {ju:.2f} rupees.")
        return
    d = per_day if per_day is not None else 1
    if d > 4:
        res["checks"].append(f"That is {d:g} a day, more than usual for one medicine. Check the dose you typed.")
    res["per_day"] = d; res["per_day_assumed"] = per_day is None
    res["monthly_brand_inr"] = round(bu * d * period, 2); res["monthly_ja_inr"] = round(ju * d * period, 2)
    if ju >= bu:
        res["not_cheaper"] = True
        res["checks"].append("The Jan Aushadhi price is not lower than this brand's list price, so this line is not in the total.")
        return
    res["monthly_saving_inr"] = round((bu - ju) * d * period, 2)
    res["saving_pct"] = round(100 * (bu - ju) / bu) if bu else None

REL_WORDS = {"sr", "er", "xr", "pr", "cr", "mr", "xl", "cd"}
NTI = {"warfarin", "acenocoumarol", "phenytoin", "levothyroxine", "thyroxine", "carbamazepine", "lithium", "digoxin", "tacrolimus",
       "cyclosporine", "ciclosporin", "sodium valproate", "valproic acid", "divalproex", "theophylline"}

def guard(res, query):
    """Checker rules applied to every resolution (model, cache or rules) before a line can be shown as Same.
    1 name: the typed brand word must be the brand's own first word (else we say what we read it as).
    2 variants: the brand name may not add variant words, and the line may not have words the brand lacks.
    3 release: a plain line never becomes a modified-release product when a plain one of the same brand exists, and an SR line never a plain one."""
    if not res.get("brand"): return res
    b = catalog.brand(res["brand"]["id"])
    qt, _ = catalog.query_tokens(query)
    nt = catalog.toks_of(b["name"])
    f = catalog.fit_of(query, b) or {}
    why = []
    if qt and nt and qt[0] != nt[0]:
        why.append(f"We read \u201c{qt[0]}\u201d as {b['name']}. If your strip shows a different name, this row is not your medicine.")
    typed_flat = re.sub(r"[^a-z0-9]", "", query.lower())
    extra = [w for w in f.get("extra_words") or [] if re.sub(r"[^a-z0-9]", "", w) not in typed_flat]
    if extra:
        f = dict(f, extra_words=extra)
    if extra:
        why.append(f"The brand record has \u201c{' '.join(f['extra_words'])}\u201d in its name, which you did not type. Check the strip.")
    elif f.get("coverage", 1) < 0.999 and not why and not f.get("extra_words"):
        why.append(f"Part of what you typed is not in the brand name {b['name']}. Check the strip.")
    if not re.search(r"\d", query) and res.get("status") == "same" and catalog.other_strength(b):
        why.append(f"You did not type a strength; we matched {res['brand']['composition']}. Check that your strip shows this strength.")
    typed_rel = [t for t in qt if t in REL_WORDS]
    if b["release"] == "modified" and not typed_rel:
        sib = catalog.plain_sibling(b)
        if sib is not None:
            why.append(f"{b['name']} is a slow-release product, and {sib['name']} is a plain one. You did not type SR/ER/XR, so check which one your strip is.")
    if typed_rel and b["release"] == "plain":
        why.append(f"You typed {typed_rel[0].upper()}, but {b['name']} is a plain-release product. Check the strip.")
    if res.get("status") in ("same", "check") and any(n in NTI for n, _ in json.loads(b["salts"])):
        why.append("Narrow-therapeutic-index medicine: small differences between brands can matter. Switch only with your doctor's OK, then stay on one brand.")
    if why:
        if res.get("status") == "same": res["status"] = "check"
        res["checks"] = [c for c in res["checks"] if not c.startswith("Same salts")] + why
    return res

def match_generic(j, per_day, days):
    """The line names salts and strengths, not a brand: the Jan Aushadhi product with exactly those is what the doctor wrote."""
    res = {"generic": True, "status": "same", "brand": None,
           "ja": {"code": j["drug_code"], "name": j["generic_name"], "pack": j["unit_size"], "mrp_inr": j["mrp"],
                  "unit_price_inr": unit_price(j["mrp"], j["units"]), "group": j["group_name"]},
           "checks": [f"You typed a generic name. Jan Aushadhi sells exactly these salts and strengths as a {'slow-release ' if j['release'] == 'modified' else ''}{j['form']}. "
                      "No brand price, so no saving is shown."]}
    if any(n in NTI for n, _ in json.loads(j["salts"])):
        res["status"] = "check"
        res["checks"].append("Narrow-therapeutic-index medicine: once on one maker's product, stay on it; ask your doctor before switching.")
    return res

def run(text=None, image=None, strategy="prefetch", source="web", use_cache=True):
    t0 = time.time(); rid = uuid.uuid4().hex[:12]
    trace, usage = [], {"llm_calls": 0, "llm_ms": 0, "tok_in": 0, "tok_out": 0, "cost": 0.0}
    error = None; fallback = False; cache_hits = 0
    try:
        skipped = []
        if image:
            raw = read_photo(image, trace, usage)
        else:
            raw, skipped = split_text(text)
        parsed = [dose.parse(l) for l in raw]
        queries = [p[0] for p in parsed]
        resolved = {}
        todo = []
        generic = {}
        typo = {}
        for i, q in enumerate(queries):
            g = catalog.ja_generic(q)
            if g is None:
                fixed = catalog.salt_typo(q)
                if fixed:
                    g = catalog.ja_generic(fixed[0])
                    if g is not None: typo[i] = fixed[1]
            if g is not None:
                generic[i] = g; continue
            hit = telemetry.cache_get(norm_key(q)) if use_cache else None
            if hit:
                resolved[i] = (hit, "cached resolution"); cache_hits += 1
            else:
                todo.append(i)
        if generic: trace.append({"step": "generic_names", "lines": sorted(generic)})
        trace.append({"step": "cache", "hits": cache_hits, "misses": len(todo)})
        if todo:
            try:
                got = resolve_llm([queries[i] for i in todo], trace, usage, strategy)
                for j, i in enumerate(todo):
                    resolved[i] = got.get(j, (None, "model gave no answer for this line"))
                    if resolved[i][0] and use_cache: telemetry.cache_put(norm_key(queries[i]), resolved[i][0])
            except llm.LLMError as e:
                fallback = True
                trace.append({"step": "fallback", "reason": str(e)})
                for i in todo:
                    resolved[i] = resolve_rule(queries[i])
        items = []
        for i, line in enumerate(raw):
            bid, why = resolved.get(i, (None, ""))
            it = {"line": line, "query": queries[i], "per_day": parsed[i][1], "days": parsed[i][2], "why": why}
            if i in generic:
                it.update(match_generic(generic[i], parsed[i][1], parsed[i][2])); it["why"] = "generic name: salts and strengths matched directly"
                if i in typo:
                    it["status"] = "check"; it["checks"].insert(0, f"We read \u201c{typo[i][0]}\u201d as {typo[i][1]}. If that is not what the prescription says, this row is not your medicine.")
            elif bid:
                it.update(guard(match(bid, parsed[i][1], parsed[i][2]), queries[i]))
            else:
                it["status"] = "unresolved"
            items.append(it)
        counted = [x for x in items if x["status"] == "same" and x.get("monthly_saving_inr") is not None]
        total = {"monthly_brand_inr": round(sum(x["monthly_brand_inr"] for x in counted), 2),
                 "monthly_ja_inr": round(sum(x["monthly_ja_inr"] for x in counted), 2),
                 "periods": sorted({x["period_days"] for x in counted})}
        total["monthly_saving_inr"] = round(total["monthly_brand_inr"] - total["monthly_ja_inr"], 2)
        out = {"id": rid, "items": items, "total": total, "skipped": skipped, "from_photo": bool(image)}
    except Exception as e:  # noqa: BLE001 — every failure is recorded and shown, never a stack trace
        error = ("photo:" if image else "") + type(e).__name__; out = {"id": rid, "items": [], "error": "Could not read this prescription. Try typing the lines."}
    ms = int((time.time() - t0) * 1000)
    out.update(trace=trace, ms=ms, mode="fallback (rules only)" if fallback else ("llm" if usage["llm_calls"] else "cache"),
               cost_usd=round(usage["cost"], 6), version=config.VERSION)
    st = [x.get("status") for x in out.get("items", [])]
    telemetry.record({"rid": rid, "version": config.VERSION, "strategy": strategy, "latency_ms": ms, "lines": len(st), "same": st.count("same"),
                      "chk": st.count("check"), "none_": st.count("none"), "unresolved": st.count("unresolved"), "llm_calls": usage["llm_calls"],
                      "llm_ms": usage["llm_ms"], "tok_in": usage["tok_in"], "tok_out": usage["tok_out"], "cost_usd": usage["cost"],
                      "cache_hits": cache_hits, "fallback": int(fallback), "error": error, "photo": int(bool(image)), "source": source,
                      "text_in": None if image else (text or "")[:600]})
    return out
