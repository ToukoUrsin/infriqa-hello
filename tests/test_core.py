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


def _rules(text):
    os.environ["LLM_DISABLED"] = "1"
    from app import agent, config
    config.LLM_DISABLED = True
    return agent.run(text=text, source="eval", use_cache=False)["items"]

def test_plain_line_never_becomes_slow_release():
    it = _rules("Glycomet 500 1-0-1")[0]
    assert it["status"] in ("same", "check")
    assert it["ja"]["code"] != "372" or it["status"] == "check"     # 372 = metformin prolonged release

def test_name_typo_is_check_not_same():
    assert _rules("Rozuvas 10")[0]["status"] != "same"

def test_strength_in_composition_only():
    it = _rules("Amlong 5 0-0-1")[0]
    assert it["status"] == "same" and it["brand"]["name"] == "Amlong Tablet"

def test_generic_name_maps_to_ja():
    it = _rules("Atorvastatin 10 HS")[0]
    assert it["status"] == "same" and it.get("generic") and it["brand"] is None

def test_course_length_and_sos():
    a, b = _rules("Azee 500 OD x 3 days\nCetzine 10 SOS")
    assert a["period_days"] == 3 and a["monthly_brand_inr"] < 200
    assert b.get("as_needed") and b.get("monthly_saving_inr") is None

def test_dose_extras():
    assert dose.parse("Thyronorm 50 mcg OD empty stomach")[0] == "Thyronorm 50 mcg"
    assert dose.parse("Glycomet 500 1/2-0-1/2")[1] == 1.0
    assert abs(dose.parse("Alendronate 70 once a week")[1] - 1 / 7) < 1e-3

def test_round2_fixes():
    from app import agent, config, dose
    config.LLM_DISABLED = True
    assert dose.parse("Stamlo 5 - 1-0-0") == ("Stamlo 5", 1.0, None)          # spaced dash is not a fourth dose slot
    assert dose.parse("Pantocid DSR 1-0-0 AC") == ("Pantocid DSR", 1.0, None)
    assert dose.parse("Telma 40 half tab OD")[1] == 0.5
    assert dose.parse("Tab. Cortidel 6 Tablet BD")[1] == 2                      # '6 Tablet' is a strength, not a count
    one = lambda l: agent.run(text=l, source="eval", use_cache=False)["items"][0]
    it = one("Nexpro 40 1-0-0"); assert (it["status"], it["ja"]["code"]) == ("same", "484")       # PPI tablets are gastro-resistant on both sides
    it = one("Met XL 50 1-0-0"); assert (it["status"], it["ja"]["code"]) == ("same", "291")       # succinate 47.5 mg = tartrate 50 mg ER
    it = one("Metfromin 500 BD"); assert it["status"] == "check" and it["ja"]["code"] == "145"   # typo of a salt name: shown, never Same
    assert one("Warf 5 OD")["status"] == "check"                                                  # narrow therapeutic index
    assert one("Gemer 2 1-0-0")["status"] == "same"                                               # 'Gemer V2' is not its plain sibling

def test_round3_fixes():
    from app import agent, config, dose
    config.LLM_DISABLED = True
    assert dose.parse("Tab Telma 40 1-0-0 AC")[0] == "Telma 40 tablet"
    one = lambda l: agent.run(text=l, source="eval", use_cache=False)["items"][0]
    assert one("Tab Telma 40 1-0-0 AC")["status"] == "same"
    assert one("Warfarin 5mg OD")["status"] == "check"
    assert one("Amlong OD")["status"] == "check"
