# Stryker UC-13: Unified Finance, Operations & Demand Planning Intelligence Platform

A Databricks App that takes Finance from "upload a workbook and run the Office Script by hand" to an exception-based
operating model: one submission point, automated values-only cleansing, 12 structure/format checks plus mapping
validation against a governed mapping repository, exception feedback to the submitter, owner approval of new terms,
resubmission, a guarded serverless publish job with 15 data-quality / reconciliation checks, and the financial,
operational and demand-planning analytics (KPIs, demand vs financial, quarterly, L0/L1/L2 evolution, a forecast-change
waterfall that reconciles to the cent, Base vs NPI, adjustments) on validated data.

- **App:** https://stryker-uc13-finance-demand-7474646946702553.aws.databricksapps.com
- **Publish job:** `stryker-uc13-finance-demand-publish` ([job 658105832236009](https://fevm-serverless-stable-bico5u.cloud.databricks.com/jobs/658105832236009))
- **Full documentation:** [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) (architecture, data model, business rules, redeploy, tests, found-and-fixed)
- **Workspace resources:** [CREATED_RESOURCES.md](CREATED_RESOURCES.md)
- **Requirement:** `~/code/stryker-usecases/requirements/uc13.md` (sections 1-16)

## Layout

| Path | What |
|---|---|
| `app/app.py` | Apps entry point (binds `DATABRICKS_APP_PORT`) |
| `app/uc13/` | Backend package: `calc.py` (§9, one implementation), `workbook.py` (§5.2-§5.5), `mapping.py` (§5.4), `pipeline.py` + `gold.py` (§6-§10), `services.py` (workflow), `server.py` (FastAPI), `store.py` (Lakebase / memory), `notify.py` (outbox + rules), `seed.py` (deterministic synthetic data) |
| `app/samples/` | Sample finance packs (formulas with cached values): clean P07/P08, P08 v1, **P09 v1 with the §5.5 issues**, **P09 v2 corrected** |
| `jobs/publish_job.py` | Serverless job: land -> conform / build / check -> record |
| `frontend/` | React 19 + Vite 8 + Tailwind v4 tokens + framer-motion + recharts + React Flow (ER explorer) |
| `scripts/` | `setup_uc.py` (schema, tables, seed, volume files), `make_samples.py`, `e2e_scenario.py` (§13 on the deployed app), `e2e_playwright.py`, `live_check.py`, `row_counts.py`, `reset_demo.py` |
| `tests/` | 47 offline pytest (golden vectors, workbook, pipeline/DQ, API contract with fakes, notifications, ER, hygiene) |
| `databricks.yml` | Bundle: the app (inline config, warehouse / job / postgres resources) and the job |

## Quick commands

```bash
uv venv --python 3.11 .venv && uv pip install --python .venv/bin/python --index-url https://pypi-proxy.dev.databricks.com/simple/ -r app/requirements.txt xlsxwriter pytest httpx
.venv/bin/python -m pytest tests -q                      # offline backend tests
cd frontend && npm install && npx vitest run && npx vite build && cd ..   # UI tests + build into app/static
databricks bundle deploy --profile fevm-serverless-stable-bico5u && databricks bundle run uc13 --profile fevm-serverless-stable-bico5u
.venv/bin/python scripts/e2e_scenario.py                 # §13 scenario on the deployed app (run scripts/reset_demo.py first to start from P08)
```
