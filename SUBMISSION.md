# Submission walkthrough

[Public API](https://tomato-live-nine-theta.vercel.app) · [Swagger](https://tomato-live-nine-theta.vercel.app/docs) · [GitHub](https://github.com/Klaze3083/tomato-live) · [Verification log](PROGRESS.md)

## Verified

- [x] Production runs on Vercel and Supabase. Authenticated recovery runs through Supabase Cron and pg_net. Development machines can be offline.
- [x] Open public Swagger without a session, load its assets and create evaluation actors. The route checker found all ten endpoints.
- [x] Validate payment signatures, replay rejection, actor ownership, idempotency, expiry, delivery and live tracking with isolated evaluation actors. A 240.6-second stream reconnect recovered a missed cancellation through Last-Event-ID in the December 27 audit.
- [x] Verify the 200-, 300- and 600-order production runs against database history. The new pool and dispatch rules also passed a 300-order local run. See README.md for timings and scope.
- [x] Remove PROBE_TOKEN from production, redeploy and verify both probe endpoints return 404. Retain local diagnostics.
- [x] Verify the earlier public checkout from a clean clone. Review the secret scans. The local findings belong to ignored environment files. The history match is a list of variable names in an earlier README.
- [x] Document setup, generated test logins, feature status, architecture, decisions, AI use and known limits.

## Before judging

- [ ] Confirm the public repo creation time of 27 December 2026 at 21:43:21 IST follows the official brief unlock.
- [x] Verify GPT-6 Luna request settings, strict tool selection, timeout fallback, order ownership and delay evidence locally.
- [x] Configure GPT-6 Luna in Vercel production. The initial call returned HTTP 429. The endpoint answered through the database fallback.
- [ ] Verify both questions return `source=model` with the [support demo](README.md#ai-support) and `--require-model` once provider access succeeds.
- [ ] Confirm the linked build succeeds, the diagram renders on GitHub and a clean clone passes the tests.
- [ ] Confirm the judging area has fresh actors and no conflicting work. Older orders can continue retrying after the simulator disconnects. Review those with their owner before any cleanup.

## Walkthrough

1. Create fresh actors. Submit a paid order and show the READY outbox insert and the queue subscriber.
2. Show the two partial unique indexes in sql/003_orders.sql and physical capacity slots. Explain the surge rule using five waiting orders and one rider slot.
3. Let an offer expire. Show the late HTTP 409 and the replacement rider accepting. Explain the database clock check after lock acquisition.
4. Move the rider, compare SSE and support with order data, and deliver. Explain the indexed location upsert and 60-second freshness rule.
5. Show the original production load report and the local regression run. Explain how polling contributes to the time the client observes.

## Suggested secret checks

Run these from the repository root with Git and a current Gitleaks installation. A full clone is required to inspect the entire available history.

```sh
git status --short
git check-ignore -v .env
git ls-files .env.example README.md ARCHITECTURE.md
gitleaks dir --redact .
gitleaks git --redact --log-opts="--all" .
```

A clean automated scan cannot prove that every credential is absent. Review configuration files and the AI log as well.
