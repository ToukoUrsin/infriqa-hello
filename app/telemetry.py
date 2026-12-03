"""Request telemetry + per-line resolution cache. Postgres when DATABASE_URL is set (Infriqa managed), else SQLite.
Stores no photos and no IP addresses."""
import json, sqlite3, threading, time
from . import config

_lock = threading.Lock()
_conn = None
PG = config.DATABASE_URL.startswith("postgres")

SCHEMA = [
    """create table if not exists req (ts double precision, rid text, version text, strategy text, latency_ms integer,
       lines integer, same integer, chk integer, none_ integer, unresolved integer, llm_calls integer, llm_ms integer,
       tok_in integer, tok_out integer, cost_usd double precision, cache_hits integer, fallback integer, error text,
       photo integer, source text, text_in text)""",
    "create table if not exists line_cache (k text primary key, brand_id integer, ts double precision)",
]

def conn():
    global _conn
    if _conn is None:
        if PG:
            import psycopg
            _conn = psycopg.connect(config.DATABASE_URL, autocommit=True)
        else:
            _conn = sqlite3.connect(config.TELEMETRY_SQLITE, check_same_thread=False)
            _conn.isolation_level = None
        for s in SCHEMA:
            _conn.execute(s)
    return _conn

def _q(sql):
    return sql.replace("?", "%s") if PG else sql

def execute(sql, args=()):
    with _lock:
        try:
            return conn().execute(_q(sql), args)
        except Exception:
            # one reconnect (managed Postgres may restart)
            global _conn
            _conn = None
            return conn().execute(_q(sql), args)

def record(row: dict):
    cols = ["ts", "rid", "version", "strategy", "latency_ms", "lines", "same", "chk", "none_", "unresolved", "llm_calls", "llm_ms",
            "tok_in", "tok_out", "cost_usd", "cache_hits", "fallback", "error", "photo", "source", "text_in"]
    row = dict(row, ts=time.time())
    try:
        execute(f"insert into req ({','.join(cols)}) values ({','.join('?' * len(cols))})", [row.get(c) for c in cols])
    except Exception:
        pass

def cache_get(k):
    try:
        r = execute("select brand_id from line_cache where k = ?", (k,)).fetchone()
        return r[0] if r else None
    except Exception:
        return None

def cache_put(k, brand_id):
    try:
        if PG:
            execute("insert into line_cache (k, brand_id, ts) values (?,?,?) on conflict (k) do update set brand_id = excluded.brand_id, ts = excluded.ts", (k, brand_id, time.time()))
        else:
            execute("insert or replace into line_cache (k, brand_id, ts) values (?,?,?)", (k, brand_id, time.time()))
    except Exception:
        pass

def pct(xs, p):
    if not xs: return None
    xs = sorted(xs); i = min(len(xs) - 1, max(0, int(round(p / 100 * (len(xs) - 1)))))
    return xs[i]

def summary(hours=24, source=None, version=None):
    since = time.time() - hours * 3600
    sql = "select latency_ms, lines, cost_usd, cache_hits, fallback, error, llm_calls, version, strategy, same, chk, none_, unresolved, source from req where ts > ?"
    args = [since]
    if source: sql += " and source = ?"; args.append(source)
    if version: sql += " and version = ?"; args.append(version)
    rows = execute(sql, args).fetchall()
    n = len(rows); lat = [r[0] for r in rows if r[0] is not None]; lines = sum(r[1] or 0 for r in rows)
    by = {}
    for r in rows:
        k = f"{r[7]} / {r[8]} / {r[13] or 'web'}"; by.setdefault(k, []).append(r)
    return {"window_h": hours, "requests": n, "p50_ms": pct(lat, 50), "p95_ms": pct(lat, 95),
            "error_rate": (sum(1 for r in rows if r[5] and not str(r[5]).startswith("photo:")) / n) if n else None,
            "photo_unreadable_rate": (sum(1 for r in rows if r[5] and str(r[5]).startswith("photo:")) / n) if n else None,
            "fallback_rate": (sum(1 for r in rows if r[4]) / n) if n else None,
            "cache_hit_rate": (sum(r[3] or 0 for r in rows) / lines) if lines else None,
            "cost_per_prescription_usd": (sum(r[2] or 0 for r in rows) / n) if n else None,
            "llm_calls_per_prescription": (sum(r[6] or 0 for r in rows) / n) if n else None,
            "lines": lines, "same": sum(r[9] or 0 for r in rows), "check": sum(r[10] or 0 for r in rows),
            "none": sum(r[11] or 0 for r in rows), "unresolved": sum(r[12] or 0 for r in rows),
            "by_version": {k: {"n": len(v), "p50_ms": pct([r[0] for r in v if r[0] is not None], 50), "p95_ms": pct([r[0] for r in v if r[0] is not None], 95),
                               "fallback_rate": sum(1 for r in v if r[4]) / len(v), "cost_per_prescription_usd": sum(r[2] or 0 for r in v) / len(v)}
                           for k, v in sorted(by.items())}}
