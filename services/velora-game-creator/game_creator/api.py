"""Versioned, least-privilege service API for AI Poker."""
from __future__ import annotations

import hmac
import os
import re
import time
from hashlib import sha256
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from . import store
from .compiler import RESULT_SCHEMA
from .patterns import MODEL_ID, PATTERNS, SPEC_JSON_SCHEMA, SPEC_SCHEMA_VERSION
from .worker import nudge

router = APIRouter(prefix="/api/v1/game-creator", tags=["Velora Game Creator"])


class GenerateRequest(BaseModel):
    model_id: str = Field(default=MODEL_ID, max_length=80)
    prompt: str = Field(min_length=20, max_length=2000)
    dimension: str | None = Field(default=None, pattern=r"^(2d|3d)$")
    configuration: dict = Field(default_factory=dict)


class CorrectRequest(BaseModel):
    source_version: int = Field(ge=1)
    instruction: str = Field(min_length=5, max_length=1200)


def _validate_model(model_id: str) -> None:
    if model_id != MODEL_ID:
        raise HTTPException(422, detail={"code": "unsupported_model", "supported": MODEL_ID})


def _bearer(request: Request) -> str:
    authorization = request.headers.get("authorization", "")
    return authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""


def _token() -> str:
    token = os.getenv("VELORA_GAME_CREATOR_TOKEN", "").strip()
    if not token:
        raise HTTPException(503, detail={"code": "service_not_configured"})
    return token


def _authorized(request: Request) -> None:
    candidate = _bearer(request)
    current = _token()
    previous = os.getenv("VELORA_GAME_CREATOR_PREVIOUS_TOKEN", "").strip()
    if not candidate or not (hmac.compare_digest(candidate, current) or
                             bool(previous and hmac.compare_digest(candidate, previous))):
        raise HTTPException(401, detail={"code": "unauthorized"})


def _uuid(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_id"}) from exc


def _store_error(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, ValueError):
        code = str(exc).split(":", 1)[0]
        if code not in {"idempotency_key_conflict", "source_version_not_found",
                        "hourly_job_limit", "unsupported_correction", "artifact_storage_limit"}:
            return HTTPException(503, detail={"code": "storage_unavailable"})
        return HTTPException(409 if code == "idempotency_key_conflict" else
                             404 if code == "source_version_not_found" else
                             429 if code == "hourly_job_limit" else 422,
                             detail={"code": code})
    return HTTPException(503, detail={"code": "storage_unavailable"})


def _key(value: str | None) -> str:
    if not value or not re.fullmatch(r"[A-Za-z0-9._:-]{8,100}", value):
        raise HTTPException(400, detail={"code": "idempotency_key_required"})
    return value


def _job_response(job: dict) -> dict:
    game_id = str(job["game_id"])
    version = job["version"]
    ready = job["state"] == "succeeded"
    base = f"/api/v1/game-creator/games/{game_id}/versions/{version}"
    return {
        "job_id": str(job["id"]), "state": job["state"], "kind": job["kind"],
        "model_id": MODEL_ID, "game_id": game_id, "version": version,
        "source_version": job["source_version"], "error_code": job["error_code"],
        "created_at": job["created_at"].isoformat(), "updated_at": job["updated_at"].isoformat(),
        "status_url": f"/api/v1/game-creator/jobs/{job['id']}",
        "game_url": base if ready else None,
        "preview_url": f"{base}/preview" if ready else None,
        "zip_url": f"{base}/zip" if ready else None,
    }


def _signature(game_id: str, version: int, kind: str, expires: int, secret: str) -> str:
    message = f"v1:{game_id}:{version}:{kind}:{expires}".encode()
    return hmac.new(secret.encode(), message, sha256).hexdigest()


def _artifact_authorized(request: Request, game_id: str, version: int, kind: str,
                         expires: int | None, signature: str | None) -> None:
    if _bearer(request):
        _authorized(request)
        return
    current = _token()
    if not expires or expires < int(time.time()) or expires > int(time.time()) + 300 or not signature:
        raise HTTPException(401, detail={"code": "unauthorized"})
    previous = os.getenv("VELORA_GAME_CREATOR_PREVIOUS_TOKEN", "").strip()
    if not any(hmac.compare_digest(signature, _signature(game_id, version, kind, expires, key))
               for key in (current, previous) if key):
        raise HTTPException(401, detail={"code": "unauthorized"})


@router.get("/models")
async def models(request: Request) -> dict:
    _authorized(request)
    return {"models": [{"id": MODEL_ID, "architecture": "Velora APL game design specification and runtime-bound synthesis",
                        "spec_schema_version": SPEC_SCHEMA_VERSION, "spec_schema": SPEC_JSON_SCHEMA,
                        "spec_fields": list(SPEC_JSON_SCHEMA["required"]),
                        "capabilities": {"prompt_extraction": ["subject", "setting", "visual_style", "objective", "content"],
                                         "design": ["levels", "progression", "rules", "enemies", "items", "controls", "victory", "defeat"],
                                         "correction": "complete immutable specification; only requested fields and dependent fields change",
                                         "formats": ["HTML5 offline"], "dimensions": ["2d", "3d"]},
                        "patterns": [{"id": p.id, "dimension": p.dimension,
                                      "mechanics": ["collectible movement", "obstacle avoidance", "lives", "timer", "levels", "restart"] if p.dimension == "2d" else
                                                   ["driving", "circuit laps", "checkpoints", "obstacle avoidance", "lives", "timer", "restart"]}
                                     for p in PATTERNS],
                        "formats": ["HTML5 preview", "offline ZIP"],
                        "ps1_ps2_verified_titles": [], "result_event_schema": RESULT_SCHEMA}]}


@router.post("/jobs/generate", status_code=202)
async def generate(payload: GenerateRequest, request: Request,
                   idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> JSONResponse:
    _authorized(request)
    _validate_model(payload.model_id)
    try:
        job, created = await run_in_threadpool(store.enqueue_generate, payload.model_dump(), _key(idempotency_key))
    except Exception as exc:
        raise _store_error(exc) from exc
    if created:
        nudge()
    return JSONResponse(_job_response(job), status_code=202, headers={"Cache-Control": "no-store"})


@router.post("/games/{game_id}/corrections", status_code=202)
async def correct(game_id: str, payload: CorrectRequest, request: Request,
                  idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> JSONResponse:
    _authorized(request)
    game_id = _uuid(game_id)
    try:
        job, created = await run_in_threadpool(store.enqueue_correction, game_id, payload.source_version,
                                                payload.instruction, _key(idempotency_key))
    except Exception as exc:
        raise _store_error(exc) from exc
    if created:
        nudge()
    return JSONResponse(_job_response(job), status_code=202, headers={"Cache-Control": "no-store"})


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, request: Request) -> JSONResponse:
    _authorized(request)
    try:
        job = await run_in_threadpool(store.get_job, _uuid(job_id))
    except Exception as exc:
        raise _store_error(exc) from exc
    if not job:
        raise HTTPException(404, detail={"code": "job_not_found"})
    return JSONResponse(_job_response(job), headers={"Cache-Control": "no-store"})


@router.get("/games/{game_id}/versions/{version}")
async def game_metadata(game_id: str, version: int, request: Request) -> JSONResponse:
    _authorized(request)
    try:
        game = await run_in_threadpool(store.get_game, _uuid(game_id), version)
    except Exception as exc:
        raise _store_error(exc) from exc
    if not game:
        raise HTTPException(404, detail={"code": "game_version_not_found"})
    return JSONResponse(game["metadata"], headers={"Cache-Control": "no-store"})


@router.post("/games/{game_id}/versions/{version}/links")
async def artifact_links(game_id: str, version: int, request: Request) -> JSONResponse:
    _authorized(request)
    game_id = _uuid(game_id)
    try:
        game = await run_in_threadpool(store.get_game, game_id, version)
    except Exception as exc:
        raise _store_error(exc) from exc
    if not game:
        raise HTTPException(404, detail={"code": "game_version_not_found"})
    expires = int(time.time()) + 300
    base = f"/api/v1/game-creator/games/{game_id}/versions/{version}"
    return JSONResponse({
        "expires_at_unix": expires,
        "preview_url": f"{base}/preview?expires={expires}&signature={_signature(game_id, version, 'preview', expires, _token())}",
        "zip_url": f"{base}/zip?expires={expires}&signature={_signature(game_id, version, 'zip', expires, _token())}",
    }, headers={"Cache-Control": "no-store"})


async def _artifact(game_id: str, version: int, kind: str, request: Request,
                    expires: int | None, signature: str | None) -> Response:
    game_id = _uuid(game_id)
    _artifact_authorized(request, game_id, version, kind, expires, signature)
    try:
        game = await run_in_threadpool(store.get_game, game_id, version, include_data=True)
    except Exception as exc:
        raise _store_error(exc) from exc
    if not game:
        raise HTTPException(404, detail={"code": "game_version_not_found"})
    content = bytes(game["preview_html"] if kind == "preview" else game["zip_data"])
    headers = {"Cache-Control": "private, no-store", "X-Robots-Tag": "noindex, nofollow"}
    if kind == "preview":
        headers.update({
            "Content-Security-Policy": "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline'; "
            "style-src 'unsafe-inline'; img-src data:; connect-src 'none'; "
            "object-src 'none'; form-action 'none'; frame-ancestors *",
            "Cross-Origin-Opener-Policy": "unsafe-none", "Cross-Origin-Embedder-Policy": "unsafe-none",
            "Cross-Origin-Resource-Policy": "cross-origin",
        })
        return Response(content, media_type="text/html; charset=utf-8", headers=headers)
    headers["Content-Disposition"] = f'attachment; filename="velora-game-{game_id}-v{version}.zip"'
    return Response(content, media_type="application/zip", headers=headers)


@router.get("/games/{game_id}/versions/{version}/preview")
async def preview(game_id: str, version: int, request: Request,
                  expires: int | None = None, signature: str | None = None) -> Response:
    return await _artifact(game_id, version, "preview", request, expires, signature)


@router.get("/games/{game_id}/versions/{version}/zip")
async def download(game_id: str, version: int, request: Request,
                   expires: int | None = None, signature: str | None = None) -> Response:
    return await _artifact(game_id, version, "zip", request, expires, signature)


@router.get("/patches/compatibility")
async def patch_compatibility(request: Request) -> dict:
    _authorized(request)
    return {"verified_titles": [], "verified_versions": [], "patch_generation_available": False,
            "notice": "No PS1/PS2 title/version has been verified; ROM, ISO, BIOS and protected assets are not distributed."}


@router.post("/patches/jobs")
async def patch_request(request: Request) -> JSONResponse:
    _authorized(request)
    raise HTTPException(501, detail={"code": "no_verified_patch_targets",
                                     "verified_titles": [], "verified_versions": []})
