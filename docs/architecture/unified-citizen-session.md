# Unified Citizen Identity & Session Architecture

## Architecture

One canonical website (`civiscope-citizen-web` / `https://civiscope.cloud.run`) proxies to both isolated backends on the same origin without merging PostgreSQL and Firestore or granting the collector any access to private citizen data:

- `/api/workspace/[...path]` → Gate D Private Citizen API (`HOSTED_PRIVATE_API_ORIGIN`, PostgreSQL). Unchanged.
- `/api/investigations/[...path]` → Isolated Live Gateway (`LIVE_GATEWAY_ORIGIN`, Firestore + GCS + isolated Cloud Run collector job in `civiscope-live-2026-anas`).

## Single Google Sign-In, Refresh, Expiration & Logout

1. **Sign-in (`POST /api/investigations/session`):**
   - After Google sign-in via existing Firebase Auth (`citizenAuth`), the client sends `Authorization: Bearer <firebase-id-token>` (or JSON `{"id_token": "..."}`) with same-origin `Origin: <HOSTED_WEB_ORIGIN>`.
   - Server verifies RS256 signature against Google's public Firebase JWKS (with single forced-refresh retry on unknown `kid` for key rotation), validates `iss`, `aud === HOSTED_FIREBASE_PROJECT_ID`, `exp`, `iat`, `auth_time`, `email_verified === true`, and `firebase.sign_in_provider === "google.com"` when `HOSTED_PASSWORD_AUTH_ENABLED !== "true"`.
   - Server derives the deterministic 32-hex actor `sha256("firebase:" + sub)[:32]` (preserving all existing Firestore jobs, ownership, and contribution history) and sets `__Host-civiscope-live` (`HttpOnly; Secure; SameSite=Strict; Path=/`) capped to `min(LIVE_STOP_EPOCH, token.exp, now + 3600)`.
2. **Seamless token refresh & zero second sign-in:**
   - On `onIdTokenChanged`, E calls `POST /api/investigations/session` with the refreshed Firebase ID token, OR sends `Authorization: Bearer <firebase-id-token>` directly on `/api/investigations/v1/demo/...` calls (the proxy verifies the Bearer token and refreshes `__Host-civiscope-live` automatically).
   - If an explicit `Bearer` token fails verification, the proxy returns `401 live_sign_in_required` and never falls back to a stale cookie.
3. **Session check (`GET /api/investigations/session`):**
   - Returns `200 {"authenticated": true, "actor", "expires", "source"}` or `200 {"authenticated": false}`.
4. **Coherent single logout (`DELETE /api/investigations/session` + Firebase `signOut`):**
   - E's Sign Out handler calls `DELETE /api/investigations/session` (clears `__Host-civiscope-live` with `Max-Age=0`) and Firebase `signOut(auth)` (ends `/api/workspace` Bearer auth and browser session).
5. **Anonymous public reads & open contributions:**
   - `GET /api/investigations/v1/demo/public/investigations[?open_only=true]` and `GET /api/investigations/v1/demo/jobs/{id}(/result|/versions(/...))?` work anonymously; private jobs return `404 unknown_job`.
   - Authenticated citizens can start jobs (`POST /api/investigations/v1/demo/jobs`), contribute to `public_open` jobs without owner grants (`POST /api/investigations/v1/demo/jobs/{id}/contribute`), manage owner visibility/access, and read personal history (`GET /api/investigations/v1/demo/me/investigations` & `/me/contributions`).

## B1 Deployment Requirements (Zero Firebase Authorized Domain Changes)

No new Cloud Run service, no DB migration, and no Firebase Authorized Domain change (runs on the already-authorized `civiscope-citizen-web` origin). On `civiscope-citizen-web`, B1 adds:
1. Env vars: `LIVE_GATEWAY_ORIGIN`, `LIVE_PROXY_KEY` (Secret Manager), `LIVE_SESSION_KEY` (Secret Manager), `LIVE_STOP_EPOCH`.
2. Single IAM grant: `civiscope-citizen-web` service account → `roles/run.invoker` on `civiscope-live-gateway` only (no Firestore, GCS, or collector permissions on `civiscope-citizen-web`; no Gate D permissions on `civiscope-live-*`).
