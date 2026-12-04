# Velora Game Creator v1.0.0

Model ID: `velora-game-creator-v1.0.0`. Base URL: `https://www.iavelora.it/api/v1/game-creator`.

This is a Velora APL pattern synthesis service, not a generic chat endpoint. Version 1 supports two tested mechanics: a 2D collect-and-dodge arcade game and a 3D checkpoint race. Prompts asking for unsupported mechanics fail with `unsupported_game_pattern`; the service does not pretend to generate arbitrary genres. Games have input controls, objectives, terminal states, restart, procedural visuals, animation, physics/collision, Web Audio, levels, a result event, a browser preview and a self-contained offline ZIP. Phaser and Three.js are bundled locally in each artifact with their licenses.

## Server configuration

Set `VELORA_GAME_CREATOR_TOKEN` to a random, dedicated AI Poker service token. For rotation, put the old value in `VELORA_GAME_CREATOR_PREVIOUS_TOKEN` temporarily, then remove it after AI Poker has switched. Set `VELORA_GAME_CREATOR_DATABASE_URL` to a PostgreSQL connection string, or use the existing `VELORA_SOLAR_DATABASE_URL` on the Velora server. The worker starts with the web process and resumes queued or interrupted jobs from PostgreSQL; no in-memory-only job queue is used.

AI Poker keeps `VELORA_API_TOKEN`, `VELORA_API_BASE_URL`, `VELORA_MODEL_ID` on the server only. It owns user accounts, quotas, subscriptions, publishing and votes. Velora owns game generation, immutable versions and private artifacts.

## HTTP API

All routes below are prefixed with `/api/v1/game-creator` and require `Authorization: Bearer <service token>`, except artifact URLs signed for five minutes. Every POST that creates a game or correction requires a unique `Idempotency-Key` of 8–100 ASCII letters, numbers, dots, underscores, colons or hyphens. Replaying a key with identical input returns the same job; different input returns 409. Responses include no-store headers.

| Route | Request / response |
|---|---|
| `GET /models` | Model ID, patterns and result event schema. |
| `POST /jobs/generate` | `{ "model_id": "velora-game-creator-v1.0.0", "prompt": "...", "dimension": "2d" }` or `"3d"`; HTTP 202 job. Prompt 20–2000 characters. |
| `POST /games/{game_id}/corrections` | `{ "source_version": 1, "instruction": "..." }`; HTTP 202 job for a new immutable version. Instruction 5–1200 characters. |
| `GET /jobs/{job_id}` | State `queued`, `running`, `succeeded` or `failed`, error code, game ID, version, status and artifact paths. |
| `GET /games/{game_id}/versions/{version}` | Metadata, genre, tags, controls, result schema and hashes. |
| `POST /games/{game_id}/versions/{version}/links` | Five-minute signed preview and ZIP paths for end-user access. Keep these links private. |
| `GET /games/{game_id}/versions/{version}/preview` | Isolated HTML game. Requires bearer or valid signed query. |
| `GET /games/{game_id}/versions/{version}/zip` | Offline ZIP. Requires bearer or valid signed query. |
| `GET /patches/compatibility` | Verified PS1/PS2 targets. Currently empty. |
| `POST /patches/jobs` | HTTP 501 until a specific title and version is verified. No ROM, ISO, BIOS or protected assets are accepted or distributed. |

Errors use `{ "detail": { "code": "..." } }`. Common codes: `unauthorized` (401), `idempotency_key_required` (400), `idempotency_key_conflict` (409), `unsupported_model` (422), `unsupported_game_pattern` (failed job), `source_version_not_found` (404), `hourly_job_limit` (429), `artifact_storage_limit` (422), `storage_unavailable` (503). Limit: 30 submitted jobs per tenant per hour and 400 MB of stored artifacts. The only configured tenant is AI Poker.

The ZIP contains `index.html`, `game.json`, `README.txt`, and `LICENSE-THIRD-PARTY.txt`. Extract it and open `index.html` without network. The browser emits a `window.parent.postMessage` event shaped as:

```json
{"type":"velora.game.result.v1","model_id":"velora-game-creator-v1.0.0","game_id":"UUID","version":1,"result":"won","score":12,"duration_ms":55000,"level_reached":2,"attempts":1,"completed_at":"2026-12-04T12:00:00.000Z"}
```

Treat client-supplied scores as untrusted. The preview has a restrictive CSP and sandboxed origin. Use the `GET /models` result to inspect current capabilities before offering a genre. The PS1/PS2 patch endpoint must remain unavailable until compatibility and IP-safe patch handling have been verified for named games and versions.
