# Submission walkthrough

These are planning files and test clients. Copy the files you want into the new project after the brief unlocks. Review any existing files before merging. The server currently implements the deployment probe only. The competition endpoints still need to be built.

## First commit

- [ ] Confirm the public GitHub repository was created after the brief unlocked.
- [ ] Include the ignore rules before creating any local credentials. Keep only empty values or safe defaults in `.env.example`.
- [ ] Copy the exact required AI tool names from the full organizer contract if specified. No identifiers appear in the supplied excerpt. Track the required endpoint spelling in the OpenAPI document.
- [ ] Log AI help from the start. Update the log with actual use and verification.

## Before judging

- [ ] Use a fresh test environment. Set the evaluation flag and the required webhook secret in the host settings. Keep real credentials separate.
- [ ] Verify the public URL and /docs in a private window without a session on the host. Confirm the Swagger assets load and new actors can be created.
- [ ] Run the route checker from the README. Other stacks can pass `--schema /path/to/schema.json`. Test actual request bodies, auth and responses separately.
- [ ] Run the demo and load scripts in isolated test environments. Review the simulator assumptions first. Confirm movement, updated ETA, rejection of late acceptance and correct support answers in actual data.
- [ ] Verify the README from a clean clone. Include setup, environment variable names, fresh test logins, evidence for each feature, unfinished items and the AI usage log.
- [ ] Match ARCHITECTURE.md to the running implementation. Render the diagram on GitHub and check the data model and trade-offs.
- [ ] Check the working tree and all accessible Git history for secrets. Review scan results manually. If anything leaked, rotate it and remove it from the repository and its history before submission.
- [ ] Confirm the production URL, subscriber delivery and tracking reconnect work. Remove PROBE_TOKEN, redeploy and verify the probe is disabled. Remove template instructions and replace all placeholders.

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
