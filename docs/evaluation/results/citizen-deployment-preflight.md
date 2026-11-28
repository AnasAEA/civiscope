# Citizen deployment preflight

28 November 2026. This is the local evidence for the [restricted deployment runbook](../../architecture/citizen-deployment.md). The checks exercise the packaged web and API, PostgreSQL roles, migration, worker, and a populated logical restore. They use a local Docker Unix socket. The web, API, worker and PostgreSQL containers run without external networking. The image build downloads public base layers and locked dependencies.

## Source and images

| Input | Tested identifier |
| --- | --- |
| Combined application source | `99b98858612bef94dde0d23dae0cbd22eb57a77c`, tree `5f8edb5bc6c65914250c26dff47abb7e458e23eb` |
| Integrated backend | `f772358698788ea0650146c651ecc23855cf23a8`, tree `6e92d044fa52aaac0a9eedba8adc14e7216c0b01`. No change under `apps/api`, `deploy` or `.github` between the two commits. |
| Web build base | `node:22-bookworm-slim@sha256:be979e5523c76fa4d5ca4ebd3099078f220aa47ec39c48ad5b5df9314debd6eb`, amd64 manifest `sha256:d20a7b8b4184bf74fe77499b5460a3d69e582bc733d50287e40c3fe791764851` |
| API build base | `python:3.13-slim-bookworm@sha256:1284ed9f6807edb3fb05db99bce501971395b964ea445bc6d19d4eb5712ffeb6` |
| PostgreSQL | `postgres:17.11-alpine@sha256:266d3c257594e195b309ae9d1805e54c788f1d7b375f56bf6c367aac6c917e7b`, amd64 manifest `sha256:e4cb93687b062cd25a0e8f672d85a7708235009d70d31f8a7698d9370092a9c4` |
| Web output | Local tag `civiscope-citizen-web:preflight-99b9885-3H8FYSwf7Q`, amd64 manifest `sha256:8be3db736a152ed27e0ad9c2f8a9a8611c8edf2e35e6e194611a9a741d2f3da7`, local index `sha256:13e9731993e003d2623818cc1bc17b34eccff35e6fa7be7f7edfdbb307b4717c` |
| API and worker output | Local tag `civiscope-citizen-api:preflight-99b9885-3H8FYSwf7Q`, amd64 manifest `sha256:70b06b69562ff99a2b23298f0b548da28b00a2752b06c988470214270d616809`, local index `sha256:e68d69d75ae9c93f358d655ff689f37ea4b1157e1349b9ed789134b3fbad5ed9` |

[CI run 46082301939](https://github.com/AnasAEA/civiscope/actions/runs/46082301939) was green on the recorded combined source. F's [browser report](https://github.com/AnasAEA/civiscope/pull/100#issuecomment-7230472865) covers the real API with the Firebase Auth Emulator and disposable PostgreSQL.

The web and API manifests identify the locally run images. BuildKit attestation metadata can change an image index on rerun. Take the tested platform manifest from `docker image inspect --platform linux/amd64` and the index from the build output. Use the registry's recorded digests only after an authorized build.

## Repeat the local checks

From the root of this draft PR checkout, with Docker and Python 3 available:

```bash
git fetch --no-tags origin refs/pull/100/head feat/citizen-platform
source_sha=99b98858612bef94dde0d23dae0cbd22eb57a77c
backend_sha=f772358698788ea0650146c651ecc23855cf23a8
git rev-parse "$source_sha^{tree}" "$backend_sha^{tree}"
git merge-base --is-ancestor "$backend_sha" "$source_sha"
git diff --exit-code "$backend_sha" "$source_sha" -- apps/api deploy .github
bash deploy/google-cloud/citizen/local-preflight.sh "$source_sha"
```

The script archives exact tracked build inputs, pins both Node base lines, builds `linux/amd64` images, and runs the VM generator for a fake project ID. It creates a socket-only disposable PostgreSQL container and separate migration, operator, API, worker and read logins. It runs `alembic upgrade head` on a fresh database and `0010_public_request_refs` → `0011_citizen_platform` → `0010_public_request_refs` → head on a second empty database. The populated open database must refuse downgrade.

The script uses a local identity substitution in the API test process to create two citizens, one case and a second contribution. The worker uses the installed CLI, its own SQL login and the packaged corpus. It reassembles the case and publishes the version. The script then takes a logical archive with `pg_dump -Fc --no-owner --no-acl`, restores with `pg_restore --exit-on-error --no-owner --no-acl --role=citizen_migrate`, reapplies the matching grants as peer admin and exercises read-only mode on the restore. The dump and disposable data are removed on exit. Docker keeps the locally built images for inspection.

## Results

| Check | Result on `99b9885` |
| --- | --- |
| Migration | Fresh → `0011` passed. `0010` → `0011`, empty downgrade and re-upgrade passed. The populated, open `0011` database refused destructive downgrade with the guard's error. |
| API and worker | Private socket worked with distinct SQL logins. The corpus loaded five seeds. Two citizens created and joined one case, idempotent replay preserved receipts, and the other citizen's receipt returned `404`. Two contribution jobs and one reassembly reached terminal states with no failed jobs. A partial fixture result published a version with six artifacts. |
| Restore | The independent empty database restored revision `0011`, markers `hosted/open`, two receipts, six artifacts and one published case. The read login lacked registration-function execute, the API login retained it, and the recovered read-only application passed readiness and denied admin reads and writes. |
| Web image | Canonical Host and account headers passed, CSP nonces differed per request, alternate Host returned `404`, missing Firebase bearer returned `401` and registration returned `404` with writes off. `/healthz` returned `200`, the catalog-specific `/readyz` returned `503` and `/demo` returned `404`. |
| Generated VM configuration | Generated for the exact source using a disposable project ID. Bash syntax, ShellCheck and backup lifecycle JSON parse checks passed. |

The archive test restores into a second database on disposable PostgreSQL. The live acceptance drill uses a separate recovery target and confirms Cloud Storage generation, operator access and measured recovery time.

## Revalidate after F's final checkpoint

The follow-up `86aa79da17ef6fbfb9a240a8882dcbac1b8252f5` (tree `dc4bfb35118cc059937a9b6ca066073a2a29209e`) changes browser tests, the local integration harness and prototype documentation. It leaves `apps/api`, `deploy` and `.github` unchanged from the tested source. The web Dockerfile copies the web tree, so the new head still needs a fresh image record after acceptance. [Follow-up CI][next-ci]

1. Record the accepted #100 SHA, its CI run and the integration merge SHA after approval. Verify the accepted source and deployed paths. If the merge tree differs from the accepted head, inspect the delta and run the checks on the exact combined deployment source.
2. Re-run `local-preflight.sh` with that full source SHA. Record the tree and local image IDs printed by Docker. Compare the tracked build inputs, pinned bases, runtime grants and `0011` migration. Preserve this run as evidence for `99b9885`.
3. Attach Abdel's disposable database verification and H's independent integration verdict to the final source record. Give E the updated source and image identifiers and any build or rollout differences for independent infrastructure review.
4. Registry digests come from the separately approved build. Record those in the deployment approval record. Real OAuth, email delivery, Firebase provider revocation, Civiscope RC-1, COS boot, Google Cloud routing and backup recovery remain part of [hosted acceptance](../../architecture/citizen-deployment.md#hosted-acceptance-and-gono-go).

[next-ci]: https://github.com/AnasAEA/civiscope/actions/runs/46124054090
