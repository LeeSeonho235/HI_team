@docs/CLAUDE.md

## 핵심 안전 규칙

1. main 은 직접 고치지 않는다 (커밋·push 금지). 작업은 브랜치에서 하고 PR 로 올린다.
2. `git add` 는 바꾼 파일 이름을 직접 적는다 (`git add .`, `git add -A` 금지).
3. `.env`, API 키, 토큰, 서명 주소 값은 출력하지 않는다.
4. 서비스(edustudio-api / edustudio-caddy / edustudio-tunnel)를 재시작하거나 멈추지 않고, 실제 외부 API(Claude·ElevenLabs)를 부르지 않는다.
5. 병합은 사람이 리뷰한 뒤 직접 한다.
6. `npm run build` 금지 (`dist/` 는 공개 사이트다). 빌드 확인은 `npx vite build --outDir <임시 폴더>` 로만. `~/Team-project` 는 main 고정, 작업은 `~/Team-project-dev` 에서. 공개 `dist/` 빌드와 API 재시작은 사람이 병합 뒤에 한다.
