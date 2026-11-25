ARG READER_IMAGE=scratch
FROM ${READER_IMAGE}

ARG READER_IMAGE
ARG CATALOG_SHA256
ARG CA_SHA256
LABEL org.opencontainers.image.base.name="${READER_IMAGE}" \
      org.civiscope.catalog.sha256="${CATALOG_SHA256}" \
      org.civiscope.private-api-ca.sha256="${CA_SHA256}"

USER root
RUN install -d -m 0755 /opt/civiscope/pinned /usr/local/share/civiscope
COPY --chown=0:0 --chmod=0444 catalog.json private-api-ca.pem /opt/civiscope/pinned/
COPY --chown=0:0 --chmod=0444 reader-pins.sha256 /usr/local/share/civiscope/reader-pins.sha256
COPY --chown=0:0 --chmod=0555 start-pinned-reader.sh /usr/local/bin/civiscope-pinned-reader
USER node
RUN test -x /usr/local/bin/docker-entrypoint.sh \
    && sha256sum --check /usr/local/share/civiscope/reader-pins.sha256

ENTRYPOINT ["/usr/local/bin/civiscope-pinned-reader"]
CMD ["node", "hosted/server.js"]
