# Analyzer image with the opt-in semantic claim comparison.
#
# Same runtime as api.Dockerfile plus ONNX Runtime, tokenizers and the bundled models. The models
# are exported from pinned Hugging Face revisions in the first stage, so torch and transformers
# stay out of the final image. The analyzer has no network access at run time.
#
# The build fails when an export does not match PyTorch (export_onnx.py exits 1) and when any
# shipped model file differs from the bundle that was evaluated (model-bundle.json, checked by
# verify_bundle.py). Another verifier needs its own evaluated manifest.
#
#   docker build --platform linux/amd64 -f deploy/google-cloud/live/analyzer-semantic.Dockerfile .
FROM ghcr.io/astral-sh/uv:0.10.6 AS uv

FROM python:3.13-slim AS models
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /export
COPY apps/api/evaluation/semantic_pipeline/requirements-export.txt ./
# CPU torch from its own index, then the rest from PyPI (one index per step keeps uv from
# looking for transformers on the PyTorch index).
RUN uv pip install --system --no-cache --index-url https://download.pytorch.org/whl/cpu \
        "torch==2.15.0+cpu" \
    && uv pip install --system --no-cache -r requirements-export.txt
COPY apps/api/evaluation/semantic_pipeline/export_onnx.py ./
ARG VERIFIER=verifier-deberta-base-fever
# The large verifier (not the default) needs about 10 GiB while exporting.
RUN python export_onnx.py /models encoder-e5-small reranker-minilm-l6 "$VERIFIER" \
    && find /models -path '*/encoder-*/model.onnx' -delete \
    && find /models -path '*/reranker-*/model.onnx' -delete \
    && find /models -name 'model.*.onnx' ! -name 'model.int8.onnx' -delete

FROM python:3.13-slim AS build
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /src
COPY apps/api/pyproject.toml apps/api/uv.lock ./
RUN uv export --locked --no-dev --no-editable --no-emit-project --extra semantic > /tmp/requirements.txt \
    && pip install --no-cache-dir --require-hashes --prefix=/install -r /tmp/requirements.txt

FROM python:3.13-slim
COPY --from=build /install /usr/local
COPY --from=models /models /srv/models
WORKDIR /srv
COPY apps/api/src /srv/apps/api/src
COPY apps/api/evaluation/public_web_cloud.py apps/api/evaluation/public_web_live.py \
    apps/api/evaluation/public_web_demo.py apps/api/evaluation/pilot_dns.py /srv/
ARG VERIFIER=verifier-deberta-base-fever
COPY apps/api/evaluation/semantic_pipeline/verify_bundle.py /tmp/
COPY apps/api/evaluation/semantic_pipeline/model-bundle.json /srv/models/
# Hash every shipped file once at build. SEMANTIC_VERIFY_DIGESTS=1 makes the analyzer hash every
# file again at each request too, the weights included, so the fingerprint in the bundle is
# checked and not only recorded.
RUN PYTHONPATH=/srv/apps/api/src PYTHONDONTWRITEBYTECODE=1 python /tmp/verify_bundle.py /srv/models --verifier "$VERIFIER" \
        --expect /srv/models/model-bundle.json \
    && rm /tmp/verify_bundle.py
ENV PYTHONPATH=/srv/apps/api/src PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 \
    CLAIM_COMPARISON_PROFILE=semantic SEMANTIC_MODEL_DIR=/srv/models \
    SEMANTIC_VERIFIER=$VERIFIER SEMANTIC_VERIFIER_PRECISION=fp32 \
    SEMANTIC_RETRIEVAL_PRECISION=int8 SEMANTIC_THREADS=4 SEMANTIC_VERIFY_DIGESTS=1 \
    HF_HUB_OFFLINE=1
USER 65532:65532
ENTRYPOINT ["python", "/srv/public_web_live.py"]
