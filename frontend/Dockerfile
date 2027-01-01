ARG BASE_REGISTRY=
FROM ${BASE_REGISTRY}node:22-alpine AS build
WORKDIR /src
COPY package*.json ./
RUN npm ci --no-fund --no-audit
COPY src src
COPY index.html tsconfig.json vite.config.ts ./
RUN npm run build
FROM ${BASE_REGISTRY}caddy:2-alpine
COPY --from=build /src/dist /srv
