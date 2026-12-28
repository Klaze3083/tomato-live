# Tomato Live

FastAPI backend for paid orders, asynchronous rider dispatch, live tracking and support. [Architecture](ARCHITECTURE.md) · [Verification log and suggested commits](PROGRESS.md) · [Release checklist](SUBMISSION.md) · [Brief](BRIEF.md)

**Production** — [Swagger UI](https://tomato-live-nine-theta.vercel.app/docs) · [OpenAPI](https://tomato-live-nine-theta.vercel.app/openapi.json) · [Health](https://tomato-live-nine-theta.vercel.app/health). The evaluation deployment uses Supabase PostGIS in Ireland, Vercel Queues and a protected recovery publisher. The support endpoint reports how it selected the tool in `source`. See the [support checks](#ai-support) for live verification.

## Run on Ubuntu

Use Git, uv, Docker with access to the daemon, PostgreSQL client tools, Bash and curl. Python 3.12 is pinned and uv can install it. For the Vercel CLI use Node 24+ (`nvm use 24` on the development machine). Run commands from the repository root.

```sh
uv sync --locked
tools/sandbox.sh test
tools/sandbox.sh probe
tools/sandbox.sh demo
tools/sandbox.sh load --orders 200 --riders 100 --seconds 80
tools/sandbox.sh load --orders 300 --riders 100 --seconds 120
tools/sandbox.sh serve
```

Each invocation creates a disposable, loopback-only PostGIS container with generated credentials. The last command keeps the development API at http://127.0.0.1:8080/docs until stopped. The SDK embedded development service runs the actual subscriber functions in process. Its queue disappears when the process stops. Each load run ends with [the SQL audit](sql/audit.sql). The test command uses a fresh database per integration test and no model key. To reuse a local test server, export `TEST_DATABASE_URL` for a loopback account with CREATE DATABASE and PostGIS installation privileges and run `uv run python -m pytest -q`. Without that variable the database tests skip.

## Deployment and verification

1. Create an isolated Supabase project. Use the SQL Editor or a direct session to run the four numbered files in `sql/` in order, once. PostGIS must be in `extensions`. Keep `tomato` out of the REST API. For a separately created runtime role, grant USAGE on schemas tomato and extensions, SELECT/INSERT/UPDATE on all tables in tomato and USAGE on its sequences. Do not grant DDL or access to Vault. Configure the transaction pooler URI with TLS as DATABASE_URL.
2. Use [.env.example](.env.example) as a list of names. Keep actual settings private, use independent values per environment and redeploy after changes. Generate independent random values of at least 32 characters for JWT_SECRET and OUTBOX_RECOVERY_TOKEN. Use the supplied organizer value only for PAYMENT_WEBHOOK_SECRET. Enable EVAL_ENABLED only on isolated judging data. DISPATCH_RADIUS_M defaults to 5000. For GPT-6 Luna, set OPENAI_MODEL to `gpt-6-luna` and add OPENAI_API_KEY as a sensitive server variable.
3. For separate local subscriber processes, export development settings and run `vercel dev --local --listen 127.0.0.1:3000` from a stable working directory. Use `vercel login` and `vercel link` when the account is ready. Check the correct project and FastAPI root before deploying. Keep the main.py entry point, subscriber declarations in pyproject.toml and no output directory override. Use `vercel deploy --prod` only after publication is authorized.
4. Enable Cron and pg_net in Supabase. Add the matching recovery credential in Vault under `tomato_recovery_token`. Set the fixed HTTPS endpoint in [recovery.sql](sql/recovery.sql) and run as owner. It schedules a five-second check for unpublished jobs. Test the protected callback before judging. See [Supabase Cron](https://supabase.com/docs/guides/cron/quickstart) and [Vercel Python Queues](https://vercel.com/docs/queues/python-sdk).
5. Set BASE_URL to the evaluation origin. Supply PAYMENT_WEBHOOK_SECRET privately in the client shell. Use PROBE_TOKEN only for optional local diagnostics. Use an isolated evaluation database and a unique pickup area per load run. Stop old clients and isolate previous orders and riders so they cannot receive new offers.

```sh
export BASE_URL=http://127.0.0.1:3000
curl -fsS "$BASE_URL/health"
python3 tools/check_contract.py "$BASE_URL"
python3 tools/tomato_sim.py --url "$BASE_URL" --demo
python3 tools/tomato_sim.py --url "$BASE_URL" --orders 300 --riders 100 --seconds 120
```

Repeat against the stable HTTPS production domain. Check Swagger in a private browser and bearer-authenticated SSE reconnect across function renewal. Production disables both probe endpoints. Check that POST /_probe/start returns 404. Keep deployments with outstanding jobs available until drained.

## Test logins and contract

POST `/api/eval/actors` with the following JSON through Swagger on the evaluation server. The response contains one array per group. Use a fresh returned token with the matching ID via Swagger Authorize or `Authorization: Bearer <token>`. Do not record the response in logs. JWTs expire after four hours.

```json
{"riders":2,"restaurants":1,"customers":2,"near":{"lat":30.964,"lng":76.473},"rider_capacity":2}
```

Restaurants use the supplied pickup point. Riders need a location ping to become eligible. The hook supports 0–1000 actors per group and 1–10 slots per rider. Only an operator with the database and signing settings can run `uv run python -m tools.admin` to issue a private admin token in a new ignored `secrets/admin.token` file. The hook never returns admin credentials.

| Method and path | Input and behavior |
|---|---|
| POST /api/eval/actors | As above. Disabled by default |
| POST /api/orders | Customer supplies Idempotency-Key and order body below. Returns id, status, total. Changed retries conflict |
| POST /api/payments/webhook | X-Signature with t and v1. Exact bytes, HMAC-SHA256, timestamp within 300 seconds, unique event ID, correct amount |
| POST /api/orders/{id}/status | One status field. Restaurant accepts paid PLACED and marks ACCEPTED orders READY. Assigned rider changes READY to PICKED_UP then DELIVERED |
| POST /api/riders/{id}/location | Matching rider supplies lat and lng every five seconds. At 60 seconds the rider is offline |
| GET /api/riders/{id}/offers | That rider's pending offers with offer_id, order_id and expires_at |
| POST /api/riders/{id}/offers/{offerId}/accept | No body required. Owner must still be online and inside the 30-second window. Order stays READY |
| GET /api/orders/{id} | Customer, owning restaurant, currently assigned rider or admin |
| GET /api/orders/{id}/track | Customer SSE. Send Last-Event-ID on reconnect to replay order events then receive a current snapshot |
| POST /api/support/ask | Customer provides order_id and question. Ask “Where is my order?” or “Why is it late?” |

The brief leaves some schemas open. We use the simulator's body, a fixed menu item priced at 100 minor units, and the proposed cancellation policy. Replace the placeholder UUID with a restaurant ID.

```json
{"restaurant_id":"00000000-0000-4000-8000-000000000000","items":[{"item_id":"meal","quantity":1}],"delivery_location":{"lat":30.966,"lng":76.474}}
```

For a payment send `{"id":"event-1","type":"payment.succeeded","data":{"order_id":"<order UUID>","amount":100}}`. The header is `t=<unix seconds>,v1=<hex digest>`. Sign the timestamp, a period and the raw request bytes. The customer can cancel PLACED orders. The restaurant and admin can cancel before pickup. Paid cancellations flag refund_required for operations. There is no payment processor refund integration.

Failures use `{"error":{"code":"...","message":"..."}}`. Invalid auth returns 401, forbidden actions 403, hidden or unknown records 404, conflicts including replay 409, invalid bodies 422 and support quota exhaustion 429.

## AI support

A customer can ask about their own order by sending `{"order_id":"<order UUID>","question":"Where is my order?"}` to `POST /api/support/ask` with their bearer token. The server checks ownership and the ten-request limit before contacting the provider. It passes the question with two fixed tool definitions. The order ID, rider and database records stay on the server. [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) uses Chat Completions with `reasoning_effort="none"`. The model chooses one tool with empty arguments. The server reads the data after that choice and renders the response.

| Question | Expected tool | Evidence |
|---|---|---|
| Where is my order? | `get_order_status` | Current status, latest rider position and ETA when available. Stale GPS suppresses the ETA. |
| Why is it late? | `get_delay_reason` | Current status and a reason code. A pending payment, expired unassigned offer or stale GPS can explain a wait. Otherwise the code is UNKNOWN. |

The response includes `source=model` when the service accepts a model tool call. Missing configuration, a four-second timeout, provider errors or invalid calls trigger local selection with `source=fallback`. Both paths use the same database functions. Admin GET `/api/admin/delays` returns the latest 100 reports with the order version and evidence. The codes are PAYMENT_PENDING, OFFER_EXPIRED, STALE_GPS and UNKNOWN.

For a deployed evaluation environment with paid calls enabled, use an isolated pickup point and supply PAYMENT_WEBHOOK_SECRET privately in the simulator shell. The demo requires both questions to return `source=model`, checks the assigned rider and ETA, and expects UNKNOWN after the expired offer has been replaced and the new rider has picked up. Provider charges can apply. If the demo falls back, inspect the Vercel runtime logs for `Support fallback`. The log includes the HTTP status and a recognized limit code when available.

```sh
python3 tools/tomato_sim.py --url "$BASE_URL" --demo --require-model --center 30.52 76.09
```

## Bonuses

Support allows ten questions per customer per calendar minute. Rider GET `/api/riders/{id}/batches` lists compatible same-restaurant pairs in delivery order. POST `/api/riders/{id}/batches/pickup` with an order_ids array of two IDs rechecks and picks up both atomically. Deliver separately. At five or more unmatched READY orders at a restaurant, workers compare each order's position by age to nearby free capacity. With five waiting orders and two slots, only the oldest two can claim them. With five slots, any of the five can proceed. Each eligible order still gets its nearest available rider.

## Production verification

Unauthenticated requests to the production root reached Swagger, health returned HTTP 200, and the route checker passed 10/10. A paid demo order in Dublin received a first offer 0.825 s after READY by database timestamps. The client saw a replacement at 32.0 s from the READY request. The expired offer returned 409, the second rider accepted and delivered, and SSE reached DELIVERED. A forged payment returned 401 and replay returned 409. Twenty concurrent creates using one key returned a single ID. A different customer received 404 for read and stream. Reconnect replayed a missed status before the refreshed snapshot. These are individual checks.

### Production load measurements

These runs predate the smaller connection pools and surge priority rule. A later 1,500-order attempt with 500 riders hit the Supabase 200-client limit and stopped early. Only 13 deliveries completed during that attempt. Exclude simulator cleanup events from delivery counts.

These runs used the public domain, Supabase PostgreSQL and Vercel Queues. See [aggregate client and SQL measurements](evidence/production-load.json). Each run used a different pickup area and fresh evaluation actors. Riders had two slots, polled after a one-second sleep and sent GPS updates about every five seconds. They picked up orders after about two seconds and delivered about twelve seconds later. Each run used 100 customers and five restaurants.

| Orders / riders | Last submission | All READY confirmed | All delivered | HTTP 200 | Peak slots used | Offer p50 / p95 | Client poll p95 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 200 / 100 | 79.60 s | 80.39 s | 97.65 s | 10,974 | 43 / 200 | 114 / 171 ms | 1,748 ms |
| 300 / 100 | 119.60 s | 120.44 s | 136.95 s | 15,449 | 47 / 200 | 123 / 276 ms | 1,798 ms |
| 600 / 200 | 119.80 s | 120.58 s | 137.09 s | 31,004 | 85 / 400 | 111 / 154 ms | 1,701 ms |

All 1,100 synthetic orders were delivered. All 57,427 HTTP requests returned 200. The database audit found zero overlapping reservations by order or rider slot, zero repeated acceptances and zero expired offers. The 120-second target measures order submissions. The simulator waits for the final deliveries afterward. Server latency uses the time between the database READY timestamp and first offer row creation. Client measurements include HTTP, queueing and the wait for the rider's next poll. The slowest baseline offer took 5.216 seconds. The 600-order run followed the baseline, so the faster result may reflect warm instances. These short trips test order throughput. They do not establish a sustained capacity limit or measure concurrent SSE or AI requests.

To reproduce, use a fresh evaluation database or choose an unused pickup point well outside other runs' dispatch areas. Set BASE_URL, DATABASE_URL and PAYMENT_WEBHOOK_SECRET privately. Replace the sample coordinates for every run. Use the same coordinates for the simulator and its audit.

```sh
python3 tools/tomato_sim.py --url "$BASE_URL" --orders 600 --riders 200 --seconds 120 --center 30.12 76.47
uv run python tools/benchmark_audit.py --orders 600 --center 30.12 76.47
```

The [SQL audit](sql/benchmark.sql) checks intervals across the full assignment history and selects results for restaurants within one metre of the specified pickup point. Use a unique center to avoid mixing historical results.

## Evidence

| Area | Local verification |
|---|---|
| M1 | JWT expiry, issuer, audience, roles, cross-actor access, actor counts and capacity |
| M2 | 20 concurrent creates, changed-body conflicts, cancellation and complete paid delivery |
| M3 | PostGIS proximity, radius exclusion, stale pings and movement |
| M4 / G1 | Duplicate delivery, one and two slot contention, locked late acceptance, cancellation, expiry, recovery |
| M5 | SSE replay, authorization, stale GPS, changing ETA and terminal status |
| M6 | Changed bytes, timestamp skew, wrong amount, replay, concurrent events and payment gate |
| M7 | Verified tool schema, SDK timeout, authorization, GPS, assignment, all delay codes and admin evidence locally. Live Luna returned HTTP 429 on the first check. Model selection still needs verification |
| G2 | 200, 300 and 600 orders delivered in production with zero SQL overlaps |
| Bonuses | Detour rejection, atomic pickup race, surge priority under contention, retry timing and support quota tested |

Local loopback measurements with SDK embedded dispatch, PostgreSQL 17, PostGIS 3.5, 100 moving riders and two slots each. Trips release capacity during the run. The first-offer SQL metric uses row creation time and excludes commit latency. The HTTP metric includes polling. Neither predicts hosted performance.

| Orders | READY window | Delivered | Pings | HTTP errors | Order / slot overlaps | SQL p50 / p95 | First poll p50 / p95 |
|---|---|---|---|---|---|---|---|
| 200 | 79.6 s | 200 | 1,900 | 0 | 0 / 0 | 7.8 / 13.5 ms | 642 / 977 ms |
| 300 | 119.6 s | 300 | 2,700 | 0 | 0 / 0 | 7.5 / 12.1 ms | 673 / 990 ms |

**Vercel CLI cross-check** — With the explicit Uvicorn development command, the local CLI delivered 300/300 orders via separate queue subscribers in the 120-second creation scenario. SQL overlaps were 0/0. SQL timing was 7.0/10.5 ms and polling 677/1,004 ms at p50/p95. The CLI demo observed a second offer at 30.9 s, 409 on late acceptance and a terminal SSE frame. The original disposable database suite passed 18 tests.

## AI usage log

| Task | Assistance and verification |
|---|---|
| Initial design | ChatGPT compared options, proposed slot guards, drafted the probe, clients and planning materials |
| Implementation | Codex implemented FastAPI modules, schema, queue handlers, SSE, support and bonuses following the milestone request. PostgreSQL integration tests and simulator runs checked the behavior |
| Corrections and evidence | Codex fixed fixture teardown across AnyIO tasks, checked SDK subscriber registration, ran the local timing and overlap audits and updated documentation. The production deployment and load tests passed. Live model verification remains open |
| Production benchmark | Codex added pickup isolation, timing measurements and a read-only SQL audit. Verified client results against database history for all three production runs |
| December 28 release | Codex tuned the pool, disabled production diagnostics and added surge priority. Verified 23 tests, a local load run, a production delivery and three production surge cases |
| AI support | Codex configured the Luna request, validated tool calls, tested provider timeout and order evidence, and added an opt-in model check to the demo |

## December 28 release checks

The production API, dispatch subscriber and tracking run on Vercel. Supabase stores state and schedules outbox recovery. A developer laptop is needed only for local development or a simulator running there.

All 23 tests passed. With the new pool and surge rules, a local PostGIS run delivered 300/300 orders with 100 riders, 18,175 successful HTTP requests and zero reservation overlaps. SQL p95 time to first offer was 31.58 ms. The production demo completed delivery after expiry and reassignment. In a separate production test, the newest of five orders yielded an available slot to the oldest. See [the progress log](PROGRESS.md) for the timing and test conditions.
