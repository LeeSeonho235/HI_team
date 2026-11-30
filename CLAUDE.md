@docs/CLAUDE.md

## 핵심 안전 규칙

1. main 은 직접 고치지 않는다 (커밋·push 금지). 작업은 브랜치에서 하고 PR 로 올린다.
2. `git add` 는 바꾼 파일 이름을 직접 적는다 (`git add .`, `git add -A` 금지).
3. `.env`, API 키, 토큰, 서명 주소 값은 출력하지 않는다.
4. 서비스(edustudio-api / edustudio-caddy / edustudio-tunnel)를 재시작하거나 멈추지 않고, 실제 외부 API(Claude·ElevenLabs)를 부르지 않는다.
5. 병합은 사람이 리뷰한 뒤 직접 한다.
