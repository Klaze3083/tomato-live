# Tomato Live | Hackathon requirements

Summary of the organizer brief supplied by the developer. The target is one city with 50,000 daily orders. When food is ready, match the nearest eligible rider within seconds. The API is tested. A frontend is optional. Deploy on Vercel. A single project with clear modules is fine.

## Required HTTP contract

- POST /api/orders requires Idempotency-Key. Order JSON includes id, status and total.
- POST /api/orders/:id/status
- POST /api/riders/:id/location
- POST /api/riders/:id/offers/:offerId/accept
- GET /api/orders/:id
- GET /api/orders/:id/track as SSE. The original brief also allows a documented WebSocket channel. This project chooses SSE.
- POST /api/eval/actors enabled by an environment flag on the evaluation deployment. Example input and shape of a single-actor response follow. Honor requested counts and capacities.
- GET /api/riders/:id/offers returns {"offers":[{"offer_id":"...","order_id":"..."}]} for that rider.
- POST /api/payments/webhook receives {"id":"...","type":"payment.succeeded","data":{"order_id":"...","amount":100}}. Header X-Signature has the form t=<unix seconds>,v1=<hex HMAC-SHA256(secret, timestamp + "." + raw body)>. Set PAYMENT_WEBHOOK_SECRET privately to the organizer-provided test value. Keep it out of Git and separate from JWT_SECRET.
- POST /api/support/ask answers “where is my order?” and “why is it late?” through authorized tool calls. Classify delays for ops.
- Serve interactive OpenAPI docs at /docs.

Example actor request

    {"riders":1,"restaurants":1,"customers":1,"near":{"lat":30.964,"lng":76.473},"rider_capacity":2}

Example actor response

    {"riders":[{"id":"...","token":"...","capacity":2}],"restaurants":[{"id":"...","token":"..."}],"customers":[{"id":"...","token":"..."}]}

Keep required endpoints, JSON keys and tool names exact. The supplied excerpt does not specify exact AI function identifiers, cancellation details or every request schema. Check for additional organizer instructions. Document defaults and clearly distinguish them from required fields. Never treat simulator-specific assumptions as official requirements.

## Scoring and verification

| Area | Points | Acceptance criteria |
|---|---:|---|
| M1 | 10 | JWT roles for customer, restaurant, rider and admin, validation, consistent errors, docs |
| M2 | 15 | Idempotent creation and legal PLACED → ACCEPTED → READY → PICKED_UP → DELIVERED transitions with cancellation rules |
| M3 | 10 | Efficient geospatial writes every 5 seconds, nearest lookup and offline at 60 seconds |
| M4 | 20 | Queue-driven async worker outside HTTP matching. Nearest available rider in radius. Accept within 30 seconds or move to next rider. No duplicate assignments or overcapacity |
| M5 | 15 | Customer receives live order status, movement and updating ETA |
| M6 | 10 | Verify signed events, reject forgeries and replays, gate acceptance on payment |
| M7 | 10 | Real order data through tools, no invented status, operational delay reasons |
| Engineering | 10 | Integration tests, working public deployment and reproducible documentation |

G1 covers integration tests for dispatch races. G2 covers a simulator creating 200 orders with 100 moving riders. The evaluation uses 300 orders and 100 riders in 2 minutes. Capacity two means at most 200 simultaneous slots. Simulate completions and check event history for overlapping assignments. The bonus ceiling is 30 points for live features such as batching two compatible deliveries, surge-aware assignment and rate limiting. The per-feature split was not specified.

## Submission

- Public GitHub repository created after the brief unlocked. No secrets in the repo or history.
- Stable live URL works in a private window. Check /docs and each test hook.
- README.md includes setup, .env.example reference, test logins, feature status and honest AI usage log.
- ARCHITECTURE.md includes a diagram, data model and trade-offs.
- Rehearse how double assignments are prevented, what happens on late acceptance and how location writes scale.
