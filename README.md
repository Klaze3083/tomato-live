# Tomato Live

Order dispatch, live rider tracking and delivery support for one city.

> Vercel starter. This version contains the infrastructure test only. The ten competition routes are the next milestones. See [the 16-hour build plan](PLAN.md), [system design](ARCHITECTURE.md) and [release checklist](SUBMISSION.md).

**Live service** — Add the public production domain after testing.  
**OpenAPI** — Add the same domain followed by `/docs`.

## Start with a deployment test

Create a new public repository after the brief unlock. Put the contents of this folder at the repository root. Protect credentials from the first commit with the provided ignore rules. Retain project files such as `.python-version` and `.env.example`.

### 1. Configure a fresh Supabase project

Choose Mumbai if available. In SQL Editor run `sql/001_probe.sql`. Confirm the query reports the PostGIS version. Keep schema `tomato` private. Use a dedicated app role with the permissions in the SQL comments. Copy the transaction pooler URI from Connect and use TLS. URL-encode any special characters in the password. No Supabase REST service key is needed.

### 2. Install and link

Install uv, Node.js 24+ and the current Vercel CLI. The application is Python. Node runs the Vercel development tool. In the project root run

```sh
uv sync
npx vercel@latest login
npx vercel@latest link
```

If you use Git integration, import this repository as a Vercel FastAPI project and link the CLI to that same project. Keep the project root at this folder, with no output-directory override. The CLI route also works without Git auto-deployments. Commit the generated `uv.lock` with the source files. Leave `.vercel` and local secrets untracked.

### 3. Configure private settings

For the probe, set only `DATABASE_URL` and `PROBE_TOKEN` under the project's environment variables. Generate a random probe value locally with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Keep it private. Set values separately in Development and Production. Prefer different test databases and tokens. With no token or one shorter than 32 characters, both private probe routes return 404.

The production domain for this competition should point to an isolated evaluation environment. After implementing the business routes, add JWT_SECRET, EVAL_ENABLED=true and the organizer-supplied PAYMENT_WEBHOOK_SECRET to that environment. Set OPENAI_API_KEY and OPENAI_MODEL for tool calls, and OUTBOX_RECOVERY_TOKEN for a separately protected recovery route. Generate private JWT and recovery keys independently. Never use the organizer’s public testing value as a JWT key. Redeploy after changing variables.

### 4. Run the integration path

```sh
npx vercel@latest dev
```

In a second terminal, set `PROBE_TOKEN` privately in the shell to the value for that environment. The example uses a hidden prompt supported by Bash and zsh through Python.

```sh
export PROBE_TOKEN="$(python3 -c 'import getpass; print(getpass.getpass("Probe token: "))')"
export BASE_URL=http://localhost:3000
curl -fsS "$BASE_URL/health"
python3 tools/probe.py "$BASE_URL"
unset PROBE_TOKEN
```

Use the actual port printed by the CLI. The local queue is in memory. Restarting local development clears its pending messages. A plain Uvicorn server does not emulate Vercel Queues.

### 5. Confirm the production domain

```sh
npx vercel@latest deploy --prod
```

Use the stable production domain in `BASE_URL`, including https and no path. Repeat the private probe with the token for that deployment. The CLI can target production on the first deployment, so set Production variables before deploying. Confirm the public root redirects to /docs in a private browser. Keep application JWT checks independent of Vercel access protection.

Expect an immediate receipt and one scheduled for at least 30 seconds after creation. Times include DB and queue latency. Watch the stream arrive incrementally. If it fails, inspect the queue consumer and function logs. The protected probe deliberately writes only synthetic UUIDs and times. It is separate from the business API. Remove PROBE_TOKEN and redeploy after testing. Delete or replace the probe subscriber once dispatch has its own registration and no test jobs remain.

### 6. Implement the order API

Add business modules as described in PLAN.md. Keep the app export in `main.py` and register each queue subscriber module separately in `pyproject.toml`. For example, once `queues/dispatch.py` exists, append

```toml
[[tool.vercel.subscribers]]
entrypoint = "queues.dispatch"
```

The following sections are the intended contract. Replace the status entries with evidence from the actual build.

## Test logins

After implementing the evaluation hook, generate fresh test identities on the isolated evaluation deployment. They are valid on that deployment only.

```sh
curl -sS -X POST "$BASE_URL/api/eval/actors" \
  -H 'Content-Type: application/json' \
  -d '{"riders":2,"restaurants":1,"customers":2,"near":{"lat":30.964,"lng":76.473},"rider_capacity":2}'
```

| Role | Login source | Permitted action to try |
|---|---|---|
| Customer | `customers[0].token` | Place an order, retrieve it, track it or ask about it |
| Restaurant | `restaurants[0].token` | Accept its paid order and mark it ready |
| Rider | `riders[0].token` | Ping, check offers, accept a valid offer and deliver |
| Admin | Document the implemented private admin provisioning command or organizer-approved login method here | View operational delay classifications |

Use `Authorization: Bearer <token>` or Swagger's Authorize button. Use each returned ID with its own token. A second customer must be unable to subscribe to the first customer's order. The evaluation endpoint must issue only the actor groups in the brief.

## API contract

The braces below are OpenAPI path parameters.

| Request | Essential behavior |
|---|---|
| POST /api/eval/actors | Accept riders, restaurants, customers, near and rider_capacity. Return riders with id, token and capacity plus restaurants and customers with id and token |
| POST /api/orders | Require Idempotency-Key. Return id, status and total |
| POST /api/orders/{id}/status | Authorize the actor and enforce the transition |
| POST /api/riders/{id}/location | Accept a location from that rider |
| GET /api/riders/{id}/offers | Return offers containing offer_id and order_id |
| POST /api/riders/{id}/offers/{offerId}/accept | Check the rider, offer and deadline |
| GET /api/orders/{id} | Return authorized order details including id, status and total |
| GET /api/orders/{id}/track | Stream authenticated text/event-stream updates |
| POST /api/payments/webhook | Validate X-Signature over the timestamp, period and exact request bytes. Process an event once |
| POST /api/support/ask | Use authorized tool calls to answer from recorded data |

**AI tool names** — Copy any required identifiers verbatim from the organizer's complete contract. The provided excerpt specifies the support endpoint but leaves those identifiers unspecified. Document the implemented tool schemas here.

## Tests and reproducibility

Run the route check first. It reads the public documentation without creating any data. Run the demo and load clients only on a test deployment you control. Supply the webhook secret privately to the simulator process. Use a fresh isolated test environment for each run so riders from earlier runs cannot receive offers.

```sh
export BASE_URL=http://localhost:3000
export PAYMENT_WEBHOOK_SECRET="$(python3 -c 'import getpass; print(getpass.getpass("Evaluation webhook secret: "))')"
python3 tools/check_contract.py "$BASE_URL"
python3 tools/tomato_sim.py --url "$BASE_URL" --demo
python3 tools/tomato_sim.py --url "$BASE_URL" --orders 200 --riders 100 --seconds 80
python3 tools/tomato_sim.py --url "$BASE_URL" --orders 300 --riders 100 --seconds 120
unset PAYMENT_WEBHOOK_SECRET
```

The demo expects a seeded item called `meal`, integer totals, `delivery_location`, a status field, a support question and a non-2xx replay response. Match the client builders to the final contract where unspecified. The load client records time from the READY request to the first successful offers poll. Measure server-side dispatch separately using the first committed offer and READY timestamps. Test races with independent database connections and inspect the full assignment history.

## Feature status

| Requirement | Status | Evidence to attach |
|---|---|---|
| M1 Auth, roles and errors | Planned | Role and resource ownership tests |
| M2 State and idempotency | Planned | Concurrent key retries and illegal transitions |
| M3 Location store | Planned | Nearest eligible rider and 60-second boundary |
| M4 Queue and dispatch | Planned | Duplicate workers, one-slot contention, expiry and recovery |
| M5 Tracking and ETA | Planned | Public SSE trace with moving coordinates |
| M6 Payments | Planned | Fresh signature, forged request, replay and amount mismatch |
| M7 AI support | Planned | Both questions, evidence codes and unknown-data response |
| G1 Race integration tests | Planned | Test report from real PostgreSQL |
| G2 Simulator | Client provided | Add a run against the deployed backend |
| Bonus | Undecided | Implement and verify before claiming |

## AI usage log

| Task | AI assistance | Verification and changes |
|---|---|---|
| Architecture and planning | ChatGPT compared implementation options and proposed SQL capacity guards | Design review pending |
| Documentation and client tooling | ChatGPT drafted these templates, the Vercel probe, the contract checker and simulator | Offline checks only. Live service verification pending |

Keep this log current. Add material prompts or links if required by the organizer, code areas affected, corrections you made and the tests you ran. Never include secrets.
