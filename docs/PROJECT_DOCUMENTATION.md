# UC-13 Unified Finance, Operations & Demand Planning Platform: project documentation

App: https://stryker-uc13-finance-demand-7474646946702553.aws.databricksapps.com · workspace `fevm-serverless-stable-bico5u`
· all data synthetic (deterministic seed 1313), Stryker-style hierarchy and SKUs, no real Stryker data.

## 1. What it does (requirement map)

| Requirement | Where | How |
|---|---|---|
| §5.1 central submission | Submit & Track | Upload with reporting month, category, scope, file name, submitter (request identity), timestamp, version (per period), status. Original kept in the UC volume; processing starts on upload. |
| §5.2 automated cleansing | `workbook.cleanse` | The Office Script, automated: every worksheet rebuilt as a replacement sheet of evaluated (cached) values, originals dropped from the working copy, replacements renamed to the original names. Formula errors and formulas without a cached value are flagged; approved blank rules applied (data sheets: interior / leading blank rows and blank columns removed and logged, trailing trimmed; informational sheets such as Cover keep their layout); a per-sheet numeric checksum proves values were not changed. Cleansed copy stored next to the original. |
| §5.3 validations | `workbook.validate`, Validation & Exceptions | All 12 checks (file format, worksheet availability, worksheet naming, column headers, duplicate columns, data types, formula errors, mandatory fields, reporting period, duplicate records, empty worksheets, duplicate submissions) plus mapping validation and a Finance Summary tie-out. CRITICAL / HIGH block publication. |
| §5.4 mapping repository | Mapping Management, `mapping.py` | 83 approved entries across 10 types (headers, measures/KPIs, worksheet A/B/P classification, region, country, market, franchise, BU, product hierarchy, Base/NPI) incl. historical names ("Surgical Instruments", "Joint Repl.", "Deutschland"). Approved aliases are recognised automatically; unknown / renamed / conflicting values become PENDING proposals with a suggested target (string + token similarity) routed to the mapping owner, who approves, overrides the target or rejects with a reason. One live alias per (type, value) is enforced by a partial unique index. Every change is in `mapping_change`. |
| §5.5 exception feedback | Exception report, Notifications | Each finding carries file, period, worksheet, column / measure, cells, description, expected, received, severity, recommended action. Feedback e-mail to the submitter + Teams card to Finance via the outbox; CSV export of the report. Resubmission as a new version supersedes the earlier one and resolves its issues; "Re-validate" re-runs a stored submission against the current mappings. |
| §6 integration | `pipeline.standardize`, gold | Every bronze dataset conformed through the approved mapping snapshot. Grain kept: finance at country x BU x month, products aggregated UP to that grain before meeting finance, inventory at BU (never allocated to countries), adjustments at market x franchise x BU (no SKU). |
| §7 KPIs | KPI Performance | All 13 KPIs vs Actual / Budget / Projection / PY (or year start / prior month / target where that is the applicable comparison), MTD / QTD / YTD / FY, drill by region, country, franchise, BU. |
| §8.1-§8.6 | Demand vs Financial (+ Quarterly), Plan Evolution & Drivers, Base vs NPI & Adjustments | YTD, ROY, FY outlook, variances, YoY, ASP; quarterly phasing; L0/L1/L2 with cutoffs, revenue / volume / ASP, monthly / cumulative; decomposition waterfall; equivalent-period Base vs NPI; with / without adjustments. |
| §9 calculations | `uc13/calc.py` | One implementation used by the job, the API and the fallback; golden vectors in `tests/golden/calc_vectors.json`; definitions published to `silver_ref_kpi_definition`. |
| §10 DQ | DQ & Reconciliation, `gold.build` | 15 checks per publish (12 §10 checks, financial outlier and cross-reporting splits). |
| §11 downstream | job `stryker-uc13-finance-demand-publish` | Triggered by the app after successful validation; idempotent; gold written only if no CRITICAL check fails (last good data retained, freshness shown on every page); completion / failure notifications. |
| §12 monitoring | Monitoring & Audit | Latest files, period/version, stage statuses (cleanse, format, mapping, DQ, publish), DQ results, open exceptions, runs, readiness, last published period, dataset freshness + owner certification, history. |
| §13 scenario | `scripts/e2e_scenario.py` | Executed on the deployed app (evidence in §6 below and `docs/e2e_evidence.txt`). |
| §16 five questions | Readiness & Performance (home) | Q1 readiness verdict with blockers and notes; Q2 KPIs vs targets; Q3 FY outlook vs budget / projection / LRFP; Q4 L2 -> L1 -> L0; Q5 drivers waterfall. |

Screens (sidebar order): How It Works · Readiness & Performance · Submit & Track · Validation & Exceptions · Mapping
Management · KPI Performance · Demand vs Financial (+ Quarterly) · Plan Evolution & Drivers · Base vs NPI & Adjustments
· DQ & Reconciliation · Monitoring & Audit · Notifications · Data Model (ER) · Admin.

## 2. Architecture

```
Finance (Excel) --upload--> App (FastAPI + React) --original / values-only copy / manifest--> UC volume
                               |  cleanse + validate + map (uc13.workbook / mapping)
                               v
                    Lakebase (app SP owns schema): submissions, events, checks, issues, mapping repository +
                    approvals, outbox, dataset registry, roles, audit, publish runs
                               |  passes -> jobs.run_now(manifest with approved mapping snapshot)
                               v
ERP / IBP / Anaplan / MDG extracts -> bronze --(approved mappings)--> silver --(§9 calc + §10 checks)--> gold
                               serverless job: land -> conform_build_check -> record_outcome (run_if ALL_DONE)
                               |  ops_publish_runs + gold_dq_results
                               v
          app reconciler (background, 15 s) -> Lakebase status, completion / failure notifications
```

- **Read path, one choke point per store:** Lakebase reads fall back to the seeded in-memory store; UC reads (SQL
  warehouse, cached 120 s, invalidated on publish) fall back to an in-process synthetic baseline computed with the
  same pipeline and gold code. Responses carry `source` (`lakebase`, `warehouse`, `synthetic`) and pages show a source
  pill (amber when synthetic). A safety handler makes every GET answer 200. Writes fail loudly (400 / 403 / 404 /
  409 / 503).
- **Ownership:** the app SP creates and owns the Postgres schema at startup (idempotent DDL + seed-if-empty) and
  grants SELECT to `databricks_superuser` for inspection. UC tables are written only by the publish job (runs as the
  deployer); the app SP has `SELECT` and volume `READ/WRITE` only.
- **Identity & roles:** `X-Forwarded-Email`; deployer = bootstrap admin through `BOOTSTRAP_ADMINS` (bundle variable
  `${workspace.current_user.userName}`) or the app creator; admins grant / revoke roles in-app (audited,
  last-admin guard) and can "View as" any role (`X-View-As-Role`, honoured for admins only).

| Role | Can |
|---|---|
| Finance submitter | upload / resubmit, re-validate, waive non-blocking issues, certify owned datasets |
| Mapping owner | approve / override / reject proposals (reason required for override / reject), add or retire aliases |
| Demand planner | analytics, certify the demand datasets it owns (plan, adjustments, backorders, NPI, planning performance) |
| Reporting / Admin | everything above + publish / retry, roles, rules, resend, demo reset |
| (no role) | read-only viewer |

## 3. Data model (row counts on the deployed workspace after the §13 run)

Unity Catalog `serverless_stable_bico5u_catalog.stryker_uc13_finance_demand` (40 tables, every table and column
commented): bronze 13 (finance pack rows 72, sales FY25 96 / FY26 72, demand plan 96, adjustments 36, budget 72,
LRFP 18, inventory 50, E&O 50, backorders 72, planning performance 27, product master 5, NPI register 2), silver 17
(geography 4, product 5, calendar 24, mapping snapshot 83, KPI definitions 26, finance actuals FY25 72 / FY26 54,
budget 72, projection 72, LRFP 18, sales 96 / 72, demand plan 96, adjustments 36, inventory position 50, backorders 72,
planning performance 27), gold 10 (business performance monthly 72, ops monthly 30, quarterly 24, annual 6, plan
evolution 72, outlook by BU x segment 21, decomposition 54, adjustment analysis 30, DQ results 60, publish runs 4).

Lakebase `databricks_postgres.stryker_uc13_finance_demand` (12 tables): app_user_role 1, role_audit 1, submission 6,
submission_event 39, validation_check 84, validation_issue 15, mapping_entry 85, mapping_change 7,
notification_outbox 16, audit_log 12, dataset_registry 14, publish_run 4.

Compact hierarchy (100-row cap): 2 regions (Americas, EMEA), 4 countries / markets (US, Canada, Germany/DACH, UK/UKI),
2 franchises (Orthopaedics; MedSurg & Neurotechnology), 3 BUs (Joint Replacement, Trauma & Extremities,
Instruments), 5 SKUs (2 NPI: Insignia hip, Gamma4 nail) and 8 planning items (market x SKU). Large datasets are split
by fiscal year (sales, finance actuals) rather than exceeding the cap. Retention keeps runtime growth bounded:
landed pack rows for the last two periods, DQ results for six runs, publish runs 50, per-check validation rows for
the six most recent submissions; the Admin demo reset restores the baseline.

The ER explorer (Data Model page, `GET /api/data-model`) shows Architecture -> Domains -> Entities -> Columns with
systems of record outside the boundary, 14 declared domains (every table in exactly one), 32 declared logical FKs
validated against the specs, declared primary keys, live row counts, SVG / PNG export.

## 4. Business rules

**Demo calendar.** Anchored on the September 2026 close like the §8.3 example: ERP sales closed through 2026-09; L0 =
October cycle (actual Jan-Sep, forecast Oct-Dec), L1 = September (Jan-Aug / Sep-Dec), L2 = August (Jan-Jul /
Aug-Dec). Finance is published through 2026-08 until the P09 pack passes. Wall-clock timestamps are real.

**Calibration.** The seed is calibrated to the requirement's illustrations, to the cent: L1 -> L0 start
$1,647,583,212.45, actualization -$4,712,330.18, base -$8,983,402.61, NPI +$214,577.91, other $0.00, end
$1,634,102,057.57 (displayed $1,647.6M / -4.7 / -9.0 / +0.2 / 0.0 / $1,634.1M); L0 / Q4 / MedSurg without adjustments
$109,738,415.27 + $6,891,204.66 = $116,629,619.93 ($109.74M / $6.89M / $116.63M). Finance actuals equal ERP sales by
country x BU x month (cross-reporting check). Built-in scenarios: Gamma4 supply-constrained backorders, NPI
under-forecasting, historical BU names in the budget extract, an aged pending header alias (SLA escalation).

**Decomposition (§8.4)** from submission P to N: actualization = actual - P plan (incl. adjustments) for months newly
completed between the cutoffs; base / NPI revision = N - P forecast over months still forecast in N, by item segment;
other planning adjustments = change in the product-less adjustments over those months. START and END are the two
full-year outlooks computed independently; residual = END - START - movements must be 0.00 (per BU and in total, and
START / END cross-checked against the plan-evolution table).

**Severity.** CRITICAL / HIGH block publication; MEDIUM / LOW can be waived with a reason; INFO is informational
(e.g. "recognised through an approved alias", blank rows removed). Formula errors in mandatory measure cells are
CRITICAL; errors propagated into derived / summary cells are MEDIUM.

**§10 checks (per publish):** source-to-output (cleansed workbook = silver = gold, cents), mapping completeness (every
coded value of every bronze dataset), duplicate validation, reporting period, financial values (+ ±25 % vs budget
warning), forecast-submission completeness (L0/L1/L2, consecutive cycles, every active item x forecast month),
adjustment reconciliation (base + adj = adjusted; every product-less record retained), forecast-movement
reconciliation, monthly-quarterly, quarterly-annual, cross-reporting (finance vs ERP, workbook budget vs approved
budget, one FY outlook across pages), data freshness.

**Readiness (Q1).** READY when the current period (a submitted period after the last published one, else the next
period once its ERP month is closed) has a published version, the latest publish run succeeded, all datasets are
fresh and the owners certified their datasets. Pending proposals not used by the published pack and a rejected newer
version are shown as notes, not blockers.

**Notifications.** Outbox with unique dedupe keys; e-mail via SMTP (`SMTP_HOST` ...) and Teams Adaptive Card via
`TEAMS_WEBHOOK_URL` when configured, otherwise `SIMULATED`. Rules: R1 mapping approval pending > 24 h reminder /
> 72 h escalation; R2 blocking exceptions > 48 h reminder / > 96 h escalation; R3 publish run > 30 min alert.

## 5. How to redeploy

```bash
cd ~/code/stryker-uc13-finance-demand
.venv/bin/python scripts/make_samples.py                                  # optional: regenerate the sample packs
DATABRICKS_CONFIG_PROFILE= .venv/bin/python scripts/setup_uc.py --reseed  # schema, volume, 40 tables, seed, history files, baseline manifest
(cd frontend && npm install && npx vite build)                            # writes app/static (included via sync.include)
databricks bundle deploy --profile fevm-serverless-stable-bico5u          # job + app resource
databricks jobs run-now 658105832236009 --profile fevm-serverless-stable-bico5u   # baseline publish (P08) builds gold
databricks bundle run uc13 --profile fevm-serverless-stable-bico5u        # deploy + start the app (SP creates and seeds its Lakebase schema)
DATABRICKS_CONFIG_PROFILE= .venv/bin/python scripts/setup_uc.py --skip-files --grant-sp <service_principal_client_id>
```
For a new workspace change the `targets.dev.workspace.host` and the catalog / warehouse / Lakebase variables in
`databricks.yml`. To replay the demo: Admin -> Reset demo (or `scripts/reset_demo.py`), then `scripts/e2e_scenario.py`.

## 6. Test results (2026-12-09)

| Suite | Result |
|---|---|
| pytest (offline: golden vectors, workbook §5.2-§5.5, pipeline / gold / DQ pass and failure paths, API contract with fakes incl. outages, roles, notifications, ER, hygiene) | **47 passed** |
| vitest (shell, readiness, decomposition, submit, exception report, mapping decision, KPI tiles, adjustments, ER adapter + canvas) | **11 passed** |
| TypeScript strict check (7.1.0-beta) | 0 errors |
| Live sweep of every `/api` GET with the OAuth bearer (`scripts/live_check.py`) | **30/30 200**, sources `lakebase` / `warehouse` / `app`, none synthetic |
| §13 scenario on the deployed app (`scripts/e2e_scenario.py`) | **PASSED** twice (second run after a live demo reset / rollback run) |
| Playwright smoke of every page + UI upload workflow (`scripts/e2e_playwright.py`) | **16/16 views, 0 app console errors**; duplicate re-upload rejected |
| Row counts (`scripts/row_counts.py`) | 40 UC + 12 Lakebase tables, all within 1-100 |

Trimmed §13 evidence (final deployment):
```
[1] FIN-2026-09-V1 VALIDATION_FAILED, 4 blocking / 11 findings
    Actuals | Unrecognized column header | Net Sales USD | Net Revenue USD | CRITICAL
    Budget | Invalid financial value | Numeric value | #REF! | CRITICAL
    Projection | Missing mandatory column | Reporting Month | Column not found | CRITICAL
    Finance Summary | Unmapped value | Approved franchise name (...) | Ortho & Spine | HIGH
[1] feedback in outbox: EMAIL to submitter + TEAMS to Finance [SIMULATED]
[2] demand planner approving -> HTTP 403; mapping owner APPROVED 'Net Revenue USD' -> 'Net Sales USD', REJECTED 'Ortho & Spine'
[3] FIN-2026-09-V2 PUBLISHING, 0 blocking; V1 SUPERSEDED, its issues RESOLVED
[4] publish run 548852278014516 SUCCEEDED after 127s: 8 gold tables refreshed; 15/15 checks passed
[5] KPI published_period 2026-08 -> 2026-09; DQ {pass 15, warn 0, fail 0}
[5] Waterfall L1 -> L0 (reconciles=True, residual 0.00): 1,647,583,212.45 / -4,712,330.18 / -8,983,402.61 / +214,577.91 / 0.00 / 1,634,102,057.57
[5] Adjustments L0/Q4/MedSurg: 109,738,415.27 + 6,891,204.66 = 116,629,619.93
[6] planner certified 5 datasets; readiness READY for 2026-09
[7] Lakebase: V1 SUPERSEDED, V2 PUBLISHED dq=PASS; mapping_change PROPOSE/APPROVE/REJECT; UC ops_publish_runs SUCCEEDED 15/0
```
Screenshots: `docs/screenshots/` (every page, ER levels, duplicate-upload workflow).

## 7. Found and fixed

| # | Found | Fix |
|---|---|---|
| 1 | Validator crashed (`_V.add() got multiple values for 'column'`) on rows with empty mandatory values (workbook test) | removed the duplicate keyword |
| 2 | `Identity.is_admin` returned `None` instead of `False` when the app-creator lookup failed (API contract test) | strict booleans |
| 3 | Finance Summary tie-out reported false mismatches when the Actuals Net Sales header was not recognised | tie-out only when the detail column resolved |
| 4 | Blank-row rules produced noise on the informational Cover sheet | layout-preserving rule for informational sheets |
| 5 | A pending header alias for a mandatory column was reported twice | one CRITICAL "Mapping awaiting approval" |
| 6 | After September published, readiness looked for an October pack (ERP not closed) | current period bounded by the ERP close |
| 7 | A rejected duplicate or an unrelated pending proposal turned a published period NOT READY | readiness blockers vs notes |
| 8 | Synthetic forecast accuracy was unrealistic (96 %) | item-level error spread widened (80-89 %) |
| 9 | How It Works edge labels clipped under the boxes | wider lanes, labels on cross-lane edges only |
| 10 | "All forecast months" on Adjustments silently fell back to Q4 | explicit `ALL` value |
| 11 | `validation_check` would exceed the 100-row cap after a few more uploads | retention: per-check rows for the six most recent submissions |
| 12 | recharts formatter typings failed the strict type-check | typed formatters |

## 8. Limitations and deviations

- E-mail and Teams are **simulated** (no SMTP server / webhook in the demo workspace); the adapters are implemented
  and unit-tested and switch on with `SMTP_*` / `TEAMS_WEBHOOK_URL`.
- No AI agent / chat and no Genie space: UC-13 asks for governed analytics, not NL Q&A, so the agentic layer does not
  apply; "Where it runs" says so.
- TypeScript 7.0.x is no longer served by the npm proxy (only 7.1.0-beta / 7.1.1-rc); the build uses Vite and the
  strict type-check ran with 7.1.0-beta.
- The volume is named `stryker_uc13_finance_demand_files` (the app prefix in UC identifier form; hyphens are not
  valid in UC names without quoting).
- Next-year budget is represented by the LRFP next-year target (no FY2027 AOP dataset in scope).
- Demo state after acceptance: P09 published (V2), plus a rejected duplicate V3 from the Playwright UI workflow.
