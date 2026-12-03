FROM node:22-bookworm-slim AS build
WORKDIR /srv
RUN corepack enable
COPY apps/web/package.json apps/web/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY apps/web/app ./app
COPY apps/web/components ./components
COPY apps/web/hooks ./hooks
COPY apps/web/lib ./lib
COPY apps/web/public ./public
COPY apps/web/next.config.ts apps/web/tsconfig.json apps/web/proxy.ts ./
COPY deploy/google-cloud/live/home.tsx /tmp/live-home.tsx
RUN find app -mindepth 1 -maxdepth 1 \
    ! -name live ! -name live-demo ! -name api ! -name layout.tsx \
    ! -name globals.css ! -name tokens.css ! -name brand-logo.tsx ! -name fonts ! -name fonts.ts -exec rm -rf {} + \
    && find app/api -mindepth 1 -maxdepth 1 ! -name live -exec rm -rf {} + \
    && cp /tmp/live-home.tsx app/page.tsx
ENV NEXT_TELEMETRY_DISABLED=1 NEXT_PUBLIC_DEMO_RUNNER_ORIGIN=/api/live
RUN pnpm build && node -e 'const p=require("./.next/server/app-paths-manifest.json"); for(const k of Object.keys(p)) if(!/^\/(?:_not-found\/page|_global-error\/page|page|live\/page|live-demo\/\[\[\.\.\.parts\]\]\/page|api\/live\/\[\.\.\.path\]\/route)$/.test(k)) throw Error(k)'

FROM node:22-bookworm-slim
WORKDIR /srv
COPY --from=build /srv/.next/standalone ./
COPY --from=build /srv/.next/static ./.next/static
COPY --from=build /srv/public ./public
ENV NODE_ENV=production HOSTNAME=0.0.0.0 PORT=8080 NEXT_PUBLIC_DEMO_RUNNER_ORIGIN=/api/live
USER 65532:65532
CMD ["node", "server.js"]
