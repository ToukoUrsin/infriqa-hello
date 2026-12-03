"""Deterministic dose parsing for Indian prescriptions: '1-0-1', 'BD', 'OD', 'x 30 days'."""
import re

FREQ = {"od": 1, "qd": 1, "hs": 1, "bd": 2, "bid": 2, "tds": 3, "tid": 3, "qid": 4, "qds": 4, "sos": 0, "stat": 0,
        "once": 1, "twice": 2, "thrice": 3}

def parse(line: str):
    """Return (query_text, per_day or None, days or None)."""
    s = " " + line.strip() + " "
    per_day = None
    N = r"(\d(?:\.\d)?|½|1/2)"
    # '1-0-1' written tight wins over a spaced one, so 'Stamlo 5 - 1-0-0' reads 1-0-0, not 5-1-0-0
    m = re.search(r"\s" + N + r"-" + N + r"-" + N + r"(?:-" + N + r")?(?=\s|$|[,;])", s) or \
        re.search(r"\s" + N + r"\s*-\s*" + N + r"\s*-\s*" + N + r"(?:\s*-\s*" + N + r")?(?=\s|$|[,;])", s)
    mult = None
    if m:
        per_day = sum(0.5 if g in ("½", "1/2") else float(g) for g in m.groups() if g)
        s = s[:m.start()] + " " + s[m.end():]
    else:
        # a count of tablets ('1 tab daily', 'half tab OD', '40 1 tablet'), not a strength followed by the form ('Cortidel 6 Tablet')
        cnt = re.search(r"(?<![\d.])\b(\d|½|1/2|half|one|two)\s*(tabs?|tablets?|caps?|capsules?)\b(?=\s|$|[,;.])", s, re.I)
        if cnt and not (cnt.group(2).lower() in ("tab", "tabs", "cap", "caps") or not cnt.group(1).isdigit()
                        or re.search(r"\d\s*(?:mg|mcg|g)?\s*$", s[:cnt.start()], re.I)):
            cnt = None
        if cnt:
            g = cnt.group(1).lower(); mult = {"½": 0.5, "1/2": 0.5, "half": 0.5, "one": 1, "two": 2}.get(g) or float(g)
            s = s[:cnt.start()] + " " + s[cnt.end():]
        w = re.search(r"\b(once\s+(?:a|every|per)\s+week|once\s+weekly|weekly|1\s*/\s*week)\b", s, re.I)
        f = re.search(r"\b(od|qd|hs|bd|bid|tds|tid|qid|qds|sos|stat|once|twice|thrice)\b(?:\s+(?:a\s+)?(?:daily|day))?", s, re.I)
        if w:
            per_day = round(1 / 7, 4)
            s = s[:w.start()] + " " + s[w.end():]
        elif f:
            per_day = FREQ[f.group(1).lower()]
            s = s[:f.start()] + " " + s[f.end():]
        elif re.search(r"\b(daily|a\s+day|per\s+day)\b", s, re.I):
            per_day = 1
        if per_day and mult: per_day = per_day * mult
    days = None
    m = re.search(r"(?:x|for|×)\s*(\d+)\s*(d|day|days|wk|week|weeks|m|mo|month|months)\b", s, re.I)
    if m:
        n = int(m.group(1)); u = m.group(2).lower()
        days = n * (7 if u.startswith("w") else 30 if u.startswith("m") else 1)
        s = s[:m.start()] + " " + s[m.end():]
    for _ in range(2):                                                # trailing timing notes: AC/PC (before/after food), a/c, HS
        s = re.sub(r"\s(ac|pc|a/c|p/c|hs)\s*$", " ", s, flags=re.I)
    s = re.sub(r"^\s*\d+[.)]\s*", " ", s)
    s = re.sub(r"^\s*rx\.?\s+", " ", s, flags=re.I)
    pre = re.match(r"^\s*(tab\.?|t\.|cap\.?|c\.|syp\.?|syr\.?|inj\.?)\s+", s, flags=re.I)
    if pre:
        p = pre.group(1).lower()[0]
        s = s[pre.end():] + " " + {"t": "tablet", "c": "capsule", "s": "syrup", "i": "injection"}[p]
    s = re.sub(r"\b\d+\s*(units?|u)\b", " ", s, flags=re.I)          # insulin dose in units is a dose, not a strength
    s = re.sub(r"\b(after|before|with)\s+(food|meals?|breakfast|dinner|lunch|milk|water)\b|\b(on\s+)?empty\s+stomach\b|\bat\s+(night|bedtime)\b"
               r"|\b(daily|morning|night|evening|bedtime|continue|cont)\b|\bif\s+needed\b|\bas\s+needed\b|\bprn\b"
               r"|\b(subah|sham|raat|khali\s+pet|khane\s+(?:ke\s+)?(?:baad|bad|pehle|pahle|se\s+pehle))\b|\ba\s+day\b|\bper\s+day\b", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" ,;-"), per_day, days
