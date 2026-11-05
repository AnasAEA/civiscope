# Draft architecture

**Provisional.** This describes the development stack in the repository today, which exists so that
the team can start working. It is not the application's architecture. That will follow the MVP
definition, and nothing here is agreed until the team has reviewed it. See
[ADR 0001](../decisions/0001-provisional-development-stack.md).

## Today

```text
Browser ──> Next.js server ──> FastAPI ──> PostgreSQL
            127.0.0.1:3000     127.0.0.1:8000   127.0.0.1:55432 (Docker)
```

- The browser only talks to the Next.js server. The API is called from server code, so there is no
  CORS configuration and no API address in client code.
- The database has no schema. Schema design waits for the evidence and review-state requirements.
- The API and web app run directly on the host for fast reload. Only Postgres runs in Docker.

## Health model

| Endpoint | Question it answers | Fails when |
|---|---|---|
| `GET /health` | Is the API process running? | The process is down |
| `GET /ready` | Can it reach what it depends on? | PostgreSQL is unreachable (`503`) |

A passing `/health` doesn't mean the application works. Add each new required dependency to `/ready`.

## Configuration

Settings are validated at startup.

- The API uses `pydantic-settings`. A missing or malformed `DATABASE_URL` stops startup with an error
  that doesn't echo the value.
- The web app validates `API_BASE_URL` in `apps/web/lib/env.ts` and shows the problem on the page.

## Deliberately not included

Kubernetes, microservices, graph databases, Kafka, Redis, agent frameworks, paid AI services,
heavyweight ML dependencies and authentication. Add one when a specific agreed requirement needs it,
and record the decision in an ADR.

## Questions the MVP will need to answer

- Can PostgreSQL alone model evidence, review history and a propagation graph at demo scale?
- Where do LLM or embedding calls run, given no guaranteed credits or GPUs?
- What is the simplest identity and role model that still supports anti-abuse controls and audit?
- What must work offline for the demo?
