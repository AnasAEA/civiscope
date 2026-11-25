FROM python:3.13-slim-bookworm@sha256:1284ed9f6807edb3fb05db99bce501971395b964ea445bc6d19d4eb5712ffeb6
RUN python -m pip install --no-cache-dir uv==0.10.6
WORKDIR /srv/civiscope/apps/api
COPY pyproject.toml uv.lock alembic.ini ./
COPY src ./src
COPY migrations ./migrations
RUN uv sync --locked --no-dev --extra hosted
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 10001:10001
ENTRYPOINT ["/srv/civiscope/apps/api/.venv/bin/python"]
CMD ["-m", "uvicorn", "civiscope_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8443", "--ssl-certfile", "/tls/current/cert.pem", "--ssl-keyfile", "/tls/current/key.pem", "--no-access-log"]
