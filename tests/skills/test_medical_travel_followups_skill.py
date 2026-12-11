"""Behaviour of the medical-travel-followups planner: what it schedules, when, and what it refuses."""
import json
import runpy
from datetime import date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from cron.jobs import parse_schedule

SCRIPT = (Path(__file__).resolve().parents[2]
          / "optional-skills/health/medical-travel-followups/scripts/plan_followups.py")
MUSCAT = ZoneInfo("Asia/Muscat")


@pytest.fixture(scope="module")
def mod():
    return runpy.run_path(str(SCRIPT))


def _plan(mod, **over):
    kw = dict(patient_ref="SLL-0042", travel=date(2027, 3, 1), procedure=date(2027, 3, 3),
              return_date=date(2027, 3, 15), destination="India", visa_required=True,
              at=time(10, 0), tz="Asia/Muscat", deliver="origin", language="ar",
              now=datetime(2026, 12, 1, tzinfo=MUSCAT))
    kw.update(over)
    return mod["build_plan"](**kw)


def test_full_plan_fires_at_patient_local_time_and_parses_as_one_shot(mod):
    jobs = _plan(mod)
    assert [j["name"].split(":")[-1] for j in jobs][:3] == ["docs-start", "pretravel-30", "visa-status"]
    first = datetime.fromisoformat(jobs[0]["schedule"])
    assert first == datetime(2027, 1, 15, 10, 0, tzinfo=MUSCAT)  # travel - 45 days
    for job in jobs:
        assert job["name"].startswith("mtf:SLL-0042:")
        parsed = parse_schedule(job["schedule"])
        assert parsed["kind"] == "once"
        assert datetime.fromisoformat(parsed["run_at"]) == datetime.fromisoformat(job["schedule"])
    assert [j["schedule"] for j in jobs] == sorted(j["schedule"] for j in jobs)


def test_post_op_prompts_carry_escalation_and_pre_travel_do_not(mod):
    jobs = _plan(mod)
    for job in jobs:
        assert ("emergency services" in job["prompt"]) == (job["category"] == "post-op")


def test_no_visa_and_no_return_drop_those_reminders(mod):
    keys = {j["name"].split(":")[-1] for j in _plan(mod, visa_required=False, return_date=None)}
    assert "visa-status" not in keys and "home-1" not in keys
    assert {"docs-start", "docs-final", "postop-1"} <= keys


def test_late_booking_keeps_only_future_reminders(mod):
    now = datetime(2027, 2, 27, 12, 0, tzinfo=MUSCAT)  # 2 days before travel
    keys = [j["name"].split(":")[-1] for j in _plan(mod, now=now)]
    assert keys[0] == "pretravel-1"
    assert "pretravel-3" not in keys


@pytest.mark.parametrize("over", [
    {"patient_ref": "Fatima Al Said"},
    {"procedure": date(2027, 2, 1)},
    {"return_date": date(2027, 3, 2)},
    {"tz": "Mars/Olympus"},
])
def test_rejects_bad_input(mod, over):
    with pytest.raises(ValueError):
        _plan(mod, **over)


def test_cli_prints_json(mod, capsys):
    rc = mod["main"](["--patient-ref", "SLL-7", "--travel-date", "2099-01-10",
                      "--procedure-date", "2099-01-12", "--destination", "Thailand",
                      "--language", "en", "--deliver", "whatsapp_cloud:968000"])
    assert rc == 0
    jobs = json.loads(capsys.readouterr().out)
    assert jobs and all(j["deliver"] == "whatsapp_cloud:968000" for j in jobs)
    assert all("in English" in j["prompt"] for j in jobs)
