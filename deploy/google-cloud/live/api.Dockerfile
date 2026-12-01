FROM ghcr.io/astral-sh/uv:0.10.6 AS uv

FROM python:3.13-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /src
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv export --locked --no-dev --no-editable --no-emit-project > /tmp/requirements.txt \
    && pip install --no-cache-dir --require-hashes --prefix=/install -r /tmp/requirements.txt

FROM python:3.13-slim
COPY --from=build /install /usr/local
WORKDIR /srv
COPY apps/api/src /srv/apps/api/src
COPY apps/api/evaluation/public_web_cloud.py apps/api/evaluation/public_web_live.py \
    apps/api/evaluation/public_web_demo.py apps/api/evaluation/pilot_dns.py /srv/
ENV PYTHONPATH=/srv/apps/api/src PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
USER 65532:65532
ENTRYPOINT ["python", "/srv/public_web_live.py"]
