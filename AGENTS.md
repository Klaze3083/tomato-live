# Tomato Live project instructions

Read BRIEF.md first, then PLAN.md, ARCHITECTURE.md, README.md and SUBMISSION.md. Inspect the actual code and Git working tree before making changes. Treat the organizer's supplied contract as authoritative over these planning notes. Preserve the user's edits.

## Working agreement

- This is a solo backend hackathon with less than 24 hours to build. Use Python, FastAPI, Supabase PostgreSQL with PostGIS, Vercel Queues and SSE. Keep the code simple enough for the developer to explain live. Prioritize the ten endpoints, M1–M7, public deployment and test evidence. Save the frontend and bonuses for spare time.
- The initial starter includes a protected infrastructure probe, configuration, documentation templates and simulator clients. It does not implement the business endpoints. Update this assessment from the working tree and tests as implementation advances.
- Inspect installed tools before using them. The target workflow uses Python 3.12, uv, Node.js 24+ for the Vercel CLI, and Git. Use vercel dev to exercise real local queue integration. Verify current SDK behavior against official docs if needed. Run dependency locking and commit the lockfile with the project when authorized.
- Deliver small working milestones. Run relevant tests, fix failures, and continue through the next milestone without waiting between routine edits. If deployment or account access is blocked, keep implementing and testing the independent parts. Never describe mocks as live tests.
- Start by verifying the deployment probe when possible. Implement auth and the actor hook, then one paid order, READY queue publication, matching, acceptance, pickup and delivery. Next cover expiry and races, SSE and ETA, support, load testing, documentation and release. Maintain a short progress log of completed checks, failures, assumptions and pending external steps in PROGRESS.md.
- Do not print credentials, commit .env files, copy session tokens into logs, or hardcode the organizer's signing secret. Use server-side environment variables. Keep test data isolated from real users. Obtain explicit authorization before creating a public repo, publishing externally, spending funds or making destructive changes.
- The user needs to explain the implementation to judges. After each milestone summarize the important decision, what can go wrong and how the tests cover it. Keep the README feature table and AI usage log accurate.

## Correctness requirements

- Check actor ownership as well as JWT roles, including order tracking and support. Never issue admin credentials through the eval hook. Verify the signature on the untouched webhook bytes. Separate restaurant acceptance from rider acceptance.
- Write READY and durable publication intent in one database transaction. Use a queue subscriber to match riders. Handle duplicate delivery, stale timers and recovery after a crash. Never use only process memory for authoritative state.
- Enforce one live reservation per order and per real rider slot with database constraints. Test with independent PostgreSQL transactions. Check the database clock after acquiring locks for acceptance. Treat 30 seconds as expired and a last ping 60 seconds old as offline.
- Give subscribers an authorized snapshot and ordered status changes. Test connection renewal on Vercel and avoid a dedicated database connection for each stream. Keep facts server-owned in AI answers, including unknown delay reasons.
- Run tools/check_contract.py on the deployed API, then test actual bodies, authorization, concurrency, replay and SSE separately. Use tools/tomato_sim.py on isolated evaluation data. Check its sample input builders against confirmed schemas. Record measured results and distinguish client polling latency from server-side time to first offer.
