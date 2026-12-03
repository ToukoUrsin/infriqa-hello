# SameSalt

Type or photograph an Indian prescription; SameSalt finds the Jan Aushadhi generic with the same salts, strength, form and release, and shows what you save per month.

**Live:** https://hk-infriqa-design-build-o.fly.dev · ops view: https://hk-infriqa-design-build-o.fly.dev/ops
**Also on Infriqa:** INFRIQA_URL

![SameSalt](docs/screen.png)

## The problem

India's Jan Aushadhi scheme (PMBJP) sells 2,453 generic medicines through government Kendras, usually far cheaper than the branded equivalents. A patient holding a prescription for "Glycomet GP 2, Telma 40, Rosuvas 10" cannot easily tell which Jan Aushadhi product is the *same* medicine: brand names hide the salts, Jan Aushadhi names list salts with different spellings and counter-ions, and a near miss (plain vs gastro-resistant, immediate vs extended release, a third hidden ingredient) is a different medicine.

## What SameSalt does

1. Reads the prescription: typed lines, or a photo read by a vision model.
2. Parses the dose (1-0-1, BD, OD, "x 30 days") deterministically.
3. A resolver agent maps each messy brand line to a brand record using a search tool over 253,973 Indian brands.
4. A deterministic matcher compares a canonical key, `salts@strength # form # release`, against the Jan Aushadhi list, and stamps each line:
   - **SAME**: identical salts, strengths, form and release.
   - **CHECK**: a close product exists, but the coating differs or the brand record may be missing an ingredient. Ask the pharmacist.
   - **NONE**: no Jan Aushadhi product has these salts at this strength.
   - **UNRESOLVED**: the brand could not be identified.
5. It prices both per unit, then multiplies by the dose and 30 days.

The language model only ever *identifies* the brand. Whether two medicines are the same is decided by code, never by the model.

The prefilled example prescription gives 4 SAME and 1 CHECK. Monthly cost is ₹1,823 branded vs ₹223 at Jan Aushadhi, a saving of ₹1,600 (`numbers.json → flagship`). Brand prices are about 2023 values.

## Results (held-out test set)

Every number below comes from [numbers.json](numbers.json), which [scripts/make_numbers.py](scripts/make_numbers.py) writes from `eval/results/*.json`.

The test set has 300 synthetic, noisy typed lines, grouped into 60 prescriptions of 5 lines each. They are generated from real brand names with typos, dose notation and `Tab.` prefixes, and use brands disjoint from the dev set.

The gold labels come from Claude Opus 5.5, given the full Jan Aushadhi list and blind to every method. Pharmacists did not check them.

| Method | Correct | Unsafe¹ | Found when one exists | p50 latency | Model cost / prescription |
|---|---|---|---|---|---|
| B1: fuzzy salt-name search of the JA list | 41% | 59% | 57.2% | — | — |
| B2: LLM alone, whole JA list in the prompt (gpt-6-luna) | 45.7% | 11.3% | 32.1% | — | $0.000233 |
| SameSalt, rules only (LLM off, in-process, no network) | 80.7% | 0.3% | 74.9% | 298 ms | $0. |
| SameSalt v1 live: tool loop | 87% | 0.3% | 83.3% | 3237 ms | $0.000589 |
| SameSalt v2 live: prefetch (current) | 88% | 0.7% | 84.2% | 1782 ms | $0.000398 |
| Drill: v2 live with LLM switched off | 80.7% | 0.3% | 74.9% | 258 ms | $0. |

¹ Unsafe: a product shown as SAME that is not a gold match. This is the number that matters most.

- **vs LLM alone (B2):** the same model, handed the whole list, gets 45.7% correct and 11.3% unsafe. SameSalt v2 gets 88% correct and 0.7% unsafe.
- **v1 → v2 (an operate-driven change):**
  - p50 latency 3237 → 1782 ms (-44.9%)
  - model cost per prescription $0.000589 → $0.000398 (-32.4%)
  - model calls per prescription 2.03 → 1.17
  - accuracy 87% → 88%
- **Chaos drill:** with the LLM switched off in production, the app fell back to the rules resolver. It stayed up at 80.7% correct and 0.3% unsafe, with p50 258 ms and $0 model cost.

Latency was measured against the deployed app from Helsinki, so it includes the network. Cost is what the LLM gateway booked; it varies with the provider's prompt-cache hits.

### Reproduce

```sh
python3 -m venv .venv && . .venv/bin/activate && pip install -r requirements.txt pytest
gunzip -k data/raw/indian_medicine_data.csv.gz
python3 pipeline/build_catalog.py data/raw/janaushadhi_products_2026-12-03.csv data/build/ja_structured.jsonl data/raw/indian_medicine_data.csv data/catalog.sqlite
pytest -q
GOLD=test_gold.json python3 eval/run.py rules eval/results/test_rules.json          # no key needed
GOLD=test_gold.json python3 eval/run.py b1 eval/results/test_b1.json
GOLD=test_gold.json python3 eval/run.py url:https://hk-infriqa-design-build-o.fly.dev:default eval/results/test_live_v2.json
LLM_API_KEY=... GOLD=test_gold.json python3 eval/run.py b2 eval/results/test_b2.json  # any OpenAI-compatible endpoint via LLM_BASE_URL
python3 scripts/make_numbers.py
```

The eval sets are rebuilt with `eval/make_set.py` (seeds 7 and 11) and labelled with `eval/label_gold.py`.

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
- FastAPI `/api/match` → Reader (vision LLM, photos only) → dose parser → resolver agent → matcher/checker → pricer.
- The resolver agent (gpt-6-luna through an OpenAI-compatible gateway):
  - has the tools `search_brand(q)` and `answer(items)`
  - in v2, the first search for every line runs *before* the model call
  - any brand id the search did not return is rejected
  - on timeout, error or 429 it falls back to a strict rules resolver
- Typed lines are cached per line.

**Operate**
- Telemetry, one row per request: latency, tokens, cost, fallback, cache hit, version, source (web / replay / drill / canary). It is stored in Postgres when `DATABASE_URL` is set, otherwise SQLite.
- `/ops` shows live p50/p95, error and fallback rates, cost per prescription, per-version latency, the bundled eval table and the change log.
- `/metrics` (Prometheus text) and `/readyz` (the catalogue and telemetry store answer, and the LLM is configured).
- CI ([ci.yml](.github/workflows/ci.yml)) builds the catalogue, runs the tests and fails if rules-only accuracy drops below 78% or unsafe rises above 1.5% on the dev set.
- A canary ([canary.yml](.github/workflows/canary.yml)) runs every 6 h: readiness plus a known prescription that must return three exact codes in under 15 s, cold start included.
- The change log of diagnoses and fixes, with measured effects: [app/static/changelog.json](app/static/changelog.json), also shown on `/ops`.

**Security and cost**
- CSP self-only, no third-party scripts or trackers.
- 20 requests/min per IP, 4 MB photo limit, 2,000-character text limit.
- IPs and photos are never stored. Typed text is logged for diagnostics.
- The LLM gateway has a hard $10 cap and 30 requests/min.
- The machine scales to zero when idle.

## Built with Infriqa vs other tools

INFRIQA_SECTION

| Part | Tool |
|---|---|
| App code, pipeline, eval, UI | Written in this repo with AI coding agents (Claude) |
| Build-time structuring and gold labels | Claude Opus 5.5 |
| Runtime model | gpt-6-luna through an OpenAI-compatible gateway with a spend cap |
| Primary hosting used for the measurements | Fly.io (Singapore), one shared-cpu-1x 512 MB machine, scales to zero |
| CI and canary | GitHub Actions |

## What is real, synthetic or simulated

- **Real:**
  - the official Jan Aushadhi product list and MRPs (fetched 3 Dec 2026)
  - brand names, compositions and prices from the Indian Medicine Dataset (MIT licence, scraped from 1mg around 2023)
  - every LLM call and every latency and cost figure, measured on the deployed app
  - the chaos drill, a real switch in production
- **Synthetic:**
  - the eval lines (generated from real brand names with typing noise)
  - the gold labels (an LLM, not pharmacists)
  - the sample prescription photo used in the demo
- **Not claimed:**
  - no real patients or users
  - no partnerships
  - no clinical validation

## Limits

- Only 144,078 of 253,973 brand records have a complete composition. In the rest the source cut multi-salt compositions to two ingredients, so a match there is shown as CHECK, never SAME.
- Brand prices are from about 2023. Jan Aushadhi MRPs are current. Kendra stock is not known.
- 1,727 of 2,453 Jan Aushadhi products got a full key. The rest (devices, nutraceuticals, ambiguous names) are never matched.
- Photo reading was checked on a printed sample, not on handwriting.
- On Fly.io, telemetry lives in SQLite on the machine and resets when it scales to zero. On Infriqa it uses managed Postgres.
- This is not medical advice. Switching should go through a pharmacist or doctor.

## Licence

MIT, see [LICENSE](LICENSE). Data: Jan Aushadhi product list (Government of India, public), Indian Medicine Dataset (MIT).

Built by Touko Ursin with AI agents (Claude).
