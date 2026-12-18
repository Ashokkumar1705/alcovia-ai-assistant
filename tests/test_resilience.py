"""Exercise storage failures, competing workers and the public JSON boundary."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from helpers import LOG_PATH, ToolTestCase, call, http, log_lines, reset

from main import create_app

MOVE = "/tools/reschedule_session"


def booking(student, session):
    return {
        "role": "teen",
        "caller_id": student,
        "args": {"session_id": session, "new_datetime": "2026-12-28T09:00:00+05:30"},
    }


class StorageTests(ToolTestCase):
    def test_two_workers_cannot_double_book_mentor(self):
        workers = [create_app(LOG_PATH), create_app(LOG_PATH)]
        requests = [booking("ST001", "S001"), booking("ST005", "S002")]
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs = [
                pool.submit(http, "POST", MOVE, body, application=worker)
                for worker, body in zip(workers, requests, strict=True)
            ]
            results = [job.result()[1] for job in jobs]
        self.assertEqual(sum(r["ok"] for r in results), 1)
        self.assertEqual(len(log_lines()), 1)
        self.assertError(next(r for r in results if not r["ok"]), "invalid_request")

    def test_concurrent_feedback_stays_unique(self):
        def write(i):
            return call("log_feedback", "P001", "parent", text=f"line one\nline {i}")

        with ThreadPoolExecutor(max_workers=6) as pool:
            responses = list(pool.map(write, range(12)))
        ids = {self.assertOk(r)["feedback"]["feedback_id"] for r in responses}
        self.assertEqual(len(ids), 12)
        self.assertEqual([row["seq"] for row in log_lines()], list(range(1, 13)))

    def test_failed_commit_preserves_previous_actions_and_session(self):
        self.assertOk(call("log_feedback", "ST001", "teen", text="keep"))
        initial = self.sessions("ST001", "teen")
        before = Path(LOG_PATH).read_bytes()
        with patch("app.journal.os.replace", side_effect=OSError("private details")):
            status, result = http("POST", MOVE, booking("ST001", "S001"))
            self.assertEqual(status, 503)
            self.assertFalse(result["ok"])
            self.assertNotIn("private details", str(result))
            self.assertFalse(reset()["ok"])
        self.assertEqual(before, Path(LOG_PATH).read_bytes())
        self.assertEqual(initial, self.sessions("ST001", "teen"))

    def test_incomplete_history_fails_closed(self):
        Path(LOG_PATH).write_bytes(b'{"seq":')
        status, result = http("POST", MOVE, booking("ST001", "S001"))
        self.assertEqual(status, 503)
        self.assertFalse(result["ok"])
        self.assertEqual(Path(LOG_PATH).read_bytes(), b'{"seq":')
        self.assertOk(reset())


class BoundaryTests(ToolTestCase):
    @patch.dict("os.environ", {"ALCOVIA_GATEWAY_TOKEN": "a" * 64})
    def test_internal_mode_has_no_reset_or_documentation(self):
        app = create_app(LOG_PATH, evaluator=False)
        self.assertError(http("GET", "/tools", application=app)[1], "forbidden")
        headers = {"Authorization": "Bearer " + "a" * 64}
        self.assertEqual(len(http("GET", "/tools", application=app, headers=headers)[1]), 8)
        self.assertEqual(http("POST", "/reset", {}, application=app)[0], 404)
        self.assertEqual(http("GET", "/openapi.json", application=app)[0], 404)

    def test_examples_execute(self):
        spec = http("GET", "/openapi.json")[1]["paths"]["/tools/{name}"]["post"]
        examples = spec["requestBody"]["content"]["application/json"]["examples"]
        self.assertEqual(set(examples), {x["name"] for x in http("GET", "/tools")[1]})
        for name, example in examples.items():
            self.assertOk(http("POST", "/tools/" + name, example["value"])[1])

    def test_invalid_envelopes_never_write(self):
        for raw in [
            b'{"caller_id":"P001","caller_id":"P002","role":"parent"}',
            b'{"role":"teen","caller_id":"ST001","args":{"text":"\\ud800"}}',
            b'{"caller_id":"ST001","role":"teen","args":{"text":"yes"},"admin":true}',
            b" " * 32769,
            b"\xff",
            b"NaN",
        ]:
            result = http("POST", "/tools/log_feedback", raw=raw)[1]
            self.assertError(result, "invalid_request")
            self.assertEqual(set(result["error"]), {"message", "code"})
        self.assertEqual(log_lines(), [])

    def test_no_guess_from_generic_terms(self):
        for query in [
            "mentor salary",
            "Can I cancel a session?",
            "Can I move to another city?",
            "How much does the programme cost?",
            "retention discount",
        ]:
            self.assertEqual(
                self.assertOk(call("search_faqs", "ST001", "teen", query=query))["results"], [], query
            )

    def test_dates_and_ids_preserve_all_progress(self):
        entries = []
        for i in range(1, 16):
            data = self.assertOk(
                call("get_progress", f"ST{i:03}", "teen", **{"from": "2026-01-01", "to": "2026-12-31"})
            )
            entries.extend(data["entries"])
        self.assertEqual(len({e["log_id"] for e in entries}), 57)

    @patch.dict("os.environ", {"ALCOVIA_GATEWAY_TOKEN": ""})
    def test_internal_mode_requires_credentials(self):
        with self.assertRaises(RuntimeError):
            create_app(LOG_PATH, evaluator=False)

    def test_all_current_questions(self):
        from app.store import Store

        for faq in Store(log_path=LOG_PATH).faqs:
            answer = call("search_faqs", "C01", "coach", query=faq["question"])
            self.assertEqual(self.assertOk(answer)["results"][0]["faq_id"], faq["faq_id"])

    def test_malformed_booking_times(self):
        for time in ["20261229", "2026-12-29T15:00:00+05:75", "2026-12-29T15:00:00.999Z"]:
            self.assertError(
                call("reschedule_session", "ST001", "teen", session_id="S001", new_datetime=time),
                "invalid_request",
            )
        self.assertEqual(log_lines(), [])
