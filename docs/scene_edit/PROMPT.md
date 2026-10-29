# Claude Code 요청문 (① 대본 수정 화면, 계획만)

브랜치를 만든 뒤 아래 블록을 Claude Code **새 대화**에 그대로 붙여 넣는다.

```
먼저 docs/CLAUDE.md, docs/Handoff.md, docs/Design.md를 읽고, docs/scene_edit/README.md를 처음부터 끝까지 읽어줘. 그다음 docs/scene_edit/sample_scenes.json, src/App.jsx, src/api.js, src/components/ResultPanel.jsx, src/components/Gallery.jsx, src/styles.css, src/lib/format.js, src/lib/format.test.js, package.json을 읽어줘. docs/scene_edit/prototype.html은 시안이야: 구조와 동작(<script> 부분)만 참고하고, 모양은 docs/Design.md와 src/styles.css를 따른다.
git branch로 지금 브랜치가 main이 아닌 feature 브랜치인지 확인하고, main이면 멈추고 알려줘. docs/scene_edit/ 폴더가 없으면 멈추고 알려줘(③ 작업이 아직 내 브랜치에 안 들어온 것).

[배경] ③ 수정 기능(임채진)이 "씬 하나 대본 고치기 → 검사 → 그 씬만 다시 만들기" 서버 기능을 끝냈다. 웹 API는 ③이 server/api/에 만들고, 계약 초안은 docs/scene_edit/README.md에 있다. 화면은 ①(나)이 만든다. 조장 결정: 대본 본문은 편집 화면용 API에서만, 이번에는 직접 고치기만(AI로 다시 쓰기는 다음 단계).

[목표] 대본 수정 화면 1차.
 1. src/lib/sceneScript.js: splitScript, joinScript(README의 칸 나누기), 글자 수 세기 같은 순수 함수와 node --test 테스트. sample_scenes.json 씬 7개의 왕복(joinScript(splitScript(s, items.length)) === s) 테스트를 포함.
 2. src/api.js: getScenes, checkScene, editScene (README 계약). VITE_SCENE_EDIT_FAKE=1일 때만 sample_scenes.json을 돌려주는 가짜 함수를 쓰고, 기본값은 진짜 API.
 3. src/components/SceneEditor.jsx 새 파일: README "화면 명세" 1~9. props는 jobId, onClose, onSaved.
 4. src/styles.css 끝에 "대본 수정" 구획 추가. 색과 크기는 기존 변수만, .jsx에는 쓰지 않는다.
 5. 붙이기: 결과 화면(ResultPanel)에 [대본 수정] 버튼. 위치와 띄우는 방식(결과 영역 안 / 팝업 / 전체 화면)은 선택지를 보여 주고 내가 정한다.

[범위] 건드려도 되는 곳: src/ 아래 위 파일들, package.json의 test 스크립트(새 테스트 파일 추가만). 건드리면 안 되는 곳: server/, renderer/, docs/scene_edit/(③ 문서. 고칠 점은 나에게 알려줘), docs/Handoff.md.

[확인] npm run build, npm run lint, npm test 결과. 가짜 모드(VITE_SCENE_EDIT_FAKE=1 npm run dev)로 내가 브라우저에서 눌러 볼 체크리스트: 씬 바꾸기, 칸 누르면 영상 시간 이동, 빈 칸 경고, 검사 통과 전 저장 꺼짐, 저장 중 잠금, 저장 안 한 채 이동 안내, 처음 대본으로, 좁은 화면.

[규칙] 계획만 먼저 보여줘(코드 쓰지 마). 계획에는 바꿀 파일과 함수, 컴포넌트 구조와 상태, 가짜 모드 방식, 새 테스트를 넣어줘. API 계약과 다르게 하고 싶은 게 있으면 고치지 말고 "③에게 물어볼 것"으로 따로 적어줘. --llm real, --tts real 실행 금지. git commit 금지. 공용 서버라 렌더가 도는 동안 pytest나 다른 렌더를 실행하지 마.
```
