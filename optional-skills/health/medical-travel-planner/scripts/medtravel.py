#!/usr/bin/env python3
"""Recommend clinics from a local dataset and draft a treatment-trip itinerary.

Commands:
  procedures  - list the procedures the dataset knows
  clinics     - list clinics, optionally filtered by procedure or country
  recommend   - rank clinics for a procedure (budget, JCI, country, flight stops)
  itinerary   - day-by-day trip plan for one clinic, enriched by the maps skill

Stdlib only. Every value the dataset does not mark as verified is labelled
"GUESS" in the output so the agent never presents an estimate as a quote.
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DATA = SKILL_DIR / "data" / "clinics.json"
MAPS_REL = Path("productivity") / "maps" / "scripts" / "maps_client.py"
MAPS_TIMEOUT_S = 90


# ---------------------------------------------------------------------------
# Data
# ---------------------------------------------------------------------------

def load_data(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def to_omr(data, usd):
    return round(usd * data["usd_to_omr"], 0)


def route(data, origin, airport):
    if origin == airport:
        return {"stops": 0, "approx_hours": 0}
    return data.get("routes_from", {}).get(origin, {}).get(airport)


def price_view(data, clinic, procedure):
    usd = clinic.get("prices_usd", {}).get(procedure)
    if usd is None:
        return None
    return {
        "usd": usd,
        "omr": to_omr(data, usd),
        "status": "verified" if clinic.get("prices_verified") else "GUESS",
    }


def accreditation_view(clinic):
    labels = clinic.get("accreditation") or []
    return {
        "labels": labels,
        "status": "verified" if clinic.get("accreditation_verified") else "GUESS",
        "source": clinic.get("accreditation_source"),
    }


def has_jci(clinic, verified_only):
    if "JCI" not in (clinic.get("accreditation") or []):
        return False
    return clinic.get("accreditation_verified", False) or not verified_only


# ---------------------------------------------------------------------------
# Recommend
# ---------------------------------------------------------------------------

def score(price_usd, cheapest, trip):
    """Lower is better: relative price plus a penalty per flight stop."""
    price_part = price_usd / cheapest if cheapest else 1.0
    stops = trip["stops"] if trip else 2
    return round(price_part + 0.15 * stops, 3)


def recommend(data, procedure, origin, budget_usd=None, require_jci=False,
              verified_jci=False, countries=None, limit=5):
    if procedure not in data["procedures"]:
        raise SystemExit(json.dumps({"error": f"unknown procedure: {procedure}",
                                     "known": sorted(data["procedures"])}))
    wanted = {c.lower() for c in countries or []}
    candidates = []
    for clinic in data["clinics"]:
        price = price_view(data, clinic, procedure)
        if price is None:
            continue
        if budget_usd is not None and price["usd"] > budget_usd:
            continue
        if require_jci and not has_jci(clinic, verified_jci):
            continue
        if wanted and clinic["country"].lower() not in wanted:
            continue
        candidates.append((clinic, price))
    cheapest = min((p["usd"] for _, p in candidates), default=0)
    ranked = []
    for clinic, price in candidates:
        trip = route(data, origin, clinic["airport"])
        ranked.append({
            "id": clinic["id"],
            "name": clinic["name"],
            "city": clinic["city"],
            "country": clinic["country"],
            "price": price,
            "accreditation": accreditation_view(clinic),
            "arabic_support": "yes" if clinic.get("arabic_support") else "no",
            "arabic_support_status": "verified" if clinic.get("arabic_support_verified") else "GUESS",
            "flight_from_origin": trip or "unknown route",
            "score": score(price["usd"], cheapest, trip),
        })
    ranked.sort(key=lambda r: r["score"])
    return {
        "procedure": procedure,
        "procedure_label": data["procedures"][procedure]["label"],
        "origin": origin,
        "filters": {"budget_usd": budget_usd, "require_jci": require_jci,
                    "verified_jci_only": verified_jci, "countries": sorted(wanted)},
        "count": len(ranked),
        "results": ranked[:limit],
        "disclaimer": disclaimer(data),
    }


def disclaimer(data):
    return (f"Dataset {data['dataset_version']} reviewed {data['last_reviewed']}. "
            "Prices marked GUESS are rough estimates, not quotes. Confirm price, "
            "accreditation and medical suitability with the clinic and the patient's doctor.")


# ---------------------------------------------------------------------------
# Maps skill bridge
# ---------------------------------------------------------------------------

def find_maps_client(explicit=None):
    if explicit:
        return Path(explicit)
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    candidates = [
        SKILL_DIR.parents[1] / MAPS_REL,              # installed: skills/<cat>/<skill>
        SKILL_DIR.parents[2] / "skills" / MAPS_REL,   # repo: optional-skills/<cat>/<skill>
        home / "skills" / MAPS_REL,
        home / "skills" / "maps" / "scripts" / "maps_client.py",
    ]
    return next((p for p in candidates if p.is_file()), None)


def run_maps(client, *args):
    if client is None:
        return {"error": "maps skill not found"}
    try:
        proc = subprocess.run([sys.executable, str(client), *args], capture_output=True,
                              text=True, timeout=MAPS_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return {"error": f"maps {args[0]} timed out"}
    return last_json(proc.stdout) or {"error": f"maps {args[0]} returned no JSON",
                                       "stderr": proc.stderr[-300:]}


def last_json(text):
    """The maps client can print one error object per mirror it tried; keep the last."""
    decoder, pos, last = json.JSONDecoder(), 0, None
    text = text.strip()
    while pos < len(text):
        try:
            last, end = decoder.raw_decode(text, pos)
        except json.JSONDecodeError:
            break
        pos = end
        while pos < len(text) and text[pos].isspace():
            pos += 1
    return last


def top_places(result, limit):
    if "error" in result:
        return {"error": result["error"]}
    return [{k: p.get(k) for k in ("name", "distance_m", "maps_url")}
            for p in result.get("results", [])[:limit]]


def maps_context(client, data, clinic):
    lat, lon = str(clinic["lat"]), str(clinic["lon"])
    airport = data["airports"][clinic["airport"]]["name"]
    transfer = run_maps(client, "distance", airport, "--to", f"{clinic['name']}, {clinic['city']}")
    if "error" not in transfer:
        transfer = {k: transfer.get(k) for k in ("distance_km", "duration_minutes")}
    return {
        "airport_transfer": transfer,
        "hotels": top_places(run_maps(client, "nearby", lat, lon, "hotel", "--radius", "2000",
                                      "--limit", "5"), 5),
        "pharmacies": top_places(run_maps(client, "nearby", lat, lon, "pharmacy", "--radius",
                                          "1000", "--limit", "3"), 3),
        "mosques": top_places(run_maps(client, "nearby", lat, lon, "mosque", "--radius",
                                       "2000", "--limit", "3"), 3),
        "timezone": run_maps(client, "timezone", lat, lon),
    }


# ---------------------------------------------------------------------------
# Itinerary
# ---------------------------------------------------------------------------

def build_days(proc, start, trip):
    days = []
    cursor = start

    def add(title, detail, count=1):
        nonlocal cursor
        first = cursor
        cursor = cursor + timedelta(days=count)
        days.append({"from": first.isoformat(), "to": (cursor - timedelta(days=1)).isoformat(),
                     "title": title, "detail": detail})

    add("Travel", f"Fly from origin ({trip}). Airport transfer to the hotel near the clinic.")
    add("Consultation and pre-procedure tests",
        "Meet the surgeon, blood work and imaging. Confirm the final price in writing.")
    if proc["hospital_nights"]:
        add("Procedure and hospital stay", "Admitted for the procedure.", proc["hospital_nights"])
    else:
        add("Procedure", "Outpatient or day-case procedure.")
    if proc["local_recovery_days"] > 1:
        add("Local recovery", "Stay near the clinic for follow-up visits.",
            proc["local_recovery_days"] - 1)
    final = "Fit-to-fly check and discharge summary" if proc["fit_to_fly_check"] else \
        "Final review and discharge summary"
    add(final, "Collect the medical report and medicines list for the doctor at home.")
    add("Return flight", "Fly home. Book a follow-up with the patient's local doctor.")
    return days


def itinerary(data, clinic_id, procedure, origin, start, maps_client=None, offline=False):
    clinic = next((c for c in data["clinics"] if c["id"] == clinic_id), None)
    if clinic is None:
        raise SystemExit(json.dumps({"error": f"unknown clinic: {clinic_id}"}))
    if procedure not in data["procedures"]:
        raise SystemExit(json.dumps({"error": f"unknown procedure: {procedure}"}))
    proc = data["procedures"][procedure]
    trip = route(data, origin, clinic["airport"])
    trip_text = (f"{origin} to {clinic['airport']}, {trip['stops']} stop(s), about "
                 f"{trip['approx_hours']} h, GUESS" if trip else "route unknown, check airlines")
    days = build_days(proc, start, trip_text)
    plan = {
        "clinic": {"id": clinic["id"], "name": clinic["name"], "city": clinic["city"],
                   "country": clinic["country"], "accreditation": accreditation_view(clinic)},
        "procedure": procedure,
        "procedure_label": proc["label"],
        "length_note": "Stay lengths are GUESSES from typical recovery; the surgeon decides.",
        "price": price_view(data, clinic, procedure),
        "start": start.isoformat(),
        "end": days[-1]["to"],
        "total_days": (date.fromisoformat(days[-1]["to"]) - start).days + 1,
        "days": days,
        "checklist": [
            "Passport valid 6+ months and the destination visa or e-visa",
            "Medical reports, imaging and current medicines list (English copies)",
            "Travel and medical insurance that covers the procedure abroad",
            "Companion for the trip if the procedure needs one",
        ],
        "disclaimer": disclaimer(data),
    }
    if offline:
        plan["maps"] = {"skipped": "offline mode"}
    else:
        plan["maps"] = maps_context(find_maps_client(maps_client), data, clinic)
    return plan


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def cmd_procedures(data, _args):
    return {k: v["label"] for k, v in data["procedures"].items()}


def cmd_clinics(data, args):
    rows = []
    for c in data["clinics"]:
        if args.procedure and args.procedure not in c.get("prices_usd", {}):
            continue
        if args.country and c["country"].lower() != args.country.lower():
            continue
        rows.append({"id": c["id"], "name": c["name"], "city": c["city"],
                     "country": c["country"], "accreditation": accreditation_view(c),
                     "procedures": sorted(c.get("prices_usd", {}))})
    return {"count": len(rows), "clinics": rows}


def cmd_recommend(data, args):
    budget = args.budget_usd
    if args.budget_omr is not None:
        budget = round(args.budget_omr / data["usd_to_omr"], 2)
    return recommend(data, args.procedure, args.origin, budget, args.require_jci,
                     args.verified_jci, args.country, args.limit)


def cmd_itinerary(data, args):
    start = date.fromisoformat(args.start) if args.start else date.today() + timedelta(days=30)
    return itinerary(data, args.clinic, args.procedure, args.origin, start,
                     args.maps_client, args.offline)


COMMANDS = {
    "procedures": cmd_procedures,
    "clinics": cmd_clinics,
    "recommend": cmd_recommend,
    "itinerary": cmd_itinerary,
}


def build_parser():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--data", default=str(DEFAULT_DATA), help="clinic dataset JSON")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("procedures")
    pc = sub.add_parser("clinics")
    pc.add_argument("--procedure")
    pc.add_argument("--country")
    pr = sub.add_parser("recommend")
    pr.add_argument("procedure")
    pr.add_argument("--origin", default="SLL", help="origin airport code")
    pr.add_argument("--budget-usd", type=float)
    pr.add_argument("--budget-omr", type=float)
    pr.add_argument("--require-jci", action="store_true")
    pr.add_argument("--verified-jci", action="store_true",
                    help="with --require-jci, drop clinics whose JCI status is a guess")
    pr.add_argument("--country", action="append", help="repeatable")
    pr.add_argument("--limit", type=int, default=5)
    pi = sub.add_parser("itinerary")
    pi.add_argument("clinic", help="clinic id from recommend")
    pi.add_argument("procedure")
    pi.add_argument("--origin", default="SLL")
    pi.add_argument("--start", help="YYYY-MM-DD travel date (default: 30 days from today)")
    pi.add_argument("--maps-client", help="path to maps_client.py if not auto-found")
    pi.add_argument("--offline", action="store_true", help="skip maps lookups")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    data = load_data(args.data)
    if getattr(args, "origin", None):
        args.origin = args.origin.upper()
    print(json.dumps(COMMANDS[args.command](data, args), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
