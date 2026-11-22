# Citizen update browser acceptance

We ran the production web build in Chromium (Google Chrome 158) against a disposable PostgreSQL 17.11 database. FastAPI and the worker used the restricted runtime database role. The test advanced the real worker one job at a time so we could check the browser before and after publication.

| Step | What we saw |
| --- | --- |
| [V1](01-v1.png) | The attributed bootstrap queued the fictional report. V1 appeared after collection and assembly and contained six stored sources. |
| [Contribution](02-contribution.png) | The invitation manager issued a code for the second citizen. A separate mobile browser context submitted the English-language page and received a queued private receipt. |
| [Processing](03-processing.png) | The investigation displayed the pending update with V1 still current. Automatic checks stopped after 45 seconds. |
| [V1 ↔ V2](04-v1-v2.png) | V2 added the contributed page and one topical-similarity suggestion. Five existing suggestion scores changed. The added page opened in the stored evidence reader. |
| [V3 and correction](05-v3.png) | The reviewer entered a reason. V2 stayed visible while the correction awaited publication. After the worker ran, the correction showed as applied in V3 with its reason and timestamp. |
| [V2 ↔ V3](06-v2-v3.png) | The rejected suggestion disappeared and all seven source pages carried forward. V1 and V2 were still readable, including the original highlighted evidence. |

The browser test also checked keyboard form controls, the mobile form and comparison layout, operator sign-out, an invitation's read boundary, separate handling of 401, 403, 404, 409, 422 and 503, and a new report through the original receipt and highlighted evidence reader. The tested browser responses, storage and API/web logs contained no manager or reviewer API bearer values. Both demo entry routes returned 404 with the demo unset.

| Check | Result |
| --- | --- |
| `corepack pnpm test:citizen-demo` | Passed with real HTTP requests, worker steps and persisted state |
| `make lint` | Passed Ruff, formatting, ESLint, TypeScript and repository safety |
| `corepack pnpm test` | 15 passed |
| `corepack pnpm build` | Passed |
| `uv run --locked pytest -q` | 543 passed on disposable PostgreSQL 14.19 |
| `scripts/checkpoint-smoke.py` | Passed against the continuous worker. Town A collected four pages, the training family collected six, and every tested supporting span resolved through the private evidence endpoint. |

[Run the demo and read the remaining API limits](../../../project/citizen-update-demo.md).
