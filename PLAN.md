# Tomato Live on Vercel

**Solo build · 16 working hours · API first**

Aim to complete a paid order from creation to delivery on the public domain before adding optional features. The critical path is queue delivery, safe reservations and proof under contention.

**What is included.** A FastAPI connectivity probe, a Vercel queue subscriber, a PostGIS setup script for the probe, documentation templates and three test clients. The business endpoints, their database migrations and the public deployment are still to be built. A successful probe only verifies the infrastructure path.

## 1. Decide the deployment boundary

| Responsibility | Choice | Reason |
|---|---|---|
| Production URL, /docs and API | Python 3.12, FastAPI, Pydantic on Vercel | Validation and interactive OpenAPI in one app |
| Async dispatch | Vercel Queues with Python push subscribers | A message invokes a worker function independently of request completion |
| Persistent state | Supabase PostgreSQL, PostGIS and Psycopg 3 | Transactions and geographic searches in one database |
| Recovery | Transactional outbox with a small Supabase Cron check | Retry a publish lost after a DB commit, even if no clients return |
| Live gateway | Authorized SSE on Vercel | Read one order’s committed changes across function instances |
| Support | Model function calling and server-owned evidence | Keep the model away from credentials, arbitrary SQL and order ownership decisions |
| Evidence | Pytest, independent DB sessions and HTTP simulator | Check failure races and public behavior separately |

Assume the competition allows a managed database. All application code, including the queue worker, runs on Vercel. Choose Mumbai for the Vercel project and database if available. If you choose another database region, change the Vercel region in `vercel.json` to match. The queue service is in beta, so verify it at the beginning.

## 2. Build to a clock

| Time from start | Deliverable | Stop condition |
|---|---|---|
| 0–1 h | Create the eligible public repo, link Vercel, configure Supabase and run the probe | Two committed receipts and visibly separate SSE events on the public domain |
| 1–3 h | Actors, JWT roles, validation, idempotent create and read | Two parallel creates with one key return one order. Customer B cannot read customer A’s data |
| 3–5 h | Signed payment, legal transitions and cancellation | Unpaid acceptance fails. A fresh signed event enables it. A replay cannot repeat an effect |
| 5–8 h | Location upserts, durable dispatch, acceptance, expiry, reassignment | The nearest eligible rider wins. A late acceptance loses. A full rider cannot receive a third live reservation |
| 8–9 h | Recovery and contention tests | Interrupt publication after a DB commit. The job recovers. Duplicate deliveries and an old timer have no extra effect |
| 9–10.5 h | Authenticated tracking and ETA | Test two moving locations, reconnect, stale data and terminal delivery using the production URL |
| 10.5–12 h | Tool calls, delay classification and provider fallback | Both questions match database evidence. A foreign order is denied before any model call |
| 12–14 h | Race tests and public load runs | Preserve the actual metrics, failures, SQL audit and evidence for the README |
| 14–16 h | Fix, document, test from incognito and rehearse | Clean clone works. All checklist items reviewed. Record a fallback demo |

With less time, skip the UI and bonuses and keep the final 15% for production checks. With spare time, implement rate limiting on AI support first. Protect model spend without throttling the high-frequency location, offer or evaluation routes. Then consider routing two nearby deliveries with a measured detour limit.

## 3. Prove hosting first

Follow the README setup. Keep the server entry point as `main.py` at the repository root. Keep queue handlers importable without a database connection. Vercel imports these modules during the build. Start with the supplied probe. It posts two messages, writes receipt times exactly once per kind and streams the measurements. It deliberately uses a small connection per check to avoid keeping a database session open across the stream. Add bounded pools to the business API.

If the probe fails, check these in order.

1. **Vercel login redirect.** Use the production domain in the dashboard. Verify it in a private window.
2. **404 on the probe.** Both private PROBE_TOKEN values must match and be at least 32 characters long. Redeploy after changing Vercel variables.
3. **Database failure.** Verify the connection URI, TLS, role permissions and execution of the probe SQL in the correct project. Use the transaction pooler for the runtime. Use SQL Editor or a direct/session connection for migrations.
4. **No receipt.** Check that the Python subscriber was built, inspect the correct deployment’s queue logs and retry depth, then verify worker database access. Run `vercel dev` locally for queue integration.
5. **One burst of SSE data.** Check the public URL with an unbuffered client, confirm that response compression or a proxy is not buffering the stream, and inspect response headers.

If Python queue delivery remains unavailable on the target project, keep the API on Vercel. Use a PostgreSQL jobs table and Supabase Cron with pg_net to invoke a protected Vercel worker route every one or two seconds only when jobs are due. Claim batches with `FOR UPDATE SKIP LOCKED`. Acknowledge each job only on commit. Test this fallback before relying on it. Use one active dispatch design.

## 4. Implement the business modules

| File or directory to add | Responsibility |
|---|---|
| app/security.py and app/errors.py | Sign short-lived JWTs and verify algorithm, expiration, issuer, audience and actor ID. Map validation, authorization and domain failures to one JSON envelope |
| app/eval.py | Issue exactly the requested arrays, fresh tokens and capacity slots when EVAL_ENABLED is true. Never mint admin credentials through this endpoint |
| app/orders.py and app/payments.py | Calculate totals from trusted catalog data. Store money as integer minor units. Use legal transitions and replay protection |
| app/locations.py | Accept location only from the matching rider. Validate coordinates and upsert server time |
| app/dispatch.py and queues/dispatch.py | Claim slots, expire offers and handle repeated jobs safely. Register the subscriber entrypoint in pyproject.toml |
| app/tracking.py | Authenticated SSE using the persisted order event sequence plus a current snapshot |
| app/support.py | Read-only model tools, deterministic response fields, admin delay codes and an explicit unknown answer |
| sql/002_domain.sql and later migrations | Add the data model and constraints documented in ARCHITECTURE.md |
| tests/ | Real PostgreSQL integration tests, concurrency barriers, webhook test vectors and SSE checks |

Use one consistent error envelope, for example `{"error":{"code":"OFFER_EXPIRED","message":"This offer has expired."}}`. Return 401 for invalid authentication, 403 or a consistent 404 for inaccessible resources, 409 for conflicting transitions, and 422 for input errors. Match any more specific organizer rules. Document all choices.

### State rules

| Action | Allowed caller | Required condition |
|---|---|---|
| Create PLACED order | Customer | Unique customer plus Idempotency-Key. Same canonical body returns original result. Changed body conflicts |
| Mark payment succeeded | Signed webhook | Fresh timestamp, matching signature, matching event type, order and amount. Store event ID and paid flag atomically |
| PLACED → ACCEPTED | Owning restaurant | Payment succeeded |
| ACCEPTED → READY | Owning restaurant | Commit the READY event and dispatch outbox row together |
| Accept rider offer | That rider | Pending, current, eligible and unexpired. Order stays READY |
| READY → PICKED_UP | Assigned rider | The current offer was accepted |
| PICKED_UP → DELIVERED | Assigned rider | Close assignment and free the reserved slot on commit |
| Cancel | Proposed rule | Customer while PLACED. Restaurant or admin before pickup. Close the reservation and record any refund requirement |

Verify the HMAC with `hmac.compare_digest` over the timestamp string, a literal period and the untouched body bytes before parsing JSON. Reject malformed signatures and stale or excessively future timestamps. A ±300 second window is a proposed default. Reject a duplicate event ID with a documented conflict for the supplied replay test. A fresh event ID targeting an already paid order must not credit it again.

### Worker flow

1. In the READY transaction, insert a unique outbox ID. After commit, await publishing that ID to the queue. The request performs zero matching work. If the send fails, leave it recoverable in the outbox.
2. A subscriber locks the referenced job and order. Mark the job processed in the same successful transaction as its effects. If processed, cancelled or stale, acknowledge with no new effect. Find the nearest eligible rider around the pickup and reserve one real slot. Write a PENDING offer and a second outbox row for expiry in the same transaction.
3. Schedule the expiry message after commit using the remaining whole seconds rounded up from the database deadline. At the start this is about 30 seconds. Use distinct outbox IDs per attempt. Use the same idempotency key for retries of one outbox ID.
4. Acceptance and expiry lock the same order before its offer. Compare against database time after waiting for locks. A delayed message cannot extend the acceptance window. An early callback reschedules the remaining time. An old callback cannot close an accepted or replacement offer.
5. A due pending offer expires and releases the slot. Try the next eligible rider. If no candidate exists, retry with short, bounded backoff and start a fresh candidate round only after all eligible riders were tried. Keep work durable until assignment or cancellation.
6. If the queue publish succeeds but marking published fails, re-sending is safe. Recover unsent records using a 5-second Supabase Cron check and authenticated pg_net callback. The callback publishes existing outbox IDs and holds no dispatch logic. Use a narrowly scoped random recovery token in Vault and Vercel settings.

### Tracking and AI

Persist each status and assignment change in an ordered per-order event log. Include a per-order version stored under the order lock. For GPS, upsert the latest point and timestamp on the rider. Read a short indexed query about once per second per active order at demo scale, coalescing identical observations. Return the connection immediately. Send status events in order, plus the latest point whenever the location version changes. Do not hold a DB session for every connected customer.

Send a snapshot immediately after ownership verification, use event IDs and heartbeats, and deliberately finish before the function limit, for example after 240 seconds on a 300-second deployment. Reconnect with bearer auth and Last-Event-ID, replay newer status events and refresh the location. Use an authenticated fetch stream if building a browser client with bearer tokens. Recheck authorization on every connection.

Before pickup, estimate rider → pickup → customer plus handling time. After pickup, estimate the remaining rider → customer distance. A starting assumption of 20 km/h and 1.25 times straight-line distance gives 7.5 minutes for 2 km. Recompute on each ping. Report unavailable when no credible estimate exists and zero at delivery. Label the assumptions.

For AI, scope an order on the server before calling the model. Require the tool call to read status, timestamps and ETA or to return evidence of delay. Use a server-rendered response for factual fields. Persist a reason code with supporting observations, such as repeated offer expiry or a stale rider. Do not infer traffic or restaurant fault without evidence. If a tool has no evidence return UNKNOWN. If the model times out, call the same read-only service directly and disclose the fallback in the README. Verify exact tool identifiers against any additional organizer materials.

## 5. Test and present

Use a dedicated test database and separate sessions. Rehearse with the release URL. Eliminate previous test actors from the candidate set by using isolated runs or waiting for their 60-second freshness to lapse. Never reset shared judging data.

| Exercise | What should be true |
|---|---|
| 20 parallel creates with one key | Exactly one stored order and the same response ID |
| Two dispatch jobs for the same order | One pending or accepted offer |
| Ten orders compete for one slot | One live reservation until the slot is released |
| Lock held from 29.9 through 30.1 seconds | Late acceptance loses even if the HTTP request began before expiry |
| Accept vs cancel, expiry vs accept, duplicate expiry | One legal outcome, no stranded slots or second rider |
| Wrong amount, altered bytes, replay, fresh ID for a paid order | No unintended payment effect |
| Nearest stale rider, in-radius and out-of-radius candidates | Ignore stale or distant riders. Verify the exact 60-second boundary |
| Reconnect and unauthorized streaming | Fresh snapshot and ordered changes. No cross-customer data |
| 300 orders, 100 moving riders in 120 seconds | Zero overlapping reservations per slot or order. Measure all failures and time to drain |
| No model or no evidence | Grounded answer or explicit uncertainty |

For the database audit, log reservation and release timestamps. Compare each new interval with previous intervals for both order ID and rider-slot ID. The audit should find zero overlaps. Capture p50 and p95 of first offer creation minus READY. Report queue wait separately when all riders are occupied. Show the number of accepted, delivered, failed and pending orders at the end. Zero duplicate observations in an HTTP client are insufficient on their own.

**Two-minute walkthrough.** Start the demo client. During the first offer window, explain idempotency, the payment gate and both unique indexes. Show the late refusal and the second rider accepting. Point to SSE location changes and the support answer. Finish with recorded load-test evidence, the database audit and one honest limitation. The included demo needs all required business routes to be implemented.

## Technical references

- [FastAPI on Vercel](https://vercel.com/docs/frameworks/backend/fastapi) and [Python queue guide](https://vercel.com/kb/guide/python-and-vercel-queues)
- [Python queue SDK](https://vercel.com/docs/queues/python-sdk) and [function limits](https://vercel.com/docs/functions/limitations)
- [Supabase database connections](https://supabase.com/docs/guides/database/connecting-to-postgres), [PostGIS](https://supabase.com/docs/guides/database/extensions/postgis) and [Cron](https://supabase.com/docs/guides/cron)
- [PostgreSQL partial indexes](https://www.postgresql.org/docs/current/indexes-partial.html) and [time semantics](https://www.postgresql.org/docs/current/functions-datetime.html)
- [Function calling](https://developers.openai.com/api/docs/guides/function-calling/) and [Python HMAC](https://docs.python.org/3/library/hmac.html)
