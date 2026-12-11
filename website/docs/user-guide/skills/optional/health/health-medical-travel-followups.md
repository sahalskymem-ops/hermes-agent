---
title: "Medical Travel Followups — Patient reminders for medical travel and recovery"
sidebar_label: "Medical Travel Followups"
description: "Patient reminders for medical travel and recovery"
---

{/* This page is auto-generated from the skill's SKILL.md by website/scripts/generate-skill-docs.py. Edit the source SKILL.md, not this page. */}

# Medical Travel Followups

Patient reminders for medical travel and recovery.

## Skill metadata

| | |
|---|---|
| Source | Optional — install with `hermes skills install official/health/medical-travel-followups` |
| Path | `optional-skills/health/medical-travel-followups` |
| Version | `0.1.0` |
| Author | sahal (sahalskymem-ops), Hermes Agent |
| License | MIT |
| Platforms | linux, macos, windows |
| Tags | `health`, `medical-tourism`, `reminders`, `cron`, `patients`, `travel`, `visa` |

## Reference: full SKILL.md

:::info
The following is the complete skill definition that Hermes loads when this skill is triggered. This is what the agent sees as instructions when the skill is active.
:::

# Medical Travel Follow-ups Skill

Schedules a medical-travel patient's reminders as one-shot cron jobs: pre-travel checklist
nudges, visa and document checks, and post-operative check-ins after the procedure and after
the return home. A helper script turns the patient's dates into a reviewed plan; the agent then
creates one `cronjob_manage` job per line. It does not give medical advice: post-op check-ins
only ask questions and route red-flag symptoms to the treating hospital or emergency services.

## When to Use

- A coordinator books a patient (for example from Salalah or Muscat) for treatment abroad and
  wants the reminder sequence set up.
- A patient's travel, procedure or return date changes and the reminders must move.
- A coordinator asks which reminders are scheduled for a patient, or wants them cancelled.

## Prerequisites

- Cron available in this session (`cronjob_manage` tool).
- A connected messaging platform to reach the patient, usually WhatsApp (`whatsapp_cloud`), and
  the patient's chat id on it. Without one, deliver to `origin` so the coordinator gets the
  text to forward by hand.
- Python 3.9+ (stdlib only; uses `zoneinfo`).

## How to Run

```bash
python "${HERMES_SKILL_DIR}/scripts/plan_followups.py" --patient-ref SLL-0042 --travel-date 2027-02-01 --procedure-date 2027-02-03 --return-date 2027-02-15 --destination India --visa-required yes --deliver origin
```

Run it with the `terminal` tool. It prints a JSON list; each entry carries `name`, `schedule`
(offset-aware ISO timestamp), `deliver`, `category` and `prompt`.

## Quick Reference

| Flag | Default | Meaning |
|---|---|---|
| `--patient-ref` | required | Short case ID. Never a full name, civil ID or diagnosis. |
| `--travel-date` | required | Departure from Oman, `YYYY-MM-DD`. |
| `--procedure-date` | required | `YYYY-MM-DD`. |
| `--return-date` | none | Adds the welcome-home check-in. |
| `--destination` | required | Country or city of the hospital. |
| `--visa-required` | `yes` | `no` drops the visa status check. |
| `--time` | `10:00` | Patient-local send time. |
| `--tz` | `Asia/Muscat` | Patient's IANA zone. |
| `--deliver` | `origin` | Cron deliver target, e.g. `whatsapp_cloud:<chat_id>`. |
| `--language` | `ar` | `ar` or `en` for the patient message. |

Default sequence (days relative to the anchor date):

| Category | Anchor | Days |
|---|---|---|
| documents | travel | -45, -21 (visa only), -7 |
| pre-travel | travel | -30, -14, -3, -1 |
| post-op | procedure | +1, +3, +7, +14, +30, +90 |
| post-op | return | +1 |

Reminders already in the past are dropped, so a late booking only gets the ones still ahead.

## Procedure

1. Collect the patient ref, dates, destination, visa need, language and the deliver target.
   Done when every required flag has a value.
2. Run the script with `terminal`. Done when it exits 0 and prints the plan.
3. Show the coordinator a short table of name, local date/time and category, and get a yes.
   Done when they confirm.
4. For each entry call `cronjob_manage` with `action=create`, and `name`, `schedule`, `prompt`
   and `deliver` copied from the entry unchanged. Done when every create returns success.
5. To reschedule: `cronjob_manage action=list`, remove every job whose name starts with
   `mtf:<patient_ref>:`, then repeat steps 2–4 with the new dates. Done when the list shows
   only the new set.
6. To cancel: list, then remove every `mtf:<patient_ref>:` job. Done when none remain.

## Pitfalls

- Keep health details out of job names and prompts: they sit in `jobs.json` and cron logs.
  The ref plus dates is enough for the message.
- Copy `schedule` verbatim. It already carries the patient's UTC offset; rewriting it as a
  naive time makes it fire in the profile's zone instead.
- Post-op jobs must keep the red-flag escalation text the script adds. Do not trim it.
- One patient, one ref. Reusing a ref makes step 5 delete another patient's reminders.

## Verification

- `cronjob_manage action=list` shows one `mtf:<patient_ref>:` job per plan entry, each with a
  `next_run_at` matching the plan.
- Optional dry run: `cronjob_manage action=run` on the first job delivers a sample message to
  the coordinator's own chat before the patient's target is used.
