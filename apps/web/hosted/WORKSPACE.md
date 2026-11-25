# Hosted workspace

The public reader still loads from the reviewed publication catalog. The workspace uses the
private API from #75 and #76. Its routes and navigation are off in the default reader image.

Set these values at runtime on a separate, approved staging revision:

| Variable | Value |
| --- | --- |
| `HOSTED_WORKSPACE_ENABLED` | `true` opens the workspace and its read routes |
| `HOSTED_WORKSPACE_WRITES_ENABLED` | Keep unset until the independent security approval covers writes |
| `HOSTED_WEB_ORIGIN` | Exact HTTPS origin where participants sign in |
| `HOSTED_PRIVATE_API_ORIGIN` | Exact HTTPS origin of the VM's private listener |
| `NODE_EXTRA_CA_CERTS` | Path to the mounted trust bundle for the private listener |
| `HOSTED_PUBLIC_REQUESTS_ENABLED` | Keep unset until independent acceptance of the resolver with the real portal 0010 and public reference 0011 migrations and the approved catalog |
| `CIVISCOPE_FICTIONAL_SHOWCASE_FILE` | Optional separate mount for the reviewed fictional showcase during local acceptance |
| `HOSTED_WORKLOAD_AUDIENCE` | Same audience as the private API |
| `HOSTED_FIREBASE_PROJECT_ID`, `HOSTED_FIREBASE_AUTH_DOMAIN`, `HOSTED_FIREBASE_WEB_API_KEY` | Public web app configuration for the reviewed Firebase project |

Authorize the exact staging web origin's domain in Firebase and enable Google sign-in there.
The workspace keeps Firebase session state in memory. Reports and invitations go through the
same-origin handler. The handler supplies the Cloud Run metadata token, refuses cross-origin
writes and forwards only the workspace routes. The VM still checks both credentials and every
principal's grants and receipt ownership. See the identity runbook in #75 for network and
enrollment setup.

The workspace checks the API's `access_mode` as well as its web write flag. In read-only staging, set
`HOSTED_ACCESS_MODE=read_only` on the API with an empty source profile list and the read-only
database role. Keep the web write flag unset. The TLS connection requires the reviewed trust bundle.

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
