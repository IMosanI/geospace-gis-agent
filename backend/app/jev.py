"""TypeSafe Jev adapter for bounded GIS tool selection.

Only task text, tool descriptions and compact selected dataset metadata leave the server.
Credentials remain server-side and are never included in responses.
"""

from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import httpx

API_URL = "https://api.typesafe.ai/v1/systemone"
MODEL = "jev-latest"
LOCAL_ENV = Path(__file__).resolve().parents[2] / ".env"


class JevUnavailable(Exception):
    """The decision service cannot provide a usable answer."""


def api_key() -> str | None:
    value = os.environ.get("TYPESAFE_API_KEY")
    if value:
        return value.strip()
    if LOCAL_ENV.exists():
        for line in LOCAL_ENV.read_text(encoding="utf-8").splitlines():
            if line.startswith("TYPESAFE_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"') or None
    return None


def choose_tool(goal: str, tools: list[dict[str, str]], client: httpx.Client | None = None, *, dataset: dict | None = None, secondary_dataset: dict | None = None, raster: dict | None = None) -> dict[str, Any]:
    """Ask Jev to choose one registered logical tool or unsupported.

    This is semantic selection only: no GIS calculation or permission check is
    delegated to Jev. The caller must validate parameters before execution.
    """
    key = api_key()
    if not key:
        raise JevUnavailable("Jev API key is not configured")
    candidates = {item["id"]: item["description"] for item in tools}
    if not candidates or "unsupported" in candidates:
        raise ValueError("registered tool candidates are invalid")
    candidates["unsupported"] = "The registered tools cannot fulfill the request."
    payload = {
        "model": MODEL,
        "state": {"user_request": goal, "registered_gis_tools": tools},
        "questions": {
            "tool": {
                "type": "choice",
                "instructions": "Choose the registered GIS tool that best matches user_request. Select unsupported when no candidate can fulfill it. Do not infer missing parameters or assume tools exist outside registered_gis_tools.",
                "criteria": candidates,
            }
        },
    }
    if dataset is not None:
        payload["state"]["selected_dataset"] = dataset
    if secondary_dataset is not None:
        payload["state"]["secondary_dataset"] = secondary_dataset
    if raster is not None:
        payload["state"]["selected_raster"] = raster
    owns_client = client is None
    transport = client or httpx.Client(timeout=10)
    try:
        for attempt in range(2):
            try:
                response = transport.post(
                    API_URL,
                    json=payload,
                    headers={"Authorization": "Bearer " + key},
                )
            except httpx.RequestError as error:
                if attempt == 0:
                    time.sleep(0.2)
                    continue
                raise JevUnavailable("Jev connection failed") from error
            if response.status_code in (429, 529) and attempt == 0:
                time.sleep(0.2)
                continue
            if response.status_code == 401:
                raise JevUnavailable("Jev authentication failed")
            if response.status_code != 200:
                raise JevUnavailable(f"Jev service returned HTTP {response.status_code}")
            try:
                body = response.json()
                answer = body["answers"]["tool"]
                choice = answer["choice"]
                confidence = float(answer["confidence"])
                probabilities = answer["probabilities"]
                if answer["type"] != "choice" or choice not in candidates:
                    raise ValueError("unexpected choice")
                if not 0 <= confidence <= 1 or not isinstance(probabilities, dict) or set(probabilities) != set(candidates):
                    raise ValueError("unexpected probability distribution")
                if not all(0 <= float(value) <= 1 for value in probabilities.values()) or abs(sum(float(value) for value in probabilities.values()) - 1) > 0.02:
                    raise ValueError("invalid probability")
                return {
                    "choice": choice,
                    "confidence": confidence,
                    "probabilities": probabilities,
                    "model": body["model"],
                    "usage": body.get("usage", {}),
                    "decision_scope": "registered_tool_selection",
                }
            except (KeyError, TypeError, ValueError) as error:
                raise JevUnavailable("Jev response did not match the expected Choice schema") from error
        raise JevUnavailable("Jev service is temporarily unavailable")
    finally:
        if owns_client:
            transport.close()
