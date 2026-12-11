---
title: "Medical Travel Planner — Match clinics to a procedure and plan the treatment trip"
sidebar_label: "Medical Travel Planner"
description: "Match clinics to a procedure and plan the treatment trip"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Medical Travel Planner

Match clinics to a procedure and plan the treatment trip.

## Skill metadata

| | |
|---|---|
| Source | Optional — install with `hermes skills install official/health/medical-travel-planner` |
| Path | `optional-skills/health/medical-travel-planner` |
| Version | `0.1.0` |
| Author | sahal (sahalskymem-ops), Hermes Agent |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `health`, `medical-tourism`, `clinics`, `hospitals`, `jci`, `itinerary`, `travel`, `oman` |
| Related skills | [`maps`](../../bundled/productivity/productivity-maps.md) |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Hermes loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Medical Travel Planner Skill

Recommends clinics abroad for a procedure from a local dataset (price, accreditation such
as JCI, city, flight stops from the patient's airport) and drafts a day-by-day treatment
trip. The `maps` skill adds the airport transfer, nearby hotels, pharmacies and mosques.
It does not give medical advice, book anything, or quote real prices: the shipped dataset is
a starter set and every unverified value is labelled `GUESS`.

## When to Use

- A patient asks where to get a procedure abroad, within a budget, or only at JCI hospitals.
- Comparing a shortlist of hospitals on price, accreditation and travel from their city.
- Turning a chosen hospital into a trip plan with dates, recovery days and a packing checklist.
- Not for diagnosis, choosing a treatment, or emergencies: send those to a doctor.

## Prerequisites

- Python 3.8+, stdlib only. No API keys.
- The `maps` skill (bundled) for the itinerary's map details. Without network access, or if
  `maps` is missing, the itinerary still builds and the map section carries an `error`.
- Default origin is Salalah (`SLL`). Pass `--origin MCT` (or any code in `routes_from`) for others.

## How to Run

Run through `terminal`. Paths are relative to this skill's directory:

```bash
MT=scripts/medtravel.py
python $MT recommend knee_replacement --budget-omr 4000 --require-jci
python $MT itinerary aster-medcity-cok knee_replacement --start 2027-01-10
```

All output is JSON.

## Quick Reference

| Command | Purpose |
|---|---|
| `procedures` | Procedure keys and labels the dataset knows |
| `clinics [--procedure P] [--country C]` | Browse the dataset |
| `recommend P [--budget-usd N \| --budget-omr N] [--require-jci] [--verified-jci] [--country C]... [--origin SLL] [--limit 5]` | Ranked shortlist |
| `itinerary CLINIC_ID P [--start YYYY-MM-DD] [--origin SLL] [--offline] [--maps-client PATH]` | Trip plan plus maps details |
| `--data FILE` (before the command) | Use another clinic dataset with the same shape |

Ranking: price relative to the cheapest match, plus 0.15 per flight stop from the origin.
Lower `score` is better.

## Procedure

1. Map the patient's words to a procedure key with `procedures` ("knee op" → `knee_replacement`).
   Ask for budget, preferred countries and whether JCI is a must before recommending.
2. Run `recommend`. Present the top 3 as a short list: hospital, city, price in OMR and USD,
   accreditation, flight stops, and Arabic support. Say "estimate" for any `GUESS` price and
   "unverified" for any `GUESS` accreditation; link `accreditation.source` when present.
3. When the patient picks one, run `itinerary` with their travel date. Present the day ranges,
   total days, the hotels and mosques near the hospital (with `maps_url`), and the checklist.
4. End every answer with the `disclaimer` text in plain words: prices and stay lengths are
   estimates, and the hospital and the patient's own doctor confirm the plan.
5. For a current price or accreditation, check with `web_search` / `web_extract` (the JCI site,
   the hospital's international patient page) and tell the user what you found.

## Pitfalls

- Never present a `GUESS` price as a quote, and never call a `GUESS` accreditation confirmed.
- Stay lengths come from the `procedures` table and are typical, not medical guidance.
- Flight routes in `routes_from` are rough guesses; airline schedules change every season.
- Clinic coordinates are approximate (`coords_verified: false`); maps results near them are
  good for "hotels in the area", not for exact walking distances.
- `royal-hospital-mct` has no prices on purpose: it is the domestic public referral option.
- The maps APIs rate-limit; one itinerary makes about five map calls.

## Verification

```bash
python scripts/medtravel.py recommend knee_replacement --require-jci --verified-jci --limit 1
# Should return one JCI hospital whose accreditation.status is "verified"

python scripts/medtravel.py itinerary aster-medcity-cok knee_replacement --start 2027-01-10 --offline
# Should return 17 total_days ending 2027-01-26
```
