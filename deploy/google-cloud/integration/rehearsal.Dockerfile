FROM python:3.13-slim-bookworm@sha256:1284ed9f6807edb3fb05db99bce501971395b964ea445bc6d19d4eb5712ffeb6
RUN python -m pip install --no-cache-dir uv==0.10.6
WORKDIR /srv/civiscope/apps/api
COPY apps/api /srv/civiscope/apps/api
COPY data/synthetic /srv/civiscope/data/synthetic
COPY synthetic-smoke.py /srv/civiscope/synthetic-smoke.py
RUN uv sync --locked --no-dev
USER 10001:10001
ENV PYTHONUNBUFFERED=1
CMD ["/srv/civiscope/apps/api/.venv/bin/python", "/srv/civiscope/synthetic-smoke.py"]
