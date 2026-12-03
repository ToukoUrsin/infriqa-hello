import base64, hmac, json, os, re, time, collections, threading
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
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

# script-src is limited to our own /static/ path, not the whole origin: hosting edges can inject same-origin script tags
# (Infriqa's edge adds a Google tag served from its own path), and 'self' would let those run.
def csp(request: Request):
    host = re.sub(r"[^A-Za-z0-9.:-]", "", request.headers.get("x-forwarded-host") or request.headers.get("host") or "")
    scripts = f"{host}/static/" if host else "'self'"
    return ("default-src 'self'; img-src 'self' data: blob:; style-src 'self'; script-src " + scripts + "; connect-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")

@app.middleware("http")
async def headers(request: Request, call_next):
    if request.method == "POST" and int(request.headers.get("content-length") or 0) > 6_000_000:
        return JSONResponse({"error": "too large"}, status_code=413)
    r = await call_next(request)
    r.headers["Content-Security-Policy"] = csp(request)
    r.headers["X-Content-Type-Options"] = "nosniff"
    r.headers["Referrer-Policy"] = "no-referrer"
    r.headers["Permissions-Policy"] = "camera=(self), microphone=(), geolocation=()"
    return r

_hits = collections.defaultdict(collections.deque); _hl = threading.Lock()
def limited(request: Request):
    # only headers the edge sets itself (Cloudflare on Infriqa, Fly's proxy on Fly); a client-supplied X-Forwarded-For is ignored
    ip = (request.headers.get("cf-connecting-ip") or request.headers.get("fly-client-ip") or (request.client.host if request.client else "") or "?").strip()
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

@app.exception_handler(RequestValidationError)
def bad_request(request: Request, exc: RequestValidationError):
    # never echo the submitted text back
    return JSONResponse({"error": "That is too long or not in the expected format. Type up to 2,000 characters (about 15 medicines)."}, status_code=422)

@app.post("/api/match")
def match(body: MatchIn, request: Request):
    if limited(request):
        return JSONResponse({"error": "Too many requests. Try again in a minute."}, status_code=429, headers={"Retry-After": "60"})
    if body.image:
        m = re.match(r"^data:image/(jpeg|png|webp);base64,", body.image)
        if not m or len(base64.b64decode(body.image[m.end():][:8].ljust(8, "="), validate=False)) == 0 or len(body.image) * 3 / 4 > config.MAX_IMAGE_BYTES:
            return JSONResponse({"error": "Photo must be a JPEG, PNG or WebP under 4 MB."}, status_code=400)
    elif not (body.text or "").strip():
        return JSONResponse({"error": "Type at least one medicine."}, status_code=400)
    strategy = body.strategy if body.strategy in ("loop", "prefetch") else os.environ.get("LLM_STRATEGY", "prefetch")
    key = request.headers.get("x-ops-key", "")
    tagged = body.source in ("eval", "replay", "drill", "canary") and config.OPS_KEY and hmac.compare_digest(key, config.OPS_KEY)
    source = body.source if tagged else "web"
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
            "live_24h": telemetry.summary(24, "web"), "slo_24h": telemetry.summary(24, "web", config.VERSION), "all_24h": telemetry.summary(24), "data": json.loads(m.get("built_from", "{}")),
            "data_dates": json.loads(m.get("dates", "{}")), "eval": _numbers()}

@app.api_route("/healthz", methods=["GET", "HEAD"])
def healthz():
    return {"ok": True}

@app.api_route("/readyz", methods=["GET", "HEAD"])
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
    help_ = {"requests": "Prescriptions matched in the last hour", "p50_ms": "Median server time per prescription (ms)", "p95_ms": "95th percentile server time (ms)",
             "error_rate": "Share of requests that failed (unreadable photos excluded)", "photo_unreadable_rate": "Share of requests with a photo we could not read",
             "fallback_rate": "Share of requests answered by the rules path", "cache_hit_rate": "Share of lines answered from the line cache",
             "cost_per_prescription_usd": "Model cost per prescription (USD)"}
    for k, h in help_.items():
        if s.get(k) is not None:
            out += [f"# HELP samesalt_{k}_1h {h}", f"# TYPE samesalt_{k}_1h gauge", f'samesalt_{k}_1h{{version="{config.VERSION}"}} {s[k]}']
    return "\n".join(out) + "\n"

@app.api_route("/", methods=["GET", "HEAD"])
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))

@app.api_route("/ops", methods=["GET", "HEAD"])
def ops_page():
    return FileResponse(os.path.join(STATIC, "ops.html"))

app.mount("/static", StaticFiles(directory=STATIC), name="static")
