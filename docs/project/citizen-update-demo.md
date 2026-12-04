# Citizen investigation update demo

The demo uses the fictional **Boue bleue toxique** collection. A local operator creates the first report with the existing attributed bootstrap. The browser uses the same API and worker as the report and receipt flow.

## Set up a fresh local run

Run these commands from the repository root. Use Node 22 or later with Corepack, Python via `uv`, Docker and OpenSSL. The ports below are for this disposable stack.

```sh
(cd apps/api && uv sync --locked)
(cd apps/web && corepack pnpm install --frozen-lockfile && corepack pnpm build)

export DEMO_DIR="$(mktemp -d)"
chmod 700 "$DEMO_DIR"
umask 077
owner_password="$(openssl rand -hex 16)"
runtime_password="$(openssl rand -hex 16)"

docker run --rm -d --name civiscope-citizen-db \
  -p 127.0.0.1:55439:5432 -e POSTGRES_USER=demo_owner \
  -e "POSTGRES_PASSWORD=$owner_password" -e POSTGRES_DB=citizen_demo \
  postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b

until docker exec civiscope-citizen-db pg_isready -h 127.0.0.1 -U demo_owner -d citizen_demo; do sleep 1; done

cat > "$DEMO_DIR/backend.env" <<EOF_ENV
export DATABASE_URL=postgresql://demo_owner:$owner_password@127.0.0.1:55439/citizen_demo
export CHECKPOINT_ENABLED=true
export CHECKPOINT_ENVIRONMENT=development
export DEVELOPMENT_IDENTITY_ENABLED=true
export RECEIPT_SIGNING_KEY=$(openssl rand -hex 32)
export RETRIEVAL_MODE=bm25
export LIVE_PILOT_ENABLED=false
EOF_ENV

cat > "$DEMO_DIR/runtime.env" <<EOF_ENV
export DATABASE_URL=postgresql://citizen_runtime:$runtime_password@127.0.0.1:55439/citizen_demo
EOF_ENV

cat > "$DEMO_DIR/web.env" <<EOF_ENV
export NEXT_TELEMETRY_DISABLED=1
export API_BASE_URL=http://127.0.0.1:18039
export CIVISCOPE_DEMO_ORIGIN=http://127.0.0.1:13039
export CIVISCOPE_DEMO_BUNDLE=$DEMO_DIR/bundle.json
export CIVISCOPE_DEMO_MANAGER_CODE=$(openssl rand -hex 32)
export CIVISCOPE_DEMO_REVIEWER_CODE=$(openssl rand -hex 32)
EOF_ENV

. "$DEMO_DIR/backend.env"
(cd apps/api && uv run --locked alembic upgrade head && \
  uv run --locked python -m civiscope_api.review.bootstrap "$DEMO_DIR/bundle.json")

docker exec -i civiscope-citizen-db psql -X -v ON_ERROR_STOP=1 \
  -U demo_owner -d citizen_demo -v "runtime_password=$runtime_password" <<'SQL'
CREATE ROLE citizen_runtime LOGIN PASSWORD :'runtime_password';
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO citizen_runtime;
-- The API and worker read the environment and platform markers when they connect.
GRANT SELECT ON database_environment, platform_mode TO citizen_runtime;
GRANT SELECT, INSERT ON reports, receipts, contributions, artifact_versions, run_artifacts,
    machine_versions, corrections, invitation_capabilities TO citizen_runtime;
GRANT SELECT, INSERT, UPDATE ON investigations, investigation_jobs TO citizen_runtime;
GRANT UPDATE (revoked_at) ON invitation_capabilities TO citizen_runtime;
GRANT SELECT, UPDATE (id) ON principals, principal_permissions TO citizen_runtime;
SQL
```

Keep `DEMO_DIR` outside the checkout and set it to the same path in each terminal. Use the two local operator codes from `web.env` in the browser. Keep `bundle.json` private. It contains the actual API credentials.

## Walk through the demo

Start the API and web app in two terminals.

```sh
. "$DEMO_DIR/backend.env"
. "$DEMO_DIR/runtime.env"
(cd apps/api && uv run --locked uvicorn civiscope_api.main:create_app \
  --factory --host 127.0.0.1 --port 18039 --no-proxy-headers --no-access-log)
```

```sh
. "$DEMO_DIR/web.env"
(cd apps/web && corepack pnpm start --port 13039)
```

Run worker steps from a third terminal. For a live demo, running the worker without `--once` processes jobs as they arrive. With `--once`, the jury can see processing before each publication.

```sh
. "$DEMO_DIR/backend.env"
. "$DEMO_DIR/runtime.env"
cd apps/api
uv run --locked python -m civiscope_api.worker --once
```

1. Open `http://127.0.0.1:13039/demo` with the manager code. Run the worker twice for initial collection and assembly. V1 has six stored sources.
2. Issue an invitation and pass its code privately to the second citizen. In a separate browser profile or private window, open `http://127.0.0.1:13039/demo/contribute`, paste the invitation, and submit the prefilled fictional URL. The citizen gets a private receipt.
3. In the manager view, choose **Check for updates**. V1 stays current during processing. Run the worker twice. Open **Compare V1 ↔ V2** and follow the added source link to its stored text and provenance.
4. Sign out and open the investigation with the reviewer code. Expand **Reject a machine suggestion in V2**. Select the suggestion involving *Ecological Disaster: Toxic Blue Mud Dumped into River* and enter a reason about the evidence. For example, “The excerpts cover the same topic but do not support this connection on their own.” Record the rejection.
5. The correction first shows **Awaiting publication** with V2 still current. Run the worker once, then open **Compare V2 ↔ V3**. The suggestion is removed and all seven sources carry forward. Open the V2 and V1 dossiers from history and follow a supporting excerpt to the stored text.

Stop the three local processes when finished. Stop the disposable database with `docker stop civiscope-citizen-db` and remove the private demo directory when its screenshots and logs are no longer needed.

## Browser acceptance

Use the same setup with a freshly bootstrapped database and free API and web ports. The test starts its own production web server and API, and runs real worker steps between browser assertions. It restarts the API with development identity disabled to check the 503 state.

```sh
. "$DEMO_DIR/backend.env"
. "$DEMO_DIR/runtime.env"
. "$DEMO_DIR/web.env"
export CIVISCOPE_DEMO_SCREENSHOTS="$DEMO_DIR/screens"
(cd apps/web && corepack pnpm exec playwright install chromium && corepack pnpm test:citizen-demo)
```

For a machine with Google Chrome installed, `CIVISCOPE_BROWSER_CHANNEL=chrome` uses it instead. The test writes screenshots and separate API and web logs under the configured output directory.

## Boundaries and remaining contracts

- The demo is opt-in and requires direct numeric loopback origins. Run both listeners on loopback without a reverse proxy, tunnel or port forwarding. Each browser operator code establishes a short-lived, HttpOnly session for one provisioned role. The web server uses the corresponding scoped API principal for each action and checks the request origin for writes. This setup assumes trusted operators on the local machine.
- Invitations expire after 20 minutes. A holder can submit again until expiry, using the bound demo contributor’s attribution. The invitation is delivered once through the manager’s browser and passed privately. If that response is lost, issue a fresh invitation and let the earlier one expire. Keep a contribution or review form open when retrying an uncertain write so it can reuse its submission key.
- Version reads expose stored source URLs, timestamps, extraction and collection provenance, and immutable version differences. The API has no scoped read of the frozen contribution-to-artifact supplier manifest. The UI can explain invitation-bound attribution and link source evidence. A per-source list of contributors would need a privacy-filtered, version-bound manifest endpoint under the investigation read grant.
- `update_pending` reports unapplied inputs. The API has no aggregate job status that distinguishes queued, running or terminally failed reassembly, and no operator retry endpoint. The browser stops automatic checks after 45 seconds and offers a manual refresh. An applied input can leave the publication unchanged when its content is identical.
- A correction is an attributed review decision. The demo uses fixture identities and one investigation. Shared invitations establish capability possession. Future hosted identity, verified participant independence and any endorsement workflow would need separate support.
