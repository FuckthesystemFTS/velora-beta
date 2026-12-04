"""Velora APL game patterns: retrieve, bind slots, and revise immutable designs.

This module deliberately does not call a generic chat endpoint.  A selected
gameplay pattern supplies mechanics, scoring and termination, while the prompt
binds its presentation slots.  Unsupported mechanics are not silently claimed.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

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


def synthesize(prompt: str, dimension: str | None = None) -> dict:
    pattern = select_pattern(prompt, dimension)
    words = _words(prompt)
    palette = next((value for name, value in PALETTES.items() if name in words), PALETTES["blu"])
    difficulty = "hard" if words & {"difficile", "hard", "impegnativo"} else "normal"
    seed = int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:8], 16)
    target = 12 if pattern.dimension == "2d" else 3
    if difficulty == "hard":
        target += 5 if pattern.dimension == "2d" else 1
    title = _title(prompt, pattern)
    description = (
        f"Raccogli {target} cristalli, evita gli ostacoli e completa due livelli prima del tempo."
        if pattern.dimension == "2d" else
        f"Completa {target} giri del circuito, supera i checkpoint ed evita gli ostacoli."
    )
    return {
        "model_id": MODEL_ID, "pattern_id": pattern.id, "pattern_version": 1,
        "title": title, "description": description, "genre": pattern.genre,
        "dimension": pattern.dimension, "format": "HTML5 offline", "tags": list(pattern.tags),
        "seed": seed, "difficulty": difficulty, "palette": list(palette),
        "target": target, "time_limit_seconds": 120 if pattern.dimension == "2d" else 150,
        "level_count": 2 if pattern.dimension == "2d" else target,
    }


def revise(base: dict, instruction: str) -> dict:
    changed = dict(base)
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
    changed["description"] = (
        f"Raccogli {changed['target']} cristalli, evita gli ostacoli e completa due livelli prima del tempo."
        if changed["dimension"] == "2d" else
        f"Completa {changed['target']} giri del circuito, supera i checkpoint ed evita gli ostacoli."
    )
    changed["level_count"] = 2 if changed["dimension"] == "2d" else changed["target"]
    changed["seed"] = int(hashlib.sha256(f"{base['seed']}:{instruction}".encode()).hexdigest()[:8], 16)
    return changed
