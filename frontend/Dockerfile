# Frontend image: build the SvelteKit SPA with Node + pnpm, serve it with Caddy.
# Build context: the repository root (see docker-compose.yml and the root .dockerignore).

FROM node:24-alpine AS build
WORKDIR /app
# pnpm version comes from the `packageManager` field in package.json.
RUN corepack enable
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN pnpm build

FROM caddy:2-alpine
COPY frontend/Caddyfile /etc/caddy/Caddyfile
COPY frontend/caddy-entrypoint.sh /usr/local/bin/caddy-entrypoint.sh
# (a Windows checkout may have CRLF line endings)
RUN sed -i 's/\r$//' /usr/local/bin/caddy-entrypoint.sh \
    && chmod 755 /usr/local/bin/caddy-entrypoint.sh
COPY --from=build /app/build /srv
EXPOSE 80
ENTRYPOINT ["/usr/local/bin/caddy-entrypoint.sh"]
