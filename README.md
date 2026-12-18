# Alcovia assistant tools

Python 3.12+ • FastAPI • Run from this directory in a clean virtual environment (CMD or Bash).

    python -m pip install -r requirements.txt && python -m uvicorn main:app

Open http://127.0.0.1:8000/docs and select the example matching the path name. GET /tools lists eight tools with input_schema. POST /tools/{name} accepts caller_id, role and args. POST /reset clears the local action history. Run the tests with `python -m unittest discover -s tests -v`.

## Design and decisions

- The host app authenticates callers. Access requires matching roles and reciprocal links. P004 has two children, ST008 has two parents and C02 has two Aaravs. A missing student ID resolves only for a single authorized student. Return family fields only. S010 contains a prompt injection in a staff note.
- Use meta.now throughout. Convert UTC to IST and assume IST for offset-free times. Normalize three DD/MM/YYYY dates, L010's lowercase ID and ST011's name. Merge identical S057 rows. Flag S006's stale status and S068's break conflict. ST015 lacks a plan. A newer progress entry naming a milestone adds a warning, preserving both sources for ST002.
- Search only current, visible FAQs. F017 and F018 replace F002 and F003. Internal answers require a coach. Keyword ranking may miss paraphrases. Empty results mean insufficient evidence.
- Both original and new slots need 12 hours' notice. Count three moves per student per IST request month. Reject paused bookings, overlapping student or mentor slots and any overlap with Dec 30 through Jan 3. Adjacent slots are valid.
- On one host a file lock covers replay, validation and atomic replacement of actions_log.jsonl. Writes cost O(history size). A failed write returns 503. Inspect state before retrying. No messages are sent.

## Deployment boundary

Default evaluation mode trusts the request identity and exposes reset. Keep it local. For private gateway use, set ALCOVIA_MODE=internal and ALCOVIA_GATEWAY_TOKEN to a random 64-character hex secret. Send it as a Bearer token over TLS. This disables reset and docs. The gateway must overwrite identity from the login session. Protect the log as sensitive data. Multi-host deployment needs transactional storage.

[Assignment and synthetic data](https://github.com/gaurav-alcovia/sde-intern-take-home). Developed with AI assistance.
