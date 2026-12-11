---
name: medical-tourism-intake
description: "Run a patient enquiry for treatment abroad over chat."
version: 0.1.0
author: sahal (sahalskymem-ops), Hermes Agent
license: MIT
platforms: [linux, macos, windows]
metadata:
  hermes:
    tags: [health, medical-tourism, intake, whatsapp, patients, consent]
    category: health
---

# Medical Tourism Intake Skill

Runs a structured first enquiry with a patient (or a family member) who wants treatment abroad, usually over WhatsApp: what procedure, budget, dates, medical history, reports, and consent to store and share their health information. Every answer goes into a case record that a human coordinator picks up. It does not give medical advice, quote prices, recommend hospitals, or book anything.

## When to Use

- A new WhatsApp (or other gateway) message asks about treatment, surgery, or a hospital abroad.
- A patient with an open case sends more details or a report (PDF, photo of a scan or lab result).
- The coordinator asks "what's missing on case MT-...?" or "give me the summary for ...".

Don't use for: general health questions, emergencies (see Pitfalls), or follow-up after a case is handed off; the coordinator owns those.

## Prerequisites

- A gateway platform the patient writes on, typically `whatsapp` or `whatsapp_cloud`. Documents the patient sends arrive as `[The user sent a document: '...'. It is saved at: <path>]`; images arrive described, with their saved path.
- Python 3.11+ for `scripts/case_record.py` (stdlib only). Cases live under `$HERMES_HOME/medical-tourism/cases/<case_id>/`.
- Business details to fill into `templates/consent.md` before going live: company name, who receives data (partner hospitals), retention period, contact for deletion requests.

## How to Run

Run the helper with `terminal`, from this skill's folder:

```bash
python scripts/case_record.py find --phone "+968 9xxx xxxx"
python scripts/case_record.py new --phone "+968 9xxx xxxx" --language ar
python scripts/case_record.py consent MT-20261211-ABC123 --granted --quote "نعم موافق"
python scripts/case_record.py set MT-20261211-ABC123 "procedure.requested=knee replacement" budget.amount=4000 budget.currency=OMR
python scripts/case_record.py add MT-20261211-ABC123 medical.medications "metformin 500mg"
python scripts/case_record.py attach MT-20261211-ABC123 "<saved path>" --label "MRI right knee 2026-10"
python scripts/case_record.py status MT-20261211-ABC123
python scripts/case_record.py summary MT-20261211-ABC123
```

Every command except `summary` prints JSON; `status` lists the `missing` required fields, which is the to-do list for the conversation. An `{"error": ...}` reply (exit code 2) means nothing was saved.

## Quick Reference

| Step | Collect | Fields |
|---|---|---|
| 1 Greet | language, who is writing | `patient.language`, `enquirer.relation`, `patient.name` |
| 2 Consent | yes/no in their own words | `consent` command |
| 3 Request | procedure, diagnosis, urgency, countries | `procedure.*` |
| 4 Patient | age, sex, city, passport | `patient.*` |
| 5 Budget | amount, currency, what it covers, who pays | `budget.*` |
| 6 Dates | earliest, latest, flexible, companions, visa | `dates.*`, `travel.*` |
| 7 History | conditions, medications, allergies, surgeries | `medical.*` |
| 8 Reports | any scans, labs, doctor letters | `attach` |
| 9 Close | read back summary, next step | `stage ... handed_off` |

Required for completion: name, age, city, relation, procedure, budget amount + currency + funding, earliest date, conditions, medications, allergies, and granted consent. Use `none` for an empty medical list, never leave it blank.

Full bilingual wording: `references/question-flow.md`. Consent text: `templates/consent.md`.

## Procedure

### 1. Find or open the case

Run `find --phone` with the sender's number. If a case is open, run `status` and continue from the first missing field; greet them back by name. Otherwise run `new`. Reply in the language they wrote in (Arabic or English); switch if they switch. Done when you have a case id.

### 2. Ask for consent before any health detail

Send the consent message from `templates/consent.md` in their language and wait for a clear yes or no. Record it with `consent --granted` or `--declined` and their exact words as `--quote`. The script refuses `medical.*` fields and reports until consent is granted. If they decline, thank them, say a coordinator can still call them about general options, and stop. If they send medical details before answering, don't store them; ask for consent first. Done when consent is recorded.

### 3. Collect the request, one or two questions per message

Follow `references/question-flow.md`. Keep messages short (WhatsApp, often on a phone, often a family member writing for an elderly parent). Save each answer with `set` or `add` right after it arrives, not at the end, so nothing is lost if the chat stops. Normalise as you save: dates as `YYYY-MM-DD` (ask for a month if they say "after Ramadan" and note the original words in `notes`), budget as a number plus `OMR`/`USD`, lists separated by `;`. Done when `status` shows no missing fields, or the patient has said they don't know a field (record `unknown` in `notes` and move on).

### 4. Receive reports

When a document or image arrives, `attach` its saved path with a short label (type, body part, date if visible). Don't interpret the report to the patient. If a file is unreadable or is clearly not medical, say so and ask them to resend. Done when every file they sent is attached.

### 5. Read back and hand off

Send a short read-back of the request (procedure, budget, dates, number of reports) and ask them to confirm or correct. Then run `stage <case> handed_off` (refused while fields are missing) and tell them a coordinator will contact them, with the business-hours wording from the question flow. Post the `summary` output to the coordinator's channel if one is configured. Done when the stage is `handed_off` and the patient knows what happens next.

## Pitfalls

- **Emergencies.** Chest pain, trouble breathing, heavy bleeding, stroke signs, suicidal thoughts, or "is this urgent?" about a sudden symptom: stop the intake and tell them to call 9999 (Oman emergency) or go to the nearest emergency department now. Record `procedure.urgency=urgent` and a note.
- **Medical advice.** Never say which treatment, country, or hospital is best, whether surgery is needed, or what a report means. "The coordinator and the hospital's doctors will review this" is the answer.
- **Prices and promises.** Never quote costs, waiting times, success rates, or visa outcomes.
- **Consent drift.** Consent covers this enquiry and sharing with partner hospitals for a quote. Anything else (marketing, testimonials) needs a separate ask.
- **Third parties.** When a son or daughter writes for a parent, record `enquirer.relation` and note whether the patient agreed to the enquiry.
- **Phone formats.** Omani numbers arrive as `9xxxxxxx`, `+968...`, or `00968...`; the script normalises all to `+968...`, so always pass the raw sender id.
- **Long voice notes.** Summarise what you understood and confirm before saving.

## Verification

- [ ] `status` shows `consent: granted` before any `medical.*` value or report exists in `case.json`.
- [ ] Every report the patient sent is listed in `reports` with a sha256, and the copy is in `reports/`.
- [ ] `summary` reads cleanly to someone who never saw the chat.
- [ ] No message to the patient contains a price, a recommendation, or a reading of a report.
- [ ] Declined cases have stage `declined` and hold no health data.
