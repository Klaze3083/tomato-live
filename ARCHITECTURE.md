# Tomato Live architecture

Proposed design for a solo build. Update this document to match the deployed application.

## Request flow

```mermaid
flowchart TD
    A[Clients] --> B[FastAPI on Vercel]
    P[Signed payment webhook] --> B
    B --> C[Orders and payments]
    B --> D[Locations and support]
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
| orders | id, unique (customer_id, idempotency_key) | Request fingerprint, original response, restaurant, drop-off, total in minor units, payment flag, status and transition times |
| payment_events | provider_event_id unique | Deduplicate signed events and record payment effects atomically |
| rider_locations | rider_id unique, GiST on position | Latest geography point and server receipt time |
| rider_slots | primary key (rider_id, slot_no) | One row per unit of configured capacity |
| offers | id, order_id, foreign key (rider_id, slot_no) | Reservation, offer state, creation, acceptance and expiry times |
| outbox | id, index on pending records | Kind, order, offer, due time, attempts, published_at and processed_at for recovery |
| order_events | id, order_id, created_at | Audit state changes, offer outcomes and the source of an ops classification |

## Order lifecycle

PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED. Payment success is a separate flag. The restaurant may accept only its own paid order. Rider acceptance leaves the order READY. Only the assigned rider may pick up or deliver. Proposed cancellation policy allows the customer to cancel PLACED orders and the restaurant or admin to cancel before pickup. Document any organizer-specific overrides. Cancellation and delivery close the active offer and release its slot in the same transaction.

## Dispatch invariants

Provision exactly as many rider slots as the configured capacity. Require non-null order, rider, slot and offer state columns. Use the composite foreign key above. Two partial unique indexes provide the final guard against concurrent writes.

```sql
CREATE UNIQUE INDEX one_live_offer_per_order ON offers (order_id)
    WHERE state IN ('PENDING', 'ACCEPTED');
CREATE UNIQUE INDEX one_live_offer_per_slot ON offers (rider_id, slot_no)
    WHERE state IN ('PENDING', 'ACCEPTED');
```

1. Lock the delivered outbox record by ID. Skip processed records. Lock the order next. For a match job, recheck READY and the absence of an existing live offer. For an expiry job, verify the specific offer ID and deadline.
2. Upsert location pings with database receipt time. Use a geography point with longitude first. Search around the restaurant with `ST_DWithin`, rank by proximity, and exclude riders silent for 60 seconds, full riders and previously tried riders in this round.
3. Lock and recheck the chosen slot. Commit a PENDING offer and a matching expiry job together. Retry conflicts in a fresh transaction. When no rider qualifies, schedule a bounded retry. Avoid holding a transaction open for the 30-second window.
4. Acceptance and expiry both lock the order and then the offer. Validate identity and use `expires_at > clock_timestamp()` in the guarded acceptance update after locking. Late acceptance fails even if cleanup is behind. Expiry closes only its own pending offer and queues the next attempt.
5. Make stale jobs harmless. Record acceptance, expiry, cancellation and delivery timestamps. Test different orders competing for the same slot as well as many workers targeting one order.

## Tracking, payments and support

Authenticate before opening the stream. Read persisted status events and current location using indexed queries about once per second for active orders. Send a snapshot on connect and replay missing statuses by event ID on reconnect. Use short queries and release connections between updates. End the stream around 240 seconds and reconnect to stay within the configured 300-second limit. Heartbeats keep the channel active. Before pickup estimate both route legs. After pickup use the remaining customer leg. Show a stale location explicitly. Avoid claiming a precise arrival time without sufficient data.

Verify the webhook timestamp, HMAC-SHA256 signature over the exact raw bytes and event type before processing. Compare digests with a timing-safe library function. Validate the order and amount. Save the unique event ID and payment effect together. Keep the evaluation secret and JWT key separate.

Bind the authenticated customer and order to read-only server tools. Let the model request the order snapshot and delay evidence. Render factual fields from tool output and return unknown when evidence is insufficient. Confirm exact tool identifiers against the organizer contract. Preserve a fallback when the model is unavailable.

## Trade-offs

| Decision | Benefit | Limitation and mitigation |
|---|---|---|
| Vercel Queues plus outbox | Independent invocations and retries | Publication can fail after commit. Recover unpublished rows and test duplicate delivery |
| PostGIS latest position | Indexed proximity queries, one current row per rider | Frequent updates cause index churn. Benchmark before splitting location storage |
| 30-second reservation | A pending offer cannot oversell the rider | Slow responders hold slots. Expire promptly and try the next rider |
| SSE | Simple HTTP subscription for one-way tracking | Streams can reconnect. Publish snapshots and keep a heartbeat |
| Short event queries | No permanent connection per stream | Reads rise with open streams. Measure pool usage, batch queries or add managed fan-out when needed |
| Geometric ETA | Works without a routing provider | Report it as an estimate. Calibrate speed and distance assumptions |

## Evidence to add after deployment

Record commit, host, timing window, order and rider counts, capacities, first-offer latency, failed requests, deliveries and any overlapping assignments from the database audit. With 100 riders of capacity two, at most 200 slots can be held simultaneously. Complete deliveries to release capacity during the 300-order scenario.
