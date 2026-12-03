"""Deterministic dose parsing for Indian prescriptions: '1-0-1', 'BD', 'OD', 'x 30 days'."""
import re

FREQ = {"od": 1, "qd": 1, "hs": 1, "bd": 2, "bid": 2, "tds": 3, "tid": 3, "qid": 4, "qds": 4, "sos": 0, "stat": 0,
        "once": 1, "twice": 2, "thrice": 3}

def parse(line: str):
    """Return (query_text, per_day or None, days or None)."""
    s = " " + line.strip() + " "
    per_day = None
    N = r"(\d(?:\.\d)?|½|1/2)"
    m = re.search(r"\s" + N + r"\s*-\s*" + N + r"\s*-\s*" + N + r"(?:\s*-\s*" + N + r")?(?=\s|$|[,;])", s)
    w = re.search(r"\b(once\s+(?:a|every|per)\s+week|once\s+weekly|weekly|1\s*/\s*week)\b", s, re.I)
    if m:
        per_day = sum(0.5 if g in ("½", "1/2") else float(g) for g in m.groups() if g)
        s = s[:m.start()] + " " + s[m.end():]
    elif w:
        per_day = round(1 / 7, 4)
        s = s[:w.start()] + " " + s[w.end():]
    else:
        m = re.search(r"\b(od|qd|hs|bd|bid|tds|tid|qid|qds|sos|stat|once|twice|thrice)\b(?:\s+(?:a\s+)?(?:daily|day))?", s, re.I)
        if m:
            per_day = FREQ[m.group(1).lower()]
            s = s[:m.start()] + " " + s[m.end():]
    days = None
    m = re.search(r"(?:x|for|×)\s*(\d+)\s*(d|day|days|wk|week|weeks|m|mo|month|months)\b", s, re.I)
    if m:
        n = int(m.group(1)); u = m.group(2).lower()
        days = n * (7 if u.startswith("w") else 30 if u.startswith("m") else 1)
        s = s[:m.start()] + " " + s[m.end():]
    s = re.sub(r"^\s*\d+[.)]\s*", " ", s)
    s = re.sub(r"^\s*rx\.?\s+", " ", s, flags=re.I)
    pre = re.match(r"^\s*(tab\.?|t\.|cap\.?|c\.|syp\.?|syr\.?|inj\.?)\s+", s, flags=re.I)
    if pre:
        p = pre.group(1).lower()[0]
        s = s[pre.end():] + " " + {"t": "tablet", "c": "capsule", "s": "syrup", "i": "injection"}[p]
    s = re.sub(r"\b\d+\s*(units?|u)\b", " ", s, flags=re.I)          # insulin dose in units is a dose, not a strength
    s = re.sub(r"\b(after|before|with)\s+(food|meals?|breakfast|dinner|lunch|milk|water)\b|\b(on\s+)?empty\s+stomach\b|\bat\s+(night|bedtime)\b"
               r"|\b(daily|morning|night|evening|bedtime|continue|cont)\b|\bif\s+needed\b|\bas\s+needed\b|\bprn\b", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" ,;-"), per_day, days
