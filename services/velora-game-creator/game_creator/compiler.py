"""Compile an APL game design into a self-contained, offline browser artifact."""
from __future__ import annotations

import hashlib
import html
import io
import json
from pathlib import Path
import zipfile

from .patterns import MODEL_ID

ROOT = Path(__file__).resolve().parent
RESULT_SCHEMA = {
    "type": "velora.game.result.v1",
    "model_id": "string",
    "game_id": "uuid",
    "version": "integer",
    "result": "won|lost",
    "score": "non-negative integer",
    "duration_ms": "non-negative integer",
    "level_reached": "positive integer",
    "attempts": "positive integer",
    "completed_at": "ISO-8601 UTC timestamp",
}


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def compile_game(spec: dict, game_id: str, version: int,
                 parent_version: int | None = None) -> tuple[bytes, bytes, dict]:
    dimension = spec["dimension"]
    vendor = _read("vendor/phaser.min.js" if dimension == "2d" else "vendor/three.iife.min.js")
    game_code = _read("templates/arcade2d.js" if dimension == "2d" else "templates/race3d.js")
    metadata = {**spec, "game_id": game_id, "version": version, "parent_version": parent_version,
                "result_event_schema": RESULT_SCHEMA,
                "controls": ["WASD", "Arrow keys", "Touch buttons", "R to restart"],
                "objective": spec["description"], "offline": True}
    script_data = json.dumps(metadata, ensure_ascii=False, separators=(",", ":"))
    # User-supplied title and description are never interpolated into JS syntax.
    script_data = script_data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    if "</script" in vendor.lower() or "</script" in game_code.lower():
        raise ValueError("unsafe vendor or game script")
    title = html.escape(str(spec["title"]))
    description = html.escape(str(spec["description"]))
    accent, background, _ = spec["palette"]
    document = f"""<!doctype html>
<html lang="it"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark"><title>{title} - Velora Game Creator</title>
<style>
:root{{--accent:{accent};--background:{background};color-scheme:dark}}
*{{box-sizing:border-box}}html,body{{margin:0;min-height:100%;font-family:system-ui,-apple-system,Segoe UI,sans-serif;background:var(--background);color:#f5f9ff}}
body{{display:flex;flex-direction:column;align-items:center;padding:18px;gap:12px}}
h1{{font-size:clamp(20px,4vw,32px);margin:0;color:var(--accent)}}p{{margin:0;color:#d4e4f2}}
header{{width:min(960px,100%);display:flex;justify-content:space-between;align-items:end;gap:16px;flex-wrap:wrap}}
#hud{{font-weight:700;color:#fff;min-height:24px}}#stage{{width:min(960px,100%);aspect-ratio:16/9;position:relative;background:#06111e;border:2px solid #42627b;border-radius:16px;overflow:hidden}}
#game,#game canvas{{width:100%;height:100%;display:block}}#overlay{{position:absolute;inset:0;display:grid;place-content:center;justify-items:center;gap:16px;text-align:center;padding:24px;background:rgba(2,8,18,.84);z-index:5}}
#overlay[hidden]{{display:none}}#heading{{font-size:clamp(25px,6vw,48px);font-weight:800}}#subtitle{{max-width:560px;line-height:1.5}}
button{{border:0;border-radius:10px;padding:12px 22px;background:var(--accent);color:#07111d;font-size:16px;font-weight:800;cursor:pointer}}
button:focus-visible{{outline:3px solid white;outline-offset:3px}}#touch{{display:flex;gap:8px;align-items:center;justify-content:center;flex-wrap:wrap}}
#touch button{{min-width:50px;min-height:46px;background:#1f3a4d;color:#fff;touch-action:none}}footer{{color:#aac0d1;font-size:13px;text-align:center}}
</style></head><body><header><div><h1>{title}</h1><p>{description}</p></div><div id="hud" aria-live="polite"></div></header>
<main id="stage"><div id="game"></div><div id="overlay"><div id="heading">{title}</div><p id="subtitle">{description}<br>WASD o frecce per giocare · R per ricominciare</p><button id="start" type="button">Gioca</button></div></main>
<div id="touch" aria-label="Comandi touch"><button data-direction="left" aria-label="Sinistra">◀</button><button data-direction="up" aria-label="Avanti">▲</button><button data-direction="down" aria-label="Indietro">▼</button><button data-direction="right" aria-label="Destra">▶</button></div>
<footer>Creato con Velora Game Creator · Giocabile anche senza connessione · Nessun account richiesto dal gioco</footer>
<script>window.VELORA_GAME_META={script_data};</script><script>{vendor}</script><script>{game_code}</script>
</body></html>"""
    html_bytes = document.encode("utf-8")
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=8) as zipped:
        zipped.writestr("index.html", html_bytes)
        zipped.writestr("game.json", json.dumps(metadata, ensure_ascii=False, indent=2).encode("utf-8"))
        zipped.writestr("README.txt", (
            "Velora Game Creator\n\nEstrai tutto e apri index.html in un browser con WebGL "
            "per i giochi 3D. Il gioco non effettua richieste di rete.\n\n" 
            "Controlli: WASD, frecce o pulsanti touch. R per ricominciare.\n"
            "Il messaggio di fine partita e inviato alla pagina contenitrice tramite postMessage.\n"
            "I punteggi prodotti nel browser non sono prova antifrode e vanno trattati come dati non affidabili.\n"
        ).encode("utf-8"))
        license_file = "vendor/PHASER-LICENSE.md" if dimension == "2d" else "vendor/THREE-LICENSE.txt"
        zipped.writestr("LICENSE-THIRD-PARTY.txt", _read(license_file).encode("utf-8"))
    zip_bytes = archive.getvalue()
    if len(html_bytes) > 3_000_000 or len(zip_bytes) > 2_500_000:
        raise ValueError("artifact size limit exceeded")
    metadata["html_sha256"] = hashlib.sha256(html_bytes).hexdigest()
    metadata["zip_sha256"] = hashlib.sha256(zip_bytes).hexdigest()
    return html_bytes, zip_bytes, metadata
