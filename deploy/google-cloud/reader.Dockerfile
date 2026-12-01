FROM node:22-bookworm-slim AS build
ENV NEXT_TELEMETRY_DISABLED=1 COREPACK_ENABLE_DOWNLOAD_PROMPT=0
WORKDIR /src/apps/web
RUN corepack enable
COPY apps/web/package.json apps/web/pnpm-lock.yaml ./
RUN corepack pnpm install --frozen-lockfile
COPY apps/web/ ./
ARG HOSTED_READER_BUILD_PROFILE=reader
RUN HOSTED_READER_BUILD_PROFILE="$HOSTED_READER_BUILD_PROFILE" corepack pnpm build:hosted \
    && node hosted/tests/assert-isolated-build.mjs hosted/.next \
    && cp -R hosted/.next/static hosted/.next/standalone/hosted/.next/static \
    && cp -R hosted/public hosted/.next/standalone/hosted/public

FROM node:22-bookworm-slim
WORKDIR /srv
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 HOSTNAME=0.0.0.0 PORT=8080
COPY --from=build --chown=node:node /src/apps/web/hosted/.next/standalone/ ./
# The Inter, Google Sans Flex and Newsreader WOFF2 files ship in hosted/.next/static/media, and
# the OFL says its notice has to go with every copy of them.
COPY --from=build /src/apps/web/app/fonts/OFL.txt /srv/licenses/fonts-OFL.txt
USER node
EXPOSE 8080
CMD ["node", "hosted/server.js"]
