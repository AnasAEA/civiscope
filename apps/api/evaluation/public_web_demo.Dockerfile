FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends iptables util-linux \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /demo/requirements.txt
RUN pip install --no-cache-dir --require-hashes -r /demo/requirements.txt
COPY src /demo/apps/api/src
COPY public_web_demo.py pilot_dns.py public_web_demo_egress.sh /demo/
ENV PYTHONPATH=/demo/apps/api/src PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
WORKDIR /demo
ENTRYPOINT ["/bin/sh", "/demo/public_web_demo_egress.sh"]
