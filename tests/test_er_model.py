"""ER data-model payload: domains cover every table exactly once, declared relationships resolve, architecture shape."""
from uc13 import datamodel
from uc13.config import Config
from uc13.lakebase_schema import LB_TABLES
from uc13.schema_spec import TABLES


def test_payload_shape_and_coverage():
    cfg = Config()
    p = datamodel.build(cfg, {t["name"]: 1 for t in TABLES}, {t["name"]: 1 for t in LB_TABLES})
    ids = [f"{t['layer']}.{t['name']}" for t in TABLES] + [f"{cfg.pg_schema}.{t['name']}" for t in LB_TABLES]
    placed = [t for d in p["domains"] for t in d["tables"]]
    assert sorted(placed) == sorted(ids) and len(placed) == len(set(placed))
    assert p["relationship_problems"] == []
    assert len(p["relationships"]) >= 25
    kinds = {n["kind"] for n in p["architecture"]["nodes"]}
    assert {"external", "layer", "store", "consumer"} <= kinds
    assert all(n["zone"] == "outside" for n in p["architecture"]["nodes"] if n["kind"] == "external")
    node_ids = {n["id"] for n in p["architecture"]["nodes"]}
    assert all(e["from"] in node_ids and e["to"] in node_ids for e in p["architecture"]["edges"])
    for s in p["schemas"]:
        for t in s["tables"]:
            assert t["comment"] and t["primary_key"] and all(c["comment"] for c in t["columns"])


def test_relationship_validation_catches_a_bad_endpoint(monkeypatch):
    monkeypatch.setattr(datamodel, "LB_RELATIONSHIPS", datamodel.LB_RELATIONSHIPS + [("submission.nope", "submission.submission_id", "x")])
    assert datamodel.validate_relationships("s") == ["unknown column s.submission.nope"]
