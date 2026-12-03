import json, os, sqlite3, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "pipeline"))
from norm import canon_salt, canon_strength, release_class, form_variant
from app import dose

def test_salts():
    assert canon_salt("Metformin Hydrochloride") == "metformin"
    assert canon_salt("Amoxycillin") == "amoxicillin"
    assert canon_salt("Magnesium Hydroxide") == "magnesium hydroxide"
    assert canon_salt("Paracetamol/Acetaminophen") == "acetaminophen"
    assert canon_salt("Sodium Valproate") == "valproate"

def test_strength():
    assert canon_strength("500mg") == (500.0, "mg")
    assert canon_strength("30mg/5ml") == (6.0, "mg/ml")
    assert canon_strength("1 g") == (1000.0, "mg")
    assert canon_strength("100 mg per 5 ml") == (20.0, "mg/ml")

def test_release_and_form():
    assert release_class("Glycomet-GP 2 Tablet PR") == "modified"
    assert release_class("Aspirin Gastro-resistant Tablets") == "delayed"
    assert release_class("Telma 40 Tablet") == "plain"
    assert form_variant("Lamotrigine Dispersible Tablets 25mg", "tablet") == "tablet-dispersible"

def test_dose():
    assert dose.parse("Glycomet GP 2  1-0-1 x 30 days") == ("Glycomet GP 2", 2.0, 30)
    assert dose.parse("Pan 40 OD before breakfast")[1] == 1
    q, d, _ = dose.parse("Tab. Telma 40 BD")
    assert d == 2 and "tablet" in q

CAT = os.path.join(ROOT, "data", "catalog.sqlite")

def test_catalog_invariant_never_crosses_release_or_strength():
    """Safety invariant: every 'same' link joins identical salts+strengths+form+release keys."""
    db = sqlite3.connect(CAT)
    bad = db.execute("select count(*) from brand b join ja_product j on j.drug_code = b.ja_code where b.match_key != j.match_key").fetchone()[0]
    assert bad == 0
    near = db.execute("select b.release, j.release from brand b join ja_product j on j.drug_code = b.near_code").fetchall()
    assert all("modified" not in pair for pair in near)

def test_flagship_rules_path():
    os.environ["LLM_DISABLED"] = "1"
    from app import agent, config
    config.LLM_DISABLED = True
    r = agent.run(text="Glycomet GP 2 1-0-1\nTelma 40 1-0-0\nRosuvas 10 0-0-1", source="eval", use_cache=False)
    assert [i["status"] for i in r["items"]] == ["same", "same", "same"]
    assert r["items"][0]["ja"]["code"] == "34"
    assert r["total"]["monthly_saving_inr"] > 0
