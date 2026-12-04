# SameSalt

Type or photograph an Indian prescription; SameSalt finds the Jan Aushadhi generic with the same salts, strength, form and release, and shows what you save.

**Live (Infriqa, primary):** https://infriqa-hello-dev.infriqa.ai · ops view: https://infriqa-hello-dev.infriqa.ai/ops

**Demo video (1:51):** https://youtu.be/BnDN4zRfSqE

**Backup host, same image (Fly.io):** https://hk-infriqa-design-build-o.fly.dev · ops: https://hk-infriqa-design-build-o.fly.dev/ops

Both hosts scale to zero when idle, so the first request after a quiet spell waits for a cold start (measured by outside testers at 19–27 s on Infriqa). **Try a sample photo** runs the photo path on a synthetic printed prescription.

![SameSalt](docs/screen.png)

## The problem

India's Jan Aushadhi scheme (PMBJP) sells 2,453 generic medicines through government Kendras, usually far cheaper than the branded equivalents. A patient holding a prescription for "Glycomet GP 2, Telma 40, Rosuvas 10" cannot easily tell which Jan Aushadhi product is the *same* medicine: brand names hide the salts, Jan Aushadhi names list salts with different spellings and counter-ions, and a near miss (plain vs gastro-resistant, immediate vs extended release, a third hidden ingredient) is a different medicine.

## What SameSalt does

1. Reads the prescription: typed lines, or a photo read by a vision model.
2. Parses the dose deterministically: 1-0-1, ½, BD/OD/TDS, "1 tab daily", "half tab", weekly, SOS, "x 5 days", and notes like "after food", "AC", "HS" or "at night". More than 4 a day gets a "check the dose" note.
3. A line that is already a generic name ("Metformin 500 mg") goes straight to the Jan Aushadhi product with those salts and strengths. A near-miss spelling of a salt ("Metfromin") takes the same path but is shown as CHECK, saying what we read.
4. For a brand line, a resolver agent finds the brand record using a search tool over 253,973 Indian brands. When the brand name has no number, a typed strength is matched against the brand's composition.
5. A deterministic matcher compares a canonical key, `salts@strength # form # release`, against the Jan Aushadhi list, and stamps each line:
   - **SAME**: identical salts, strengths, form and release.
   - **CHECK**: a close product exists, but something needs a pharmacist's eye (see the guard below).
   - **NONE**: no Jan Aushadhi product has these salts at this strength.
   - **UNRESOLVED**: the brand could not be identified.
6. A guard (the Checker) downgrades SAME to CHECK when:
   - the first typed word is not the brand's first word (a typo or a different brand; the row says what was read);
   - the brand has words the line doesn't (Telma vs Telma H);
   - the release differs from what was typed (SR, ER, CR, XL: plain typed, a modified-release brand found, or the reverse);
   - the brand record's composition may be cut short in the source data;
   - no strength was typed and the brand comes in more than one strength;
   - the medicine has a narrow therapeutic index (warfarin, levothyroxine, phenytoin, carbamazepine, lithium, digoxin and similar), where a brand switch needs the doctor.
7. The pricer multiplies unit prices by the dose for the course length (30 days when none is given). SOS lines and lines where Jan Aushadhi is not cheaper are shown but left out of the total.

The language model only ever *identifies* the brand. Whether two medicines are the same is decided by code, never by the model.

The prefilled example prescription gives 4 SAME and 1 CHECK: ₹1,823 a month branded vs ₹223 at Jan Aushadhi, a saving of ₹1,600 (`numbers.json → flagship`). Brand prices are about 2023 values.

## Results (held-out test set)

Every number below comes from [numbers.json](numbers.json), which [scripts/make_numbers.py](scripts/make_numbers.py) writes from `eval/results/*.json`. The last measured version is v3.1 on Infriqa (v3.2 changed only the cases in the change log; its rules-only score is unchanged): **88% correct, 0.3% unsafe (1 of 300 lines), p50 2174 ms, p95 4032 ms, $0.000425 model cost per prescription.**

The test set has 300 synthetic, noisy typed lines, grouped into 60 prescriptions of 5 lines each. They are generated from real brand names with typos, dose notation and `Tab.` prefixes, and use brands disjoint from the dev set. The gold labels come from Claude Opus 5.5, given the full Jan Aushadhi list and blind to every method. Pharmacists did not check them.

| Method | Correct | Unsafe¹ | Found when one exists | p50 latency | Model cost / prescription |
|---|---|---|---|---|---|
| B1: fuzzy salt-name search of the JA list | 41% | 59% | 57.2% | — | — |
| B2: LLM alone, whole JA list in the prompt (gpt-6-luna) | 45.7% | 11.3% | 32.1% | — | $0.000233 |
| SameSalt v2, rules only (LLM off, in-process, no network) | 80.7% | 0.3% | 74.9% | 298 ms | $0 |
| SameSalt v3, rules only (LLM off, in-process, no network) | 80.3% | 0.3% | 74.4% | 289 ms | $0 |
| SameSalt v3.1, rules only (LLM off, in-process, no network) | 80.3% | 0.3% | 74.4% | 427 ms | $0 |
| SameSalt v3.2, rules only (LLM off, in-process, no network) | 80.3% | 0.3% | 74.4% | 373 ms | $0 |
| v1 on Fly.io: tool loop | 87% | 0.3% | 83.3% | 3237 ms | $0.000589 |
| v2 on Fly.io: prefetch | 88% | 0.7% | 84.2% | 1782 ms | $0.000398 |
| Drill, v2 on Fly.io: LLM switched off | 80.7% | 0.3% | 74.9% | 258 ms | $0 |
| v2 on Infriqa: prefetch | 87.7% | 0.3% | 84.2% | 1999 ms | $0.000393 |
| v3 on Infriqa: tool loop | 86.7% | 0.3% | 83.3% | 3767 ms | $0.000618 |
| v3 on Infriqa: prefetch | 87.7% | 0.3% | 84.2% | 2138 ms | $0.000427 |
| Drill, v3 on Infriqa: LLM switched off | 80.3% | 0.3% | 74.4% | 599 ms | $0 |
| v3.1 on Infriqa: prefetch (current, primary host) | 88% | 0.3% | 84.7% | 2174 ms | $0.000425 |

¹ Unsafe: a product shown as SAME that is not a gold match. This is the number that matters most.

- **vs LLM alone (B2):** the same model, handed the whole list, gets 45.7% correct and 11.3% unsafe.
- **Tool loop → prefetch (an operate-driven change):** first measured on Fly.io (v1 → v2), then re-measured with v3 on Infriqa by switching the resolver strategy on the same deployment:
  - Fly.io, v1 → v2: p50 3237 → 1782 ms (-44.9%), cost $0.000589 → $0.000398 (-32.4%), model calls 2.03 → 1.17
  - Infriqa, v3 loop → prefetch: p50 3767 → 2138 ms (-43.2%), cost $0.000618 → $0.000427 (-30.9%), model calls 2.08 → 1.23, correct 86.7% → 87.7%
- **Chaos drills:** with the model switched off in production, the app falls back to the rules resolver and stays safe. On Fly.io (v2): 80.7% correct, 0.3% unsafe, p50 258 ms. On Infriqa (v3): 80.3% correct, 0.3% unsafe, p50 599 ms. Both at $0 model cost.
- **v3 vs v2, rules only:** 80.7% → 80.3% correct. The v3 fixes target cases a fresh tester found (release-type mix-ups, typos, strengths only in the composition, generic names, course length); they are rare in the synthetic set, and each has a unit test in [tests/test_core.py](tests/test_core.py).
- **v3.1:** fixes from an outside review (gastro-resistant PPIs on the Jan Aushadhi side, metoprolol succinate 47.5 mg = 50 mg ER, dose parsing, narrow-therapeutic-index cautions, salt-name typos). Held-out replay on Infriqa: 88% correct, 0.3% unsafe, 84.7% found. While it ran, the app still reported its version as "v3" (the image's default version label was not bumped); the code was commit 9494870 (`ops/releases.jsonl`).

Latency was measured from Helsinki against the deployed apps, so it includes the network (Infriqa runs in Azure eastus, Fly.io in Singapore). Cost is what the LLM gateway booked; it varies with the provider's prompt-cache hits.

The demo video was re-recorded on the live v3.2 app on 4 Dec 2026. It quotes the v3.1 replay on Infriqa (88% correct, 0.3% unsafe) and, for the prefetch change and the first drill, the Fly.io v1 → v2 rows above.

### Reproduce

```sh
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt pytest
gunzip -k data/raw/indian_medicine_data.csv.gz
python3 pipeline/build_catalog.py data/raw/janaushadhi_products_2026-12-03.csv data/build/ja_structured.jsonl data/raw/indian_medicine_data.csv data/catalog.sqlite
pytest -q
GOLD=test_gold.json python3 eval/run.py rules eval/results/test_rules_v3_1.json      # no key needed
GOLD=test_gold.json python3 eval/run.py b1 eval/results/test_b1.json
GOLD=test_gold.json python3 eval/run.py url:https://infriqa-hello-dev.infriqa.ai:prefetch /tmp/live.json   # counts as web traffic without OPS_KEY
LLM_API_KEY=... GOLD=test_gold.json python3 eval/run.py b2 eval/results/test_b2.json  # any OpenAI-compatible endpoint via LLM_BASE_URL
python3 scripts/make_numbers.py
```

The eval sets are rebuilt with `eval/make_set.py` (seeds 7 and 11) and labelled with `eval/label_gold.py`. Live replays are paced to the gateway's 30 requests/min. With the deployment's `OPS_KEY` they are tagged `source=eval` and show on `/ops` under "All traffic" but not in the web-page objectives; without the key a request always counts as web traffic.

## Architecture

![architecture](docs/architecture.png)

**Build time (offline, in the repo)**
- An LLM batch (Claude Opus 5.5) turns each Jan Aushadhi generic name into salts, strengths, form and release. The output is checked in code: every strength must literally appear in the name.
- A normaliser handles:
  - salt spellings and counter-ions (cefuroxime axetil → cefuroxime)
  - per-5 ml syrups
  - dispersible tablets
  - "PPIs are always gastro-resistant"
  - "metoprolol succinate is always extended-release"
- `pipeline/build_catalog.py` writes `catalog.sqlite` with an FTS5 brand index and a precomputed key per brand. The Docker build runs it, so the image is reproducible from the repo.

**Request path**
- FastAPI `/api/match` → Reader (vision LLM, photos only) → dose parser → generic-name path → line cache → resolver agent → matcher → guard → pricer.
- The resolver agent (gpt-6-luna through an OpenAI-compatible gateway):
  - has the tools `search_brand(q)` and `answer(items)`
  - with the `prefetch` strategy (default since v2), the first search for every line runs *before* the model call; `loop` lets the model drive every search
  - any brand id the search did not return is rejected
  - on timeout, error or 429 it falls back to a strict rules resolver
- Typed lines are cached per line.

## Operate

- **Telemetry**, one row per request: latency, tokens, cost, fallback, cache hit, version, strategy, source (web / eval / drill / canary). A request is tagged anything but web only when it carries the deployment's `OPS_KEY`, so outside traffic cannot move itself out of the objectives. Stored in Infriqa's managed Postgres (`DATABASE_URL`), or SQLite on the Fly.io backup.
- **[/ops](https://infriqa-hello-dev.infriqa.ai/ops)** shows the service objectives with OK/Breach stamps, live p50/p95, error and fallback rates, cost per prescription, a table by version/strategy/source, the bundled eval table and the change log. Also `/metrics` (Prometheus text with HELP/TYPE; the version label is the running version, and the figures cover all of the last hour's requests), `/readyz` and `/healthz`. Nothing scrapes `/metrics` yet and there is no alerting: the canary runs inside every release, and the objectives are read on `/ops`.
- **Releases** go through [scripts/release.sh](scripts/release.sh): unit tests → rules-only eval gate (≥78% correct, ≤1.5% unsafe on the dev set) → Infriqa deploy through its deploy API → Fly.io deploy → canary on both hosts → one JSON line appended to [ops/releases.jsonl](ops/releases.jsonl). Releases v3 and v3.1: gate 83.7% / 0.3%, canary passed on both hosts.
- **Canary** ([scripts/canary.sh](scripts/canary.sh)): readiness, then a known prescription that must return three exact codes in under 15 s, and must not come from the fallback path. It reports the wake time and the match time separately.
- **GitHub Actions is blocked on this account by a billing lock.** The [ci.yml](.github/workflows/ci.yml) and [canary.yml](.github/workflows/canary.yml) workflows are kept for reference with manual triggers only, so they don't fail on every push; `release.sh` runs the same steps.
- **Change log** of diagnoses, fixes and measured effects: [app/static/changelog.json](app/static/changelog.json), also on `/ops`.

**Service objectives** (web-page traffic of the deployed version, last 24 h, cache hits included) and what to do on a breach:

| Objective | On a breach |
|---|---|
| p95 latency under 6 s | Check the by-version row and the canary's wake vs match time. Cold starts show as wake time; slow matches point at the gateway. Confirm the strategy is `prefetch`. |
| Errors under 2% (photos we could not read are counted apart) | Check `/readyz` and the Infriqa overview. Redeploy the last good commit with `release.sh`. |
| Fallback to rules under 5% | `/api/ops` → `llm.disabled` must be false (Infriqa keeps env vars between deploys; `release.sh` resets `LLM_DISABLED=0`). Otherwise the gateway is failing or rate-limited. The app stays safe on rules meanwhile. |
| Model cost under $0.002 per prescription | Check model calls per prescription. Above ~1.3 means lines are going through the loop; switch back to `prefetch`. The gateway's $10 cap bounds the worst case. |

**Drill on Infriqa, 3 Dec 2026 10:27–10:49 UTC:** redeployed with `LLM_DISABLED=1` through the deploy API, replayed the held-out set (80.3% correct, 0.3% unsafe), redeployed. The restore deploy left the model off, because Infriqa keeps environment variables from earlier deploys. The next release set `LLM_DISABLED=0` explicitly; since then `release.sh` always sets it and the canary fails if the answer came from the fallback path. During the drill /ops showed the fallback share of all traffic rising, as expected:

![drill on /ops](docs/infriqa/drill_ops.png)

**Security and cost**
- Content-Security-Policy allows scripts only from the app's own `/static/` path. Infriqa's edge adds inline scripts and a Google Tag Manager script served from the same domain; the policy blocks all of them, so nothing third-party runs on the page on either host.
- 30 requests/min per client IP, read from the edge's own header (`cf-connecting-ip` on Infriqa, `fly-client-ip` on Fly.io), never from `X-Forwarded-For`, which a client can set. 4 MB photo limit, 2,000-character text limit.
- IPs and photos are never stored. Typed text is logged for diagnostics.
- The LLM gateway has a hard $10 cap and 30 requests/min.

## Built with Infriqa vs other tools

| Stage | What Infriqa did | Evidence |
|---|---|---|
| Design | Studio's Orchestrator read the GitHub repo and drew a first-pass architecture: SameSalt Backend (Python / FastAPI) reading a PostgreSQL database. It also generated Terraform files and a deploy checklist. Those files were not used; the full diagram above is drawn by hand. | [studio_architecture.png](docs/infriqa/studio_architecture.png) |
| Build | Infriqa Managed builds the repo's own Dockerfile in Azure Container Registry and deploys it to Azure Container Apps (eastus) on the Free plan. Its deploy report says it "auto-fixed container build config" on its side; the repo was not changed. Every release goes through Infriqa's deploy API from `release.sh`. | [build_logs.png](docs/infriqa/build_logs.png) |
| Operate | Infriqa injects a managed Postgres `DATABASE_URL`, so the telemetry behind `/ops` survives redeploys. The loop vs prefetch measurement, the chaos drill and release v3 all ran on Infriqa. The LLM key and base URL are Infriqa secrets; the drill switch is an Infriqa environment variable set per deploy. App Intelligence and the overview page are used for health and findings. | [overview.png](docs/infriqa/overview.png), [app_intelligence.png](docs/infriqa/app_intelligence.png), [drill_ops.png](docs/infriqa/drill_ops.png) |

Notes from using it, kept as they happened:
- The app is named `infriqa-hello` because the Free plan allows one active managed app. I first deployed a test app under that name and could not delete it: there is no delete button, and the delete endpoint returned a server error. So the test app's repo, `ToukoUrsin/infriqa-hello`, is a mirror of this repository, pushed on every commit, and the app is built from it.
- The Free plan has no deploy key, so `release.sh` uses the signed-in account's ID token, the same call the console's Rebuild button makes.
- App Intelligence detected the stack as Node.js and listed `NODE_ENV` and `PORT` as missing secrets. The app is Python, and those findings don't apply. After that scan, deploys were refused until both had values, so `NODE_ENV=production` (unused) and `PORT=8080` (what the Dockerfile listens on) are set. Its "plaintext secret" finding is about the `DATABASE_URL` that Infriqa injects itself.
- Environment variables persist across deploys (see the drill above).
- Infriqa's runtime log stream says it is "not available in this release", so runtime monitoring relies on the app's own `/ops`, `/metrics` and the canary.

| Part | Tool |
|---|---|
| App code, pipeline, eval, UI | Written in this repo with AI coding agents (Claude) |
| Build-time structuring and gold labels | Claude Opus 5.5 |
| Runtime model | gpt-6-luna through an OpenAI-compatible gateway with a spend cap |
| Primary host | Infriqa Managed (Azure Container Apps, eastus), managed Postgres for telemetry |
| Backup host, same image | Fly.io (Singapore), one shared-cpu-1x 512 MB machine, scales to zero |
| Release and canary | `scripts/release.sh`, `scripts/canary.sh` (GitHub Actions is blocked by an account billing lock) |

## What is real, synthetic or simulated

- **Real:**
  - the official Jan Aushadhi product list and MRPs (fetched 3 Dec 2026)
  - brand names, compositions and prices from the Indian Medicine Dataset (MIT licence, scraped from 1mg around 2023)
  - every LLM call and every latency and cost figure, measured on the deployed apps
  - the chaos drills, real switches in production
- **Synthetic:**
  - the eval lines (generated from real brand names with typing noise)
  - the gold labels (an LLM, not pharmacists)
  - the sample prescription photo used in the demo
- **Not claimed:**
  - no real patients or users
  - no partnerships
  - no clinical validation

## Limits

- The brand list is a 2023 snapshot of about 254k names. Some common brands are missing from it (for example Shelcal, Becosules, Neurobion Forte, Liv 52); those lines show as not found. Some resolve to a near namesake instead: "Crocin 650" can come back as Crocin Pain Relief (paracetamol + caffeine), shown as CHECK with the extra words named.
- Only 144,078 of 253,973 brand records have a complete composition. In the rest the source cut multi-salt compositions to two ingredients, so a match there is shown as CHECK, never SAME.
- Doses in units (insulin, "Lantus 10 units") are not priced, and insulin pack forms (vial, cartridge, pen) are not compared: such lines stay CHECK.
- Brand prices are from about 2023. Jan Aushadhi MRPs are current. Kendra stock is not known.
- 1,727 of 2,453 Jan Aushadhi products got a full key (1,693 distinct keys; some products share one). The rest (devices, nutraceuticals, ambiguous names) are never matched.
- The eval is synthetic with LLM gold labels. Photo reading was checked only on a computer-generated sample image, not on real photos or handwriting.
- Cold starts: both hosts scale to zero, so the first request after idle has taken 19–27 s on Infriqa, with a blank page until it answers.
- On Fly.io, telemetry lives in SQLite on the machine and resets when it scales to zero.
- This is not medical advice. Switching should go through a pharmacist or doctor.

## Licence

MIT, see [LICENSE](LICENSE). Data: Jan Aushadhi product list (Government of India, public), Indian Medicine Dataset (MIT).

Built by Touko Ursin with AI agents (Claude).
