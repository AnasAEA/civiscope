# Hosted workspace

The public reader still loads from the reviewed publication catalog. The workspace uses the
private API from #75 and #76. Its routes and navigation are off in the default reader image.

Set these values at runtime on a separate, approved staging revision:

| Variable | Value |
| --- | --- |
| `HOSTED_WORKSPACE_ENABLED` | `true` opens the workspace and its read routes |
| `HOSTED_WORKSPACE_WRITES_ENABLED` | Keep unset until approved. The frontend also requires the synthetic origin policy before it will accept writes |
| `HOSTED_WEB_ORIGIN` | Exact HTTPS origin where participants sign in |
| `HOSTED_PRIVATE_API_ORIGIN` | Exact HTTPS origin of the VM's private listener |
| `NODE_EXTRA_CA_CERTS` | Path to the private listener's CA bundle when supplied at runtime. The pinned reader embeds its reviewed trust bundle |
| `HOSTED_PUBLIC_REQUESTS_ENABLED` | Keep unset until independent acceptance of the resolver with the real public reference migration (0010) and the approved catalog |
| `CIVISCOPE_FICTIONAL_SHOWCASE_FILE` | Optional separate mount for the reviewed fictional showcase during local acceptance |
| `HOSTED_WORKLOAD_AUDIENCE` | Same audience as the private API |
| `HOSTED_FIREBASE_PROJECT_ID`, `HOSTED_FIREBASE_AUTH_DOMAIN`, `HOSTED_FIREBASE_WEB_API_KEY` | Public web app configuration for the reviewed Firebase project |

Authorize the exact staging web origin's domain in Firebase and enable Google sign-in there.
The invited workspace keeps Firebase session state in memory (`inMemoryPersistence`). Citizen mode
doesn't: it uses session persistence, or local persistence when "Keep me signed in on this device"
is ticked ([citizen platform](../../../docs/architecture/citizen-platform.md#sessions-and-recent-sign-in)).
Reports and invitations go through the
same-origin handler. The handler supplies the Cloud Run metadata token, refuses cross-origin
writes and forwards only the workspace routes. The VM still checks both credentials and every
principal's grants and receipt ownership. See the
[hosted identity runbook](../../../deploy/google-cloud/hosted-auth/README.md) for network and
enrollment setup.

The workspace checks the API's `access_mode` as well as its web write flag. In read-only staging, set
`HOSTED_ACCESS_MODE=read_only` on the API with an empty source profile list and the read-only
database role. Keep the web write flag unset. The TLS connection requires the reviewed trust bundle.

## Isolated synthetic origin

The synthetic service has its own reader origin, private API listener and audience, and database.
Its ingress must preserve the original `Host`. Requests for an alternate host or an incomplete
policy receive a 404 on pages and workspace API routes. The mutation handler also requires an
exact `Origin` match. Health checks and static assets do not authorize workspace access.

| Variable | Value |
| --- | --- |
| `HOSTED_SYNTHETIC_ORIGIN` | Exact HTTPS synthetic origin, equal to `HOSTED_WEB_ORIGIN` |
| `HOSTED_READ_ONLY_ORIGIN` | Exact HTTPS read-only staging origin, distinct from the synthetic service |
| `HOSTED_SYNTHETIC_AUTH_ORIGINS` | JSON object with exact HTTPS origins in the `script` and `connect` arrays and the verified `frame` origin matching `HOSTED_FIREBASE_AUTH_DOMAIN` |

Set all three only on the dedicated synthetic service. There are no default external sources.
Use the origin-only trace of the approved Google sign-in and token-refresh flow to fill the
policy. Record the opener separately from the Firebase helper and the popup. Requests made by
those other documents do not belong in the opener’s allowlists. The trace must omit URLs with
query strings, cookies, tokens and account data.

The reader enforces the policy with a new script nonce per response and
`Cross-Origin-Opener-Policy: same-origin-allow-popups`. Build the synthetic reader with
`--build-arg HOSTED_READER_BUILD_PROFILE=synthetic`. That build renders each document at request
time so Next can apply the matching nonce. The default reader still prerenders static pages.
A default build refuses synthetic runtime settings rather than serving static HTML with a
nonce from a different request. Before enabling writes, verify the popup
and return, fresh sign-in after revocation, owned receipts, sign-out, and rejection of an
alternate host or cross-origin write. Keep P2 unset throughout this rehearsal. The offline
source profile and isolated infrastructure have their own review.
[Next.js nonce guide](https://nextjs.org/docs/app/guides/content-security-policy)

The contextual contribution page reads approved public evidence from the catalog. Its public
reference is resolved through the private API after sign-in. The submission still needs the
named recipient's invitation code in the invitation header. Keep the public-reference feature
disabled until the resolver and approved reference data have passed acceptance.

The receipt incorporation view uses the owner projection from
[`77fc5a3`](https://github.com/AnasAEA/civiscope/pull/83#issuecomment-7160105828).
An owner without investigation read access sees a single pending state for the shared update.
Only authorized readers get update detail, private version information and request titles.
Automatic checks stop after three minutes. Owners can refresh the receipt at any time.

The live publication file uses the GOV.UK catalog validator. The optional fictional file has
its own contract and source allowlist. The hosted reader labels its evidence as fictional and
offers no contribution action from it.
