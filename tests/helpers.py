"""Exercise the ASGI boundary against a disposable journal."""

import asyncio
import atexit
import json
import os
import tempfile
import unittest

import httpx

from app.store import ROOT
from main import create_app

_temp = tempfile.TemporaryDirectory()
atexit.register(_temp.cleanup)
LOG_PATH = os.path.join(_temp.name, "actions_log.jsonl")
api = create_app(LOG_PATH)

with open(os.path.join(ROOT, "data", "sample_calls.json"), encoding="utf-8") as _f:
    SAMPLES = json.load(_f)


async def request(method, path, body=None, raw=None, application=api, headers=None):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=application), base_url="http://test"
    ) as client:
        response = await client.request(method, path, content=raw, json=body, headers=headers)
    return response.status_code, response.json()


def http(*args, **kwargs):
    return asyncio.run(request(*args, **kwargs))


def call(tool, caller_id, role, **args):
    return http("POST", f"/tools/{tool}", {"caller_id": caller_id, "role": role, "args": args})[1]


def reset():
    return http("POST", "/reset", {})[1]


def log_lines():
    if not os.path.exists(LOG_PATH):
        return []
    with open(LOG_PATH, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


class ToolTestCase(unittest.TestCase):
    def setUp(self):
        reset()

    def assertOk(self, response):
        self.assertTrue(response.get("ok"), response)
        return response["data"]

    def assertError(self, response, code):
        self.assertFalse(response.get("ok"), response)
        self.assertEqual(response["error"]["code"], code, response)
        self.assertNotIn("data", response)
        return response["error"]

    def sessions(self, caller_id, role, **args):
        return self.assertOk(call("list_sessions", caller_id, role, **args))["sessions"]

    def session(self, session_id, caller_id, role, **args):
        matches = [s for s in self.sessions(caller_id, role, **args) if s["session_id"] == session_id]
        self.assertEqual(len(matches), 1)
        return matches[0]
