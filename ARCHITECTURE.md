# Tomato Live architecture

```mermaid
flowchart TD
    C[Customer / Restaurant / Rider] -->|JWT REST + SSE| A[FastAPI]
    E[Evaluator / Payment provider] -->|Actor hook / signed webhook| A
    A -->|Transactions| P[(PostgreSQL)]
    A -->|GEO + TTL location| R[(Redis)]
    P -->|Durable READY jobs| W[Separate dispatch worker]
    W -->|Nearest online candidates| R
    W -->|Transactional offers| P
    A -->|Authorized snapshot + optional tool call| G[Gemini]
    A -->|Status, location, approximate ETA| C
```

## Data model

```mermaid
erDiagram
    ACTORS ||--o{ ORDERS : customer_restaurant_rider
    ORDERS ||--o{ PAYMENT_EVENTS : receives
    ORDERS ||--o| DISPATCH_JOBS : queues
    ORDERS ||--o{ DISPATCH_OFFERS : attempts
    ACTORS ||--o{ DISPATCH_OFFERS : receives
```

PostgreSQL owns actor identity, order state, payments, durable jobs and offers. Redis stores transient movement and presence; every ping atomically updates a GEO sorted set and expiring JSON key. Old GEO members are filtered by TTL and timestamp (stale index members are not automatically removed; add scheduled cleanup for sustained production use).

## Order and dispatch correctness

- Unique `(customer_id, idempotency_key)` and canonical payload hash distinguish retries from conflicting requests. PostgreSQL `INSERT ON CONFLICT DO NOTHING` is the final duplicate guard, not a check-then-insert alone. Assumes PostgreSQL default READ COMMITTED isolation.
- Order state changes lock the order row, check role, ownership, current state and payment flag. READY transition and dispatch job insertion commit atomically. Unpaid acceptance is blocked both by business logic and a database check constraint.
- Worker claims due job with `FOR UPDATE SKIP LOCKED`; multiple worker tasks can process different jobs. Job and offer changes are durable. Worker crash before commit rolls back; after commit, job is scheduled at offer expiry. No HTTP endpoint dispatches synchronously.
- Lock acquisition order for dispatch and acceptance: job, order, rider (acceptance also locks its offer under the order lock). All reservation and assignment operations serialize on the rider actor row; pending unexpired reservations plus READY/PICKED_UP assignments cannot exceed capacity under these code paths. Delivered orders release capacity. Partial unique indexes allow at most one PENDING and one ACCEPTED offer per order. Expired offers remain for audit and fallback ranking. Worker skips temporarily locked riders, so nearest selection is best-effort under contention.
- On expiry, the worker marks the offer expired, considers untried online riders in distance order, then retries older offers with cooldown. Acceptance revalidates expiry, order availability, rider capacity and current location. No available rider causes a delayed job retry rather than losing the order.
- Location is operational and can become stale immediately after a check; presence is not a transactional cross-system guarantee. Redis failure rolls back the worker's current transaction; jobs remain durable.
- Webhook signature verified on original bytes; timestamp freshness, unique event ID, amount match and order lock prevent replay side effects. No financial settlement/refunds implemented.

## Real-time and AI

SSE polls committed snapshots at one-second intervals; emits only changed snapshots. This provides reconnect recovery without event replay infrastructure, but adds database reads per open stream; a production upgrade would use a durable outbox and shared pub/sub fanout. ETA is a transparent approximation, not navigation or traffic data. Support fetches only authorized order data; optional Gemini tool call classifies question intent and deterministic renderer prevents factual hallucination. Precise locations and actor IDs are not sent to Gemini. Question text is sent when model enabled.

## Trade-offs

PostgreSQL queue chosen over Redis Streams + outbox relay for simpler atomicity. UUIDs avoid centralized sequential ID generation, at cost of index locality. Worker pool default 4; API pool size 10 plus 10 overflow per process. These are starting settings, not benchmark-optimal. Evaluation actor hook and known test payment secret are intentionally non-production. No claim of horizontal-scale benchmarks, real payment security, provider routing, user registration or optional bonuses.
