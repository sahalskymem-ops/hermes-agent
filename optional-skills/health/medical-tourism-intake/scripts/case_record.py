#!/usr/bin/env python3
"""Case records for medical tourism patient enquiries (stdlib only).

One folder per case under ``<root>/cases/<case_id>/`` holding ``case.json`` and a
``reports/`` folder with copies of the files the patient sent. ``<root>`` defaults to
``$HERMES_HOME/medical-tourism`` (``~/.hermes/medical-tourism`` when unset).

Subcommands (all print JSON except ``summary``):

  new      --phone P [--name N] [--language en|ar] [--channel whatsapp]
  find     --phone P                      open case for this phone, if any
  set      CASE field=value [field=value ...]   dotted keys from FIELDS below
  add      CASE list_field value          append to a list field (e.g. medical.medications)
  consent  CASE --granted|--declined --quote "patient's words" [--version v1]
  attach   CASE PATH [--label L]          copy a report into the case, record sha256
  status   CASE                           stage + missing required fields
  summary  CASE                           markdown handoff for the coordinator
  list     [--stage S]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

CONSENT_VERSION = "v1"
STAGES = ("new", "consented", "collecting", "complete", "handed_off", "declined", "closed")
OPEN_STAGES = ("new", "consented", "collecting", "complete")

# Every settable field. Type: "str", "int", "bool", "date" (YYYY-MM-DD), "list".
FIELDS: dict[str, str] = {
    "patient.name": "str",
    "patient.age": "int",
    "patient.sex": "str",
    "patient.city": "str",
    "patient.nationality": "str",
    "patient.language": "str",
    "patient.has_passport": "bool",
    "enquirer.relation": "str",          # self, son, daughter, spouse, parent, other
    "enquirer.name": "str",
    "procedure.requested": "str",
    "procedure.specialty": "str",
    "procedure.diagnosis_confirmed": "bool",
    "procedure.local_doctor": "str",
    "procedure.urgency": "str",          # routine, soon, urgent
    "procedure.preferred_countries": "list",
    "procedure.preferred_hospital": "str",
    "budget.amount": "int",
    "budget.currency": "str",
    "budget.covers": "str",              # treatment_only, treatment_and_travel, all_inclusive
    "budget.funding": "str",             # self, insurance, employer, government_referral
    "dates.earliest": "date",
    "dates.latest": "date",
    "dates.flexible": "bool",
    "travel.companions": "int",
    "travel.needs_visa_help": "bool",
    "travel.mobility_needs": "str",
    "medical.conditions": "list",
    "medical.medications": "list",
    "medical.allergies": "list",
    "medical.previous_surgeries": "list",
    "medical.pregnant": "bool",
    "medical.notes": "str",
    "notes": "list",
}

# Required before a case can be marked complete. medical.allergies may be ["none"].
REQUIRED = (
    "patient.name", "patient.age", "patient.city", "enquirer.relation",
    "procedure.requested", "budget.amount", "budget.currency", "budget.funding",
    "dates.earliest", "medical.conditions", "medical.medications", "medical.allergies",
)


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def root_dir(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit)
    home = os.environ.get("HERMES_HOME", "").strip()
    base = Path(home) if home else Path.home() / ".hermes"
    return base / "medical-tourism"


def normalize_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", phone)
    if not digits:
        raise ValueError(f"no digits in phone number {phone!r}")
    if len(digits) == 8 and digits[0] in "79":  # Omani mobile without country code
        digits = "968" + digits
    return "+" + digits.lstrip("0")


def _case_dir(root: Path, case_id: str) -> Path:
    if not re.fullmatch(r"MT-\d{8}-[0-9A-F]{6}", case_id):
        raise ValueError(f"bad case id {case_id!r}")
    return root / "cases" / case_id


def load(root: Path, case_id: str) -> dict:
    path = _case_dir(root, case_id) / "case.json"
    if not path.exists():
        raise FileNotFoundError(f"no case {case_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def save(root: Path, case: dict) -> None:
    folder = _case_dir(root, case["case_id"])
    folder.mkdir(parents=True, exist_ok=True)
    case["updated_at"] = _now()
    tmp = folder / "case.json.tmp"
    tmp.write_text(json.dumps(case, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / "case.json")


def _get(case: dict, dotted: str):
    node = case
    for part in dotted.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return node


def _put(case: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    node = case
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def coerce(field: str, raw: str):
    kind = FIELDS.get(field)
    if kind is None:
        raise ValueError(f"unknown field {field!r}")
    raw = raw.strip()
    if kind == "str":
        return raw
    if kind == "int":
        return int(re.sub(r"[,\s]", "", raw))
    if kind == "bool":
        low = raw.lower()
        if low in ("yes", "y", "true", "1", "نعم"):
            return True
        if low in ("no", "n", "false", "0", "لا"):
            return False
        raise ValueError(f"{field}: expected yes/no, got {raw!r}")
    if kind == "date":
        datetime.strptime(raw, "%Y-%m-%d")
        return raw
    if kind == "list":
        return [item.strip() for item in raw.split(";") if item.strip()]
    raise AssertionError(kind)


def new_case(root: Path, phone: str, name: str | None = None,
             language: str = "en", channel: str = "whatsapp") -> dict:
    phone = normalize_phone(phone)
    existing = find_open(root, phone)
    if existing:
        return existing
    case_id = f"MT-{datetime.now(UTC):%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"
    case = {
        "case_id": case_id,
        "stage": "new",
        "channel": channel,
        "contact_phone": phone,
        "created_at": _now(),
        "patient": {"language": language, **({"name": name} if name else {})},
        "consent": {"status": "pending"},
        "reports": [],
        "history": [{"at": _now(), "event": "created"}],
    }
    save(root, case)
    return case


def find_open(root: Path, phone: str) -> dict | None:
    phone = normalize_phone(phone)
    for case in all_cases(root):
        if case.get("contact_phone") == phone and case.get("stage") in OPEN_STAGES:
            return case
    return None


def all_cases(root: Path) -> list[dict]:
    folder = root / "cases"
    if not folder.exists():
        return []
    out = []
    for path in sorted(folder.glob("MT-*/case.json")):
        out.append(json.loads(path.read_text(encoding="utf-8")))
    return out


def _require_consent(case: dict, field: str) -> None:
    sensitive = field.startswith("medical.")
    if sensitive and case["consent"].get("status") != "granted":
        raise PermissionError("record consent before storing medical details")


def set_fields(root: Path, case_id: str, pairs: list[str]) -> dict:
    case = load(root, case_id)
    for pair in pairs:
        if "=" not in pair:
            raise ValueError(f"expected field=value, got {pair!r}")
        field, raw = pair.split("=", 1)
        field = field.strip()
        _require_consent(case, field)
        _put(case, field, coerce(field, raw))
    _advance(case)
    save(root, case)
    return case


def add_item(root: Path, case_id: str, field: str, value: str) -> dict:
    if FIELDS.get(field) != "list":
        raise ValueError(f"{field!r} is not a list field")
    case = load(root, case_id)
    _require_consent(case, field)
    current = _get(case, field) or []
    if value.strip() and value.strip() not in current:
        current.append(value.strip())
    _put(case, field, current)
    _advance(case)
    save(root, case)
    return case


def record_consent(root: Path, case_id: str, granted: bool, quote: str,
                   version: str = CONSENT_VERSION) -> dict:
    if not quote.strip():
        raise ValueError("consent needs the patient's own words as --quote")
    case = load(root, case_id)
    case["consent"] = {
        "status": "granted" if granted else "declined",
        "version": version,
        "quote": quote.strip(),
        "at": _now(),
    }
    case["history"].append({"at": _now(), "event": f"consent_{case['consent']['status']}"})
    if not granted:
        case["stage"] = "declined"
    else:
        _advance(case, stage_if_incomplete="consented")
    save(root, case)
    return case


def attach(root: Path, case_id: str, src: str, label: str | None = None) -> dict:
    case = load(root, case_id)
    if case["consent"].get("status") != "granted":
        raise PermissionError("record consent before storing reports")
    source = Path(src)
    if not source.is_file():
        raise FileNotFoundError(src)
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if any(r["sha256"] == digest for r in case["reports"]):
        return case
    reports = _case_dir(root, case_id) / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", source.name)[-80:] or "file"
    dest = reports / f"{len(case['reports']) + 1:02d}_{safe}"
    shutil.copyfile(source, dest)
    case["reports"].append({
        "file": str(dest.relative_to(_case_dir(root, case_id))),
        "original_name": source.name,
        "label": label or "",
        "sha256": digest,
        "bytes": len(data),
        "received_at": _now(),
    })
    _advance(case)
    save(root, case)
    return case


def missing(case: dict) -> list[str]:
    out = []
    for field in REQUIRED:
        value = _get(case, field)
        if value is None or value == "" or value == []:
            out.append(field)
    if case["consent"].get("status") != "granted":
        out.insert(0, "consent")
    return out


def _advance(case: dict, stage_if_incomplete: str = "collecting") -> None:
    """Move an open, consented case to complete or back to collecting as fields change."""
    if case["stage"] not in OPEN_STAGES or case["consent"].get("status") != "granted":
        return
    before = case["stage"]
    case["stage"] = "complete" if not missing(case) else stage_if_incomplete
    if case["stage"] != before:
        case["history"].append({"at": _now(), "event": f"stage_{case['stage']}"})


def set_stage(root: Path, case_id: str, stage: str) -> dict:
    if stage not in STAGES:
        raise ValueError(f"unknown stage {stage!r}")
    case = load(root, case_id)
    if stage == "handed_off" and missing(case):
        raise ValueError(f"cannot hand off, missing: {', '.join(missing(case))}")
    case["stage"] = stage
    case["history"].append({"at": _now(), "event": f"stage_{stage}"})
    save(root, case)
    return case


def status(case: dict) -> dict:
    return {
        "case_id": case["case_id"],
        "stage": case["stage"],
        "consent": case["consent"].get("status"),
        "missing": missing(case),
        "reports": len(case["reports"]),
    }


def _fmt(value) -> str:
    if value is None or value == "" or value == []:
        return "—"
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def summary(case: dict) -> str:
    def g(field: str) -> str:
        return _fmt(_get(case, field))

    lines = [
        f"# Case {case['case_id']} ({case['stage']})",
        "",
        f"Contact: {case['contact_phone']} via {case.get('channel', '?')}, "
        f"enquirer is {g('enquirer.relation')}",
        f"Patient: {g('patient.name')}, {g('patient.age')}, {g('patient.sex')}, "
        f"{g('patient.city')}. Language {g('patient.language')}. Passport: {g('patient.has_passport')}",
        "",
        "## Request",
        f"- Procedure: {g('procedure.requested')} ({g('procedure.specialty')})",
        f"- Diagnosis confirmed by a doctor: {g('procedure.diagnosis_confirmed')}; "
        f"local doctor: {g('procedure.local_doctor')}",
        f"- Urgency: {g('procedure.urgency')}",
        f"- Preferred countries: {g('procedure.preferred_countries')}; "
        f"hospital: {g('procedure.preferred_hospital')}",
        f"- Budget: {g('budget.amount')} {g('budget.currency')} "
        f"({g('budget.covers')}), funded by {g('budget.funding')}",
        f"- Dates: {g('dates.earliest')} to {g('dates.latest')}, flexible: {g('dates.flexible')}",
        f"- Travel: {g('travel.companions')} companions, visa help: "
        f"{g('travel.needs_visa_help')}, mobility: {g('travel.mobility_needs')}",
        "",
        "## Medical history (patient-reported, not verified)",
        f"- Conditions: {g('medical.conditions')}",
        f"- Medications: {g('medical.medications')}",
        f"- Allergies: {g('medical.allergies')}",
        f"- Previous surgeries: {g('medical.previous_surgeries')}",
        f"- Pregnant: {g('medical.pregnant')}",
        f"- Notes: {g('medical.notes')}",
        "",
        "## Reports",
    ]
    if case["reports"]:
        for r in case["reports"]:
            lines.append(f"- {r['file']} ({r['label'] or r['original_name']})")
    else:
        lines.append("- none received")
    c = case["consent"]
    lines += [
        "",
        f"Consent: {c.get('status')} ({c.get('version', '—')}) at {c.get('at', '—')}: "
        f"\"{c.get('quote', '')}\"",
        f"Missing: {', '.join(missing(case)) or 'nothing'}",
    ]
    if case.get("notes"):
        lines += ["", "## Notes"] + [f"- {n}" for n in case["notes"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", help="override the case store folder")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("new"); s.add_argument("--phone", required=True)
    s.add_argument("--name"); s.add_argument("--language", default="en")
    s.add_argument("--channel", default="whatsapp")
    s = sub.add_parser("find"); s.add_argument("--phone", required=True)
    s = sub.add_parser("set"); s.add_argument("case"); s.add_argument("pairs", nargs="+")
    s = sub.add_parser("add"); s.add_argument("case"); s.add_argument("field"); s.add_argument("value")
    s = sub.add_parser("consent"); s.add_argument("case")
    g = s.add_mutually_exclusive_group(required=True)
    g.add_argument("--granted", action="store_true"); g.add_argument("--declined", action="store_true")
    s.add_argument("--quote", required=True); s.add_argument("--version", default=CONSENT_VERSION)
    s = sub.add_parser("attach"); s.add_argument("case"); s.add_argument("path"); s.add_argument("--label")
    s = sub.add_parser("stage"); s.add_argument("case"); s.add_argument("stage", choices=STAGES)
    s = sub.add_parser("status"); s.add_argument("case")
    s = sub.add_parser("summary"); s.add_argument("case")
    s = sub.add_parser("list"); s.add_argument("--stage", choices=STAGES)
    args = p.parse_args(argv)
    root = root_dir(args.root)

    try:
        if args.cmd == "new":
            result = status(new_case(root, args.phone, args.name, args.language, args.channel))
        elif args.cmd == "find":
            case = find_open(root, args.phone)
            result = status(case) if case else {"case_id": None}
        elif args.cmd == "set":
            result = status(set_fields(root, args.case, args.pairs))
        elif args.cmd == "add":
            result = status(add_item(root, args.case, args.field, args.value))
        elif args.cmd == "consent":
            result = status(record_consent(root, args.case, args.granted, args.quote, args.version))
        elif args.cmd == "attach":
            result = status(attach(root, args.case, args.path, args.label))
        elif args.cmd == "stage":
            result = status(set_stage(root, args.case, args.stage))
        elif args.cmd == "status":
            result = status(load(root, args.case))
        elif args.cmd == "summary":
            sys.stdout.write(summary(load(root, args.case)))
            return 0
        else:
            result = [status(c) for c in all_cases(root) if not args.stage or c["stage"] == args.stage]
    except (ValueError, PermissionError, FileNotFoundError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
