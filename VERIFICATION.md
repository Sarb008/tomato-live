# Verification record

Package preparation: December 24, 2026.

## Executed during completion

- `python -m compileall -q app migrations scripts tests`: passed.
- `PYTHONPATH=. pytest -q tests/test_core.py`: 72 passed (state-machine matrix, location boundary validation, fingerprint and replay, HMAC, JWT, PostgreSQL DDL compilation, mocked presence filtering, support reason classifications, distance).
- Parsed Docker Compose YAML using PyYAML; expected five services present.
- Migration revision chain inspected; all three upgrade functions compiled to PostgreSQL SQL using Alembic offline operations (five application tables). No SQL executed against a database.

## Not executed in the AI packaging environment

Docker, PostgreSQL, Redis, asyncpg and redis-py were not available in the packaging runtime. No actual end-to-end dispatch, concurrency, SSE, Redis write or migration upgrade execution was performed here. No real Gemini request, public deployment or load benchmark was run. The uploaded source and earlier user terminal output establish that the preceding infrastructure and initial actor migration ran on the user's computer, not that the new modules are verified.

## Run on target

`docker compose up -d --build --wait`, `docker compose exec api python -m alembic check`, `docker compose exec -T api python scripts/verify.py`, `docker compose exec -T api python scripts/simulate.py --orders 200 --riders 100 --seconds 120`. Save actual output and update this record. CI provides independent Docker integration on push. Treat failure as a blocker, not a pass. See README for isolated test-area caveats.

## Participant execution — December 24, 2026

The participant subsequently reported the following terminal results from the local Windows Docker Compose stack:

- API, PostgreSQL and Redis healthy; worker running; migration service exited 0.
- `alembic current`: `c8421e6b910a (head)`; `alembic check`: no new upgrade operations detected.
- `GET /ready`: HTTP 200.
- `scripts/verify.py`: all five reported integration groups passed, including a 12-way creation race, payment gate/signature rejection/eight-way replay, concurrent acceptance/capacity-one reservation, tracking snapshot/grounded support/capacity release, and late acceptance rejection/fallback.
- 200-order/100-rider run: 200 delivered, 16.17 s elapsed, assignment p50 2.597 s, p95 3.999 s, no reported failures.
- 300-order/100-rider run: 300 delivered, 25.82 s elapsed, assignment p50 3.451 s, p95 5.052 s, no reported failures.
- Gemini API key subsequently configured (presence confirmed without exposing the key). Actual Gemini tool round-trip not yet verified.

These results establish local behavior for the tested scenarios only. Hosted CI, public deployment, sustained SSE updates, actual Gemini provider responses, and optional bonus features remain unverified or unimplemented.
