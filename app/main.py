import base64, json, os, re, time, collections, threading
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import agent, catalog, config, telemetry

app = FastAPI(title="SameSalt", docs_url=None, redoc_url=None)
STATIC = os.path.join(os.path.dirname(__file__), "static")
ROOT = os.path.dirname(os.path.dirname(__file__))
STARTED = time.time()

@app.on_event("startup")
def warm():
    catalog.first_words()          # fuzzy first-word index, ~2 s, built once per machine start
    try:
        telemetry.conn()
    except Exception:
        pass

CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

@app.middleware("http")
async def headers(request: Request, call_next):
    if request.method == "POST" and int(request.headers.get("content-length") or 0) > 6_000_000:
        return JSONResponse({"error": "too large"}, status_code=413)
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = CSP
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    return r

_hits = collections.defaultdict(collections.deque); _hl = threading.Lock()
def limited(request: Request):
    ip = (request.headers.get("fly-client-ip") or request.headers.get("x-forwarded-for", "").split(",")[0] or request.client.host or "?").strip()
    now = time.time()
    with _hl:
        q = _hits[ip]
        while q and q[0] < now - 60: q.popleft()
        if len(q) >= config.RATE_PER_MIN: return True
        q.append(now)
    return False

class MatchIn(BaseModel):
    text: str | None = Field(default=None, max_length=2000)
    image: str | None = Field(default=None, max_length=5_600_000)   # data:image/...;base64,
    strategy: str | None = None
    source: str | None = None

@app.post("/api/match")
def match(body: MatchIn, request: Request):
    if limited(request):
        return JSONResponse({"error": "Too many requests. Try again in a minute."}, status_code=429)
    if body.image:
        m = re.match(r"^data:image/(jpeg|png|webp);base64,", body.image)
        if not m or len(base64.b64decode(body.image[m.end():][:8].ljust(8, "="), validate=False)) == 0 or len(body.image) * 3 / 4 > config.MAX_IMAGE_BYTES:
            return JSONResponse({"error": "Photo must be a JPEG, PNG or WebP under 4 MB."}, status_code=400)
    elif not (body.text or "").strip():
        return JSONResponse({"error": "Type at least one medicine."}, status_code=400)
    strategy = body.strategy if body.strategy in ("loop", "prefetch") else os.environ.get("LLM_STRATEGY", "prefetch")
    source = body.source if body.source in ("web", "eval", "replay", "drill", "canary") else "web"
    return agent.run(text=body.text, image=body.image, strategy=strategy, source=source, use_cache=source == "web")

@app.get("/api/search")
def search(q: str = ""):
    return catalog.search_brand(q[:80], 8)

def _numbers():
    try:
        return json.load(open(os.path.join(ROOT, "numbers.json")))
    except Exception:
        return None

@app.get("/api/ops")
def ops():
    m = catalog.meta()
    return {"version": config.VERSION, "uptime_s": int(time.time() - STARTED), "llm": {"model": config.LLM_MODEL, "configured": bool(config.LLM_API_KEY),
            "disabled": config.LLM_DISABLED, "gateway": config.LLM_BASE_URL.split("/")[2], "strategy": os.environ.get("LLM_STRATEGY", "prefetch")},
            "telemetry_store": "postgres" if telemetry.PG else "sqlite",
            "live_24h": telemetry.summary(24, "web"), "all_24h": telemetry.summary(24), "data": json.loads(m.get("built_from", "{}")),
            "data_dates": json.loads(m.get("dates", "{}")), "eval": _numbers()}

@app.get("/healthz")
def healthz():
    return {"ok": True}

@app.get("/readyz")
def readyz():
    try:
        n = catalog.db().execute("select count(*) from ja_product").fetchone()[0]
        telemetry.execute("select 1")
        return {"ok": True, "ja_products": n, "llm": "disabled" if config.LLM_DISABLED else ("configured" if config.LLM_API_KEY else "missing")}
    except Exception as e:
        return JSONResponse({"ok": False, "error": type(e).__name__}, status_code=503)

@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    s = telemetry.summary(1)
    out = []
    for k in ("requests", "p50_ms", "p95_ms", "error_rate", "fallback_rate", "cache_hit_rate", "cost_per_prescription_usd"):
        if s.get(k) is not None: out.append(f"samesalt_{k}_1h {s[k]}")
    return "\n".join(out) + "\n"

@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))

@app.get("/ops")
def ops_page():
    return FileResponse(os.path.join(STATIC, "ops.html"))

app.mount("/static", StaticFiles(directory=STATIC), name="static")
