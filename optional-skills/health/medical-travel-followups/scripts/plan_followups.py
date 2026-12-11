#!/usr/bin/env python3
"""Plan a medical-travel patient's follow-up reminders as one-shot cron jobs.

Pure stdlib. Prints a JSON list; each entry maps 1:1 onto a ``cronjob_manage``
``action=create`` call (``name``, ``schedule``, ``prompt``, ``deliver``). The
schedule is an offset-aware ISO timestamp, so the job fires at the patient's
local wall-clock time whatever zone the Hermes profile runs in.

Nothing here talks to the scheduler: the agent reviews the plan with the
coordinator, then creates the jobs. Reminders whose time has already passed
are dropped, so the script is safe to re-run for a patient who books late.

Offsets (days) are first-version defaults chosen for travel from Oman to a
destination hospital; tune them in ``PLAN`` below.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TZ = "Asia/Muscat"
NAME_PREFIX = "mtf"
_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$")


@dataclass(frozen=True)
class Reminder:
    key: str
    category: str  # pre-travel | documents | post-op
    anchor: str  # travel | procedure | return
    offset_days: int
    task: str
    visa_only: bool = False


_SAFETY = (
    "Do not give medical advice or change any medication. If the patient reports "
    "fever above 38C, heavy bleeding, chest pain, shortness of breath, a swollen or "
    "painful calf, or a wound that is red, hot or leaking, tell them to contact "
    "the treating hospital at once or call local emergency services, and flag the "
    "message URGENT for the coordinator."
)

PLAN: tuple[Reminder, ...] = (
    # --- Documents and visa -------------------------------------------------
    Reminder("docs-start", "documents", "travel", -45,
             "Start travel documents. Check the passport is valid for at least 6 months "
             "after the return date and has two blank pages. Ask the patient for scanned "
             "copies of passport, civil ID and recent medical reports. Remind them to "
             "request the hospital's invitation letter{visa_clause}."),
    Reminder("visa-status", "documents", "travel", -21,
             "Visa status check. Ask whether the medical visa for {destination} has been "
             "issued. If not, list what is still missing and tell the coordinator so the "
             "hospital can chase it. Companion visa too, if a companion travels.",
             visa_only=True),
    Reminder("docs-final", "documents", "travel", -7,
             "Final document check: passport, visa or e-visa printout, hospital "
             "appointment letter, travel insurance that covers the procedure, flight and "
             "hotel bookings, and two paper copies of each kept separate from the originals."),
    # --- Pre-travel checklist ----------------------------------------------
    Reminder("pretravel-30", "pre-travel", "travel", -30,
             "Pre-travel checklist kickoff. Confirm the hospital appointment date, that "
             "medical reports and scans have been sent to the hospital, the list of "
             "current medicines, whether a companion is travelling, and that flights and "
             "accommodation near the hospital are booked."),
    Reminder("pretravel-14", "pre-travel", "travel", -14,
             "Pre-travel follow-up. Ask which checklist items are still open (hospital "
             "confirmation, reports sent, flights, accommodation, airport pickup, "
             "insurance) and whether the doctor gave any instructions about stopping "
             "medicines such as blood thinners before the procedure."),
    Reminder("pretravel-3", "pre-travel", "travel", -3,
             "Packing reminder: all documents and copies, enough regular medicine for the "
             "whole trip plus 5 days in original packaging, comfortable loose clothes, "
             "phone charger and adapter, some cash and a card, and the coordinator's and "
             "hospital's phone numbers saved."),
    Reminder("pretravel-1", "pre-travel", "travel", -1,
             "Day before travel. Confirm flight time, airport pickup at {destination}, "
             "hotel address, and any fasting instructions from the hospital. Wish them a "
             "safe trip."),
    # --- Post-operative check-ins ------------------------------------------
    Reminder("postop-1", "post-op", "procedure", 1,
             "First post-operative check-in. Ask how the patient feels today: pain level "
             "from 0 to 10, any fever, how the wound or treated area looks, eating and "
             "drinking, and whether they have the discharge medicines."),
    Reminder("postop-3", "post-op", "procedure", 3,
             "Day 3 check-in. Ask about pain, fever, the wound, walking or movement, and "
             "whether the follow-up visit at the hospital is booked before they fly home."),
    Reminder("postop-7", "post-op", "procedure", 7,
             "One-week check-in. Ask about recovery, medicines, the wound, and whether the "
             "doctor has cleared them to fly."),
    Reminder("home-1", "post-op", "return", 1,
             "Welcome home check-in. Ask how the flight went, how they feel, and remind "
             "them to share the hospital discharge summary with their doctor in Oman."),
    Reminder("postop-14", "post-op", "procedure", 14,
             "Two-week check-in. Ask about pain, the wound or stitches, activity level, and "
             "whether any follow-up tests the hospital asked for are booked."),
    Reminder("postop-30", "post-op", "procedure", 30,
             "One-month check-in. Ask how recovery is going, whether they still have "
             "symptoms, and whether they need a remote follow-up with the surgeon."),
    Reminder("postop-90", "post-op", "procedure", 90,
             "Three-month check-in. Ask about the final result, any remaining concerns, "
             "and invite short feedback on the whole journey."),
)


def _parse_date(value: str, flag: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise SystemExit(f"{flag}: expected YYYY-MM-DD, got {value!r}")


def _parse_time(value: str) -> time:
    try:
        return time.fromisoformat(value)
    except ValueError:
        raise SystemExit(f"--time: expected HH:MM, got {value!r}")


def build_plan(*, patient_ref: str, travel: date, procedure: date, return_date: date | None,
               destination: str, visa_required: bool, at: time, tz: str, deliver: str,
               language: str, now: datetime | None = None) -> list[dict]:
    """Return the reminder jobs still in the future, sorted by fire time."""
    if not _REF_RE.match(patient_ref):
        raise ValueError("patient ref must be 1-40 letters, digits, '-' or '_' (no full names)")
    if procedure < travel:
        raise ValueError("procedure date is before the travel date")
    if return_date is not None and return_date < procedure:
        raise ValueError("return date is before the procedure date")
    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"unknown timezone {tz!r}")
    now = (now or datetime.now(zone)).astimezone(zone)
    anchors = {"travel": travel, "procedure": procedure, "return": return_date}
    visa_clause = " and start the medical visa application" if visa_required else ""
    lang = "Arabic" if language == "ar" else "English"

    jobs = []
    for r in PLAN:
        if r.visa_only and not visa_required:
            continue
        anchor = anchors[r.anchor]
        if anchor is None:
            continue
        fire = datetime.combine(anchor + timedelta(days=r.offset_days), at, tzinfo=zone)
        if fire <= now:
            continue
        task = r.task.format(destination=destination, visa_clause=visa_clause)
        prompt = (
            f"Medical travel follow-up for patient {patient_ref} "
            f"(travelling to {destination}; travel {travel.isoformat()}, "
            f"procedure {procedure.isoformat()}"
            + (f", return {return_date.isoformat()}" if return_date else "")
            + f"). {task} Write one short, warm message to the patient in {lang}, "
            "addressed by their reference only, ending with a question they can reply to."
            + (f" {_SAFETY}" if r.category == "post-op" else "")
        )
        jobs.append({
            "name": f"{NAME_PREFIX}:{patient_ref}:{r.key}",
            "category": r.category,
            "schedule": fire.isoformat(),
            "deliver": deliver,
            "prompt": prompt,
        })
    jobs.sort(key=lambda j: j["schedule"])
    return jobs


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--patient-ref", required=True, help="short ID, not a full name (e.g. SLL-0042)")
    p.add_argument("--travel-date", required=True, help="departure from Oman, YYYY-MM-DD")
    p.add_argument("--procedure-date", required=True, help="YYYY-MM-DD")
    p.add_argument("--return-date", help="YYYY-MM-DD (optional; enables the welcome-home check-in)")
    p.add_argument("--destination", required=True, help="country or city of the hospital")
    p.add_argument("--visa-required", choices=("yes", "no"), default="yes")
    p.add_argument("--time", default="10:00", help="local send time, HH:MM (default 10:00)")
    p.add_argument("--tz", default=DEFAULT_TZ, help=f"patient's IANA timezone (default {DEFAULT_TZ})")
    p.add_argument("--deliver", default="origin", help="cron deliver target, e.g. whatsapp:<chat_id>")
    p.add_argument("--language", choices=("ar", "en"), default="ar")
    a = p.parse_args(argv)
    try:
        jobs = build_plan(
            patient_ref=a.patient_ref,
            travel=_parse_date(a.travel_date, "--travel-date"),
            procedure=_parse_date(a.procedure_date, "--procedure-date"),
            return_date=_parse_date(a.return_date, "--return-date") if a.return_date else None,
            destination=a.destination.strip(), visa_required=a.visa_required == "yes",
            at=_parse_time(a.time), tz=a.tz, deliver=a.deliver, language=a.language,
        )
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    json.dump(jobs, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
