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
| `HOSTED_WORKLOAD_AUDIENCE` | Same audience as the private API |
| `HOSTED_FIREBASE_PROJECT_ID`, `HOSTED_FIREBASE_AUTH_DOMAIN`, `HOSTED_FIREBASE_WEB_API_KEY` | Public web app configuration for the reviewed Firebase project |

Authorize the exact staging web origin's domain in Firebase and enable Google sign-in there.
The workspace keeps Firebase session state in memory. Reports and invitations go through the
same-origin handler. The handler supplies the Cloud Run metadata token, refuses cross-origin
writes and forwards only the workspace routes. The VM still checks both credentials and every
principal's grants and receipt ownership. See the identity runbook in #75 for network and
enrollment setup.

The public catalog currently has no approved request set with a workspace link. To contribute
to a private request, the named recipient enters the investigation and request references that
the manager shares privately with the code. The code stays out of the URL.
