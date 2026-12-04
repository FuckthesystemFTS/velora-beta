from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient

from app.game_creator.compiler import RESULT_SCHEMA, compile_game
from app.game_creator.patterns import MODEL_ID, revise, synthesize
from app.main import app


def test_apl_patterns_produce_distinct_complete_offline_games():
    for prompt, dimension, pattern in (
        ("Crea un arcade spaziale 2D con cristalli da raccogliere e meteoriti", "2d", "apl.arcade.collect-dodge.v1"),
        ("Crea una gara 3D con auto su un circuito verde e checkpoint", "3d", "apl.race.checkpoints.v1"),
    ):
        spec = synthesize(prompt, dimension)
        assert spec["pattern_id"] == pattern
        assert spec["model_id"] == MODEL_ID
        page, archive, metadata = compile_game(spec, "00000000-0000-0000-0000-000000000001", 1)
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            assert zipped.testzip() is None
            assert zipped.read("index.html") == page
            assert json.loads(zipped.read("game.json"))["result_event_schema"] == RESULT_SCHEMA
            assert "LICENSE-THIRD-PARTY.txt" in zipped.namelist()
        assert b"https://cdn" not in page
        assert metadata["offline"] is True
        assert all(term.encode() in page for term in ("restart", "finished", "postMessage"))


def test_apl_revision_does_not_mutate_source():
    original = synthesize("Crea un arcade 2D blu di cristalli nello spazio", "2d")
    snapshot = dict(original)
    revised = revise(original, "Rendi rosso, più difficile, 90 secondi")
    assert original == snapshot
    assert revised["palette"] != original["palette"]
    assert revised["target"] > original["target"]
    assert revised["time_limit_seconds"] == 90
    assert compile_game(revised, "00000000-0000-0000-0000-000000000001", 2, 1)[2]["parent_version"] == 1


def test_service_auth_and_patch_scope(monkeypatch):
    monkeypatch.setenv("VELORA_GAME_CREATOR_TOKEN", "unit-secret-123456789")
    client = TestClient(app)
    root = "/api/v1/game-creator"
    assert client.get(root + "/models").status_code == 401
    assert client.get(root + "/models", headers={"Authorization": "Bearer wrong"}).status_code == 401
    header = {"Authorization": "Bearer unit-secret-123456789"}
    data = client.get(root + "/models", headers=header).json()["models"][0]
    assert data["id"] == MODEL_ID and len(data["patterns"]) == 2
    assert client.get(root + "/patches/compatibility", headers=header).json()["verified_titles"] == []
    assert client.post(root + "/patches/jobs", headers=header).status_code == 501
