# Tomato Live architecture

Production runs in Dublin with Supabase in eu-west-1. See PROGRESS.md for hosted checks. The FastAPI app and the two queue entry points share database code. Each event loop opens a lazy pool with up to two connections, a ten-second idle setting and at most 64 waiting requests. Acquisition times out after six seconds. A full wait queue or timeout produces HTTP 503 for API requests. Each active runtime has its own limit, so total connections still scale with the number of runtimes. Transactions disable prepared statements and use SET LOCAL search_path for the Supabase transaction pooler.

## Request flow

```mermaid
flowchart TD
    A[Clients] --> B[FastAPI on Vercel]
    P[Signed payment webhook] --> B
    B --> C[Orders and payments]
    B --> D[Locations and support]
    D -->|Authorized support question| L[GPT-6 Luna]
    L -->|One tool name| D
    C --> F[(Supabase Postgres and PostGIS)]
    D --> F
    C -->|After commit| Q[Vercel Queues]
    Q --> G[Python subscriber on Vercel]
    G -->|Reservations and expiry jobs| F
    G -->|Delayed expiry| Q
    F -->|Unsent outbox rows| R[Protected recovery publisher]
    R --> Q
    F -->|Short reads| H[SSE gateway on Vercel]
    H --> A
```

The API and subscriber share a repository. The API commits READY and a durable outbox record together, then publishes the job ID. The HTTP request performs no selection or assignment. A queue subscriber processes the job in a short transaction. At-least-once delivery means processing must be idempotent. If the worker crashes before commit the transaction rolls back and the message can retry. Keep the original deployment available while it still has outstanding messages.

The worker commits the offer and its expiry outbox row together. Publish the delayed job after commit. Mark the row published only after successful publication. A Supabase Cron check every five seconds calls a protected Vercel publisher through pg_net only if unsent rows linger. Use a scoped recovery credential and a fixed destination. Retry the same job ID as the message idempotency key. The recovery publisher never assigns riders.

## Data model

| Table | Key or constraint | Purpose |
|---|---|---|
| actors | id, role | JWT subject and customer, restaurant, rider or admin identity |
| restaurants | actor_id, pickup geography | Pickup point for distance searches |
| orders | id, unique (customer_id, idempotency_key) | Validated JSON body, restaurant, drop-off, total in minor units, payment flag, status, creation and READY times. The original PLACED response is reconstructed from immutable id and total |
| payment_events | provider_event_id unique | Deduplicate signed events and record payment effects atomically |
| rider_locations | rider_id unique, GiST on position | Latest geography point and server receipt time |
| rider_slots | primary key (rider_id, slot_no) | One row per unit of configured capacity |
| offers | id, order_id, foreign key (rider_id, slot_no) | Reservation, offer state, creation, acceptance and expiry times |
| outbox | id, index on pending records | Order, optional offer (expiry job), due time, published_at and processed_at |
| order_events | id, order_id, created_at | Audit state changes, offer outcomes and the source of an ops classification |
| support_limits | customer_id | Atomic per-minute count before provider access |
| delay_reports | identity, order_id | Historical ops code and JSON observations bound to an order event version |

## Order lifecycle

PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED. Payment success is a separate flag. The restaurant may accept only its own paid order. Rider acceptance leaves the order READY. Only the assigned rider may pick up or deliver. Cancellation allows the customer to cancel PLACED orders and the restaurant or admin to cancel before pickup. Paid cancellations set a generated refund flag. Cancellation and delivery close the active offer and release its slot in the same transaction.

## Dispatch invariants

Provision exactly as many rider slots as the configured capacity. Require non-null order, rider, slot and offer state columns. Use the composite foreign key above. Two partial unique indexes provide the final guard against concurrent writes.

```sql
CREATE UNIQUE INDEX one_live_offer_per_order ON offers (order_id)
    WHERE state IN ('PENDING', 'ACCEPTED');
CREATE UNIQUE INDEX one_live_offer_per_slot ON offers (rider_id, slot_no)
    WHERE state IN ('PENDING', 'ACCEPTED');
```

1. Lock the delivered outbox record by ID. Skip processed records. Lock the order next. For a match job, recheck READY and the absence of an existing live offer. For an expiry job, verify the specific offer ID and deadline.
2. Upsert location pings with database receipt time. Use a geography point with longitude first. Search around the restaurant with `ST_DWithin`, rank by proximity, and exclude riders silent for 60 seconds, full riders and already tried riders while any fresh candidate remains. Once all eligible candidates have been tried, rotate by least recent attempt.
3. Lock and recheck the chosen slot. Commit a PENDING offer and a matching expiry job together. A conflicting insert has no effect. Persist another match attempt when no slot can be claimed. When no rider qualifies, schedule a bounded retry. Avoid holding a transaction open for the 30-second window.
4. Acceptance and expiry both lock the order and then the offer. Validate identity and use `expires_at > clock_timestamp()` in the guarded acceptance update after locking. Late acceptance fails even if cleanup is behind. Expiry closes only its own pending offer and queues the next attempt.
5. Make stale jobs harmless. Record acceptance, expiry, cancellation and delivery timestamps. Test different orders competing for the same slot as well as many workers targeting one order.

## Tracking, payments and support

Authenticate before opening the stream. Read persisted status events and current location using indexed queries about once per second for active orders. Send a snapshot on connect and replay missing statuses by event ID on reconnect. Use short queries and release connections between updates. End the stream at about 240 seconds and reconnect to stay within the configured 300-second limit. Heartbeats keep the channel active. Before pickup estimate both route legs. After pickup use the remaining customer leg. Show a stale location explicitly. The ETA uses 1.25 times geography distance at 20 km/h, plus 120 seconds before pickup. Missing or stale GPS gives a null estimate. Delivery gives zero.

Verify the webhook timestamp, HMAC-SHA256 signature over the exact raw bytes and event type before processing. Compare digests with a timing-safe library function. Validate the order and amount. Save the unique event ID and payment effect together. Keep the evaluation secret and JWT key separate.

Bind the authenticated customer and order to read-only server tools. Let the model request the order snapshot and delay evidence. Render factual fields from tool output and return unknown when evidence is insufficient. After the ownership and quota transaction commits, the server sends the question and fixed tool definitions to GPT-6 Luna. Chat Completions requires `reasoning_effort="none"` for Luna function calling. The server accepts one completed call to get_order_status or get_delay_reason with an empty argument object. It ignores model prose and binds the original authorized identity and order. The provider deadline is four seconds, with zero retries and no database connection held while waiting. The service executes the authorized read and stores delay evidence separately. On missing credentials, invalid selection or provider failure it selects by question text. The quota is ten questions per customer per calendar minute.

## Recovery, demand and batching

After commit, publish the UUID with the same idempotency key. Recovery selects up to 50 unsent records older than five seconds. The callback contains no matching code. Supabase Cron and Vault are configured separately with sql/recovery.sql. Queue delivery handles retries after successful publication. If a development queue is discarded or a published message ages out, the unsent sweep cannot redeliver it. Monitor overdue unprocessed records.

Workers lock the restaurant row with `FOR NO KEY UPDATE` after locking their own order. This serializes short matching decisions at a pickup while letting other restaurants proceed. Count READY orders without live offers at that restaurant, ordered by ready_at and then ID. At five or more waiting orders, an order can claim a slot only if the number of eligible free slots exceeds the number of older waiting orders. For example, the fifth order can proceed immediately with five slots but yields with four. Each admitted order still picks the nearest eligible rider. Other restaurants can compete for the same rider, so slot locks and unique indexes enforce capacity across pickups.

Failed attempts normally retry after three seconds. During a surge, the oldest three retry after one second and the rest after five. Priority is recalculated on every attempt. The policy trades some throughput at a busy restaurant for priority by waiting time. A rider may briefly wait for an older job to run.

For two accepted READY orders at the same restaurant, PostGIS compares the nearer drop followed by the farther one against the direct distance to the farther drop. The customers must be within 500 m of each other and extra distance must be at most 20%. The optional pickup action locks both orders in UUID order, checks eligibility again and writes two status events in one commit. Separate delivery transitions release the slots independently. ETA remains a direct estimate without additional stop time.

## Trade-offs

| Decision | Benefit | Limitation and mitigation |
|---|---|---|
| Vercel Queues plus outbox | Independent invocations and retries | Publication can fail after commit. Recover unpublished rows and test duplicate delivery |
| PostGIS latest position | Indexed proximity queries, one current row per rider | Frequent updates cause index churn. Benchmark before splitting location storage |
| 30-second reservation | A pending offer cannot oversell the rider | Slow responders hold slots. Expire promptly and try the next rider |
| SSE | Simple HTTP subscription for one-way tracking | Streams can reconnect. Publish snapshots and keep a heartbeat |
| Short event queries | No permanent connection per stream | Reads rise with open streams. Measure pool usage, batch queries or add managed fan-out when needed |
| Geometric ETA | Works without a routing provider | Report it as an estimate. Calibrate speed and distance assumptions |

## Verification

The [production reports](evidence/production-load.json) include server and client timings for three load runs before surge admission and pool tuning. See [PROGRESS.md](PROGRESS.md) for release checks. With 100 riders of capacity two, at most 200 slots can be held simultaneously. The simulator completes deliveries during the run to release capacity.
