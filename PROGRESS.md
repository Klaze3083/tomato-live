# Tomato Live verification

## Environment and probe

Started at clean a3aaf52 on Ubuntu 26.10. Git 2.55, Node 24.18 via nvm, npm 11.16, psql 18 and Docker available. Installed uv 0.14 and Vercel CLI 69.10 in a temporary tools directory, synced Python 3.12.16 and generated uv.lock. Created a loopback Docker PostgreSQL 17 / PostGIS 3.5 test database. Vercel dev requested account login. Project linking, Supabase credentials and hosted verification pending.

The SDK embedded queue and real PostgreSQL passed tools/probe.py. Immediate receipt 0.011 s, delayed 30.012 s, separate SSE records about once per second. Local memory loses queued work on restart. Repeat on Vercel before judging.

Suggested commit — Lock dependencies and verify the probe with the embedded Vercel Queue SDK

## M1

Two tests passed. Signed subjects, issuer, audience and expiry identify actors. The flag-gated hook creates slots in the actor transaction and refuses extra fields including admins. Tested disabled hook, requested groups, capacity and altered claims. Ownership checks follow on each resource.

Suggested commit — Authenticate actors and provision evaluation identities with capacity slots

## M2 and M6

Four tests passed cumulatively. A unique customer/key pair resolves concurrent inserts and the stored body detects changed retries. Twenty parallel creates produced one event. Competing signed requests produced one success. Checked amount, altered bytes, timestamp skew, cross-order replay, ownership, payment gate, cancellation and refund flag. READY writes its job in the order transaction. Subscriber and delivery checks follow.

Suggested commit — Persist idempotent orders and enforce signed payment and lifecycle rules

## M3 and M4

Nine tests passed cumulatively with real PostGIS and SDK embedded push delivery. Fixed AnyIO teardown across pytest fixture tasks. A geography upsert replaces each GPS ping. SKIP LOCKED and two partial unique indexes protect capacity. Ten competing orders, duplicate jobs, duplicate acceptance, early and stale timers, nearest eligible rider, delayed acceptance across the deadline, release on delivery and authenticated publication recovery passed. Recovery needs a scheduled Supabase callback in production.

Suggested commit — Dispatch READY orders through Vercel Queues with transactional reservations and expiry

## M5

Passed the tracking integration test. A snapshot includes a consistent event watermark. Reconnect replays through it before refreshing GPS. The test checked ownership, movement, stale GPS, ETA after pickup, replay and zero ETA at delivery. Public proxy buffering and renewal are unverified.

Suggested commit — Stream authorized order history and GPS-based arrival estimates over SSE

## M7 and support throttling

Real database fallback tests passed for both questions, payment evidence, unknown reason, ops visibility, denial to a foreign customer and concurrent requests over quota. The model can select only a zero-argument tool after authorization. The server renders every fact. No model credentials were used, so paid provider behavior is pending.

Suggested commit — Ground support answers in authorized order data and rate-limit model calls

## G1, G2 and bonuses

16 tests passed with the new accept/cancel, expiry/accept, surge and shared pickup cases. Both orders must be accepted and at the same restaurant. A sorted pair lock prevents two pickups succeeding. Detours above 20% are rejected. Under supply pressure the three oldest waiting orders retry faster. This prioritizes retries without reserving a slot twice.

SDK embedded queue on loopback, Python 3.12.16, Postgres 17, PostGIS 3.5, capacity two. The 300-order run preceded bonus routing and surge retries. All 300 reached READY in 119.6 s and all delivered. 2,700 pings, 18,167 HTTP 200s, zero client errors. First poll p50/p95 0.673/0.990 s. SQL READY to first offer row p50/p95 0.007501/0.012145 s. SQL order/slot overlaps 0/0. Local demo reoffered at 30.1 s, late rider 409, replacement 200, SSE ETA 14 → 8 → 2 s and DELIVERED verified by GET. No hosted results yet.

Suggested commit — Audit reservation intervals and add detour-bounded batch pickup and backlog-aware retries

## Repeatability and separate CLI processes

Installed uv and uvx under ~/.local/bin, Gitleaks from Ubuntu, Vercel 69.10.0 under nvm Node 24.18. The sandbox test script passed 16 tests from a fresh Docker database. The 200-order SDK run reached READY in 79.6 s. All delivered, 1,900 pings, 12,673 HTTP 200s and zero errors. SQL first offer p50/p95 7.78/13.47 ms. First poll 642/977 ms. SQL overlaps 0/0.

Discovered the standalone vercel dev --local flag. With separate processes the contract checker found 10/10 routes and the probe passed (0.055 s and 30.380 s receipts). The default CLI API process shut down during the demo with SSE open on two attempts, causing HTTP timeouts despite successful queue delivery. Added an explicit Uvicorn devCommand. This affects local development only.

The explicit Uvicorn devCommand resolved the CLI issue. A fresh separate-process CLI demo reoffered at 30.9 s, returned 409 to the late rider and 200 to the replacement, streamed delivery and ETA zero, and answered support via fallback. A fresh CLI load run reached READY for 300/300 in 119.6 s, delivered 300/300, with 2,700 pings and 18,108 HTTP 200s. No client errors. SQL reported zero pending, zero order and slot overlaps and 7.025/10.516 ms p50/p95 from READY to offer creation. Polling measured 677/1,004 ms.

Final isolated rerun passed 18 tests including direct attempts to violate both live indexes and the slot foreign key plus the OpenAPI route check. Ruff E4/E7/E9/F passed. Gitleaks working tree clean. The original single commit triggered generic-api-key on README.md line 34. Manual inspection found only configuration variable names and the evaluation boolean. No secret or history edit required.

Vercel CLI user sign-in and Codex plugin/MCP setup completed. Documentation search and authenticated list_teams succeeded. Project remains unlinked. Still needed for judging are the full organizer schema if available, Supabase migrations and Cron/Vault setup, evaluation environment settings, live provider verification, explicit publication authorization, public checks and release evidence. No Git commit or remote creation performed.

Suggested commit — Stabilize separate Vercel development processes and document reproducible release checks

## Public deployment

Created and linked klaze/tomato-live. Ran migrations 001–004 in a fresh Supabase schema with 12 tables and PostGIS. Production URL https://tomato-live-nine-theta.vercel.app passed the route checker (10/10). The first deployment recorded probe receipts at 2.062 and 31.357 s with incremental SSE. The public demo rejected unpaid acceptance (409), forged webhook (401), replay (409) and late acceptance (409). A second rider accepted, picked up and delivered. Support used the database fallback as requested.

First deployment ran in Mumbai with Supabase in eu-west-1. First offer row was created 2.960 s after READY and the next was seen by the simulator after 38.3 s. Moved the Vercel configuration to dub1 for proximity and set sslmode=require on the production URL. Enabled Supabase Cron and pg_net and configured Vault. Five-second Cron job runs succeeded. A separate authenticated callback through pg_net returned HTTP 200. No hosted crash was induced.

Production Dublin verification passed. Public root redirected to /docs (200), health returned up and the checker passed 10/10. First offer in one demo took 0.825 s by SQL timestamps. Client saw reoffer at 32.0 s, expired acceptance 409 and replacement acceptance 200. SSE reached DELIVERED. Twenty concurrent creates returned HTTP 200 with one unique order ID. Another customer could neither read nor track it (404). Last-Event-ID replay after cancellation produced order then snapshot. Full-duration SSE renewal and 200/300-order production benchmarks remain unverified. Live model deferred by the developer.

Suggested commit — Deploy in the Supabase region and record production payment, queue and tracking checks

## Production benchmark

Used the public Dublin deployment and an initially idle Supabase evaluation schema. The simulator now supports a distinct pickup center per run, reuses the client TLS context and reports submission, READY confirmation and drain times. The application code and Vercel settings were unchanged for these tests. The read-only benchmark audit checks the full history for intersecting intervals before reporting the selected area. Aggregate evidence is in evidence/production-load.json.

The 300-order run used 100 moving riders and two slots each. All orders were submitted in 119.60 s. Final READY confirmation arrived at 120.44 s and delivery finished at 136.95 s. All 15,449 responses were HTTP 200. SQL recorded 300 paid and delivered, 0 overlaps, 0 repeated acceptances, 0 expired offers and 0 overdue jobs. First-offer latency p50/p95 was 123/276 ms in SQL and 1,224/1,798 ms by client polling. Four first offers took over a second, including one at 5.216 s.

At twice the order and rider counts, 600 orders with 200 moving riders were submitted in 119.80 s. All 600 reached READY by 120.58 s and completed by 137.09 s. All 31,004 HTTP responses were 200. SQL p50/p95/p99/max first-offer times were 111/154/259/839 ms. Client poll p50/p95 was 712/1,701 ms. SQL confirmed zero overlaps, multiple acceptances, expiries and overdue jobs. Peak simultaneous reservations reached 85 of 400 available slots. The baseline ran first, so warm instances may have helped this run.

The separate G2 run submitted 200 orders with 100 riders in 79.60 s. All 200 reached READY by 80.39 s and finished by 97.65 s. All 10,974 responses returned 200. SQL p50/p95 was 114/171 ms with zero duplicate acceptances, overlaps, expiries or overdue jobs. The 300-order baseline outlier had one initial job processed at 1.837 s and a retry processed at 5.207 s after READY. The database records do not identify why the first attempt did not reserve a slot.

Suggested commit — Record production dispatch benchmarks and audit reservations by simulator pickup area

## December 28, 2026 · Production cleanup and connection management

Removed PROBE_TOKEN from the linked Vercel production settings and verified its absence. Production also rejects probe requests with a matching token in the regression test. Local diagnostics remain available. Deployed the tested workspace to the stable production alias via the CLI. Public main still needs the changes before a future Git deployment. Both probe endpoints returned 404. Supabase Cron was active with a successful recovery check. Three older orders were retrying and four reservations were accepted before deployment, with no fresh riders. Preserved those records.

The previous 1,500-order stress attempt hit the 200-client limit. Reduced each event loop's pool from eight connections to two and idle setting from 30 to 10 seconds. Limit waiters to 64 and return the common 503 envelope on overflow. A PostGIS regression test held both connections, verified the 65th waiter received 503 and confirmed normal service resumed after release. Total connections still depend on the number of active runtimes. Fivefold production capacity remains unverified.

Suggested commit — Bound database concurrency and disable the production probe

## December 28, 2026 · Surge-aware dispatch and verification

At five unmatched READY orders per restaurant, only orders within available capacity by age may claim a slot. Serialize matching per restaurant, recompute the backlog after locking, and retain the nearest eligible rider search. A busy pickup can now queue short competing transactions. Tests cover one versus five slots, ten jobs competing for two slots in reverse order, retry delays and the existing race cases.

All 23 tests passed on disposable PostGIS. A fresh embedded-queue run with 300 orders, 100 riders and two slots per rider confirmed READY in 119.65 seconds and delivered 300 in 134.90 seconds. All 18,175 requests returned 200. SQL found zero order or slot overlaps. Server READY-to-offer p50/p95 were 20.43/31.58 ms. Polling p50/p95 were 674/996 ms.

Production checked 10/10 routes. A demo rejected an unpaid transition, forgery, replay and late acceptance. The client observed a replacement 34.2 seconds after the READY request. The rider accepted, picked up and delivered. SSE showed ETA 14, 8 and 0 seconds. Support used the database fallback. The earlier full-length renewal test reconnected after 240.6 seconds and replayed a missed cancellation.

Ran three isolated five-order production scenarios. The oldest order received the sole offer in each. The first two had already assigned the oldest by the time the fifth dispatch ran. In the third, the fifth order retried after five seconds while the rider was online and the slot still free. The oldest order then claimed it. Cancelled all 15 test orders via their own restaurants. Reviewed secret scan matches in ignored .env files and the historic README variable list.

Suggested commit — Prioritize older READY orders when nearby rider capacity is scarce

## December 28, 2026 · M7 GPT-6 Luna integration

Configured the Chat Completions request for Luna with reasoning disabled, required single-tool selection and a four-second deadline. The model cannot supply an order ID or override facts. An invalid tool, timeout or unavailable provider triggers the same authorized database reads through local question matching. Delay evidence remains available to administrators.

All 35 tests passed against disposable PostGIS and the embedded queue SDK. SDK response fixtures exercised successful calls, malicious prose and invalid arguments. The first timeout test targeted the wrong HTTP transport and got HTTP 401 with a randomly generated test credential. Fixed the transport interception and restricted the test URL to loopback. Verified the serialized request, timeout fallback, ownership check before provider access, payment, offer expiry, stale GPS and unknown causes. The local demo passed 10/10 routes, reoffered at 30.3 seconds and completed with a database fallback answer. The new optional `--demo --require-model` checks both questions and fails if fallback occurs. The hosted result is recorded below.

Suggested commit — Route customer support through GPT-6 Luna with verified order facts and delay evidence

## December 28, 2026 · First hosted Luna check

Set the production model to gpt-6-luna. The initial hosted check denied a different customer with HTTP 404. OpenAI returned HTTP 429 on the owner's delay question. The fallback read PLACED and PAYMENT_PENDING. Cancelled the test order using the customer API. A successful model call remains unverified. Added server-side logging of recognized provider limit codes to distinguish throttling from billing issues without logging provider response bodies. All 36 tests passed, including the simulated HTTP 429 diagnostic and redaction test.

Suggested commit — Integrate GPT-6 Luna support with authorized order tools and verified fallback
