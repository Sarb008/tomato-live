# Tomato Live

Production-oriented food delivery backend for India AI Open Round 2. FastAPI + PostgreSQL + Redis, with a separate durable dispatch worker and authenticated real-time tracking. This is a contest prototype, not a commercial payment system.

## Quick start

Clone this repository and change into its directory. If updating an existing checkout, preserve `.git`, `.env` and database volumes. Do not use `docker compose down -v` on a database you want to keep.

Open `.env` in VS Code. Keep the existing PostgreSQL password and JWT secret. Ensure these evaluation settings are present exactly once:

```dotenv
ENABLE_EVAL_ACTORS=true
PAYMENT_WEBHOOK_SECRET=whsec_aiopen_r2_test
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.5-flash-lite
```

Set `GEMINI_API_KEY` to your private valid Gemini key for model-backed support. Without it, support is explicitly marked deterministic. Do not commit `.env`. For a fresh setup copy `.env.example` to `.env`, generate random PostgreSQL and JWT secrets, set the evaluation settings, and run:

```powershell
docker compose config --quiet
docker compose up -d --build --wait
docker compose ps -a
docker compose exec api python -m alembic current
docker compose exec api python -m alembic check
curl.exe -i http://localhost:8000/ready
```

The `migrate` service should exit successfully (code 0); API, PostgreSQL, Redis and worker should run. Migrations run automatically before the API and worker start. Expected latest revision: `c8421e6b910a`. Swagger: http://localhost:8000/docs. If startup fails, inspect `docker compose logs --tail=100 migrate api worker` (do not send credentials).

## Test credentials / evaluator contract

In evaluation mode, POST `/api/eval/actors` without authentication:

```json
{"riders":2,"restaurants":1,"customers":1,"near":{"lat":12.83,"lng":80.22},"rider_capacity":2}
```

Response has `riders`, `restaurants`, `customers` arrays containing `id`, `token`, and rider `capacity`. These are disposable test logins; enter the raw token in Swagger Authorize or send `Authorization: Bearer <token>`. Tokens last 24 hours; mint fresh actors for subsequent evaluation. Admin token provisioning is operator-only: `docker compose exec api python -m app.bootstrap_admin`. Do not publish the generated token. There is no password registration/login flow; the test actor hook is the contest credential mechanism. Disable `ENABLE_EVAL_ACTORS` and replace the known webhook secret outside evaluation.

## API contracts

| Method | Path | Authentication / body |
|---|---|---|
| GET | `/health`, `/ready`, `/docs` | Public |
| POST | `/api/eval/actors` | Enabled only with evaluation flag; body above |
| GET | `/api/me` | Bearer |
| POST | `/api/orders` | Customer; `Idempotency-Key`; `{restaurant_id,total,delivery_lat?,delivery_lng?}` |
| GET | `/api/orders/{id}` | Owning customer/restaurant, assigned rider, admin |
| POST | `/api/orders/{id}/status` | Authorized role/owner; `{status}` |
| POST | `/api/payments/webhook` | Signed body, no JWT |
| POST | `/api/riders/{id}/location` | Same rider; `{lat,lng,speed?,heading?}` |
| GET | `/api/riders/{id}/offers` | Same rider; `{offers:[{offer_id,order_id,expires_at}]}` |
| POST | `/api/riders/{id}/offers/{offerId}/accept` | Same rider; no body |
| GET | `/api/orders/{id}/track` | Authorized bearer; SSE |
| POST | `/api/support/ask` | Authorized bearer; `{order_id,question}` (`message`/`query` aliases) |

All order IDs are UUIDs. Order creation returns 201; identical retry returns 200 with the existing order; changed data using the same customer/key returns 409. Order JSON contains `id`, `status`, numeric `total`, participant IDs, payment flag and delivery coordinates. Prices are supplied for contest simulation, not trusted product catalog pricing. Cancellation allowed from PLACED or ACCEPTED; refunds are not implemented. Location uses Redis GEO's latitude range and expires after 60 seconds. Rider should send a ping every 5 seconds. Speed is interpreted as km/h. Offer expiry: 30 seconds. Default pickup radius: 5 km, configurable. Acceptance retry by the same rider is idempotent; expired offers return 409. Rider capacity includes outstanding unexpired offers and active assigned orders. Customer ETA is an explicitly approximate great-circle estimate with a 1.3 detour factor and 25 km/h assumed travel speed. No live routing/traffic provider.

Webhook exact contract: `X-Signature: t=<unix seconds>,v1=<lowercase hex HMAC-SHA256(secret, timestamp + "." + raw request bytes)>`; body `{"id":"evt-1","type":"payment.succeeded","data":{"order_id":"<uuid>","amount":499}}`. Evaluation secret `whsec_aiopen_r2_test`; five-minute timestamp tolerance. Verified duplicate events are acknowledged without reprocessing. Amount must match order total. The known secret is intentionally for evaluation only, not real money.

SSE uses `data: {JSON}\n\n` frames on connection and whenever the committed snapshot changes, heartbeat comments every 15 seconds during inactivity, and closes at terminal status. Header-based bearer auth works via curl or fetch streaming (native browser EventSource cannot set Authorization). Example: `curl -N -H "Authorization: Bearer TOKEN" http://localhost:8000/api/orders/ORDER_ID/track`. No long-lived SQL transaction is held. Support returns `answer`, `delay_reason`, `intent`, `status`, ETA, `source`, and `tools_used`. Model intent is constrained to four allowed values; all customer-facing facts are generated from actual authorized snapshots. Gemini integration requires a valid API key and successful provider calls; fallback is explicitly labeled.

## Automated verification

Local isolated tests (requires dependencies): `python -m pip install -r requirements.txt -r requirements-dev.txt`, then `python -m pytest -q`. End-to-end scripts run inside the API container without installing anything on Windows:

```powershell
docker compose exec -T api python scripts/verify.py
docker compose exec -T api python scripts/simulate.py --orders 200 --riders 100 --seconds 120
```

Verification exercises order creation race (12 requests), duplicate payment race (8), status transition race, repeated offer acceptance, capacity reservation/release, 30-second expiry and fallback, live snapshot and support. Run against a disposable evaluation environment with no competing active riders near its test area (12.50, 80.10). Simulator uses a separate area (13.02, 80.22), pings moving riders every five seconds and reports delivery counts, failures and observed assignment latency. For contest-size workload use `--orders 300 --riders 100 --seconds 120`. Both scripts create real disposable records; don't rerun immediately in the same area if old riders are still online. Measured local results are recorded below; these are synthetic simulator workloads, not real-world delivery times. CI runs unit tests, real PostgreSQL/Redis integration tests and a small simulator workload on push.

## Measured local benchmark — December 24, 2026

Measured by the participant on a local Docker Compose stack using the included synthetic simulator.

| Metric | 200 orders | 300 orders |
|---|---:|---:|
| Simulated riders | 100 | 100 |
| Ready orders | 200 | 300 |
| Delivered | 200 | 300 |
| Elapsed seconds | 16.17 | 25.82 |
| Assignment p50 (seconds) | 2.597 | 3.451 |
| Assignment p95 (seconds) | 3.999 | 5.052 |
| Reported failures | 0 | 0 |

The local integration script also reported `ALL INTEGRATION CHECKS PASSED`. These are observed synthetic workload results, not a production SLA or an independent evaluator score. See [VERIFICATION.md](VERIFICATION.md) for scope and outstanding checks.

## Deployment

See [DEPLOYMENT.md](DEPLOYMENT.md). A public HTTPS deployment is still required for submission. Keep it online through the evaluation period. Verify Swagger and API in an incognito window; never expose PostgreSQL or Redis publicly. GitHub Actions reports actual test outcomes after push.

## Feature status and limitations

| Feature | Implementation | Verification |
|---|---|---|
| M1 JWT, roles, validation, errors | implemented; eval actor and operator admin provisioning | local actor persistence, authentication and ownership integration checks passed |
| M2 state machine, idempotency | implemented | local 12-way creation race and status transition tests passed |
| M3 rider location/presence | implemented | local Redis location ingestion and simulator passed |
| M4 dispatch, expiry, capacity | implemented in separate worker | local acceptance race, capacity reservation, expiry and fallback passed |
| M5 tracking and ETA | implemented | initial SSE snapshot passed locally; sustained streaming pending |
| M6 payment webhooks | implemented | local signature rejection, payment gate and eight-way replay passed |
| M7 grounded support | implemented with optional Gemini tool calls | grounded support response passed locally; Gemini key configured, provider verification pending |
| G1 race tests | integration script and CI included | local integration suite passed; hosted CI pending |
| G2 simulator | 200/100 and 300/100 workloads supported | both local workloads passed |
| Bonus batching/surge/rate limits | not implemented | not claimed |

See [ARCHITECTURE.md](ARCHITECTURE.md), [VERIFICATION.md](VERIFICATION.md) and [AI_USAGE.md](AI_USAGE.md). Public deployment, sustained SSE and actual Gemini provider response verification remain pending.
