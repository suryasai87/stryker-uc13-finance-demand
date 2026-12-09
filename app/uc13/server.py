"""FastAPI application: /api/* routes + the built React SPA.

Read path: ONE guarded choke point per store - Lakebase reads fall back to the seeded in-memory store, UC reads fall
back to the in-process synthetic baseline; either way the response says ``source: "synthetic"`` and read endpoints
never return 500. Writes go to Lakebase / the UC volume / the job and fail loudly (400 / 403 / 404 / 409 / 503).
"""
from __future__ import annotations

import logging
import pathlib
import threading
import time
from contextlib import asynccontextmanager
from typing import Callable

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles

from . import analytics as A
from . import datamodel, insights, links
from . import reference as R
from . import workbook as W
from .config import Config
from .lakebase_schema import LB_TABLES
from .mapping import MAPPING_TYPES
from .notify import RULES
from .platform import JobRunner, PlatformUnavailable, VolumeFiles, Warehouse, workspace_client_factory
from .roles import PERMISSION_LABELS, ROLES, Forbidden
from .sample_workbooks import DESCRIPTIONS, FILES
from .schema_spec import TABLES
from .services import BadRequest, NotFound, Services, seed_if_empty, seeded_memory_store
from .store import Conflict, PgStore, StoreUnavailable, jsonable

log = logging.getLogger("uc13.server")
APP_DIR = pathlib.Path(__file__).resolve().parents[1]
STATIC = APP_DIR / "static"
SAMPLES = APP_DIR / "samples"


class Ctx:
    def __init__(self, cfg: Config, store=None, files=None, jobs=None, uc=None, wc=None, fallback_store=None, fallback_uc=None):
        self.cfg = cfg
        self.wc = wc or workspace_client_factory(cfg)
        self.store = store if store is not None else PgStore(cfg, self.wc)
        self.files = files if files is not None else VolumeFiles(self.wc)
        self.jobs = jobs if jobs is not None else JobRunner(self.wc, cfg.publish_job_id)
        self.uc = uc if uc is not None else Warehouse(self.wc, cfg)
        self._fb_store, self._fb_uc = fallback_store, fallback_uc
        self.app_url = ""
        self.ready = False
        self.startup_error: str | None = None
        self._creator: str | None = None
        self._creator_checked = False
        self.svc = Services(cfg, self.store, self.files, self.jobs, self.uc)

    @property
    def fb_store(self):
        if self._fb_store is None:
            self._fb_store = seeded_memory_store(self.cfg)
        return self._fb_store

    @property
    def fb_uc(self):
        if self._fb_uc is None:
            from .platform import MemoryWarehouse
            self._fb_uc = MemoryWarehouse()
        return self._fb_uc

    def creator(self) -> str | None:
        if not self._creator_checked:
            self._creator_checked = True
            try:
                self._creator = self.wc().apps.get(name=self.cfg.app_name).creator
            except Exception:
                self._creator = None
        return self._creator

    def ops_read(self, fn: Callable):
        try:
            return fn(self.store), "lakebase", None
        except Exception as e:
            log.warning("lakebase read fell back: %s", e)
            return fn(self.fb_store), "synthetic", f"Lakebase unavailable ({type(e).__name__}); showing the labelled synthetic seed"

    def uc_read(self, fn: Callable):
        try:
            return fn(self.uc), "warehouse", None
        except Exception as e:
            log.warning("warehouse read fell back: %s", e)
            return fn(self.fb_uc), "synthetic", f"SQL warehouse unavailable ({type(e).__name__}); showing the labelled synthetic baseline"


def envelope(data, *sources_notes) -> dict:
    srcs = [s for s, _n in sources_notes]
    notes = [n for _s, n in sources_notes if n]
    src = "synthetic" if "synthetic" in srcs else "+".join(dict.fromkeys(srcs)) or "app"
    return {"source": src, "data": jsonable(data), "note": "; ".join(notes) or None}


def create_app(ctx: Ctx | None = None, background: bool | None = None) -> FastAPI:
    cfg = ctx.cfg if ctx else Config()
    ctx = ctx or Ctx(cfg)
    run_bg = cfg.background if background is None else background

    @asynccontextmanager
    async def lifespan(_app):
        if run_bg:
            threading.Thread(target=_loop, daemon=True, name="uc13-bg").start()
        else:
            _startup()
        yield

    app = FastAPI(title="Stryker UC-13 Finance, Operations & Demand Planning", version="1.0.0", lifespan=lifespan)
    app.state.ctx = ctx

    # ── startup: migrations + seed as the SP (owner), background reconciler ─────────────────────
    def _startup():
        for attempt in range(6):
            try:
                ctx.store.migrate()
                seed_if_empty(ctx.store, cfg, ctx.uc)
                ctx.ready, ctx.startup_error = True, None
                log.info("lakebase schema ready")
                return
            except Exception as e:
                ctx.startup_error = f"{type(e).__name__}: {e}"
                log.warning("startup attempt %s failed: %s", attempt + 1, e)
                time.sleep(5 * (attempt + 1))

    def _loop():
        _startup()
        last_rules = 0.0
        while True:
            try:
                if ctx.ready:
                    ctx.svc.reconcile()
                    if time.time() - last_rules > 300:
                        ctx.svc.notifier.evaluate_rules()
                        last_rules = time.time()
            except Exception as e:
                log.warning("background tick: %s", e)
            time.sleep(15)

    # ── errors ──────────────────────────────────────────────────────────────────────────────
    @app.exception_handler(Forbidden)
    async def _403(_r, e):
        return JSONResponse({"error": str(e)}, status_code=403)

    @app.exception_handler(BadRequest)
    async def _400(_r, e):
        return JSONResponse({"error": str(e)}, status_code=400)

    @app.exception_handler(NotFound)
    async def _404(_r, e):
        return JSONResponse({"error": str(e)}, status_code=404)

    @app.exception_handler(Conflict)
    async def _409(_r, e):
        return JSONResponse({"error": str(e)}, status_code=409)

    @app.exception_handler(StoreUnavailable)
    async def _503a(_r, e):
        return JSONResponse({"error": f"Lakebase unavailable: {e}"}, status_code=503)

    @app.exception_handler(PlatformUnavailable)
    async def _503b(_r, e):
        return JSONResponse({"error": str(e)}, status_code=503)

    @app.exception_handler(Exception)
    async def _safety(request: Request, e: Exception):
        log.exception("unhandled: %s", e)
        if request.method == "GET":   # reads never 500
            return JSONResponse({"source": "unavailable", "data": None, "note": f"{type(e).__name__}: {e}"}, status_code=200)
        return JSONResponse({"error": f"{type(e).__name__}: {e}"}, status_code=500)

    def ident(request: Request):
        email = request.headers.get("x-forwarded-email") or cfg.local_user or "anonymous"
        if not ctx.app_url:
            h = request.headers.get("x-forwarded-host")
            ctx.app_url = f"https://{h}" if h else str(request.base_url).rstrip("/")
            ctx.svc.app_url = ctx.svc.notifier.app_url = ctx.app_url
        return ctx.svc.identity(email, request.headers.get("x-view-as-role"), ctx.creator())

    # ── platform ────────────────────────────────────────────────────────────────────────────
    @app.get("/api/health")
    def health():
        return {"ok": True, "lakebase_ready": ctx.ready, "startup_error": ctx.startup_error, "app": cfg.app_name}

    @app.get("/api/me")
    def me(request: Request):
        i = ident(request)
        return {"source": "lakebase" if ctx.ready else "synthetic", "data": {**i.as_dict(), "roles_catalog": ROLES,
                                                                            "permission_labels": PERMISSION_LABELS}}

    @app.get("/api/platform/resources")
    def platform_resources():
        return {"source": "app", "data": links.resources(cfg, ctx.wc)}

    @app.get("/api/options")
    def options():
        return {"source": "app", "data": {**A.options(), "mapping_types": MAPPING_TYPES, "roles": ROLES,
                                          "template": W.template_requirements(), "checks": [{"code": c, "name": n, "requirement": r} for c, n, r in W.CHECKS],
                                          "periods": R.MONTHS, "demo_period": R.DEMO_PERIOD, "latest_actual_month": R.LATEST_ACTUAL_MONTH,
                                          "rules": RULES}}

    # ── UC gold readers ─────────────────────────────────────────────────────────────────────
    def uc_tables(*names):
        return ctx.uc_read(lambda uc: {n: uc.table(n) for n in names})

    def flt_of(request: Request) -> dict:
        q = request.query_params
        return {k: q.get(k) for k in ("region", "country", "franchise", "bu") if q.get(k)}

    @app.get("/api/kpis")
    def kpis(request: Request, month: str | None = None, view: str = "YTD", by: str = "region"):
        t, s, n = uc_tables("gold_business_performance_monthly", "gold_ops_performance_monthly")
        return envelope(A.kpis(t["gold_business_performance_monthly"], t["gold_ops_performance_monthly"], month, view, flt_of(request), by), (s, n))

    @app.get("/api/demand-financial")
    def demand_financial(request: Request, by: str = "franchise", adjusted: bool = True):
        t, s, n = uc_tables("gold_business_performance_monthly", "gold_annual_outlook")
        return envelope(A.demand_financial(t["gold_business_performance_monthly"], t["gold_annual_outlook"], flt_of(request), by, adjusted), (s, n))

    @app.get("/api/quarterly")
    def quarterly(request: Request, adjusted: bool = True):
        t, s, n = uc_tables("gold_quarterly_performance", "gold_annual_outlook")
        return envelope(A.quarterly(t["gold_quarterly_performance"], t["gold_annual_outlook"], flt_of(request), adjusted), (s, n))

    @app.get("/api/plan-evolution")
    def plan_evolution(request: Request, adjusted: bool = True):
        t, s, n = uc_tables("gold_plan_evolution_monthly", "gold_plan_outlook_bu")
        return envelope(A.plan_evolution(t["gold_plan_evolution_monthly"], t["gold_plan_outlook_bu"], flt_of(request), adjusted), (s, n))

    @app.get("/api/decomposition")
    def decomposition(request: Request, comparison: str = "L1_L0"):
        t, s, n = uc_tables("gold_forecast_decomposition")
        return envelope(A.decomposition(t["gold_forecast_decomposition"], comparison, flt_of(request)), (s, n))

    @app.get("/api/base-npi")
    def base_npi(request: Request):
        t, s, n = uc_tables("gold_plan_outlook_bu", "gold_forecast_decomposition")
        return envelope(A.base_npi(t["gold_plan_outlook_bu"], t["gold_forecast_decomposition"], flt_of(request)), (s, n))

    @app.get("/api/adjustments")
    def adjustments(request: Request, submission: str = "L0", quarter: str | None = "Q4"):
        t, s, n = uc_tables("gold_adjustment_analysis", "silver_forecast_adjustments")
        return envelope(A.adjustments(t["gold_adjustment_analysis"], t["silver_forecast_adjustments"], submission, None if quarter in (None, "", "ALL") else quarter, flt_of(request)), (s, n))

    @app.get("/api/dq")
    def dq():
        t, s, n = uc_tables("gold_dq_results", "ops_publish_runs")
        return envelope(A.dq(t["gold_dq_results"], t["ops_publish_runs"]), (s, n))

    def freshness_rows(uc):
        try:
            return uc.query(insights.FRESHNESS_SQL.format(fq=cfg.fq_schema))
        except PlatformUnavailable:
            raise
        except Exception:
            return []

    def synthetic_freshness(uc):
        if isinstance(uc, Warehouse):
            return freshness_rows(uc)
        st = uc.tables
        return [{"dataset_id": d, "latest": lat, "loaded_at": None, "row_count": len(st.get(tb, []))} for d, tb, lat in (
            ("actual_sales", "bronze_sales_fy2026", R.LATEST_ACTUAL_MONTH), ("demand_plan", "bronze_demand_plan", R.LATEST_ACTUAL_MONTH),
            ("adjustments", "bronze_forecast_adjustments", R.LATEST_ACTUAL_MONTH), ("budget", "bronze_budget", "2026-12"),
            ("lrfp", "bronze_lrfp", "2028-12"), ("inventory", "bronze_inventory", R.LATEST_ACTUAL_MONTH),
            ("eo_inventory", "bronze_eo_inventory", R.LATEST_ACTUAL_MONTH), ("backorders", "bronze_backorders", R.LATEST_ACTUAL_MONTH),
            ("planning_performance", "bronze_planning_performance", R.LATEST_ACTUAL_MONTH), ("product_master", "bronze_product_master", "2025-10-01"),
            ("npi", "bronze_npi_register", "2025-10-01"), ("finance_workbooks", "bronze_finance_workbook_rows", R.BASELINE_PUBLISHED_PERIOD),
            ("projection", "silver_fin_projection", "2026-12"), ("business_mapping", "silver_ref_business_mapping", None))]

    @app.get("/api/readiness")
    def readiness():
        ops, s1, n1 = ctx.ops_read(lambda st: {"subs": st.select("submission"), "issues": st.select("validation_issue", {"status": "OPEN"}),
                                                "maps": st.select("mapping_entry", {"status": "PENDING"}), "runs": st.select("publish_run"),
                                                "reg": st.select("dataset_registry", order_by="dataset_id")})
        uc, s2, n2 = ctx.uc_read(lambda u: {"monthly": u.table("gold_business_performance_monthly"), "ops": u.table("gold_ops_performance_monthly"),
                                            "annual": u.table("gold_annual_outlook"), "evo": u.table("gold_plan_evolution_monthly"),
                                            "seg": u.table("gold_plan_outlook_bu"), "dec": u.table("gold_forecast_decomposition"),
                                            "runs": u.table("ops_publish_runs"), "fresh": synthetic_freshness(u)})
        data = insights.readiness(ops["subs"], ops["issues"], ops["maps"], ops["runs"], uc, ops["reg"], uc["fresh"])
        return envelope(data, (s1, n1), (s2, n2))

    @app.get("/api/monitoring")
    def monitoring():
        ops, s1, n1 = ctx.ops_read(lambda st: {"subs": st.select("submission"), "issues": st.select("validation_issue"),
                                                "events": st.select("submission_event", order_by="event_id", desc=True, limit=60),
                                                "runs": st.select("publish_run"), "reg": st.select("dataset_registry", order_by="dataset_id")})
        uc, s2, n2 = ctx.uc_read(lambda u: {"runs": u.table("ops_publish_runs"), "dq": u.table("gold_dq_results"), "fresh": synthetic_freshness(u)})
        data = insights.monitoring(ops["subs"], ops["issues"], ops["events"], ops["runs"], uc["runs"], ops["reg"], uc["fresh"], uc["dq"])
        return envelope(data, (s1, n1), (s2, n2))

    # ── submissions ─────────────────────────────────────────────────────────────────────────
    @app.get("/api/submissions")
    def submissions():
        rows, s, n = ctx.ops_read(lambda st: sorted(st.select("submission"), key=lambda r: r["submitted_at"], reverse=True))
        return envelope(rows, (s, n))

    @app.get("/api/submissions/{sid}")
    def submission(sid: str):
        def f(st):
            try:
                return ctx.svc.submission_detail(sid, st)
            except NotFound:
                return None
        d, s, n = ctx.ops_read(f)
        if d is None:
            return JSONResponse({"error": f"submission {sid} not found"}, status_code=404)
        return envelope(d, (s, n))

    @app.post("/api/submissions")
    async def submit(request: Request, file: UploadFile = File(...), period: str = Form(...), notes: str = Form("")):
        i = ident(request)
        content = await file.read()
        return envelope(ctx.svc.submit(i, content, file.filename or "upload.xlsx", period, notes), ("lakebase", None))

    @app.post("/api/submissions/{sid}/revalidate")
    def revalidate(request: Request, sid: str):
        return envelope(ctx.svc.revalidate(ident(request), sid), ("lakebase", None))

    @app.post("/api/submissions/{sid}/publish")
    def publish(request: Request, sid: str):
        i = ident(request)
        sub = ctx.svc.get_submission(sid)
        return envelope(ctx.svc.publish(i, sid, retry=sub["status"] == "PUBLISH_FAILED"), ("lakebase", None))

    @app.post("/api/reconcile")
    def reconcile(request: Request):
        ident(request)
        return envelope({"completed": ctx.svc.reconcile()}, ("lakebase", None))

    @app.get("/api/submissions/{sid}/file")
    def submission_file(sid: str, kind: str = "original"):
        sub = ctx.svc.get_submission(sid)
        path = sub["cleansed_path"] if kind == "cleansed" else sub["original_path"]
        if not path:
            return JSONResponse({"error": "no such file for this submission"}, status_code=404)
        content = ctx.files.get(path)
        return Response(content, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{path.rsplit("/", 1)[-1]}"'})

    @app.get("/api/submissions/{sid}/exception-report.csv")
    def exception_report(sid: str):
        return PlainTextResponse(ctx.svc.exception_csv(sid), media_type="text/csv",
                                 headers={"Content-Disposition": f'attachment; filename="{sid}_exception_report.csv"'})

    @app.get("/api/samples")
    def samples():
        return {"source": "app", "data": [{"name": n, "period": p, "variant": v, "description": DESCRIPTIONS.get(n, ""),
                                           "bytes": (SAMPLES / n).stat().st_size if (SAMPLES / n).exists() else None} for n, (p, v) in FILES.items()]}

    @app.get("/api/samples/{name}")
    def sample(name: str):
        if name not in FILES or not (SAMPLES / name).exists():
            return JSONResponse({"error": "unknown sample"}, status_code=404)
        return FileResponse(SAMPLES / name, filename=name, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

    # ── exceptions ──────────────────────────────────────────────────────────────────────────
    @app.get("/api/exceptions")
    def exceptions(submission: str | None = None, status: str | None = None):
        def f(st):
            where = {}
            if submission:
                where["submission_id"] = submission
            if status:
                where["status"] = status
            issues = st.select("validation_issue", where, order_by="issue_id", desc=True)
            subs = {s["submission_id"]: s for s in st.select("submission")}
            for i in issues:
                s = subs.get(i["submission_id"]) or {}
                i["file_name"], i["reporting_period"], i["version"], i["submission_status"] = s.get("file_name"), s.get("reporting_period"), s.get("version"), s.get("status")
            return {"issues": issues, "submissions": sorted(subs.values(), key=lambda s: s["submitted_at"], reverse=True)}
        d, s, n = ctx.ops_read(f)
        return envelope(d, (s, n))

    @app.post("/api/exceptions/{issue_id}/waive")
    async def waive(request: Request, issue_id: int):
        body = await request.json()
        return envelope(ctx.svc.waive_issue(ident(request), issue_id, body.get("reason", "")), ("lakebase", None))

    # ── mappings ────────────────────────────────────────────────────────────────────────────
    @app.get("/api/mappings")
    def mappings(mapping_type: str | None = None, status: str | None = None):
        def f(st):
            where = {}
            if mapping_type:
                where["mapping_type"] = mapping_type
            if status:
                where["status"] = status
            rows = st.select("mapping_entry", where, order_by=["mapping_type", "canonical_code", "mapping_id"])
            counts = {}
            for r in st.select("mapping_entry"):
                counts.setdefault(r["mapping_type"], {}).setdefault(r["status"], 0)
                counts[r["mapping_type"]][r["status"]] += 1
            return {"entries": rows, "counts": counts}
        d, s, n = ctx.ops_read(f)
        return envelope(d, (s, n))

    @app.get("/api/mappings/queue")
    def mapping_queue():
        def f(st):
            pend = st.select("mapping_entry", {"status": "PENDING"}, order_by="proposed_at")
            subs = {s["submission_id"]: s for s in st.select("submission")}
            for p in pend:
                p["origin_file"] = (subs.get(p["origin_submission_id"]) or {}).get("file_name")
                p["canonical_options"] = [{"code": c["canonical_code"], "label": c["canonical_value"]}
                                          for c in st.select("mapping_entry", {"mapping_type": p["mapping_type"], "is_canonical": True, "status": "APPROVED"})]
                p["impacted_issues"] = st.count("validation_issue", {"mapping_id": p["mapping_id"], "status": "OPEN"})
            return pend
        d, s, n = ctx.ops_read(f)
        return envelope(d, (s, n))

    @app.get("/api/mappings/history")
    def mapping_history(mapping_id: int | None = None):
        d, s, n = ctx.ops_read(lambda st: st.select("mapping_change", {"mapping_id": mapping_id} if mapping_id else None, order_by="change_id", desc=True, limit=200))
        return envelope(d, (s, n))

    @app.post("/api/mappings/{mapping_id}/decision")
    async def mapping_decision(request: Request, mapping_id: int):
        b = await request.json()
        return envelope(ctx.svc.decide_mapping(ident(request), mapping_id, b.get("decision"), b.get("reason", ""), b.get("canonical_code"),
                                               b.get("expected_version")), ("lakebase", None))

    @app.post("/api/mappings")
    async def mapping_create(request: Request):
        b = await request.json()
        return envelope(ctx.svc.create_mapping(ident(request), b.get("mapping_type"), b.get("source_value"), b.get("canonical_code"), b.get("reason", "")),
                        ("lakebase", None))

    @app.post("/api/mappings/{mapping_id}/retire")
    async def mapping_retire(request: Request, mapping_id: int):
        b = await request.json()
        return envelope(ctx.svc.retire_mapping(ident(request), mapping_id, b.get("reason", "")), ("lakebase", None))

    # ── notifications ───────────────────────────────────────────────────────────────────────
    @app.get("/api/notifications")
    def notifications():
        d, s, n = ctx.ops_read(lambda st: {"messages": st.select("notification_outbox", order_by="message_id", desc=True),
                                            "adapters": {"email": "SMTP" if cfg.smtp_host else "SIMULATED (no SMTP_HOST)",
                                                         "teams": "Webhook" if cfg.teams_webhook_url else "SIMULATED (no TEAMS_WEBHOOK_URL)"},
                                            "rules": RULES})
        return envelope(d, (s, n))

    @app.post("/api/notifications/evaluate")
    def evaluate(request: Request):
        from .roles import require
        require(ident(request), "run_rules")
        return envelope({"created": ctx.svc.notifier.evaluate_rules()}, ("lakebase", None))

    @app.post("/api/notifications/{message_id}/resend")
    def resend(request: Request, message_id: int):
        from .roles import require
        require(ident(request), "resend_notification")
        rows = ctx.store.select("notification_outbox", {"message_id": message_id})
        if not rows:
            raise NotFound("message not found")
        return envelope({"status": ctx.svc.notifier.deliver(rows[0])}, ("lakebase", None))

    # ── datasets, roles, audit, admin ──────────────────────────────────────────────────────
    @app.post("/api/datasets/{dataset_id}/certify")
    async def certify(request: Request, dataset_id: str):
        b = await request.json()
        return envelope(ctx.svc.certify_dataset(ident(request), dataset_id, b.get("period", "")), ("lakebase", None))

    @app.post("/api/datasets/certify-owned")
    async def certify_owned(request: Request):
        b = await request.json()
        return envelope(ctx.svc.certify_owned(ident(request), b.get("period", "")), ("lakebase", None))

    @app.get("/api/admin/roles")
    def roles():
        d, s, n = ctx.ops_read(lambda st: {"assignments": st.select("app_user_role", order_by=["user_email", "role"]),
                                            "audit": st.select("role_audit", order_by="audit_id", desc=True, limit=50),
                                            "bootstrap_admins": sorted(ctx.svc.bootstrap_admins())})
        return envelope(d, (s, n))

    @app.post("/api/admin/roles")
    async def grant(request: Request):
        b = await request.json()
        return envelope(ctx.svc.grant_role(ident(request), b.get("user_email", ""), b.get("role", ""), b.get("reason", "")), ("lakebase", None))

    @app.post("/api/admin/roles/revoke")
    async def revoke(request: Request):
        b = await request.json()
        ctx.svc.revoke_role(ident(request), b.get("user_email", ""), b.get("role", ""), b.get("reason", ""))
        return envelope({"revoked": True}, ("lakebase", None))

    @app.get("/api/admin/audit")
    def audit():
        d, s, n = ctx.ops_read(lambda st: st.select("audit_log", order_by="audit_id", desc=True, limit=200))
        return envelope(d, (s, n))

    @app.post("/api/admin/reset-demo")
    async def reset(request: Request):
        b = await request.json()
        return envelope(ctx.svc.reset_demo(ident(request), b.get("confirm", "")), ("lakebase", None))

    @app.get("/api/admin/settings")
    def settings():
        return {"source": "app", "data": {"app": cfg.app_name, "catalog": cfg.catalog, "schema": cfg.schema, "volume": cfg.volume_root,
                                          "warehouse_id": cfg.warehouse_id, "publish_job_id": cfg.publish_job_id, "lakebase_endpoint": cfg.lakebase_endpoint,
                                          "pg_schema": cfg.pg_schema, "smtp": bool(cfg.smtp_host), "teams": bool(cfg.teams_webhook_url),
                                          "lakebase_ready": ctx.ready, "startup_error": ctx.startup_error, "demo_calendar": {
                                              "fiscal_year": R.FY, "latest_erp_actual": R.LATEST_ACTUAL_MONTH,
                                              "baseline_published": R.BASELINE_PUBLISHED_PERIOD, "demo_period": R.DEMO_PERIOD}}}

    # ── data model ──────────────────────────────────────────────────────────────────────────
    @app.get("/api/data-model")
    def data_model():
        count_sql = " UNION ALL ".join(f"SELECT '{t['name']}' AS table_name, count(*) AS row_count FROM {cfg.fq(t['name'])}" for t in TABLES)
        ucc, s1, n1 = ctx.uc_read(lambda u: {r["table_name"]: int(r["row_count"]) for r in u.query(count_sql)})
        lbc, s2, n2 = ctx.ops_read(lambda st: {t["name"]: st.count(t["name"]) for t in LB_TABLES})
        return envelope(datamodel.build(cfg, ucc, lbc), (s1, n1), (s2, n2))

    # ── SPA ─────────────────────────────────────────────────────────────────────────────────
    if (STATIC / "assets").exists():
        app.mount("/assets", StaticFiles(directory=STATIC / "assets"), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"error": "not found"}, status_code=404)
        cand = STATIC / full_path
        if full_path and cand.is_file():
            return FileResponse(cand)
        index = STATIC / "index.html"
        if index.exists():
            return FileResponse(index)
        return PlainTextResponse("UI not built: run `npm run build` in frontend/ (writes app/static).", status_code=200)

    return app
