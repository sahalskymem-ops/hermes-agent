"""Behaviour of the medical-travel-planner helper, offline; the maps skill is a stub script."""
import json
import runpy
import sys
import textwrap
from datetime import date, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SKILL = ROOT / "optional-skills" / "health" / "medical-travel-planner"
MT = runpy.run_path(str(SKILL / "scripts" / "medtravel.py"))
DATA = MT["load_data"](SKILL / "data" / "clinics.json")


def test_every_unverified_price_is_labelled_guess():
    result = MT["recommend"](DATA, "knee_replacement", "SLL", limit=50)
    assert result["count"] > 0
    for row in result["results"]:
        clinic = next(c for c in DATA["clinics"] if c["id"] == row["id"])
        expected = "verified" if clinic["prices_verified"] else "GUESS"
        assert row["price"]["status"] == expected
        assert row["accreditation"]["status"] in {"verified", "GUESS"}


def test_budget_and_verified_jci_filters_hold():
    budget = 7000
    result = MT["recommend"](DATA, "knee_replacement", "SLL", budget_usd=budget,
                             require_jci=True, verified_jci=True, limit=50)
    assert result["results"]
    for row in result["results"]:
        assert row["price"]["usd"] <= budget
        assert "JCI" in row["accreditation"]["labels"]
        assert row["accreditation"]["status"] == "verified"
        assert row["accreditation"]["source"]


def test_direct_flight_beats_same_price_with_a_stop():
    assert MT["score"](5000, 5000, {"stops": 0}) < MT["score"](5000, 5000, {"stops": 1})


def test_unknown_procedure_is_rejected_with_known_list():
    with pytest.raises(SystemExit) as exc:
        MT["recommend"](DATA, "teleportation", "SLL")
    assert "knee_replacement" in json.loads(str(exc.value))["known"]


def test_offline_itinerary_days_are_contiguous_and_sized_by_procedure():
    proc = DATA["procedures"]["knee_replacement"]
    plan = MT["itinerary"](DATA, "aster-medcity-cok", "knee_replacement", "SLL",
                           date(2027, 1, 10), offline=True)
    # travel + consult + hospital nights + (recovery - 1) + discharge + return
    assert plan["total_days"] == 4 + proc["hospital_nights"] + proc["local_recovery_days"] - 1
    for prev, nxt in zip(plan["days"], plan["days"][1:]):
        assert date.fromisoformat(nxt["from"]) == date.fromisoformat(prev["to"]) + timedelta(days=1)
    assert "GUESS" in plan["days"][0]["detail"]
    assert plan["maps"] == {"skipped": "offline mode"}


def test_itinerary_uses_maps_skill_and_survives_its_failures(tmp_path):
    stub = tmp_path / "maps_client.py"
    stub.write_text(textwrap.dedent("""
        import json, sys
        cmd = sys.argv[1]
        if cmd == "distance":
            print(json.dumps({"distance_km": 31.5, "duration_minutes": 52, "mode": "driving"}))
        elif cmd == "nearby" and sys.argv[4] == "hotel":
            print(json.dumps({"results": [{"name": "Stub Inn", "distance_m": 300,
                                           "maps_url": "https://maps.example/1", "x": 1}]}))
        elif cmd == "nearby":
            # mirror fallback prints one error object per mirror
            print(json.dumps({"error": "mirror 1 down"}))
            print(json.dumps({"error": "mirror 2 down"}))
        else:
            print("not json")
    """), encoding="utf-8")
    plan = MT["itinerary"](DATA, "aster-medcity-cok", "knee_replacement", "SLL",
                           date(2027, 1, 10), maps_client=str(stub))
    maps = plan["maps"]
    assert maps["airport_transfer"] == {"distance_km": 31.5, "duration_minutes": 52}
    assert maps["hotels"] == [{"name": "Stub Inn", "distance_m": 300,
                               "maps_url": "https://maps.example/1"}]
    assert maps["mosques"] == {"error": "mirror 2 down"}
    assert "error" in maps["timezone"]


def test_cli_converts_omr_budget(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["medtravel.py"])
    assert MT["main"](["recommend", "lasik", "--budget-omr", "500", "--origin", "sll"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["origin"] == "SLL"
    assert out["filters"]["budget_usd"] == pytest.approx(500 / DATA["usd_to_omr"], abs=0.01)
    assert all(r["price"]["usd"] <= out["filters"]["budget_usd"] for r in out["results"])
