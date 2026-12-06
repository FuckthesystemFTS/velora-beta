"""Velora APL game patterns: retrieve, bind slots, and revise immutable designs.

This module deliberately does not call a generic chat endpoint.  A selected
gameplay pattern supplies mechanics, scoring and termination, while the prompt
binds its presentation slots.  Unsupported mechanics are not silently claimed.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from typing import Any

MODEL_ID = "velora-game-creator-v1.0.0"


@dataclass(frozen=True)
class Pattern:
    id: str
    dimension: str
    genre: str
    terms: tuple[str, ...]
    tags: tuple[str, ...]


PATTERNS = (
    Pattern("apl.arcade.collect-dodge.v1", "2d", "Arcade", (
        "arcade", "raccogli", "raccogliere", "colleziona", "schiva", "astronave", "nave", "spazio", "meteore", "stelle", "gemme", "cristalli"
    ), ("arcade", "raccolta", "riflessi")),
    Pattern("apl.race.checkpoints.v1", "3d", "Gara", (
        "gara", "corse", "corsa", "racing", "auto", "macchina", "veicolo", "pista", "circuito", "checkpoint"
    ), ("gara", "veicoli", "checkpoint")),
)

SPEC_SCHEMA_VERSION = "velora.game.spec.v1"
SPEC_JSON_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Velora Game Design Specification",
    "type": "object", "additionalProperties": False,
    "required": ["schema_version", "model_id", "pattern_id", "pattern_version", "title", "description",
                 "subject", "setting", "visual_style", "objective", "content", "levels", "progression",
                 "rules", "enemies", "items", "controls", "victory", "defeat", "genre", "dimension",
                 "format", "tags", "seed", "difficulty", "palette", "target", "time_limit_seconds", "level_count"],
    "properties": {
        "schema_version": {"const": SPEC_SCHEMA_VERSION}, "model_id": {"const": MODEL_ID},
        "pattern_id": {"type": "string"}, "pattern_version": {"const": 1},
        "title": {"type": "string", "minLength": 1, "maxLength": 80},
        "description": {"type": "string", "minLength": 1}, "subject": {"type": "string", "minLength": 1, "maxLength": 100},
        "setting": {"type": "string", "minLength": 1}, "visual_style": {"type": "string", "minLength": 1},
        "objective": {"type": "string", "minLength": 1}, "content": {"type": "object"},
        "levels": {"type": "array", "minItems": 1, "items": {"type": "object"}},
        "progression": {"type": "object"}, "rules": {"type": "array", "items": {"type": "string"}},
        "enemies": {"type": "array", "items": {"type": "object"}}, "items": {"type": "array", "items": {"type": "object"}},
        "controls": {"type": "object"}, "victory": {"type": "object"}, "defeat": {"type": "object"},
        "genre": {"type": "string"}, "dimension": {"enum": ["2d", "3d"]},
        "format": {"const": "HTML5 offline"}, "tags": {"type": "array", "items": {"type": "string"}},
        "seed": {"type": "integer"}, "difficulty": {"enum": ["normal", "hard"]},
        "palette": {"type": "array", "minItems": 3, "maxItems": 3, "items": {"type": "string", "pattern": "^#[0-9a-fA-F]{6}$"}},
        "target": {"type": "integer", "minimum": 1}, "time_limit_seconds": {"type": "integer", "minimum": 30, "maximum": 600},
        "level_count": {"type": "integer", "minimum": 1}
    }
}

PALETTES = {
    "blu": ("#38bdf8", "#0b1930", "#facc15"),
    "azzurro": ("#38bdf8", "#0b1930", "#facc15"),
    "rosso": ("#fb7185", "#281427", "#facc15"),
    "verde": ("#4ade80", "#10251d", "#facc15"),
    "viola": ("#a78bfa", "#1c1732", "#facc15"),
    "giallo": ("#facc15", "#222017", "#38bdf8"),
}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9àèéìòù]+", text.lower()))


def _title(prompt: str, pattern: Pattern) -> str:
    text = re.sub(r"\s+", " ", prompt).strip()
    text = re.sub(r"(?i)^(?:crea|genera|fammi|voglio|realizza)\s+(?:un|una)?\s*(?:videogioco|gioco|game)?\s*(?:2d|3d)?\s*(?:di|su|ambientato in|che)?\s*", "", text)
    text = re.split(r"[.!?;\n]", text, maxsplit=1)[0].strip(" ,:;-")
    if not text or len(text) > 62:
        return "Velora Arcade" if pattern.dimension == "2d" else "Velora Circuit"
    return text[0].upper() + text[1:]


def select_pattern(prompt: str, dimension: str | None = None) -> Pattern:
    words = _words(prompt)
    requested = dimension.lower() if dimension else ("3d" if "3d" in words else "2d" if "2d" in words else None)
    if requested not in (None, "2d", "3d"):
        raise ValueError("dimension must be 2d or 3d")
    eligible = [pattern for pattern in PATTERNS if requested is None or pattern.dimension == requested]
    ranked = sorted(eligible, key=lambda pattern: (
        sum(2 if term in words else 0 for term in pattern.terms), pattern.id,
    ), reverse=True)
    if not ranked or not any(term in words for term in ranked[0].terms):
        raise ValueError("unsupported_game_pattern")
    return ranked[0]


def _extract_subject(prompt: str, pattern: Pattern) -> str:
    text = re.sub(r"\s+", " ", prompt).strip()
    text = re.sub(r"(?i)^(?:crea|genera|fammi|voglio|realizza)\s+(?:un|una)?\s*", "", text)
    text = re.sub(r"(?i)^(?:videogioco|gioco|game|arcade|gara|corsa)\s+(?:2d|3d)?\s*", "", text)
    text = re.sub(r"(?i)^(?:2d|3d)\s+", "", text)
    match = re.search(r"(?i)\bdi\s+(?:un[oa]?\s+)?(.+?)(?=\s+che\s|\s+con\s|\s+in\s|\s+sul\s|\s+sulla\s|$)", text)
    if match:
        text = match.group(1)
    else:
        text = re.split(r"(?i)\b(?:in cui|dove|con|che|ambientato|ambientata|in|nel|nello|nella)\b", text, 1)[0]
    text = text.strip(" .,:;!?")
    if not text:
        raise ValueError("unsupported_game_subject")
    return text[:100]


def _validate_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Strict schema/semantics validation; only values the bundled runtimes execute pass."""
    required = {"schema_version", "model_id", "pattern_id", "title", "description", "subject",
                "setting", "pattern_version", "visual_style", "objective", "content", "levels", "progression",
                "rules", "enemies", "items", "controls", "victory", "defeat", "genre", "dimension",
                "format", "tags", "seed", "difficulty", "palette", "target", "time_limit_seconds", "level_count"}
    if set(spec) != required:
        raise ValueError("invalid_game_spec_fields")
    if spec["schema_version"] != SPEC_SCHEMA_VERSION or spec["model_id"] != MODEL_ID:
        raise ValueError("invalid_game_spec_version")
    if spec["dimension"] not in {"2d", "3d"} or spec["format"] != "HTML5 offline":
        raise ValueError("unsupported_game_configuration")
    if (spec["dimension"] == "2d") != spec["pattern_id"].startswith("apl.arcade."):
        raise ValueError("unsupported_game_configuration")
    if not spec["subject"] or not spec["objective"] or not spec["levels"]:
        raise ValueError("invalid_game_spec_content")
    json.dumps(spec, ensure_ascii=False, allow_nan=False)
    return spec


def parse_spec_json(raw: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_game_spec_json") from exc
    if not isinstance(value, dict):
        raise ValueError("invalid_game_spec_json")
    return _validate_spec(value)


def synthesize(prompt: str, dimension: str | None = None, configuration: dict | None = None) -> dict:
    configuration = configuration or {}
    dimension = configuration.get("dimension", dimension)
    game_format = configuration.get("format", "HTML5 offline")
    mechanic = configuration.get("mechanic")
    if game_format != "HTML5 offline":
        raise ValueError("unsupported_game_configuration")
    if mechanic and mechanic not in {"collect-dodge", "checkpoint-race"}:
        raise ValueError("unsupported_game_configuration")
    pattern = select_pattern(prompt, dimension)
    if mechanic and mechanic != ("collect-dodge" if pattern.dimension == "2d" else "checkpoint-race"):
        raise ValueError("unsupported_game_configuration")
    words = _words(prompt)
    palette = next((value for name, value in PALETTES.items() if name in words), PALETTES["blu"])
    difficulty = "hard" if words & {"difficile", "hard", "impegnativo"} else "normal"
    seed = int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8], 16)
    target = 12 if pattern.dimension == "2d" else 3
    if difficulty == "hard":
        target += 5 if pattern.dimension == "2d" else 1
    title = _title(prompt, pattern)
    subject = _extract_subject(prompt, pattern)
    setting = next((name for name in ("spazio", "foresta", "deserto", "città", "citta", "oceano", "montagna", "notte") if name in words), "arena" if pattern.dimension == "2d" else "circuito")
    style = next((name for name in ("pixel art", "pixel", "neon", "realistico", "cartoon", "minimalista") if name in prompt.lower()), "neon")
    levels = ([{"id": 1, "name": "Raccolta", "target": target // 2, "hazards": 4},
               {"id": 2, "name": "Sfida finale", "target": target - target // 2, "hazards": 6 if difficulty == "hard" else 4}]
              if pattern.dimension == "2d" else
              [{"id": i, "name": f"Giro {i}", "checkpoints": 4, "hazards": 12 if difficulty == "hard" else 7} for i in range(1, target + 1)])
    spec = {
        "schema_version": SPEC_SCHEMA_VERSION,
        "model_id": MODEL_ID, "pattern_id": pattern.id, "pattern_version": 1,
        "title": title, "genre": pattern.genre,
        "subject": subject, "setting": setting, "visual_style": style,
        "objective": f"{'Raccogli' if pattern.dimension == '2d' else 'Completa'} {target} {'cristalli' if pattern.dimension == '2d' else 'giri'} come richiesto: {subject}.",
        "content": {"player": subject, "collectible": "cristallo" if pattern.dimension == "2d" else "checkpoint",
                    "hazard": "ostacolo", "visual_style": style, "setting": setting},
        "levels": levels, "progression": {"kind": "level-unlock" if pattern.dimension == "2d" else "checkpoint-laps",
                                              "advance_when": "target reached", "sequence": [x["id"] for x in levels]},
        "rules": ["Movimento con WASD, frecce o controlli touch", "Evita gli ostacoli", "Il tempo scade dopo il limite configurato"],
        "enemies": [{"type": "moving-hazard", "name": "ostacolo", "count": levels[0]["hazards"], "collision": "lose-life"}],
        "items": ([{"type": "collectible", "name": "cristallo", "effect": "increment-score", "target": target}]
                  if pattern.dimension == "2d" else
                  [{"type": "checkpoint", "name": "checkpoint", "effect": "increment-score", "target": 4}]),
        "controls": {"keyboard": {"up": ["ArrowUp", "w"], "down": ["ArrowDown", "s"], "left": ["ArrowLeft", "a"], "right": ["ArrowRight", "d"], "restart": ["r"]}, "touch": True},
        "victory": {"condition": "target-reached", "target": target},
        "defeat": {"conditions": ["timer-expired", "lives-exhausted"], "starting_lives": 3},
        "dimension": pattern.dimension, "format": "HTML5 offline", "tags": list(pattern.tags),
        "seed": seed, "difficulty": difficulty, "palette": list(palette),
        "target": target, "time_limit_seconds": 120 if pattern.dimension == "2d" else 150,
        "level_count": 2 if pattern.dimension == "2d" else target,
    }
    spec["description"] = f"{subject}: {spec['objective']} Ambientazione {setting}, stile {style}."
    return _validate_spec(spec)


def revise(base: dict, instruction: str) -> dict:
    changed = json.loads(json.dumps(base, ensure_ascii=False))
    words = _words(instruction)
    palette = next((value for name, value in PALETTES.items() if name in words), None)
    if palette:
        changed["palette"] = list(palette)
    if words & {"difficile", "hard", "aumenta", "ostacoli"}:
        changed["difficulty"] = "hard"
        changed["target"] = min(30, int(base["target"]) + (4 if base["dimension"] == "2d" else 1))
    if words & {"facile", "easy", "semplifica"}:
        changed["difficulty"] = "normal"
        changed["target"] = max(3, int(base["target"]) - (3 if base["dimension"] == "2d" else 1))
    seconds = re.search(r"(?i)(\d{2,3})\s*(?:secondi|seconds)", instruction)
    if seconds:
        changed["time_limit_seconds"] = max(30, min(600, int(seconds.group(1))))
    if changed == base:
        raise ValueError("unsupported_correction: specify color, difficulty, obstacle count or time in seconds")
    changed["objective"] = f"{'Raccogli' if changed['dimension'] == '2d' else 'Completa'} {changed['target']} {'cristalli' if changed['dimension'] == '2d' else 'giri'} come richiesto: {changed['subject']}."
    changed["description"] = f"{changed['subject']}: {changed['objective']} Ambientazione {changed['setting']}, stile {changed['visual_style']}."
    changed["level_count"] = 2 if changed["dimension"] == "2d" else changed["target"]
    if changed["dimension"] == "2d":
        changed["levels"][1]["hazards"] = 6 if changed["difficulty"] == "hard" else 4
    else:
        for level in changed["levels"]:
            level["hazards"] = 12 if changed["difficulty"] == "hard" else 7
    changed["enemies"][0]["count"] = changed["levels"][0]["hazards"]
    changed["victory"]["target"] = changed["target"]
    changed["items"][0]["target"] = changed["target"] if changed["dimension"] == "2d" else 4
    return _validate_spec(changed)
