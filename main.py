"""ASGI adapter. Only a trusted app may supply caller_id and role."""

import json
import logging
import os
import secrets
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.access import ROLES
from app.catalog import call_tool, describe_tools
from app.common import ToolError
from app.store import DEFAULT_DATA_DIR, DEFAULT_LOG_PATH, Store

MAX_BYTES = 32_768
logger = logging.getLogger(__name__)


def unique_fields(pairs: list[tuple[str, object]]) -> dict:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate JSON key")
    return result


async def read_request(request: Request) -> dict:
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > MAX_BYTES:
            raise ToolError("invalid_request", "Body exceeds 32 KiB.")
        payload.extend(chunk)
    try:
        body = json.loads(payload.decode("utf8"), object_pairs_hook=unique_fields)
        # Reject unpaired Unicode surrogates before they can reach storage.
        json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf8")
    except (ValueError, RecursionError) as exc:
        raise ToolError("invalid_request", "Send a UTF-8 JSON object with unique keys.") from exc
    if not isinstance(body, dict) or body.keys() - {"caller_id", "role", "args"}:
        raise ToolError("invalid_request", "Use only caller_id, role and args.")
    return body


def request_spec() -> dict:
    samples = json.loads((Path(DEFAULT_DATA_DIR) / "sample_calls.json").read_text(encoding="utf8"))
    schema = {
        "type": "object",
        "required": ["caller_id", "role"],
        "additionalProperties": False,
        "properties": {
            "caller_id": {"type": "string"},
            "role": {"type": "string", "enum": list(ROLES)},
            "args": {"type": ["object", "null"]},
        },
    }
    examples = {item["tool"]: {"value": item["request"]} for item in samples}
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": schema, "examples": examples}},
        }
    }


def create_app(log_path: str | Path = DEFAULT_LOG_PATH, *, evaluator: bool = True) -> FastAPI:
    dependencies = []
    if not evaluator:
        token = os.getenv("ALCOVIA_GATEWAY_TOKEN", "")
        if len(token) != 64 or any(c not in "0123456789abcdefABCDEF" for c in token):
            raise RuntimeError("Set ALCOVIA_GATEWAY_TOKEN to a random hex token of 64 characters.")

        async def require_gateway(request: Request) -> None:
            supplied = request.headers.get("authorization", "").encode()
            if not secrets.compare_digest(supplied, f"Bearer {token}".encode()):
                raise ToolError("forbidden", "Trusted gateway credentials required.")

        dependencies.append(Depends(require_gateway))

    api = FastAPI(
        dependencies=dependencies,
        title="Alcovia assistant tools",
        docs_url="/docs" if evaluator else None,
        redoc_url=None,
        openapi_url="/openapi.json" if evaluator else None,
    )
    store = Store(log_path=log_path)

    @api.exception_handler(ToolError)
    async def refused(request: Request, error: ToolError):
        return JSONResponse(error.to_json())

    @api.exception_handler(OSError)
    async def unavailable(request: Request, error: OSError):
        logger.error("Action storage unavailable (%s)", type(error).__name__)
        return JSONResponse(
            ToolError("invalid_request", "Storage unavailable. Check state before retrying.").to_json(),
            status_code=503,
        )

    @api.get("/tools")
    def tools():
        return describe_tools()

    if evaluator:

        @api.post("/reset")
        def reset():
            store.reset()
            return {"ok": True, "data": {}}

    @api.post("/tools/{name}", openapi_extra=request_spec() if evaluator else {})
    async def call(name: str, request: Request):
        body = await read_request(request)
        return await run_in_threadpool(call_tool, store, name, body)

    return api


app = create_app(evaluator=os.getenv("ALCOVIA_MODE", "evaluation") == "evaluation")
