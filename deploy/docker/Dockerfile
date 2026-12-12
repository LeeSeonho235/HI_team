# 앱 이미지 (웹 API + 영상 만들기). 저장소 루트에서: docker compose build   (설명: docs/Install.md)
#
# 인터넷은 이미지를 "만들 때만" 필요하다. 만든 이미지는 인터넷 없이 켜지고 렌더된다:
# 렌더용 브라우저(Chrome Headless Shell), 렌더러 패키지, 한글 글꼴, LibreOffice, poppler 를 미리 넣어 둔다.
# FFmpeg 는 따로 설치하지 않는다: 렌더러에 들어 있는 것(npx remotion ffmpeg)을 쓴다 (pipeline/lecture.py).
# 키(.env)는 이미지에 넣지 않는다 (.dockerignore). 실행할 때 docker compose 가 환경변수로 넘긴다.

ARG NODE_IMAGE=node:22-bookworm-slim
ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ${NODE_IMAGE} AS node

FROM ${PYTHON_IMAGE}
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 DEBIAN_FRONTEND=noninteractive

# 1) 시스템 프로그램
#    poppler-utils: PDF 쪽 그림(pdftoppm)과 쪽 수(pdfinfo) / libreoffice-impress: 표·도형 슬라이드 원본 그림 / 한글 글꼴(슬라이드 그림용)
#    나머지는 Chrome Headless Shell 이 쓰는 라이브러리 (Remotion 문서의 Docker 목록)
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates poppler-utils libreoffice-impress fontconfig fonts-noto-cjk fonts-nanum \
        libnss3 libdbus-1-3 libatk1.0-0 libatk-bridge2.0-0 libgbm1 libasound2 libxrandr2 libxkbcommon0 \
        libxfixes3 libxcomposite1 libxdamage1 libpango-1.0-0 libcairo2 libcups2 \
    && rm -rf /var/lib/apt/lists/*

# 2) Node (렌더러 실행용): 공식 node 이미지에서 실행 파일만 가져온다
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s /usr/local/lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s /usr/local/lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    && npm install -g pnpm@10.28.0 && node --version && pnpm --version

# 3) 실행 사용자 (root 로 돌리지 않는다)와 데이터 폴더. 이름 있는 볼륨은 이 폴더의 주인을 물려받는다
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /app/renderer /app/tmp /app/storage /data \
    && chown app:app /app /app/renderer /app/tmp /app/storage /data
WORKDIR /app

# 4) 렌더러 패키지와 렌더용 브라우저 (app 사용자로: 렌더 중에 node_modules 의 캐시를 쓴다)
USER app
COPY --chown=app:app renderer/package.json renderer/pnpm-lock.yaml renderer/pnpm-workspace.yaml renderer/
RUN cd renderer && pnpm install --frozen-lockfile && npx remotion browser ensure

# 5) 서버 파이썬 패키지 (코드보다 먼저: 코드만 바뀌면 이 층은 다시 받지 않는다)
USER root
COPY server/pyproject.toml server/
RUN for p in api core media pipeline providers; do mkdir -p server/$p && touch server/$p/__init__.py; done \
    && pip install -e ./server

# 6) 코드 (node_modules·.env·tmp 는 .dockerignore 로 빠진다)
COPY --chown=app:app . .
USER app

ENV API_HOST=0.0.0.0 API_PORT=8000 JOBS_DIR=/data/jobs REAL_STORAGE_DIR=/data/real
WORKDIR /app/server
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3).status == 200 else 1)"
CMD ["python", "-m", "api.serve"]
