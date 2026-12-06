from __future__ import annotations

import io
import json
import zipfile

from fastapi.testclient import TestClient

from app.game_creator.compiler import RESULT_SCHEMA, compile_game
from app.game_creator.patterns import MODEL_ID, _validate_spec, parse_spec_json, revise, synthesize
import pytest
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
    assert revised["subject"] == original["subject"]
    assert revised["content"] == original["content"]
    assert revised["setting"] == original["setting"]
    assert revised["controls"] == original["controls"]
    assert revised["seed"] == original["seed"]


@pytest.mark.parametrize(("prompt", "dimension", "subject", "setting"), [
    ("Crea un gioco arcade 2D di una volpe che raccoglie cristalli nella foresta", "2d", "volpe", "foresta"),
    ("Crea una gara 3D di un taxi rosso sul circuito in città", "3d", "taxi rosso", "città"),
])
def test_full_spec_preserves_subject_and_derives_context(prompt, dimension, subject, setting):
    spec = synthesize(prompt, dimension)
    assert spec["subject"].lower() == subject
    assert spec["setting"] == setting
    assert spec["levels"] and spec["rules"] and spec["enemies"] and spec["items"]
    assert spec["controls"] and spec["victory"] and spec["defeat"]
    assert spec["objective"] and spec["visual_style"]


def test_rejects_invalid_json_shape_and_unsupported_combinations():
    spec = synthesize("Crea un gioco arcade 2D di una volpe con cristalli da raccogliere", "2d")
    assert parse_spec_json(__import__("json").dumps(spec)) == spec
    with pytest.raises(ValueError, match="invalid_game_spec_json"):
        parse_spec_json('{"schema_version":')
    with pytest.raises(ValueError, match="invalid_game_spec_fields"):
        _validate_spec({**spec, "extra": "field"})
    with pytest.raises(ValueError, match="unsupported_game_configuration"):
        synthesize("Crea un arcade 2D con cristalli", configuration={"format": "native executable"})
    with pytest.raises(ValueError, match="unsupported_game_configuration"):
        synthesize("Crea una gara 3D con checkpoint", configuration={"dimension": "3d", "mechanic": "platformer"})
    with pytest.raises(ValueError, match="unsupported_game_pattern"):
        synthesize("Crea un gioco stealth con dialoghi e inventario", "2d")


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
