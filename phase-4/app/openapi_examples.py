"""Merges app/openapi_examples.json (real examples, made by scripts/generate_openapi_examples.py) into the OpenAPI
document, so every endpoint on /docs shows a copy-paste curl command, and a request body and/or a real response."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi

EXAMPLES_FILE = Path(__file__).with_name("openapi_examples.json")


def _load() -> dict:
    try:
        return json.loads(EXAMPLES_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def install(app: FastAPI) -> None:
    def custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema
        spec = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
        examples = _load()
        for path, item in spec["paths"].items():
            for method, op in item.items():
                ex = examples.get(f"{method.upper()} {path}")
                if not ex:
                    continue
                text = (op.get("description") or "").rstrip()
                block = ["", "**Example** (`$BASE` = your server, `$TOKEN` = the token from `/api/v1/auth/login`)", "```bash", ex["curl"], "```"]
                if ex.get("response_note"):
                    block.append(ex["response_note"])
                op["description"] = (text + "\n" if text else "") + "\n".join(block)
                if "request" in ex and "requestBody" in op:
                    for media in op["requestBody"]["content"].values():
                        media["example"] = ex["request"]
                if "response" in ex:
                    ok = op["responses"].get("200") or op["responses"].get("202")
                    if ok:
                        ok.setdefault("content", {}).setdefault("application/json", {})["example"] = ex["response"]
        app.openapi_schema = spec
        return spec

    app.openapi = custom_openapi
