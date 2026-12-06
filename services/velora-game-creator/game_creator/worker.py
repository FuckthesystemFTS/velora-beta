"""Durable web-dyno worker: HTTP may finish before a compilation does."""
from __future__ import annotations

import logging
import os
import threading
import time

from . import store
from .compiler import compile_game
from .patterns import revise, synthesize

LOG = logging.getLogger("velora.game_creator")
_wake = threading.Event()
_started = False
_lock = threading.Lock()


def process_next() -> bool:
    job = store.claim_job()
    if not job:
        return False
    try:
        request = job["request_json"]
        if job["kind"] == "generate":
            spec = synthesize(request["prompt"], request.get("dimension"), request.get("configuration"))
        elif job["kind"] == "correct":
            parent = store.get_game(str(job["game_id"]), job["source_version"])
            if not parent:
                raise ValueError("source_version_not_found")
            spec = revise(parent["spec"], request["instruction"])
        else:
            raise ValueError("unsupported_job_kind")
        page, archive, metadata = compile_game(spec, str(job["game_id"]), job["version"], job["source_version"])
        store.save_result(job, spec, metadata, page, archive)
        LOG.info("game creator job %s succeeded", job["id"])
    except ValueError as exc:
        code = str(exc).split(":", 1)[0][:60]
        store.fail_job(str(job["id"]), code)
        LOG.warning("game creator job %s failed: %s", job["id"], code)
    except Exception:
        # A stopped worker is recoverable: a running job becomes claimable again
        # after its lease expires. Do not log prompts or artifacts.
        LOG.exception("game creator worker failed for job %s", job["id"])
        time.sleep(2)
    return True


def _loop() -> None:
    while True:
        try:
            active = process_next()
        except Exception:
            LOG.exception("game creator worker unavailable")
            active = False
        if not active:
            _wake.wait(5)
            _wake.clear()


def start_worker() -> None:
    global _started
    if not (os.getenv("VELORA_GAME_CREATOR_DATABASE_URL") or os.getenv("VELORA_SOLAR_DATABASE_URL")):
        return
    with _lock:
        if _started:
            return
        _started = True
        threading.Thread(target=_loop, name="velora-game-creator", daemon=True).start()


def nudge() -> None:
    _wake.set()
