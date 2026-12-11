"""Behaviour contract for the medical-tourism-intake case record helper."""
import json
import runpy
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parents[2]
          / "optional-skills/health/medical-tourism-intake/scripts/case_record.py")


@pytest.fixture
def cr():
    return runpy.run_path(str(SCRIPT))


def _fill_required(cr, root, case_id):
    cr["set_fields"](root, case_id, [
        "patient.name=Salim", "patient.age=64", "patient.city=Salalah",
        "enquirer.relation=son", "procedure.requested=knee replacement",
        "budget.amount=4,000", "budget.currency=OMR", "budget.funding=self",
        "dates.earliest=2027-02-01", "medical.conditions=diabetes; hypertension",
        "medical.medications=metformin", "medical.allergies=none",
    ])


def test_omani_numbers_normalise_and_reuse_open_case(cr, tmp_path):
    first = cr["new_case"](tmp_path, "9123 4567")
    assert first["contact_phone"] == "+96891234567"
    again = cr["new_case"](tmp_path, "0096891234567")
    assert again["case_id"] == first["case_id"]


def test_medical_data_and_reports_refused_before_consent(cr, tmp_path):
    case = cr["new_case"](tmp_path, "+96891234567")
    report = tmp_path / "mri.pdf"
    report.write_bytes(b"%PDF-1.4 scan")
    with pytest.raises(PermissionError):
        cr["set_fields"](tmp_path, case["case_id"], ["medical.allergies=penicillin"])
    with pytest.raises(PermissionError):
        cr["attach"](tmp_path, case["case_id"], str(report))
    stored = cr["load"](tmp_path, case["case_id"])
    assert "medical" not in stored and stored["reports"] == []


def test_declined_consent_closes_case(cr, tmp_path):
    case = cr["new_case"](tmp_path, "+96891234567")
    out = cr["record_consent"](tmp_path, case["case_id"], False, "لا")
    assert out["stage"] == "declined"
    assert cr["find_open"](tmp_path, "+96891234567") is None


def test_full_intake_reaches_complete_and_hands_off(cr, tmp_path):
    case_id = cr["new_case"](tmp_path, "+96891234567", language="ar")["case_id"]
    cr["record_consent"](tmp_path, case_id, True, "نعم موافق")
    with pytest.raises(ValueError, match="missing"):
        cr["set_stage"](tmp_path, case_id, "handed_off")
    _fill_required(cr, tmp_path, case_id)
    report = tmp_path / "x-ray.jpg"
    report.write_bytes(b"\xff\xd8 image")
    cr["attach"](tmp_path, case_id, str(report), "X-ray right knee")
    cr["attach"](tmp_path, case_id, str(report), "duplicate")

    case = cr["load"](tmp_path, case_id)
    assert case["stage"] == "complete"
    assert case["budget"]["amount"] == 4000
    assert case["medical"]["conditions"] == ["diabetes", "hypertension"]
    assert len(case["reports"]) == 1
    assert (tmp_path / "cases" / case_id / case["reports"][0]["file"]).read_bytes() == b"\xff\xd8 image"

    text = cr["summary"](case)
    assert "knee replacement" in text and "Missing: nothing" in text and "نعم موافق" in text
    assert cr["set_stage"](tmp_path, case_id, "handed_off")["stage"] == "handed_off"


def test_unknown_field_and_bad_date_rejected(cr, tmp_path):
    case_id = cr["new_case"](tmp_path, "+96891234567")["case_id"]
    with pytest.raises(ValueError):
        cr["set_fields"](tmp_path, case_id, ["patient.blood_type=O+"])
    with pytest.raises(ValueError):
        cr["set_fields"](tmp_path, case_id, ["dates.earliest=after Ramadan"])


def test_cli_reports_errors_as_json(cr, tmp_path, capsys):
    assert cr["main"](["--root", str(tmp_path), "status", "MT-20260101-ABCDEF"]) == 2
    assert "error" in json.loads(capsys.readouterr().out)
    assert cr["main"](["--root", str(tmp_path), "new", "--phone", "91234567"]) == 0
    assert json.loads(capsys.readouterr().out)["missing"][0] == "consent"
