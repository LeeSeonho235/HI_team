# 웹 이미지 (화면 + 앞단 프록시). 저장소 루트에서: docker compose build   (설명: docs/Install.md)
# 화면을 빌드해 Caddy 로 내보내고, /api 는 app 컨테이너로 넘긴다. 화면 설정(로그인 주소 등)은 실행 중에 /api/config 로 받으므로
# 설치하는 곳마다 다시 빌드할 필요가 없다.

ARG NODE_IMAGE=node:22-bookworm-slim
ARG CADDY_IMAGE=caddy:2-alpine

FROM ${NODE_IMAGE} AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
# 화면 배치 편집 화면은 렌더러의 장면(renderer/src)과 글꼴을 함께 묶는다 (vite.config.js)
COPY index.html vite.config.js ./
COPY public public
COPY src src
COPY renderer/package.json renderer/
COPY renderer/src renderer/src
COPY renderer/public/fonts renderer/public/fonts
RUN npx vite build --outDir /out

FROM ${CADDY_IMAGE}
COPY deploy/docker/Caddyfile /etc/caddy/Caddyfile
COPY --from=build /out /srv
