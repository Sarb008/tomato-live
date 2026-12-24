# Deployment and submission checklist

## Public deployment using a Linux VPS

This is a reproducible deployment recipe, not a hosted URL. You need a reachable Linux machine with Docker Engine/Compose, a public hostname with DNS A/AAAA records pointing to the machine, and inbound TCP ports 80/443 allowed. A paid VPS or university-provided VM may be needed; do not buy anything without reviewing the cost and account requirements. Keep SSH access private.

1. Push the project to the fresh public competition repository. On the VPS clone that repository.
2. Copy `.env.example` to `.env`. Generate fresh secrets (`python3 -c 'import secrets; print(secrets.token_hex(32))'`), configure database credentials, `JWT_SECRET`, `ENABLE_EVAL_ACTORS=true`, `PAYMENT_WEBHOOK_SECRET=whsec_aiopen_r2_test`, and `GEMINI_API_KEY` if available. Set `PUBLIC_DOMAIN` to your actual hostname. Keep secrets outside Git and restrict `.env` permissions (`chmod 600 .env`).
3. From the repository directory run:

```bash
docker compose -f compose.yaml -f deploy/compose.public.yaml config --quiet
docker compose -f compose.yaml -f deploy/compose.public.yaml up -d --build --wait
docker compose -f compose.yaml -f deploy/compose.public.yaml ps -a
```

Caddy handles HTTPS and disables proxy buffering for SSE. DNS and firewall must be correct; certificate provisioning is external and not verified by this package. API port remains bound to loopback and databases are not published.

4. Check `https://YOUR_HOST/ready`, `/docs`, and run the integration script against the actual deployment (from a test machine with HTTPX: `python scripts/verify.py --base https://YOUR_HOST`). Run the simulator once and save its actual output. Test Gemini with a real key and ensure `source` is `gemini_tool_grounded`; the fallback is functional but does not prove LLM use.
5. If changing code, pull and rebuild; migrations are applied automatically. Persist volumes and back up PostgreSQL. Do not remove volumes. Keep the deployment running through the required evaluation period.

## Submission gates

- Fresh public GitHub repo created in contest window; preserve your real existing commits, no invented history. Verify public visibility, README, architecture, AI usage log and no secrets (including previous commits).
- Public HTTPS API and `/docs` reachable without a login to the hosting service; evaluation actor endpoint enabled.
- Verify exact competition hook JSON and signature, order lifecycle, worker offers and SSE from outside your computer.
- CI and actual integration/load run results; record failures honestly. Review evaluator's current submission form and exact deadline from the official portal.
- Prepare walkthrough: explain lock order, row locks, idempotency unique constraint, raw-body HMAC, queue transaction, Redis TTL, SSE and grounded support. AI usage is permitted according to the provided contest brief but understanding and disclosure are required.
