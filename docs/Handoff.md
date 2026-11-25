# Handoff.md — 작업 인수인계 / 현재 상태

> v1.7 · 2026-11-14. 세션이 끝날 때마다 **"현재 상태"와 "다음 할 일"을 갱신**한다.
> 이 파일은 팀 전원이 건드려서 충돌이 가장 많이 난다. **조장만 수정**하고, 고치기 전에 `git pull`, 고친 뒤엔 바로 올린다.
> 팀원용 시작 안내(필독 규칙, 작업 방식, 영역별 요청문)는 노션 **"8팀 개발 가이드 (팀원 필독)"**에 있다.

---

## 현재 상태 (2026-11-14)

**계획한 기능이 모두 동작한다.** 두 가지 흐름이 있다.

```
[흐름 A] PPT 업로드  → 슬라이드 분석 → (classic 또는 설명형) 장면 → 대본 → 음성 → 영상
[흐름 B] 주제 + 참고 자료 → 목차(출처 표시) → 사람이 확인하고 승인 → 설명형 장면 → 대본 → 음성 → 영상 + 고칠 수 있는 PPT
```

- 테스트: pytest **3353개** 통과, 1개 실패, 2개 skip(11/14 main `1146f86`, 공용 서버 load 28일 때 측정이라 실패 1개는 간헐 실패로 보임. PR #166 본문 기준 3355개 통과). 화면 `npm test` 164개(11/14, #174를 main `f4663c9`와 합친 상태). 이전 기록: 2428개(11/5, #91) (`cd server && .venv/bin/pytest -q`). 테스트는 실제 API를 부르지 않는다. 서버나 렌더가 켜진 채 돌리지 않는다.
- **흐름 B 진짜 실행**: 가상 회사 보안 수칙(시험 자료) → 승인된 목차 12개 → 14씬, 강의 2편 263.5초, 설명형 5종이 고르게 섞임. 회사만의 규칙 8개가 화면과 대본에 모두 들어감(8/8), 자료에 없는 숫자 0개.
- **흐름 A 설명형**: 팀 덱(10장)을 `--style explainer`로 진짜 실행 → 10씬, 255.1초. classic(262.3초)보다 화면이 낫다는 피드백.
- **목소리 정리(10/24)**: 듣기 비교 끝에 **기존 남자 목소리(`JBFqnCBsd6RMkjVDRZzb`), 속도 1.0, 안정성 0.7**로 결정. "숨을 안 쉬고 급하게 읽는다"는 문제는 음성을 오려 붙이지 않고 **대본 쉼표 규칙**으로 해결. 한국어 단어 발음은 사전으로 하나씩 고친다. **(11/1 이후 한국어 목소리로 교체됨, 아래 "11/1~11/5 변경" 참고)**
- **웹(PR #56, 10/26)**: "문서로 만들기"(흐름 B)가 웹에 들어갔다. 문서(.pdf .txt .md) 업로드 → 목차와 출처 확인 → "이 목차로 영상 만들기"(승인) → 영상 재생과 "PPT 받기". PPT로 만들기(흐름 A)와 탭 두 개. 새 업로드 화면 디자인과 갤러리(`docs/Design.md`). **웹은 당시 항상 mock이었다(11/1 이후 자동 진짜 실행 모드가 생김).** 설명형 스타일 선택은 웹에 없다. 영상을 만든 뒤 고치는 **대본 수정 화면**은 PR #70으로 들어갔고 서버 API와 연결돼 있다(아래).
- **자막(PR #57, 10/27)**: `deck_to_video --subtitles off|file|burn`(기본 off). `file`은 강의마다 `lecture_N.srt`와 `.vtt`, `burn`은 화면 아래에 자막까지. 자막 글자는 `timing.json`의 **원래 글자**라 발음 사전의 영향이 없다. **흐름 B(`outline_to_video`)에는 아직 없고, 웹에서 켜는 버튼도 없다(웹은 11/1 이후 자막을 항상 burn으로 서버가 고정).**
- **목차 직접 고치기(PR #62, 10/29, 찬민)**: 목차 확인 화면에서 [수정하기] → 강의 제목, 학습 목표, 섹션, 핵심 내용을 고치기, 추가, 삭제, 순서 변경. 고친 줄은 "수정됨", 새 줄은 "출처 없음(직접 추가)"로 표시. 고치지 않고 승인하면 결과가 이전과 sha256까지 같다. 고치면 `edits.json`과 `outline.orig.json`이 생긴다. 추가한 항목이 장면, 대본, 영상, PPT까지 반영되는 것을 직접 확인했다.
- **씬 하나 수정 1단계(PR #63, 10/29, 채진)**: 완성된 결과 폴더에서 씬 하나의 대본을 고치면 규칙 검사 → 그 씬만 음성(mock)과 화면 다시 → 강의 재조립(나머지 씬은 캐시). 명령 `python -m pipeline.edit_scene <결과 폴더> --scene N --script-file F [--dry-run]`. 원래 대본은 `edits/original_scenes.json`에 보관, 실패하면 되돌림. 기존 스타일, 설명형, 자막(burn) 모두에서 직접 확인(고친 씬만 `render_cache=False`, 자막 srt도 갱신). 웹 API와 흐름 B 지원은 아래 10/31 항목으로 풀렸다. 설계 자료는 `docs/scene_edit/`.
- **점검 보고서와 회귀 세트(PR #61, 효빈)**: `python -m pipeline.report <결과 폴더> --out 보고서.md`(슬라이드별 처리, 건너뜀 이유, 경고 쉬운 풀이. 대본·원문·섹션 이름은 넣지 않음), `python -m pipeline.regress <덱 폴더> --baseline tmp/regress/baseline.json [--update]`(규칙을 바꾸기 전후 결과 비교, dry-run과 mock 고정). 둘 다 real 옵션이 없고 비용 0. PPT로 만든 결과만 대상.
- **추출 개선(PR #65, 은석)**: PDF 머리말·꼬리말·쪽번호 제거, 글자 크기로 제목 찾기, 깨진 쪽 건너뜀(pdfplumber 추가), PPTX 제목 자리 우선, 차트·SmartArt·수식 글 읽기, 한글 NFC. 샘플과 팀 덱의 장면과 조각 결과는 이전과 같다. **샘플에는 차트·SmartArt·머리말이 없어 바뀐 경로를 거의 못 시험했다.**
- **대본 품질(PR #66, 10/30, 은석)**: 말투 C1안(도입·마무리 합니다체, 본론 해요체, 한 장면 안에서 섞지 않기, "~거든요", "~죠?", "~네요" 금지), 순서 표현 "먼저, 이어서, 마지막으로"만, 앞뒤 장면 제목을 프롬프트에 넣어 연결, 마커 뒤 낱말 누락 검사(재요청, 그래도 남으면 경고), 길이 안내 한 줄로 합침(프롬프트는 45자, 검사 상한은 50자), 원문에 없는 평가·효과·인과·순위 금지. 평가 도구 `server/quality/`(API 키 없이 Claude Code CLI로 생성과 채점). **진짜 측정(같은 목차 14씬, main과 비교)**: 도입 장면이 한 번에 통과(이전에는 마커 부족으로 두 번 실패해 대체 장면), 도입이 섹션 3개를 먼저/이어서/마지막으로 소개, 숫자를 "칠칠공공번" 같은 한글로 풀어 쓰던 것이 "7700", "30분"으로 바뀌어 음성에 바로 쓸 수 있음, 회사 규칙 8/8과 근거 없는 숫자 0 유지, 길이 경고 통과 6개 → 4개. 지어낸 말은 없었다("분기마다 포인트" 문장도 원문에 있음). **그대로인 것**: 쉼표 없이 30자 넘게 이어지는 구간이 약 26개 → 약 24개, 마무리 장면이 목표의 1.36배.
- **프롬프트 상한(PR #64, 조장)**: 대본 프롬프트 입력 상한 `llm_max_input_chars`를 4,000자에서 5,000자로(#66의 가장 긴 경우가 약 4,620자). 목차(60000)와 장면 구성(20000) 상한은 별도 설정.
- **PPT 분석 개선(PR #69, 10/30, 민서·한울)**: 표·도형이 많아 건너뛰던 슬라이드를 **원본 슬라이드 그림(`slide_image`)**으로 영상에 넣고, 대본이 항목을 말할 때 그 자리를 밝히고 확대한다(LibreOffice → pdftoppm). **기본 켜짐**(`SLIDE_IMAGES=0`이나 `import_ --no-slide-images`로 끔, 끄면 예전과 같다). 키워드 품질(진짜 제목 고르기, "첫 번째"·"STEP 02" 라벨, 손 글머리 기호, 조각 키워드), 2열 표는 항목으로·O/X 비교표는 `explain_table`로, 숨긴 슬라이드 제외, 한 줄씩 늘려 가는 슬라이드는 하나로 합침. 동기화: 강조 마커를 그 항목을 말하는 곳으로 옮김(크레딧 0), 노트를 장면별로 나눔, `slide_timeline.json`(원본 슬라이드와 영상 시각, 챕터). 은석의 #66 요청 반영(빈 항목 표시, 같은 제목 연속 장면). 버그 2건(승인 직후 목차가 덮어써지던 경쟁 조건, 테스트가 진짜 렌더를 돌리던 문제). **팀 덱(`api_adult`)이 10장 → 12씬, 건너뜀 2장 → 0장**이 되고 영상 화면도 확인했다. good_deck은 7 → 8씬. 보호 테스트는 `test_templates`만 새 템플릿 때문에 13 → 14종으로 갱신.
- **웹 화면(PR #70, 10/31, 윤서)**: **대본 수정 화면**(`SceneEditor.jsx`: 영상과 따라 읽기, 연필로 고치기, 되돌리기(↺), 길이 안내, [이대로 만들기]), 첫 화면 안내와 만드는 순서, 둘러보기 정렬(최신순·오래된 순·날짜별, 이 웹에서 만든 영상만), 목차 수정을 박스마다 연필로 바꿈, 만드는 중 화면(남은 시간 어림). 가짜 모드(`VITE_SCENE_EDIT_FAKE=1`)로 서버 없이 볼 수 있다.
- **대본 수정 웹 API(10/31, 조장)**: `GET /api/jobs/{id}/scenes`(편집 화면 열기), `POST …/scenes/{n}/check`(저장 없이 검사, 숫자와 코드만), `POST …/scenes/{n}/edit`(202, 진행은 `GET /api/jobs/{id}`의 `edit{state,scene,error}`). **대본 본문은 `GET …/scenes`에서만 나가고** 목록·상태·오류·check·edit 응답에는 없다(테스트로 고정). 수정이 실패하면 작업 상태를 `done`으로 되돌려 원래 영상이 계속 나간다(서버를 다시 켜도 같음). 새 오류 코드: `scene_out_of_range` 404, `script_invalid` 422, `edit_busy` 409, `script_too_large` 413, `real_edit_not_supported`·`flow_not_supported`·`not_done` 409. 직접 확인: good_deck으로 씬 2개 수정(약 7초), 강조 표시 유지. **(진짜 음성 결과는 당시 `real_edit_not_supported`로 거절했으나, 11/1 이후 자동 모드 서버에서는 그 씬만 목소리를 다시 만든다. 아래 참고)**
- **흐름 B 수정 지원(10/31, 조장)**: 문서로 만든 영상도 같은 API로 수정된다. `edit_scene.py`가 폴더·파일 이름(`Layout`)을 인자로 받고 기본값은 흐름 A와 같다(A 결과 80개 파일 바이트 동일). 수정 성공 직후 `deck.pptx`를 같은 장면 정보에서 다시 내보내 **슬라이드 노트가 새 대본**이 된다(임시 파일 후 교체, 실패해도 수정은 성공이고 `video_result.json`에 `stale`만 표시). 수정 중에는 작업 `state`가 `running`이라 영상 받기와 목차 저장·승인이 잠기고 끝나면 `done`으로 돌아온다. 직접 확인: 문서 영상 씬 1 수정(24초), 노트에 새 글 반영.
- **웹 화면 보완(PR #72, 10/31, 윤서)**: 대본 수정 화면에서 고칠 수 없는 작업이면 항상 이유 문구를 보여 주고, 새 오류 코드 문구를 추가했다. 따라 읽기 줄에서 새로 쓴 문장은 ×로 지울 수 있다(강조 표시가 든 문장은 못 지움). 오류·업로드 문구를 해요체로 통일.
- **웹 진짜 실행(10/31, 조장, 문서로 만들기만)**: 두 단계로 호출한다. `POST /api/jobs/{id}/real-estimate`(헤더 `X-Admin-Token`, 외부 호출 0회, 작업 폴더에 안 씀)가 예상 호출 수와 ElevenLabs 글자 수, 상한, 하루 사용량과 `estimate_hash`를 주고, 사람이 숫자를 보고 `POST …/real-approve`(토큰 + `estimate_hash`)를 보낸다. 해시는 관리자 토큰으로 서명한 예상 숫자·목차·상한·날짜라 본 숫자와 다르면 `estimate_changed`. 상한은 씬 12개, 글자 2,500자, **하루 누적 6,000자**(`REAL_DAILY_CHARS`, 날짜별 카운터는 작업 폴더 밖 `storage/real/`). 음성 단계 전에 실패하면 예약을 환불하고, 음성 단계 뒤 실패와 서버 재시작은 환불하지 않는다(보수적). 기본 `approve`와 업로드는 **항상 mock**이고 요청의 `llm`/`tts`/`voice`는 400 `unsupported_param`. 키와 토큰은 서버 환경에서만 읽고 응답·로그·상태 파일에 안 나간다(가짜 키 검색 테스트). real 경로는 서버가 `allow_length_warning`을 고정한다(길이 위반만 남으면 경고로 통과, 마커 위반은 중단). 갤러리 목록에 `mode`(mock, real) 라벨. `python -m api.real_run --show`가 하루 사용량을 숫자만 보여 준다. **직접 확인**: 예상(씬 10, Claude 11~22회, 1,450자) → 승인 → 3분 30초 만에 완료, 예약 1,596자, 길이·마커 경고 0개, 같은 해시 재승인은 `not_in_review`. **v1.1~v1.4의 "PPT로 만들기에는 진짜 실행 장치가 있다"는 틀린 말이었다.**
- **발음 사전 보강(10/31)**: `7700` → `칠칠공공`(숫자만으로 된 키 허용, 앞에 숫자가 오거나 뒤에 숫자·`.숫자`가 오면 안 바꿈: 17700, 77001, 7700.5는 그대로). `넣` 활용형(넣었, 넣어, 넣은, 넣을, 넣는, 넣고)을 ㅎ 탈락·비음화·격음화에 맞게 추가, 어절 첫머리에서만 바뀐다. 직접 들어서 확인한 것은 넣었·넣으면·넣어·7700이고 나머지 형태는 규칙으로 넣은 것(어색하면 그 항목만 뺀다). `test_dictionary_file_phrases`는 "합의 항목 포함 + 모든 항목 검증 통과"로 바꿔서 앞으로 항목 추가에 테스트를 고치지 않아도 된다. 문서로 만들기 real-estimate의 저작권 안내 문구를 문서 흐름용으로 바로잡았다. 사전은 **다음에 만드는 영상부터** 적용된다.

### 11/1~11/5 변경 (v1.5 이후)

> 위 10/26~10/31 항목의 "웹은 항상 mock", "인증 없음", "진짜 음성 결과 수정 거절"은 이 절의 내용으로 바뀌었다.

- **자동 진짜 실행(`WEB_REAL_AUTO`)**: 업로드나 승인만 하면 소리 있는 영상이 진짜로 만들어진다(관리자 토큰 방식 `real-estimate` → `real-approve`도 그대로 남음). 하루 한도 `REAL_DAILY_CHARS`(코드 기본 6,000, 공개 스크립트는 15,000)와 `REAL_DAILY_JOBS`(15), 씬 12개와 글자 2,500자 상한, 환불 규칙(음성 단계 전 실패는 환불, 뒤는 환불 안 함), 키·토큰 유출 금지 테스트. 사용량 보기: `cd server && REAL_DAILY_CHARS=15000 .venv/bin/python -m api.real_run --show`(**한도 값을 안 주면 6,000으로 계산해 "남음 0"이라는 착시가 난다**).
- **진짜 음성 영상의 대본 수정**: 자동 모드 서버에서 고치면 그 씬만 목소리를 다시 만든다(수정 1회 최대 600자, 작업당 5회, 하루 카운터에 예약).
- **웹 스타일은 설명형(explainer)으로 고정**(mock과 real 모두), 자막은 항상 burn(진짜 실행도 서버가 고정).
- **목소리 교체**: 영국 영어 낭독자에서 **한국어 목소리**로(`.env`의 `ELEVENLABS_DEFAULT_VOICE_ID`, 이전 설정은 `tmp/env.bak`). 담당자가 "이질감이 크다"고 해서 바꿨고, 후보 3개를 직접 들어 골랐다. 영상 속 느낌은 담당자 반응 대기. 후보 비교 스크립트 `tmp/voice_try.py`.
- **발음 사전**(`server/media/pronunciation_ko.json`): 원칙은 "들어서 틀린 것만 추가".
- **마커 순서 허용(#89, #90)**: cards와 title_bullets는 마커를 말하는 순서대로 허용. 담당자 문서에서 난 `internal_error`는 긴 낱말이 2줄 규칙에 걸린 것이라 분할 안전망과 422 `scenes_gen_failed` 안내로 수정.
- **로그인 1단계(PR #91, 11/5, 조장)**: Supabase 이메일+비밀번호.
  - `AUTH_REQUIRED` 스위치(기본 꺼짐, 꺼지면 이전과 바이트까지 동일, 테스트로 고정). 11/5에 공개 서버에서 켬.
  - JWT는 Supabase JWKS 공개키로 서버가 검증(ES256만 허용, HS256과 none 거절, service role 키는 어디에도 없음). 검증은 PyJWT 대신 `cryptography`로 직접.
  - 작업에 소유자 저장, 마이페이지(=갤러리, 내 작업만, 관리자는 전체), 영상·자막·PPT는 서명 주소(HMAC, 만료 1시간, `AUTH_URL_SECRET`). 토큰 헤더는 `X-Auth-Token`(Caddy 비밀번호와 충돌 방지).
  - 사용자별 일일 한도 `USER_DAILY_CHARS`(기본 2,000), `USER_DAILY_JOBS`(기본 3)를 전체 한도 위에 추가(관리자도 동일). 11/5 `.env`는 6000, 10으로 올려 둠.
  - 허용·관리자 이메일은 환경변수 `ALLOWED_EMAILS`, `ADMIN_EMAILS`(쉼표 구분)로만 읽는다. 코드·테스트·문서에 실제 이메일을 쓰지 않는다(테스트는 example.com). 관리자 이메일은 `ALLOWED_EMAILS`에도 넣는다.
  - 로그인이 켜지면 `real-*`는 관리자 로그인만 확인. 소유자 없는 작업은 관리자만 보이고, 예시 작업은 `cd server && .venv/bin/python -m api.assign_owner <작업id> public`으로 공개 지정(`kind: example` 등록 작업은 모든 로그인 사용자에게 보임). 남의 작업은 403이 아니라 404 `job_not_found`. 공개 작업은 로그인한 허용 사용자에게만, 대본은 소유자와 관리자만, PPT 받기도 소유자와 관리자만.
  - 화면: `src/auth.js`(`@supabase/supabase-js`), `LoginPanel.jsx`, `MyPage.jsx`. 다운로드 저장은 그대로.
  - 가입(sign-up)은 막았고 계정은 Supabase 대시보드에서 직접 만든다(Auto Confirm User 체크). **구글 로그인과 고정 도메인은 미구현.**
  - 직접 확인(11/5): 관리자 계정과 일반 계정 로그인, 관리자는 전체 4개 작업, 일반 계정은 마이페이지 비어 있고 둘러보기에 공개 예시 2개(`afc1243e…` 문서, `4bb2130a…` PPT)만 보임. 진짜 Supabase 로그인 시험은 이때가 처음.
- **키 재발급(11/5)**: 스크린샷에 값이 노출돼 Anthropic, ElevenLabs 키를 새로 만들어 `.env`를 교체하고 서버를 다시 켜서 영상이 만들어지는 것을 확인했다(크레딧·글자 수는 계정에 붙어 있어 그대로). ElevenLabs 새 키에는 `user_read` 권한이 없어 `/v1/user`는 401이지만 서버 동작에는 문제없음. 옛 키는 확인 뒤 삭제. **`WEB_ADMIN_TOKEN`과 `AUTH_URL_SECRET`도 노출돼 교체했다(11/14 조장 확인, 다음 할 일 3번).**

### 11/5~11/14 변경 (v1.6 이후, PR #93~#167, #174)

> 위 "11/1~11/5 변경"과 아래 표·한계·다음 할 일 중 낡은 곳은 이 절의 내용으로 바뀌었다. 근거는 PR 번호(병합 커밋은 GitHub PR 화면).

- **로그인 보강(조장)**: 공개 가입 스위치 `AUTH_OPEN_SIGNUP`(기본 꺼짐, 1이면 이메일 인증을 마친 사용자를 `ALLOWED_EMAILS` 밖이어도 일반 사용자로, Supabase "Confirm email"이 켜져 있어야 안전, #93). 로그아웃·계정 전환 때 화면 상태와 localStorage 정리, 오류 코드 50개 한국어 문구(#119). 로그인 화면 카드형과 **"Google로 계속하기"**(Supabase `signInWithOAuth`)(#155). 11/14 조장 확인: 실제로 동작하고 Supabase의 Google 공급자가 켜져 있다.
- **발음 수정과 용어 사전(민서, 조장)**: 읽는 법만 바꿔 그 낱말이 든 씬만 다시 만들기, 겹치는 순서는 공통 사전 < 계정 < 이 영상, 계정 용어집 `storage/glossary/<이메일 sha256 앞 24자>.json`(500개, `GLOSSARY_MAX_ENTRIES`), API `GET/POST /api/glossary`, `GET …/pronunciation`, `POST …/pronunciation/check`, `POST …/pronunciation`(#94). 낱말 여러 개 한 번에(#96). 로그인 서버에서 대본 수정 영상이 재생되지 않던 문제(#95). 고친 대본이 있어도 읽는 법 저장, 낡은 씬 표시와 함께 다시 만들기 `GET …/pronunciation/stale`, `POST …/pronunciation/rebuild`(#117). **나만의 용어 사전** 메뉴·화면(#152, #154)과 표시 글자(대본·자막 글자 바꾸기, 사용자가 직접 고친 대본은 안 바꿈, #153).
- **자막 크기·위치(찬민)**: 대본 수정 화면에서 장면별 자막 크기 80~140%와 위치(`lift`), `POST …/edit`에 `subtitle`, 오류 `bad_subtitle` 400(#97). 재생바 자막(CC) 버튼 칸으로 옮김(윤서, #144).
- **대본 수정 화면**: 이어 재생과 [← 돌아가기] (윤서, #111), 새로고침·뒤로가기 때 화면과 수정 유지(`#job=…&view=edit|final`, `#mypage`)와 이탈 확인(은석, #112, #113, 윤서 #114), 직접 만든 재생바(10초 이동, 배속, 단축키 K/J/L)(채진, #116, 리뷰 3가지(단축키 범위, 휴대폰 누르기, 두 번 누르기) 반영 c883b5b), 최종 영상 화면에 [대본 수정하기] (윤서, #118), 다시 만드는 동안 남은 시간(윤서, #137), 장면 목록 시간 구간(#149), 버튼 정렬·사용성(찬민, #135, #161), 쉬운 말(씬→장면, 음성→목소리, #136).
- **고친 문장 미리듣기(한울, #115)**: 고친 문장에만 스피커(듣기는 선택), 재생 중 일시정지·이어 듣기, 같은 글은 캐시. 고친 문장은 완료하면 바로 [이대로 만들기]에 들어간다. API `POST /api/jobs/{id}/scenes/{n}/speak`(진짜 mp3, mock 무음 wav), 설정 `SPEAK_MAX_CHARS_PER_JOB`(기본 0 = 제한 없음), `SPEAK_RATE_PER_MIN`(기본 10), 오류 `speak_too_long` 413, `speak_limit_exceeded` 400, `speak_failed` 502. 진짜 음성은 하루 사용량에서 차감하고 수정 5회·하루 시작 횟수에는 세지 않는다. **"음성은 씬 단위" 규칙(CLAUDE.md 2번)의 예외**(영상에 쓰지 않는 임시 음성, 문장 약 40자만 부름)와 **보호 영역 변경**(`server/pipeline/scene.py`에 `speech_request()`를 빼서 영상 음성과 같은 목소리·모델·설정·발음 사전, 요청 비교 테스트로 고정). 팀원 피드백으로 [반영] 단계와 고치지 않은 문장의 원래 음성 듣기를 뺐다(`GET …/scenes/{n}/audio`, `sentences` 필드는 main에 없음). 대본 수정 Enter 보류 건도 이 PR에서 고쳤다(완료하면 그 줄에 머묾). 계약은 `docs/scene_edit/README.md` 4절.
- **AI 도우미(조장, #156~#160, #162, #163, #166)**: 대본 수정 화면 [✦ 도우미] → 제안 미리보기 → [적용]/[버리기], 사진 한 장(png/jpg/webp, `image_focus`, 사진 빼기), 대상 장면 고르기, [이전 모습으로 되돌리기] (클립 복원으로 렌더 0회). API `POST …/scenes/{n}/assist`, `…/assist/apply`(202), `…/assist/undo`(202). **OpenRouter**(`OPENROUTER_API_KEY`)로 부르고 화면에는 모델·회사 이름을 보이지 않는다. 설정 `ASSIST_PROVIDER`(auto/mock), `ASSIST_LLM_MODEL`(기본 `anthropic/claude-haiku-5.5`, 코드 주석에는 "추정한 이름"이라고 남아 있음), `ASSIST_MAX_TOKENS` 1500, `ASSIST_MAX_INPUT_CHARS` 6000, `ASSIST_PROMPT_MAX_CHARS` 200, `ASSIST_USER_DAILY_CALLS`·`ASSIST_DAILY_CALLS`(기본 0 = 제한 없음), `ASSIST_TIMEOUT_SEC` 60. 오류 `assist_*`, `proposal_not_found`, `proposal_stale`. 11/14 조장 확인: 공개 서버에서 켜져 있고 모델 ID 문제없음.
- **문서로 만들기(흐름 B)**: 강의 4분 상한을 없애 자료 하나 = 강의 1개, 고른 분량대로 길이 맞추기(`length_fit`, 목표 글자 180), 추천 분량 `POST /api/doc-recommend`(윤서, #111, #131~#133). 목차가 `##` 제목과 짝 문단을 따름(효빈, #107, #108). 장면당 핵심 내용 3개를 넘으면 나눠서 재요청(#121). 목차 화면 "알아 두세요"(5만 자 잘림, 표의 `|` 노출 등, #122). 이전 작업의 자료로 이어 만들기 `GET …/inputs`, `POST /api/doc-jobs`의 `from_job`, 새 자료 "새로 추가" 표시(#125, #126). **글자 없는 PDF를 자동 모드에서 AI로 읽기**(5쪽씩, 작업당 60쪽, `WEB_READ_PDF` 기본 켜짐, `REAL_DAILY_READ_PAGES` 기본 0 = 제한 없음, 오류 `read_failed` 502, `read_limit_exceeded` 400)(#127~#129). 목차를 고쳐 분량을 넘기면 안내와 `PUT …/outline/minutes`(#130). 목차 AI `WEB_OUTLINE_AI`(기본 꺼짐, 자동 모드 서버에서만, 실패하면 규칙 목차로 대신)(#148). 목차 섹션 드래그(#150, #151).
- **PPT로 만들기(흐름 A)**: 2×2·1×2 카드, URL 출처, 좌우 비교 슬라이드 변환과 대본 실패 장면 안내 `failed_scene`(#123, #124). 설명형 라벨 제목("01 · 정의")이 fanout 가운데 상자에 들어가던 문제와 한도 밖 classic 장면 줄이기(#164). 예상 영상 길이 `POST /api/deck-estimate`(분량 선택은 여전히 없고 안내만, 윤서, #134).
- **장면과 템플릿**: 아이콘 45개 추가(271개, 효빈, #98), 설명형 `explain_contrast`(전/후 비교, 효빈, #99)와 `explain_checklist`(#109) → 템플릿 16종. 장면 구성 프롬프트 보강, 이웃 같은 템플릿 재요청과 40% 규칙(`template_adjacent`), marks 글자 그대로 복사(효빈, #100, #102, #103). LLM 장면의 marks 보정 `snap_mark`/`trim_mark`(#104, #105).
- **작업 관리와 운영(조장)**: 비용 한도를 `0`이나 `off`로 끌 수 있음(설정하지 않으면 기존 값, #120. 지금 `settings.py`의 `LIMIT_FIELDS` 12개). 리뷰 묶음: `EDIT_RATE_PER_MIN` 30, `RENDER_TIMEOUT_SEC` 600, `CONCAT_TIMEOUT_SEC` 300, 자동 모드 문서 업로드에도 `auto_gate`(#138). 간헐 실패 테스트에 `wait_idle`(#139). 작업 취소 `POST …/cancel`(목소리 전이면 환불, #142), 영상 제목 서버 저장 `POST …/name`(#143), 이어서 다시 시도 `POST …/retry`(#146), 둘러보기 썸네일 `GET …/thumb`과 `server/scripts/make_thumbnails.py`(#147, 화면에서는 #167로 숨김). **렌더 캐시 지문을 `renderer/RENDER_EPOCH`로 분리**(기존 템플릿 모습이 바뀔 때만 +1, Architecture 7장 체크리스트, #165).
- **화면 다듬기(윤서)**: 최종 영상 화면과 정렬 칩(#118), 추천 분량 색 박스(#131~#133), 문서 주제 칸 빼기와 작업 직후 빠른 상태 확인(#134), 발음 교정 칸 가독성(#137), AI 목소리 안내 빼기(#145), 제목 옆 작업 중 알림·분량 메뉴·둘러보기 한 색 카드(#167).
- **남은 시간 문구(한울, #174)**: 진행 화면(문서·PPT·다시 시도)과 대본 수정 후 다시 만들기의 남은 시간을 해요체로 통일. "약 2분 25초 남았어요", 정확히 분 단위면 "약 3분 남았어요"(0초 안 씀), "약 40초 남았어요", 10초 미만 "곧 끝나요"(전에는 5초 미만), 계산 전 "열심히 작업하고 있어요"(전에는 "남은 시간 계산 중…"). 5초 단위 올림은 그대로. 공용 함수 `remainingTimeText`(`src/lib/format.js`)로 모았다. 좁은 화면에서 "단계 · 장면 · 남은 시간"이 덩어리째 줄바꿈되게 `.nowrap`과 `keep-all`. 대본 수정 후 만들기 화면은 브라우저로 직접 띄워 확인하지 못했다.
- **문서**: 루트 README(스크린샷, 법적 점검 메모, #106), 사용자용 README로 다시 씀(민서, #110, 30MB·60장·한도 숫자는 운영 값과 같음 11/14 확인), 예전 영상 수정 문구 정정(#141).

### 운영 메모 (공개 사이트와 서버)

- **공개 사이트(임시)**: 서버에서 `bash tmp/publish.sh auto`(화면 빌드 + Caddy 비밀번호 + Cloudflare 무료 터널 + 자동 진짜 실행). `bash tmp/publish.sh`(인자 없음)는 진짜 실행 꺼짐(소리 없는 미리보기). `bash tmp/publish.sh stop`으로 끔. 아이디 `team`, 비밀번호는 `tmp/pub/password.txt`(채팅에 붙이지 않음). **주소가 바뀐다**(재시작, 터널 끊김). 마지막 주소: `grep -a -o 'https://[a-z0-9-]*\.trycloudflare\.com' ~/Team-project/tmp/pub/tunnel.log | tail -1`. 터널이 며칠 지나 죽은 적이 있다(프로세스는 떠 있는데 응답 `000`/`530`). 로그아웃 때 프로세스가 정리될 수 있는 서버 설정(Linger=no). **담당자가 쓰는 중에는 `publish.sh`를 다시 실행하지 않는다(주소가 바뀜).**
- **서버만 다시 켤 때(주소 유지)**: 그냥 `python -m api.serve`로 켜면 `WEB_REAL_AUTO`와 한도가 빠진다. 아래 한 줄을 쓴다(Caddy와 터널은 안 건드림). `.env`를 고친 뒤와 코드 변경 뒤에 필요하고, 화면 코드는 `npm run build`도 해야 공개 사이트에 반영된다.
  ```
  cd ~/Team-project && pkill -u "$USER" -f "api.serve"; sleep 1; ( cd server && WEB_ALLOW_REAL=1 WEB_REAL_AUTO=1 WEB_ADMIN_TOKEN="$(cat ../tmp/pub/admin_token.txt)" REAL_DAILY_CHARS=15000 REAL_DAILY_JOBS=15 nohup .venv/bin/python -m api.serve > ../tmp/api.log 2>&1 & ); sleep 3; curl -s localhost:8000/api/config | grep -o '"real_auto"[^,}]*'
  ```
- **로그인 켜기/끄기**: `.env`의 `AUTH_REQUIRED`를 1/0으로 바꾸고 위 명령으로 다시 켠다(끄는 것은 재시작이 아니라 `.env` 수정이다). 새 계정은 Supabase에서 만들고(Auto Confirm) `ALLOWED_EMAILS`에 쉼표로 추가한 뒤 다시 켠다. 담당자와 팀원은 별도 계정 대신 일반 계정을 공유하기로 했다(한 계정을 같이 쓰면 작업과 사용자별 한도가 섞인다).
- **`.env`는 VS Code로 직접 고친다.** 긴 명령이나 여러 줄을 터미널에 붙여 넣으면 줄이 꼬여 `.env`가 깨진 적이 있다(11/5, 중복 줄과 숨은 문자). 수정 전 `cp .env tmp/env.bakN`으로 백업. 값 확인은 길이만 본다: `v=$(grep -a "^KEY=" .env | cut -d= -f2-); echo ${#v}`. 코드 상자(마크다운 문서 내용)를 터미널에 붙이지 않는다.
- **`.env` 위치**는 저장소 루트 `~/Team-project/.env`(`server/.env`가 아님). `.gitignore`에 있다.
- **Supabase**: JWT Signing Keys는 현재 ECC (P-256)=ES256. 이전 HS256 키는 "Previously used keys"에 남아 있고 서버는 거절한다. 공개키 확인: `curl -s "$SUPABASE_URL/auth/v1/.well-known/jwks.json"`. 브라우저용 키는 Publishable key만(`SUPABASE_ANON_KEY`), Secret 키는 쓰지 않는다.
- **키 관리**: 키·토큰 값은 채팅과 스크린샷에 노출하지 않는다(`.env` 편집 화면을 캡처하지 않는다). 노출되면 재발급하고, 새 키가 동작하는 것을 확인한 뒤 옛 키를 지운다.
- **서버 재부팅 시** 프로세스가 자동으로 안 올라온다(linger 미설정). 그때는 `bash tmp/publish.sh auto`.
- **유용한 스크립트(서버 `tmp/`, git 밖)**: `publish.sh`, `run_real_deck.sh`(PPT 진짜 시험), `real_test_deck.sh`, `real_test.sh`, `real_doc.sh`(문서 진짜 시험, 공개를 먼저 끔), `clean_demo.sh`(KEEP에 남길 작업 id만 두고 나머지를 `jobs_old`로 이동), `check_pr.sh <PR번호>`(보호 영역·기존 테스트·키 문자열·충돌·테스트), `after_merge.sh`, `check_edit.py`, `voice_try.py`. 서버가 바뀌면 사라지니 필요하면 다시 만든다.
- **작업 폴더**: `tmp/jobs/<작업id>/`. 완성본 예시 2개(공개 지정됨): 문서 영상 `afc1243e…`, PPT 영상 `4bb2130a…`(둘 다 이전 목소리). 담당자가 올린 PDF가 서버에 있으니 **내용을 채팅에 붙이지 않는다**(기밀일 수 있음).
- **알려진 간헐 실패 테스트**(원인은 타이밍, 서버를 끄고 다시 돌리면 통과): `test_outline_edit.py::test_put_rejects_deck_jobs_and_unknown_ids`, `test_api_scene_edit.py::test_failed_edit_returns_job_to_done_and_keeps_video`, `test_api_doc.py::test_busy_approve_keeps_review_state`(이 셋은 #139에서 `wait_idle`을 넣음), `test_outline_to_video_subtitles.py::test_off_is_byte_identical_to_default`. 11/9 이후 PR에서 더 보고된 것: `test_api_scene_edit_real.py::test_budget_guard_stops_calls_beyond_the_reservation`, `…::test_failure_after_the_voice_stage_keeps_the_reservation`, `test_api_real.py::test_busy_start_rolls_everything_back`, `test_api_real_auto.py::test_doc_approve_busy_rolls_back_without_using_a_start`(#115). `test_source_cleanup.py::test_bold_headings_found_in_pdf`는 #111·#133·#134 본문에 "원래부터 실패"로 적혀 있다. 11/14 조장이 지금 목록을 확인했다(빼거나 더할 이름은 이 문서에 아직 반영하지 않음, 다음 할 일 17번). 멈춘 `pytest server/tests`가 CPU를 계속 쓰는 일이 두 번 있었다(`pkill -u "$USER" -f "pytest server/tests"`). 서버 `ruff`는 없어 Python lint는 못 돈다.
- **서버 load**: 16을 넘으면 SSH와 VS Code가 끊긴다. `pytest`, 렌더, `check_pr.sh`는 load가 16 아래일 때만, 영상 만들기와 겹치지 않게.

### 기업 담당자 피드백 (강민서 팀장님, LG CNS)

- "기본 기능은 있다, 이 정도에서 출발하면 된다", "뒤로가기 같은 편의 기능이 추가되면 좋겠다", "목소리 이질감이 크다, 자연스러운 목소리를 적용해 달라".
- "실시간 검토는 어렵다. 팀이 정리해서 날짜를 잡고, 팔 수 있는 상품이라 생각될 때 설명과 리뷰 시간을 요청하라(벤처회사라 생각하고)." → 지금은 **팀 내부에서 완성도를 높인 뒤 리뷰 일정 요청**이 목표.
- 시연용 샘플 문서: `ai_safe_use_demo.md`(업무에서 생성형 AI 안전하게 쓰기, 3분), 새벽물류 가상 문서들(`새벽물류_신입온보딩*.md`).
- 담당자에게 보낸 안내문 요지: 자료 한도(PPT 10장 이내, 문서 A4 1쪽 안팎), 한 번에 한 건, 갤러리 공유와 저장 고지, 외부 서비스(Anthropic, ElevenLabs)로 전송됨, 주소가 바뀔 수 있음.

### 팀 추가 수정사항과 담당 (11/4 정함)

| 일 | 담당 |
|----|------|
| 로그인(Supabase 이메일+비밀번호) | 이선호 — **완료(#91)**. 구글 로그인은 고정 도메인 뒤 |
| 새로고침하면 어떻게 되는지, 페이지를 나가도 저장되는지(버그 찾기) | 이은석 — **완료(#112, #113)**, 윤서 #114 보완 |
| 대본 수정하기에서 영상이 쭉 재생되게, 뒤로가기 추가 | 이윤서 — **완료(#111, 뒤로가기 #118)** |
| 수정하고 또 수정할 수 있게(바로 최종 영상 화면으로 가지 않게) | 류한울 — **완료(11/14 조장 판단)**: 최종 영상 화면의 [대본 수정하기] (윤서 #118)로 다시 고칠 수 있다([이대로 만들기] 뒤에는 최종 화면으로 간다). 한울은 고친 문장 미리듣기(#115) |
| 아이콘 리소스 더 올리기, 테마와 화면 구성요소 다양하게 | 조효빈 — **완료**: 아이콘 271개(#98), `explain_contrast`(#99), 템플릿 배분(#100, #102). 테마(색) 다양화도 진행함(11/14 확인, PR 번호는 이 문서에 없음) |
| 자막 크기와 위치 조절 | 이찬민 — **완료(#97)**, CC 버튼 칸(윤서 #144) |
| 발음 수정 기능(용어사전, 등록된 단어 발음. 예: 일레븐랩스) | 정민서 — **완료(#94, #96)**, 이후 조장 #117, #152~#154 |
| 영상 뒤로가기 버튼, 영상 배속(유튜브 참고) | 임채진 — **완료(#116)** |

같은 화면 파일(`src/`)을 여러 명이 만져 **충돌**이 잘 난다(윤서 PR #82에서 `src/api.js`). 큰 화면 PR은 올리기 전에 `git merge origin/main`을 안내한다. 로그인 PR(#91)이 `src/App.jsx`, `src/api.js`, `Gallery.jsx`, `TopNav.jsx`를 건드렸으니, 그 파일을 만지는 팀원 PR은 main을 먼저 합쳐야 한다.

### 만들어진 것

| 영역 | 파일 | 한 줄 설명 |
|------|------|-----------|
| PPTX 가져오기 | `server/media/pptx_parse.py`, `pipeline/import_.py` | 글, 표, 그림, 노트, 글자 크기 |
| 슬라이드 → 씬 | `pipeline/slides_to_scenes.py` | 규칙 기반. `--style classic|explainer`(기본 classic). explainer면 설명형으로 옮기고(안 맞으면 원문을 자르지 않고 classic 유지), 강의 전체 navy, 아이콘 선택 |
| 아이콘 고르기 | `server/media/icon_pick.py`, `prompts/icons.md` | mock은 `catalog.json` 뜻으로 규칙 선택, real은 덱당 Claude 1회. 애매하면 없음 |
| 참고 자료 읽기 | `pipeline/sources.py`, `server/media/source_parse.py` | TXT(UTF-8/CP949/EUC-KR), MD, 글이 있는 PDF, PPTX → 출처 조각 `sources.json` |
| 목차 | `pipeline/outline.py`, `pipeline/outline_md.py`, `prompts/outline.md` | 주제와 자료 → 목차(핵심 내용마다 출처 조각 id) → `outline.md`를 사람이 고치고 `apply --approve` |
| 목차 → 장면 → 영상 | `pipeline/outline_to_scenes.py`, `pipeline/outline_to_video.py`, `prompts/scenes_from_outline.md` | 승인된 목차만 받음. 덱당 Claude 1회로 설명형 장면 구성, 장면마다 인용 조각을 대본 근거로 |
| PPT 내보내기 | `pipeline/scenes_to_pptx.py`, `server/media/pptx_icons.py` | 장면 하나 = 슬라이드 하나, 노트 = 대본. 글상자, 도형, 표(그림 0개), 아이콘은 자유형 도형 |
| 템플릿 계약 | `server/media/templates.py`, `explainer.py`, `text_budget.py` | 16종(기존 8 + `slide_image` + 설명형 7, #99·#109). 글 길이 한도 = 가장 작은 글자 단계로 들어가는지 |
| 대본 | `pipeline/script_gen.py`, `prompts/script.md` | Claude 대본, 마커 `{{eN}}`. 설명형 규칙과 도입(`guide:preview`), 정리(`guide:recap`) 규칙은 파일 끝 새 섹션 |
| 발음 사전 | `server/media/pronunciation_ko.json`, `speech.py` | 음성으로 보낼 때만 바꿈. `words`(영어 약어, 예: GET 겟)와 `phrases`(한국어 구절, 예: 넣으면 너으면, 파쇄함 B 파쇄함 비, 어절 첫머리에서만). 대본과 자막용 `timing.json`은 원래 글자 |
| 목소리 설정과 비교 | `providers/tts/voice_config.py`, `pipeline/voice_compare.py` | `.env`의 `ELEVENLABS_DEFAULT_VOICE_ID`, `_SPEED`, `_STABILITY` 등. 같은 씬을 목소리와 설정별로 만들어 비교 |
| 렌더와 조립 | `pipeline/scene.py`, `pipeline/lecture.py`, `renderer/` | Remotion. 설명형 전환(덱 안 앞뒤가 설명형일 때만). `RENDER_CONCURRENCY`(기본 2). 렌더 캐시 지문 `renderer/RENDER_EPOCH`(#165), 제한 시간 `RENDER_TIMEOUT_SEC`·`CONCAT_TIMEOUT_SEC`(#138). 강의 길이 상한 없음(#111) |
| 한 줄 실행 | `pipeline/deck_to_video.py`, `pipeline/outline_to_video.py` | `--dry-run`, 진짜 호출 전 확인, `--max-scenes`, `--max-chars` |
| 점검 도구 | `scripts/check_outline_rules.py`, `scripts/check_video_rules.py` | 시험 자료의 회사 규칙 8개가 목차와 영상에 들어갔는지, 근거에 없는 숫자 후보 |
| 웹 | `server/api/`, `src/` | PPT로 만들기, 문서로 만들기(`api/doc_flow.py`), 목차 확인·승인·직접 고치기, 진행, 재생, 갤러리, **대본 수정 화면**(`SceneEditor.jsx`). 기본 mock, 자동 모드(`WEB_REAL_AUTO`)에서는 진짜 실행. 이어 만들기(#125), 취소·다시 시도(#142, #146), 제목 저장(#143), 썸네일(#147), 직접 만든 재생바 `VideoPlayer`(#116) |
| 로그인 | `server/api/auth.py`, `server/api/assign_owner.py`, `src/auth.js`, `src/components/LoginPanel.jsx`, `MyPage.jsx` | Supabase JWT 검증(ES256), 소유자, 서명 주소, 사용자별 한도, 마이페이지. `AUTH_REQUIRED` 스위치. 공개 가입 `AUTH_OPEN_SIGNUP`(#93), Google 로그인(#155, 11/14 동작 확인), 계정 전환 정리 `src/lib/accountSwitch.js`(#119) |
| 자막 | `server/media/subtitles.py`, `renderer/src/subtitle/Subtitle.tsx`, `server/api/subtitle_size.py` | 문장별 시각, 화면 자막(burn), 강의별 SRT·VTT. CLI 기본 꺼짐, 웹은 항상 burn. PPT로 만들기에만 옵션. 장면별 크기·위치(#97) |
| 목차 편집 | `server/api/outline_edit.py`, `src/components/OutlineEditor.jsx` | 웹에서 목차를 고치고 저장. 흐름 B만 |
| 씬 수정 | `server/pipeline/edit_scene.py`, `server/api/scene_edit.py`, `docs/scene_edit/` | 씬 대본 수정 → 그 씬만 다시 → 재조립. 흐름 A와 B, 웹 API 3개. 자동 모드에서는 진짜 음성도 그 씬만 다시 |
| 고친 문장 미리듣기 | `server/api/scene_speak.py`, `pipeline/scene.py`(`speech_request`), `src/lib/voicePlayer.js`, `sentenceVoice.js` | `POST …/scenes/{n}/speak`, 고친 문장만, 일시정지·이어 듣기, 하루 사용량 차감(#115) |
| 발음·용어 사전 | `server/api/pronunciation.py`, `glossary_store.py`, `media/pron_check.py`, `pipeline/display_terms.py`, `src/components/PronunciationPanel.jsx`, `GlossaryPage.jsx` | 읽는 법만 바꿔 그 씬만 다시(#94, #96, #117), 나만의 용어 사전과 표시 글자(#152~#154) |
| AI 도우미 | `server/api/scene_assist.py`, `assist_undo.py`, `assist_photo_note.py`, `server/providers/llm/openrouter.py`, `assist_mock.py`, `src/components/AssistPanel.jsx`, `src/lib/assist.js`, `assistTarget.js` | 장면 글·템플릿·사진을 제안 → 적용 → 되돌리기(클립 복원). OpenRouter(#156~#160, #162, #163, #166) |
| 글자 없는 PDF 읽기 | `server/media/page_reader.py` | 자동 모드에서 쪽 그림을 AI로 읽어 자료로(#127~#129) |
| 작업 관리 | `server/core/proc.py`, `core/retry_hint.py`, `server/scripts/make_thumbnails.py` | 취소, 이어서 다시 시도, 썸네일(#142, #146, #147) |
| 슬라이드 그림 | `server/media/slide_render.py`, `renderer/src/layouts/SlideImage.tsx` | 표·도형 슬라이드를 원본 그림으로(`SLIDE_IMAGES`, 기본 켜짐). 항목을 말할 때 그 자리를 밝히고 확대 |
| 동기화 | `server/media/cue_align.py`, `server/pipeline/slide_timeline.py` | 강조 마커를 그 항목을 말하는 곳으로 옮김(크레딧 0), 원본 슬라이드와 영상 시각 대응(`slide_timeline.json`) |
| 진짜 실행(웹) | `server/api/real_run.py`, `server/api/doc_flow.py` | 관리자 토큰 방식(예상 → 해시 승인)과 자동 모드. 하루 카운터. 시험용 스크립트 `tmp/real_test.sh`(git 밖). 흐름 A(PPT) 새 작업의 자동 진짜 실행도 서버에서 문제없음(11/14 조장 확인) |
| 점검 | `server/pipeline/report.py`, `regress.py` | 점검 보고서(Markdown), 회귀 세트(기준 파일 비교). 비용 0 |
| 품질 평가 | `server/quality/`, `prompts/judge.md` | 대본 생성과 채점(코드 검사 C1~C13, 에이전트 채점은 흔들림). API 키 없이 Claude Code CLI |

### 설명형 템플릿 7종

| 템플릿 | 화면 | 항목(큐) | 추가 필드 |
|--------|------|----------|-----------|
| `explain_lines` | 짧은 문장이 하나씩, 아이콘, 핵심어 밑줄 | 문장 1~4개(합계 6줄) | `icons`, `marks`, `tones` |
| `explain_fanout` | 중심 개념에서 항목으로 화살표 | 항목 2~4개 | `hub`(마커 없음), `icons`, `tones` |
| `explain_table` | 행 × 열 비교 표(체크/엑스/빈칸) | 행 2~4개 | `columns`(마커 없음), `cells`, `tones` |
| `explain_flow` | 단계가 화살표로 이어짐 | 단계 2~4개 | `icons`, `tones` |
| `explain_callout` | 큰 라벨(핵심, 주의)과 문장 | 문장 1~2개 | `badge`(마커 없음), `marks`, `tone` |
| `explain_contrast` | 전(잘못된 예)과 후(올바른 예) 비교 | 항목 2개 | `labels`, `icons`. 문서 흐름에서만, PPT는 `slide_contrast`(#99) |
| `explain_checklist` | 확인 항목 목록 | 항목 3~5개 | 없음. 문서 흐름에서만, PPT는 `slide_checklist`(#109) |

- 대본 규칙: 화면 문장을 그대로 읽지 말고 풀어 말한다. 마커 바로 뒤에 밑줄 핵심어(없으면 가장 중요한 낱말)를 직접 말한다. 마커 뒤 조사만 금지.
- 목록 밖 아이콘과 문장에 없는 밑줄 핵심어는 null과 경고(거절하지 않음).

### 실행 방법 (저장소 루트에서, 기본은 전부 mock = 무료)

```bash
P=server/.venv/bin/python
# 흐름 A: PPT → 영상
$P -m pipeline.deck_to_video <pptx> --out tmp/a --style explainer --dry-run
$P -m pipeline.deck_to_video <pptx> --out tmp/a --style explainer
# 흐름 B: 주제 + 자료 → 목차 → 승인 → 영상과 PPT  (server 폴더에서 실행하는 예)
cd server
.venv/bin/python -m pipeline.sources <자료 파일...> --out ../tmp/b_src
.venv/bin/python -m pipeline.outline --topic "주제" --sources ../tmp/b_src/sources.json --audience "대상" --minutes 5 --out ../tmp/b_outline
#   ../tmp/b_outline/outline.md 를 사람이 읽고 고친 뒤 승인
.venv/bin/python -m pipeline.outline_md apply ../tmp/b_outline/outline.md --sources ../tmp/b_src/sources.json --approve --by 이름
.venv/bin/python -m pipeline.outline_to_video --outline ../tmp/b_outline/outline.json --sources ../tmp/b_src/sources.json --out ../tmp/b_video --pptx --dry-run
# 진짜 호출(키 관리자만): --llm real --tts real --voice <보이스ID> --allow-length-warning, 씬이 12개를 넘으면 --max-scenes
# PPT만(음성과 렌더 없이): outline_to_scenes → script_gen → scenes_to_pptx <scenes.json 또는 폴더> --out x.pptx
# 점검: scripts/check_outline_rules.py, scripts/check_video_rules.py
# 목소리 비교(씬 하나): pipeline.voice_compare <scenes.json> --scene N --voices <ID...> --out <폴더> --tts real (먼저 --dry-run)
# 흐름 B 대본만 새로 만들기: outline_to_video ... --llm real --tts mock (script_gen을 직접 돌리면 도입·정리 장면 규칙이 빠져 멈춘다)
# 씬 하나 고치기(mock, PPT 결과): pipeline.edit_scene <결과 폴더> --scene N --script-file <대본 파일> [--dry-run]
# 점검 보고서와 회귀 세트: pipeline.report <결과 폴더> --out 보고서.md / pipeline.regress <덱 폴더> --baseline tmp/regress/baseline.json [--update]
# 대본 품질 비교: server에서 python -m quality.eval <2_script 폴더> --input <scenes_input.json> --no-judge (에이전트 채점은 사용량이 들고 흔들려서 끔)
# 예시 작업 공개 지정(로그인 켠 뒤): cd server && .venv/bin/python -m api.assign_owner <작업id> public
```

- 자료 없이 주제만 넣어도 된다. 그러면 핵심 내용이 "출처 없음(AI 지식)"으로 표시되고 사람 확인이 더 중요해진다.
- 승인 뒤 `outline.md`나 자료가 바뀌면 다음 단계가 거절한다(해시 확인). 사람이 고친 `outline.md`는 `--force` 없이 덮어쓰지 않는다.
- 같은 `--out`으로 다시 실행하면 끝난 단계와 캐시를 재사용한다. **Claude 응답도 캐시되므로, 실패한 실행을 같은 입력으로 다시 돌리면 같은 실패가 나온다.** 원인을 고친 뒤에 다시 돌린다.
- 웹(개발): 터미널 1 `cd server && .venv/bin/python -m api.serve`, 터미널 2 `npm run dev`, Ports에서 3007만 Private으로 전달. 안 열리면 Ports에서 3007을 Stop Forwarding 후 다시 Forward, Local Address에 적힌 번호(3008 등)로 연다. 공개 사이트는 위 "운영 메모"를 따른다.
- **한 줄씩 입력하지 말고 스크립트로**: 변수(`$J`, `$T`, `$H`)는 터미널 창을 닫으면 사라지고 작업 번호를 다시 만들면 섞인다. 진짜 실행 시험은 `tmp/real_test.sh` 한 번 실행으로 끝까지 한다(예상 숫자를 보여 주고 `y`를 묻는다). 스크립트는 `tmp/`에 두어 git 밖이다.
- **시험의 자리 표시**(`고친글자`, `실제로입력한글`, `브랜치이름`)는 실제 값으로 바꿔 쓴다.
- **코드를 바꾼 뒤에는 `api.serve`를 다시 켠다.** 파이썬 서버는 파일을 바꿔도 다시 켜기 전에는 옛 코드로 돈다(10/31에 문서 영상이 `flow_not_supported`로 나온 사례). 화면(`npm run dev`)은 자동 반영되지만 공개 사이트는 `npm run build`가 필요하다.
- **서버나 렌더가 켜진 채 `pytest`를 돌리면** 가끔 실패하는 테스트가 있다. 끄고 다시 돌려 통과하면 flaky로 본다.
- **수정 시험 순서**: 화면에서 고친 뒤 서버에서 확인한다. 명령의 `고친글자` 같은 자리 표시는 실제로 넣은 글로 바꿔 쓴다. 작업 폴더는 화면 URL의 `#job=` 값으로 찾는다(`ls -dt`나 정렬 마지막은 다른 작업일 수 있다).
- **main과 브랜치 대본 비교(같은 목차)**: `git worktree add ../tp_main origin/main`에는 `renderer/node_modules`가 없어 렌더가 `npm error could not determine executable`로 실패한다. 대본만 필요하면 대본 단계까지 만들어진 뒤 렌더를 건너뛰어도 비교할 수 있고, 영상까지 필요하면 원래 저장소에서 브랜치를 바꿔 돌린다. 끝나면 `git worktree remove --force ../tp_main`.
- **pdfplumber**(PR #65): 합친 뒤 `cd server && .venv/bin/pip install "pdfplumber>=0.11.10"`을 한 번 한다(`pip install -e`는 쓰지 않는다).
- **로그인 PR(#91) 이후**: `cd server && .venv/bin/pip install -e '.[dev]'`와 루트 `npm install`(`@supabase/supabase-js`)을 한 번 한다.

### 공용 서버 사용 규칙

`dev-server-01`은 팀이 같이 쓰고 **계정마다 CPU 3개, 메모리 `memory.high` 5 GiB 상한**이 있다. 상한에 닿으면 load가 수십까지 오르고 SSH와 VS Code가 끊긴다(10/23 load 53).

1. **렌더는 한 번에 1개.** 렌더와 pytest, typecheck를 동시에 돌리지 않는다.
2. 렌더를 많이 하는 확인 작업은 `nice -n 15 ionice -c3`, 프레임은 `/dev/shm/<계정>_<작업>`에 쓰고 해시 뒤 바로 지운다.
3. 시작 전 1분 load 16 이하, `memory.stat`의 `anon` 3 GiB 이하, `memory.current` 4.5 GiB 이하.
4. VS Code Remote 설정 `Files: Watcher Exclude`에 `**/tmp/**`, Mac 쪽 `Remote.SSH: Connect Timeout` 60.
5. **연결이 끊기면**: Mac 터미널에서 `ssh cheonan` → `uptime`. 내 렌더가 원인이면 이전 Claude부터(`pkill -u <계정> -x claude`), 그다음 렌더를 끈다. 노트북이 잠들어도 끊긴다. 다시 붙으면 Claude Code 탭을 닫고 세션 목록에서 다시 연다.
6. **git 명령은 저장소 루트(`~/Team-project$`)에서.** `server` 안에서 `git add server/...`를 치면 아무것도 안 올라간다(10/24 빈 PR 사례).
7. **터미널은 두 종류**: 맥북(`seonho@...`)과 서버(`user07@dev-server-01`). 프로젝트 명령은 서버(`ssh cheonan`)에서만 된다.

## 비용과 키 규칙

| 항목 | 상태 |
|------|------|
| ElevenLabs | 최신 사용량은 11/14 조장 확인(숫자는 이 문서에 아직 없음, 다음 할 일 17번). **Starter 플랜(10/23 가입, 첫 달 1달러, 이후 월 6달러 자동 결제)**. 10/31 추정 약 25,800자, 11/4 확인 약 28,000자(이후 사용분 차감, 사이트에서 직접 확인). 2분 안팎 영상 하나가 약 1,200~1,600자. 목소리 복제 가능. 상업 이용 조건은 약관 확인 필요. 11/5 키 재발급(잔액은 계정에 붙어 유지). 새 키는 `user_read` 권한 없음(서버 동작에는 문제없음) |
| Claude API | 선불, 누적 약 $0.2 미만(추정, 11/5 기준. 11/14 조장이 최신 사용량 확인, 숫자는 아직 없음). 기본 모델 `claude-haiku-5-5`. 흐름 B 한 편에 약 26회 호출. 11/5 키 재발급. 11/5 이후 늘어난 호출: 글자 없는 PDF 읽기(5쪽마다 1회, #129), 목차 AI(`WEB_OUTLINE_AI`를 켤 때, #148), 분량 맞추기(#111, #120) |
| OpenRouter | 20달러 크레딧 보유(11/5 기준. 11/14 조장이 최신 사용량 확인, 숫자는 아직 없음). 대본·목차는 지금처럼 Anthropic 직접 연결. **AI 도우미가 `OPENROUTER_API_KEY`로 부른다**(#156, 모델 `ASSIST_LLM_MODEL`, 사진 입력은 `cost_log`에 `image_input`, #158). 도우미 하루 한도 기본 0 = 제한 없음. 사용 기한 확인 필요 |
| Supabase | 무료 플랜. 프로젝트 `Hi_team`(production). 로그인 전용, DB는 안 씀. Google 로그인(#155), 대시보드의 Google 공급자 켜짐(11/14 조장 확인) |
| Claude Code | 세션 사용량 한도가 있다. **PR 하나마다 새 대화**, 요청문에 "답은 짧게" |
| 규모 추정 | 60장 한 편: Claude 약 $0.1~0.3, ElevenLabs 약 12,000자. 하루 한 편이면 월 약 36만 자 → 더 큰 플랜 필요 |

1. 키는 서버 루트 `.env`에만. 채팅, 스크린샷, Claude Code 대화에 붙이지 않는다. (11/5에 `.env` 편집 화면 스크린샷으로 키가 노출돼 재발급했다. **`.env`가 열린 화면은 캡처하지 않는다.**)
2. **진짜 호출은 조장 서버에서만.** 팀원 서버와 개발 환경은 mock. 공개 사이트는 자동 모드(`WEB_REAL_AUTO`)로 로그인한 사용자가 진짜 영상을 만들 수 있고, 하루 한도(`REAL_DAILY_CHARS`, `REAL_DAILY_JOBS`)와 사용자별 한도(`USER_DAILY_*`)가 걸린다. 한도는 `0`/`off`로 끌 수 있으니(#120) 공개 서버에서는 끄지 않는다. 고친 문장 미리듣기(#115)와 AI 도우미(#156)도 진짜 호출이다.
3. 진짜 호출 전에 `--dry-run`. 자동 충전은 끈다.
4. 저작권 자료는 저장소와 외부 API에 넣지 않는다. 시험 자료는 직접 만든 것만(`samples/sources/`는 가상 회사 "모래시계소프트" 자료이고, 모래톡, 모래금고, MS-GUEST 등은 지어낸 이름).
5. 올리지 않는 것: `.env`, `tmp/`, `samples/media/`, `server/uv.lock`, `.claude/`, 팀 덱 원본, 담당자가 올린 자료.

## 기업과 정한 것

| 질문 | 답 |
|------|----|
| PPT는 누가 만드나 | AI가 PPT까지 만들어 주는 방향 → **흐름 B로 구현** |
| 참고 자료 | 넣을 수 있는 구조로, 시험 자료는 우리가 임의로 준비 → 구현 |
| 수정 기능 | 우리 도구로 만든 영상을 "최근 작업"에서 다시 열어 장면 단위로 고침. 다른 곳의 mp4는 불가 |
| 영상 방식 질문에 대한 답 | 영상은 Remotion(오픈소스)으로 서버에서 직접 만들고, 외부 API는 대본(Claude)과 음성(ElevenLabs)만 |
| 시연과 리뷰 | 담당자가 공개 사이트를 써 보고 피드백 중. 실시간 검토는 어렵고, 팀이 정리해 날짜를 잡아 요청하는 방식 |

## 막힌 것 / 확인 필요

| 항목 | 상태 |
|------|------|
| Remotion 라이선스 | 미확인. 영리 기업 사용 시 유료일 수 있음. README(#106)에 "3명 이하 조직만 무료"라는 11/6 정리가 있다(법률 자문 아님) |
| ElevenLabs 상업 이용 | Starter 약관 확인 필요(Udemy 업로드 전) |
| 작업 보관 기간 | 서버는 작업 최대 100개. 수정 기능에서 다시 열기를 약속하려면 정책 필요 |
| 승인된 목차와 자료 조각 | PR #65 이후 머리말이 있는 PDF나 차트·SmartArt가 있는 PPT는 조각 id와 글이 달라져, 이미 승인한 목차가 "sources.json이 목차를 만들 때와 다릅니다"로 막힐 수 있음(승인이 `sources.json` 전체 해시를 확인하기 때문). 그 경우 목차를 다시 만들어 승인한다. 가상 회사 자료는 영향 없음 |
| 로그인 | Google 로그인은 동작한다(#155, 11/14 조장 확인). 고정 도메인(이름 있는 Cloudflare 터널)은 미구현. 공개 가입은 `AUTH_OPEN_SIGNUP`으로 열 수 있음(#93, 기본 꺼짐). 담당자·팀원 개별 계정은 안 만들고 일반 계정을 공유하기로 함 |
| 평가 방식, 서버 외부 접속 | 미확인 |

### 알려진 한계

- **목소리**: 발음 사전에 없는 한국어 활용형은 아직 어색할 수 있다(예: "넣을지"가 "넣흘지"처럼 들림). 들리면 `phrases`에 한 줄씩 추가한다. 문장 사이 쉼을 음성 편집으로 넣는 실험(break, split)은 부자연스러워서 뺐다(`tmp/pause_experiment.patch`에 보관). 씬 사이 톤 이어 주기(`ELEVENLABS_CONTEXT_CHARS`)는 기본 꺼짐. 속도는 0.95~1.05만 안전(0.77은 어색했음). 11/1에 바꾼 한국어 목소리의 영상 속 느낌은 담당자 반응 대기.
- **흐름 B**: 목차가 분량을 1~2개 넘기기도 한다(경고만). 장면 구성 첫 응답이 JSON이 아니어서 재요청되는 경우가 있다. 도입과 정리 장면은 마커 위반이면 단순화된 장면으로 대체된다. 낱말 점검은 글자가 있는지만 보므로 뜻을 뒤집은 문장은 사람이 발췌와 비교해야 한다. 설명형에는 섹션 이름 표시가 없다(섹션 구분 장면 없이 진행). **문서 안의 표는 영상과 PPT에 `| 기호 |`로 그대로 나온다(11/11부터 목차 화면 "알아 두세요"로 안내만, #122). 자료 맨 앞의 안내 문장이 장면 하나가 된다.** 분량이 짧으면(2분) 앞 섹션만 들어간다(#107). 강의 상한을 없애 5분이 약 2,160자로 사용자 하루 2,000자를 넘는다(#111).
- **흐름 A 설명형**: 작은 소제목("01 · 정의")이 fanout 가운데 상자에 나오던 문제와 한도 밖 슬라이드가 classic으로 남던 문제는 #164로 고쳤다. 문장 중간이거나 너무 짧은 조각은 여전히 classic. 예상 영상 길이(#134)는 표·도형 PPT에서 어긋난다(10장 예상 약 6분, 실제 5분 2초).
- **PPT 내보내기**: 다시 올리면 템플릿이 일부 바뀐다(callout은 lines, flow와 fanout이 서로 바뀜). 표 슬라이드는 다시 올리면 건너뛴다. 맑은 고딕에서의 실제 모양은 PowerPoint로 직접 확인 필요(서버에 글꼴 없음). LibreOffice 그림에서는 한글과 숫자 사이에 빈칸이 보인다.
- 대본: 길이 흔들림, 띄어쓰기 누락, 기존 템플릿 프롬프트에는 마커 단어 누락 방지 규칙이 없다(⑥).
- 어두운 섹션 화면과 흰 설명형 화면 사이는 컷.
- **웹**: 로그인 1단계가 있다(11/5, `AUTH_REQUIRED=1`). 설명형 스타일은 웹에서 고정이라 선택 화면 없음. 갤러리는 로그인한 사용자 기준 소유자 분리(내 작업, 관리자는 전체, 공개 지정 작업은 모두)이고, 완료된 작업을 열면 [대본 수정하기]로 다시 고칠 수 있다(README 정정 #141, 최종 화면 #118). PPT로 만들기에 분량 선택이 없다(서버 `deck_to_video`, `script_gen`에 분량 설정이 없음, 예상 길이 안내만 #134). 같은 이름 작업 구분이 어려움. 화면의 기업 로고(`src/assets/lgcns-logo.png`)는 밖에 공개하기 전에 확인이 필요하다. 담당자가 올린 자료도 서버에 저장되고 관리자는 전부 볼 수 있다. mock(소리 없음) 결과는 장면이 단조롭고 자막이 정해진 말("천천히 하나씩 짚어 볼게요")이라 어색하지만, 공개 사이트가 자동 진짜 모드이면 해당 없다.
- **로그인**: 속도 제한은 여전히 IP 기준. 목록은 상한 없음(11/25, 예전 사용자별 최근 20개). 로그아웃해도 이미 받은 서명 주소는 만료(1시간)까지 쓸 수 있다. 관리자도 사용자별 한도에 똑같이 걸린다(`USER_DAILY_*`로 조정). 한 계정을 여러 명이 쓰면 작업과 한도가 섞인다. 터널 주소가 바뀌면 담당자에게 다시 알려야 한다. 로그인을 켠 상태에서 계정이 없는 사람은 못 들어온다.
- **자막**: 흐름 B CLI에 옵션이 없다. 크기·위치 조절은 #97로 들어갔다(`image_focus`는 100% 이하·위치 0만). 자막 크기를 바꾸면 기본으로 모든 장면을 다시 만든다(#144). 화면 자막과 vtt/srt의 줄 나눔이 다를 수 있다(#97).
- **사람 검토 단계**: 목차 확인(흐름 B)과 영상 후 대본 수정(웹, 흐름 A와 B)이 있다. 대본을 **음성 만들기 전**에 확인하는 단계는 없다(지금은 끝까지 자동).
- **수정 기능**: 직접 고치면 **대본만** 바뀐다(화면 글, 표, 슬라이드 본문은 그대로). AI 도우미(#156~)는 화면 글·템플릿·사진까지 바꾸지만 한 번에 한 장면만(#159), 사진 장면이 있으면 흐름 B의 PPT 받기가 다시 만들어지지 않고 stale로 표시된다(#158). 수정이 끝난 흐름 B 작업은 목차를 다시 고칠 수 없다(`not_in_review` 409). 수정 뒤 PPT 받기는 노트만 새 대본이고, PowerPoint에서 직접 고친 PPT는 덮어쓴다. 수정 중에는 작업 `state`가 `running`이라 영상 받기가 잠긴다. 씬마다 약 30초(여러 씬을 한 번에 받는 edit가 있으면 줄일 수 있음). AI로 다시 쓰기(v2)는 AI 도우미로 구현됐다(#156~#166). 장면 사이 같은 말 반복(G3)을 막으려면 앞 장면 대본을 넘겨야 하는데, 그러면 앞 장면이 바뀔 때 뒤 장면이 다시 만들어져 비용이 연쇄하므로 수정 기능과 함께 정한다. 진짜 음성 수정은 자동 모드에서만(1회 최대 600자, 작업당 5회).
- **웹 진짜 실행**: 관리자 토큰을 넣는 화면이 없어 토큰 방식은 curl로만 쓴다(자동 모드는 화면에서 바로). 진짜 키는 조장 서버에만 있어 팀원 서버는 `real_not_configured`. 하루 상한 때문에 시험을 몇 번 하면 찬다(공개 스크립트 15,000자).
- **공개 사이트**: 무료 터널이라 주소 고정 불가(고정하려면 도메인과 이름 있는 Cloudflare 터널). 며칠 뒤 터널이 죽는 일이 있다. 서버 재부팅 때 자동 재시작 안 됨.
- **음성**: 가끔 문장 끝 높낮이가 어색하다(같은 글은 캐시 때문에 다시 만들어도 같은 소리라 글을 살짝 바꿔야 새로 만들어진다). 발음 사전은 **들어서 틀린 것만** 넣는 것을 원칙으로 한다(추측으로 넣으면 새 어색함이 생길 수 있다).
- **대본 수정 화면의 Enter**: #115에서 고쳤다(한글 조합 판정을 compositionstart/end와 keyCode 229로 보강, 완료하면 그 줄에 초점을 두고 자동 스크롤을 잠시 멈춤). 원인은 브라우저에서 재현하지 못한 채 가장 가능성 높은 동작을 막은 것이고, 11/14 조장이 처음 문제를 본 브라우저에서 다시 확인해 문제없었다.
- **테스트**: 간헐 실패 목록은 운영 메모 참고(#139로 일부 정리, 이후 더 보고됨). 서버를 끄고 다시 돌려 통과하면 flaky로 본다. 화면 테스트 `src/lib/glossarySection.test.js`(#161)는 `package.json`의 `npm test` 목록에 없어 돌지 않는다(#163 본문).
- **고친 문장 미리듣기(#115)**: 진짜 목소리는 11/14 조장이 확인했다(문제없음). 문장만 따로 읽어 억양이 조금 다를 수 있다. 앞뒤 문장 맥락(`previous_text`/`next_text`)은 아직 넣지 않았다. 과금은 11/14 조장 확인으로 문제없고, 넣을지는 다음 할 일 14번.
- **진짜로 확인하지 못한 것(PR 본문 기준)**: 발음 저장 뒤 다시 만들기의 진짜 목소리(#117), 계정 전환(#119), 10분 영상 렌더(#120), 목차 드래그 터치(#150), 되돌리기 속도(#166). (Google 로그인 #155와 AI 도우미 진짜 호출 #157은 11/14 조장 확인으로 해결) marks가 13자가 되는 경우는 여전히 버려진다(#104). `tmp/regress/baseline.json`이 낡았다(#105). 규칙을 어긴 대본 캐시 삭제는 보류(#138).
- **`RENDER_EPOCH`(#165)**: 값을 올리면 기존 작업은 첫 수정 때 모든 장면을 다시 렌더한다. 옛 지문이 남은 클립은 `renderer/src`가 바뀌기 전에 한 번 열려야 새 지문이 된다.
- **PPT 분석(PR #69)**: 중간보고 덱 원본이 서버에 없어 보고된 슬라이드(2·3·5·7·8·9쪽, "인터뷰 내용 요약", "남은 과업")는 비슷하게 만든 슬라이드로만 확인했다. 라벨 목록, 아이콘 기준, 조각 키워드 점수는 약한 기준이라 원본으로 다시 맞춰야 한다. 제목만 있는 "남은 과업" 같은 슬라이드는 여전히 다음 섹션 이름을 라벨로 단 구분 장면이 된다. `slide_image` 강조 확대 중 가장자리가 조금 잘린다. 분수 수식은 분자와 분모가 붙어 나온다. 서버에 맑은 고딕이 없어 나눔·Noto CJK로 대체해 그린다.
- **대본(PR #66 이후)**: 쉼표 없이 30자 넘게 이어지는 구간이 여전히 많다(경고만). "먼저"가 순서 없는 장면에 어색하게 붙는 경우가 있다. 마무리 장면이 목표 분량의 1.36배. 문장 사이 띄어쓰기 정리("있어요.다음으로", 4단계)는 다음 PR. 에이전트 채점(J1~J8, G1~G4)은 가벼운 모델이라 판정이 흔들리므로 코드 검사 숫자를 기준으로 본다.

## 팀 역할 (7개 영역)

| # | 영역 | 담당 | 비고 |
|---|------|------|------|
| ① | 웹 화면 꾸미기 | 이윤서 | 업로드 디자인, 문서로 만들기 화면(PR #56), 대본 수정 화면과 웹 다듬기(PR #70), 못 고치는 이유와 오류 문구·새 문장 지우기(PR #72) 완료. 11/5~11/14: 이어 재생·돌아가기와 문서 분량 맞추기(#111), 최종 영상 화면(#118), 추천 분량·예상 길이(#131~#134), 남은 시간(#137), CC 버튼(#144), 둘러보기 한 색 카드(#167) 등 완료(브랜치 이름은 `feature/ryu-test`). **다음(v1.6 후보 중 남은 것):** 스타일 선택, 자막 켜기(찬민과), 수정 후 목차 버튼·PPT 노트 안내, PPT 분량 선택(서버 설정이 먼저 필요, 예상 길이 안내는 #134) |
| ② | 영상 템플릿 + 텍스트로 PPT 만들기 | **이선호(조장)** | 설명형, 흐름 B, 목소리, 상한, 대본 수정 웹 API와 흐름 B 지원, 웹 진짜 실행(관리자 토큰과 자동 모드), 진짜 음성 수정, 발음 사전, **로그인 1단계(#91)** 완료. 11/5~11/14: AI 도우미(#156~#166), 이어 만들기, 글자 없는 PDF 읽기, 목차 AI·드래그, 나만의 용어 사전, 취소·다시 시도·썸네일·제목 저장, 한도 끄기, `RENDER_EPOCH`, Google 버튼 등 완료. 다음: 고정 도메인, PPT 분량 선택, 표 처리 |
| ③ | 수정 기능 | 임채진, 이찬민, 류한울 | **"대본 확인·수정" 하나의 기능**. 완료: 목차 직접 고치기(찬민, PR #62), 씬 하나 수정 서버 함수(채진, PR #63), 웹 API와 흐름 B 지원(조장). **11/4 배정: 수정하고 또 수정할 수 있게(한울, 완료 — 위 표), 영상 뒤로가기 버튼과 배속(채진, 완료 #116)**. 11/9: 고친 문장 미리듣기(한울, #115). 11/12~11/14: 버튼 정렬과 사용성(찬민, #135, #161). 후보: 여러 씬을 한 번에 받는 edit, 음성 전 대본 검토, 갤러리에서 다시 열기, 화면 글·템플릿 수정(`CHANGE_KINDS`, 기업 답변 뒤), 작업 보관 정책 |
| ④ | 자막 | 이찬민 | PR #57 완료(PPT로 만들기), 목차 수정 화면(PR #62)도 완료. **11/4 배정: 자막 크기와 위치 조절 — 완료(#97)**. 다음: 흐름 B에 `--subtitles` |
| ⑤ | PPT 분석 개선 | 정민서, 류한울 | PR #69 완료. **11/4 배정: 민서는 발음 수정 기능(용어사전, 등록된 단어 발음) — 완료(#94, #96)**, 로그인 서버 영상 재생 수정(#95), 사용자용 README(#110). 다음: 원본 덱으로 키워드·아이콘 기준 다시 맞추기, 제목만 있는 구분 장면 문제, 분수 수식 |
| ⑥ | 대본 품질 | 이은석 | PR #65, #66 완료. **11/4 배정: 새로고침·페이지 이탈 시 저장 버그 찾기 — 완료(#112, #113)**. 다음: "먼저"를 순서 없는 장면에 억지로 붙이지 않기, 마무리 분량, 문장 사이 띄어쓰기 정리. `script.md`의 설명형 섹션(explain_, 쉼표 규칙, guide:preview, guide:recap)은 그대로 둘 것 |
| ⑦ | 점검 보고서와 회귀 세트 | 조효빈 | PR #61 완료. **11/4 배정: 아이콘 리소스 추가, 테마와 화면 구성요소 다양화** — 아이콘 271개(#98), `explain_contrast`(#99), 장면 구성 프롬프트·템플릿 배분(#100, #102, #103), 목차 `##` 제목·짝 문단(#107, #108), 테마(색) 다양화(11/14 확인) 완료. 다음: PR #69 뒤 회귀 기준 `--update`, 문서로 만든 결과도 보고서로 |

겹치는 파일: `Scene.tsx`, `types.ts`, `templates.py`(②④⑤), `lecture.py`(③④), `script.md`와 `script_gen.py`(②⑥), `src/`(①③⑦ 및 로그인 PR이 바꾼 `App.jsx`, `api.js`, `Gallery.jsx`, `TopNav.jsx`).

## 다음 할 일

**② 조장**
1. [x] 확인과 Merge: PR #56~#66, #69, #70, #72, #89~#91, 대본 수정 웹 API(흐름 A, B), 웹 진짜 실행, 자동 진짜 실행, 발음 사전
2. [x] **로그인 1단계(#91)** 구현, 공개 서버 적용, 로그인 시험
3. [x] **`WEB_ADMIN_TOKEN`과 `AUTH_URL_SECRET` 교체 후 서버 다시 켜기**(11/5 노출), 옛 ElevenLabs·Anthropic 키 삭제 — 11/14 조장 확인: 교체와 삭제 모두 문제없음(교체한 날짜는 이 문서에 없음)
4. [ ] 담당자(강민서 팀장님)에게 로그인 안내(일반 계정 공유, 주소가 바뀔 수 있음)와 리뷰 일정 요청. 목소리 반응이 나쁘면 후보 비교(`voice_try.py`) 다시, 속도·안정성 조정
5. [ ] 팀원 PR 확인과 Merge(`bash tmp/check_pr.sh <PR번호>`, Merge 뒤 `bash tmp/after_merge.sh`). 로그인 PR이 건드린 파일은 `git merge origin/main`을 안내
6. [x] **PPT로 만들기에도 진짜 실행 연결**(같은 `real_run.py`, 흐름 중립 어댑터) — 11/14 조장 확인: 새 PPT 작업의 자동 진짜 실행 문제없음
7. [ ] 발음: 영상을 들으면서 틀리게 읽히는 낱말을 모아 한 번에 사전에 추가(들어서 확인한 것만). 발음 수정 기능(#94, #96)과 나만의 용어 사전(#152~#154)은 병합됨. #94 본문의 "일레븐랩스"가 진짜 목소리로 맞게 들리는지 확인
8. [x] **AI로 다시 쓰기(v2)**: AI 도우미로 구현(#156~#160, #162, #163, #166). 관리자 장치 뒤가 아니라 키가 있으면 모든 사용자가 쓰고 하루 한도 기본 0(제한 없음). 11/14 조장 확인: 공개 서버에서 켜져 있고 `ASSIST_LLM_MODEL` 문제없음
9. [ ] **PPT로 만들기 분량 선택**: 서버(`deck_to_video`, `script_gen`)에 분량 설정이 없다. 방법을 정해서 윤서에게 알린다
10. [ ] 문서의 **표 처리**(`|` 기호), 안내 문장이 장면이 되는 문제
11. [ ] 터널 고정 주소(도메인 + 이름 있는 Cloudflare 터널) → 서버 재부팅 때 자동 재시작(linger). 구글 로그인은 #155로 들어가 11/14 동작 확인
12. [ ] 효빈에게 PR #69 뒤 회귀 기준 `--update` 알림(#105 본문에도 `tmp/regress/baseline.json`이 낡았다고 적힘), 빈 브랜치 `feature/script-gen-eval-test` 삭제. 원격 `feature/eunseok-marker-order`도 같은 내용이 #89로 main에 들어갔으니 삭제 가능(`git cherry` 결과 `-`)
13. [ ] ~~대본 수정 화면 Enter 원인 확인~~(#115로 해결, 11/14 조장 브라우저 확인), `test_api.py` 등 간헐 실패 정리(#139로 일부, 운영 메모의 목록 참고), 설명형 섹션 이름, 흐름 B 한 명령, AI 이미지(OpenRouter) (선택)
14. [ ] 고친 문장 미리듣기(#115): 진짜 목소리 확인은 끝남(11/14 조장, 문제없음). 남은 것은 앞뒤 문장 맥락(`previous_text`/`next_text`)을 넣을지 결정(과금은 11/14 조장 확인 문제없음, 넣으면 이웃 문장이 바뀔 때 캐시를 다시 씀). 담당: 조장 결정, 구현은 한울
15. [x] 한울의 11/4 배정("바로 최종 영상 화면으로 가지 않게")은 완료로 판단(11/14 조장). [이대로 만들기] 뒤 최종 화면으로 가고, 최종 화면 [대본 수정하기]로 다시 고친다
16. [ ] `src/lib/glossarySection.test.js`를 `package.json`의 `npm test` 목록에 추가(#163 본문). `.env.example`에 빠진 이름(`SPEAK_RATE_PER_MIN`, `WEB_READ_PDF`, `REAL_DAILY_READ_PAGES`, `ASSIST_*`, `OPENROUTER_API_KEY`, `GLOSSARY_*`) 추가
17. [ ] 11/14에 확인한 것 중 숫자·이름을 이 문서에 적기: ElevenLabs 남은 글자와 Claude·OpenRouter 사용액(키·계정 정보 없이 숫자와 날짜만), 지금 간헐 실패 테스트 이름(운영 메모 목록 갱신). 담당: 조장
18. [ ] `server/core/config.py`의 `assist_llm_model` 주석 "추정한 이름. 실제 모델 ID 로 바꿔 쓴다"가 지금 운영 값과 맞는지 보고 고치기(코드 PR로 따로). 담당: 조장

**팀원 연결**: 11/4 배정은 위 "팀 추가 수정사항과 담당" 표(11/14 기준 모두 완료). 찬민은 흐름 B에 `--subtitles`와 웹 자막 켜기(윤서와), 효빈은 흐름 B 보고서와 기준 파일 공유, 은석은 대본 후속.

**코드 외**: Udemy 요건, ElevenLabs 약관(상업 이용), Remotion 라이선스(영리 사용), Starter 자동 결제 날짜 확인, 맑은 고딕 PPT를 PowerPoint로 열어 확인, 화면의 기업 로고 사용 확인. 노션 영역별 페이지(10/21 작성)는 맨 위에 10/27 최신 상태 박스를 넣었지만 본문 요청문은 낡았다(수정 기능, 대본 규칙 반영 필요). CLAUDE.md의 대본 말투 기준을 C1안으로 고친 PR(`docs/seonho-claude-md-tone`) 병합 확인.

## 결정된 사항

| 날짜 | 결정 | 이유 |
|------|------|------|
| 10/17 | 씬 단위, 강의 4분 상한, 섹션을 쪼개지 않음 | 부분 수정, 챕터 단위 **(11/8 #111로 강의 4분 상한은 없앰, 아래 참고)** |
| 10/17 | 렌더 검증은 프레임 sha256 비교 | mp4 바이트는 매번 다름 |
| 10/18 | `--allow-length-warning`: 길이만 경고 통과, 마커 위반은 중단 | 한 씬 때문에 전체가 멈추지 않게 |
| 10/21 | 웹은 항상 mock | 비용 사고 방지 (11/1 이후 공개 사이트는 자동 모드, 아래 참고) |
| 10/23 | 설명형 추가, 기존 8종 유지, 강의 하나에 색 하나(navy) | 그림과 표지 화면은 설명형에 없음 |
| 10/23 | 글 길이 한도 = 가장 작은 단계, 렌더러와 서버는 공용 예시로 같은 결과 확인 | 넘침과 두 구현의 어긋남 방지 |
| 10/23 | 전환은 덱 안 앞뒤가 설명형인지로 | 강의 조립은 다시 렌더하지 않음 |
| 10/23 | 발음은 음성으로 보낼 때만, 자막용 `timing.json` 항상 | 대본과 자막은 원래 글자 유지 |
| 10/23 | `--style` 기본 classic, 설명형은 선택 | 기존 결과 바이트 유지 |
| 10/23 | 자료 조각 id는 파일 내용 해시로 | 다시 읽어도 출처가 안 꼬임 |
| 10/23 | 목차는 사람이 `outline.md`를 고치고 승인, 승인 해시로 바뀐 목차 거절 | 확인한 목차와 쓰는 목차가 같게 |
| 10/23 | 근거 점검: 숫자, 따옴표 낱말, 영어 낱말이 인용 조각에 있는지(공백 무시, "7700번"처럼 번호 접미사는 숫자만) | AI가 지어내는 건 주로 구체적인 값 |
| 10/23 | 흐름 B는 섹션 구분 장면 없이, 도입 장면이 섹션 미리보기 | 옆으로 이어지는 전환 유지 |
| 10/24 | PPT는 고칠 수 있는 글상자, 도형, 표로. 아이콘은 하나에 도형 하나. 기본 글꼴 맑은 고딕 | 사람이 고쳐 쓰는 용도, 다시 올려도 건너뛰지 않게 |
| 10/24 | 목소리는 기존 `JBFqnCBsd6RMkjVDRZzb`, 속도 1.0, 안정성 0.7(`.env`) | 한국어 목소리와 낮은 속도(0.77)보다 자연스러움. 속도 0.7 근처는 문서상 품질 저하. **(11/1에 한국어 목소리로 교체, 아래 참고)** |
| 10/24 | 문장 사이 쉼은 음성 편집이 아니라 대본으로(쉼표 없이 30자 넘게 쓰지 않기, 설명형만, 경고만) | 오려 붙인 음성과 완전한 무음은 귀에 부자연스러움 |
| 10/24 | 한국어 발음 사전은 어절 첫머리에서만 바꿈 | 짧은 항목이 다른 낱말 안에서 몰래 바뀌는 것 방지 |
| 10/24 | 테스트는 `.env`와 셸의 설정 값을 읽지 않음 | 누구 컴퓨터에서든 같은 결과 |
| 10/26 | 웹의 문서로 만들기는 목차를 **보고 승인만**, 항상 mock | 비용 사고 방지, 직접 고치기는 다음 |
| 10/27 | 자막은 기본 꺼짐, 원래 글자(`timing.json`)로 만들어 발음 사전의 영향이 없음 | 기존 영상 불변, 자막과 음성 글자 분리 |
| 10/27 | **수정 기능과 음성 전 대본 검토를 "대본 확인·수정" 하나로** 만든다 | 서버가 하는 일이 같음(대본 수정 → 규칙 검사 → 그 장면부터 다시 → 재조립) |
| 10/27 | 점검 보고서 검토를 사람 단계에서 빼고, 점검 보고서와 회귀 세트는 "개발용 점검"으로 분리 | PPT 흐름은 PPT 자체가 목차라 별도 검토가 필요 없음 |
| 10/27 | 대본 말투는 기업 교육용으로 통일, `script.md` 기존 문구 수정을 이번에만 허용 | 숏츠 같은 비격식체가 섞여 전문성이 떨어짐 |
| 10/29 | 목차 직접 고치기 허용. 고친 줄은 "수정됨", 새 줄은 "출처 없음(직접 추가)" 표시. 고치지 않고 승인하면 결과 동일 | 틀린 목차를 영상 전에 사람이 고침 |
| 10/29 | 씬 수정은 **v1 직접 편집**부터. 대본 본문은 편집용 주소에서만, mock과 PPT 결과만. AI로 다시 쓰기(v2)와 진짜 음성 재생성은 조장 | 비용 사고 방지, 키는 조장 서버에만 |
| 10/30 | 대본 프롬프트 입력 상한 4,000자 → 5,000자 | #66의 가장 긴 프롬프트가 약 4,620자 |
| 10/30 | 말투 C1안: 도입·마무리 합니다체, 본론 해요체, 한 장면 안에서 섞지 않음. 순서 표현은 먼저/이어서/마지막으로. 검사 상한 50자, 프롬프트에는 45자 안내 | 진짜 측정에서 도입 통과, 숫자 그대로 읽힘, 회사 규칙 8/8 유지 |
| 10/30 | 표·도형 슬라이드는 원본 그림(`slide_image`)으로 살리고 기본 켜짐(`SLIDE_IMAGES=0`으로 끔) | 기업이 원한 "표와 그림도 영상에 나온다", 끄면 예전과 같아 되돌릴 수 있음 |
| 10/31 | 대본 수정 웹 API는 조장이 만든다(흐름 A, 이어서 흐름 B). 대본 본문은 `GET …/scenes`에서만 내보낸다 | 목록·상태 응답으로 대본이 새지 않게, 키가 있는 조장 서버에서 검증 |
| 10/31 | 수정이 실패해도 작업 상태를 `done`으로 되돌려 원래 영상이 계속 나가게 한다. `edit_scene.py`는 flow 중립으로 두고 API에서 처리 | 수정 실패가 영상 404로 이어지지 않게 |
| 10/31 | 흐름 B 수정 뒤 `deck.pptx`를 같은 장면 정보에서 다시 내보내 노트를 새 대본으로 | PPT와 영상 대본이 어긋나지 않게 |
| 10/31 | 웹 진짜 실행은 문서로 만들기(B)에 먼저 붙이고 공통 모듈로 만들어 A는 다음 PR. 두 단계 호출(예상 → 해시 승인), 관리자 토큰은 서버만(curl), 목차 만들기는 mock 유지, 상한은 씬 12·글자 2,500·하루 6,000자 | 비용 사고 방지, 키는 조장 서버에만, 해시로 본 숫자 그대로만 실행 |
| 10/31 | 진짜 실행에서 길이 위반만 남은 씬은 경고로 통과(`allow_length_warning`을 서버가 고정), 마커 위반은 중단 | 웹이 CLI보다 엄격해 도입 장면 11자 초과로 전체가 멈췄음 |
| 10/31 | 발음 사전은 들어서 틀린 것만 넣는다(추측으로 넣지 않음). 항목 추가에 테스트 수정이 필요 없게 한다 | 추측 항목이 새 어색함을 만들 수 있고, 팀원이 한 줄씩 추가할 수 있어야 함 |
| 11/1~11/3 | 공개 사이트는 **자동 진짜 모드**(`WEB_REAL_AUTO`)로 운영, 한도는 하루 15,000자·15회(코드 기본은 6,000자). 웹 스타일은 설명형 고정, 자막은 항상 burn | 담당자가 번거로운 승인 없이 소리 있는 영상을 바로 써 볼 수 있게. 한도로 비용 사고 방지 |
| 11/1~11/3 | 목소리를 영국 영어 낭독자에서 **한국어 목소리**로 교체(후보 3개를 직접 듣고 선택) | 담당자 피드백 "이질감이 크다" |
| 11/1~11/3 | 진짜 음성 영상도 자동 모드에서는 대본 수정 허용(고친 씬만 다시, 1회 600자, 작업당 5회, 하루 카운터에 예약) | 담당자가 영상을 만든 뒤 고쳐 볼 수 있게, 비용은 한도 안에서 통제 |
| 11/4 | 로그인은 Supabase 이메일+비밀번호 1단계만(가입 막기, 계정은 대시보드에서 직접). 구글 로그인은 고정 도메인 뒤. 마이페이지 = 갤러리(내 작업만, 관리자는 전체). 다운로드 저장은 그대로 | 갤러리에 모든 작업이 모두에게 보이던 문제, 담당자 자료 보호 |
| 11/4 | 로그인 설계: `AUTH_REQUIRED` 스위치(기본 꺼짐), ES256 JWKS 공개키 검증(service role 키 없음), 토큰 헤더 `X-Auth-Token`, 소유자 없는 작업은 관리자만, 서명 주소 1시간, 사용자별 한도 2,000자·3회, 허용·관리자 이메일은 환경변수 | 켜지 않으면 기존과 바이트까지 동일, 키와 개인정보를 코드에 두지 않음 |
| 11/4 | 담당자·팀원 개별 계정은 만들지 않고 일반 계정을 공유(관리자 계정은 공유하지 않음) | 계정 추가가 번거롭고, 관리자 계정은 전체 작업과 `real-*` 권한이 있어 공유하기엔 큼 |
| 11/5 | 로그인 #91 Merge 후 공개 서버에 `AUTH_REQUIRED=1` 적용. 노출된 키는 재발급하고 새 키 확인 뒤 옛 키 삭제. `.env`는 VS Code로 직접 고친다 | `.env` 편집 화면 스크린샷으로 키가 노출됨, 터미널 붙여넣기로 `.env`가 깨진 적 있음 |
| 11/5 | 공개 가입은 스위치(`AUTH_OPEN_SIGNUP`, 기본 꺼짐)로 두고, 켤 때는 Supabase Confirm email 필수(#93) | 계정을 대시보드에서 하나씩 만드는 번거로움, `email_verified` 위조 방지 |
| 11/8 | 강의 4분 상한을 없애 자료 하나 = 강의 1개, 고른 분량대로 길이를 맞춘다(목표 글자 180, #111) | 나뉜 강의보다 한 편이 쓰기 쉽고, 분량 선택을 지키기 위해 |
| 11/9 | 고친 문장 미리듣기는 영상에 쓰지 않는 임시 음성이라 "음성은 씬 단위"(CLAUDE.md 2번)의 예외. 문장만 부르고 하루 사용량에서 차감, 수정 5회에는 세지 않음. 영상 음성과 같은 `speech_request`(보호 영역 `server/pipeline/scene.py`)를 쓴다(#115) | 씬 전체(약 250자)보다 문장(약 40자)이 싸고, 미리듣기와 영상 목소리가 어긋나지 않게 |
| 11/9 | 팀원 피드백으로 미리듣기의 [반영] 단계와 고치지 않은 문장의 원래 음성 듣기를 뺐다. 고친 문장은 완료하면 바로 [이대로 만들기]에 들어가고 듣기는 선택(#115, 032c3bf) | 수정 흐름이 길어지지 않게 |
| 11/11 | 비용 한도는 `0`/`off`로 끌 수 있고 설정하지 않으면 기존 값(#120) | 긴 영상과 시험을 막지 않으면서 기본은 안전하게 |
| 11/11 | 장면당 핵심 내용은 최대 3개, 넘으면 버리지 않고 나눠서 재요청(#121) | 내용이 빠지지 않게 |
| 11/12 | 이어 만들기는 목차를 새로 전체 다시 만든다(A안, #125). 글자 없는 PDF는 자동 모드에서만 AI로 읽는다(#129) | 단순한 흐름, 비용은 자동 모드 한도 안에서 |
| 11/13 | 목차 AI(`WEB_OUTLINE_AI`)는 기본 꺼짐, 실패하면 규칙 목차로 대신(#148). 사용자가 직접 고친 대본에는 표시 글자를 적용하지 않는다(#153) | 기존 동작 유지, 사람이 쓴 글 존중 |
| 11/13 | AI 도우미는 OpenRouter로 부르고 화면에 모델·회사 이름을 보이지 않는다. AI로 다시 쓰기(v2)를 이것으로 대신한다(#156, #157) | 크레딧이 있는 OpenRouter 활용, 10/29·10/31 결정("v2는 조장, 미정")을 대체 |
| 11/14 | 한울의 11/4 배정("수정하고 또 수정할 수 있게")은 최종 영상 화면 [대본 수정하기] (#118)로 완료로 본다. [이대로 만들기] 뒤 최종 화면으로 가는 흐름은 유지 | 조장 판단 |
| 11/14 | 렌더 캐시 지문은 `renderer/RENDER_EPOCH`로 관리하고 기존 템플릿 모습이 바뀔 때만 올린다(#165). 도우미 되돌리기는 클립 복원으로 렌더 0회(#166) | 렌더러를 고칠 때마다 모든 작업이 다시 렌더되던 문제 |

## 팀 협업 규칙

1. **main에서 작업하지 않는다.** `git checkout main`, `git pull`, 새 브랜치 `feature/이름-내용`.
2. 의존성이 바뀌면 `cd server && .venv/bin/pip install -e '.[dev]'`, `cd renderer && pnpm install`, 루트 `npm install`.
3. 작업 중 main이 바뀌면 `git fetch origin` 후 `git merge origin/main`. **force push 금지.**
4. **commit 전 `git status`, `git add .` 금지(경로 지정), 저장소 루트에서.** VS Code의 파란 Commit 버튼은 누르지 않는다.
5. PR은 올리고 Merge는 조장. Merge 후 `git checkout main`, `git pull`, `git branch -d`.
6. **Claude Code**: PR 하나마다 새 대화, "계획부터", 보호 테스트(골든, 프롬프트 해시 30개, `test_three_item_compat`, `test_templates`, `test_cues`, `test_pptx_parse`, 렌더러 프레임 해시)가 깨지면 멈추고 보고. 보고의 숫자는 직접 확인. 요청문에는 읽을 파일 목록, "main이면 멈춰", 보호 영역(`server/pipeline`, `prompts`, `core`, `providers`, `renderer`, `docs/Handoff.md`) 금지, 키 값 출력 금지, `--llm real`·`--tts real` 실행 금지, `git commit` 금지, 끝나면 보고 형식(바뀐 기존 테스트와 이유, pytest 2번 연속, 보호 영역 diff 없음, 키 유출 검사)을 넣는다.
7. 렌더러를 고칠 때는 편집 전에 기준 프레임 해시를 저장.
8. `script.md`는 기존 섹션을 바꾸지 않고 끝에 새 섹션만 추가.
9. 렌더하는 작업은 공용 서버 사용 규칙을 요청문에 넣는다.
10. 진짜 호출은 커밋 전에 한 번 돌려 본다. 실제로 돌려야만 나오는 문제가 있다(10/23 도입 장면 마커 부족).
11. **Handoff.md는 조장만 수정한다.**
12. **팀원 PR을 합치기 전**: GitHub의 Files changed에서 보호 영역(`prompts`, `core`, `providers`, `.env`, `tmp/`)이 안 바뀌었는지 보고, 서버에서 그 브랜치로 `pytest`와 필요한 웹 검사(`npm test`, `lint`, `build`)를 돌린 뒤 `main`으로 돌아온다(`bash tmp/check_pr.sh <PR번호>`로 한 번에 가능, `[확인 필요]`는 예상된 변경이면 넘어감). 확인한 커밋 번호가 PR의 마지막 커밋과 같은지 본 뒤 Merge.
13. **PR 브랜치 이름이 필요하면** PR 화면의 "from" 옆 이름을 보거나 `git for-each-ref --sort=-committerdate refs/remotes/origin --format='%(committerdate:short) %(authorname) %(refname:short)' | head`로 찾는다. 이미 Merge된 브랜치는 `git diff --stat origin/main...<브랜치>`가 비어 있다.

---

## 작업 로그

### 2026-11-05 ~ 11-14 (팀 전체, PR #93~#167, #174. v1.7은 류한울이 GitHub 기록으로 정리)
- 11/5~11/7: 공개 가입 스위치(#93), 발음 수정 기능과 로그인 서버 영상 재생 수정(민서 #94~#96), 자막 크기·위치(찬민 #97), 아이콘·`explain_contrast`·장면 구성 프롬프트(효빈 #98~#100, #102, #103, #107, #108), marks 보정(#104, #105), README(#106, 민서 #110), `explain_checklist`(#109), 대본 수정 이어 재생·문서 분량 맞추기(윤서 #111, #101은 #111로 대체해서 닫음)
- 11/8~11/9: 새로고침·뒤로가기 유지(은석 #112, #113), 로그아웃 실패 보완(윤서 #114), 고친 문장 미리듣기와 Enter 수정(한울 #115, 팀원 피드백으로 반영 단계 뺌)
- 11/11~11/12: 재생바(채진 #116), 낡은 씬 다시 만들기(#117), 최종 영상 화면(윤서 #118), 계정 전환·오류 문구(#119), 한도 끄기(#120), 장면 나누기(#121), 알아 두세요(#122), PPT 카드 변환(#123, #124), 이어 만들기(#125, #126), 글자 없는 PDF 읽기(#127~#129), 분량 안내(#130), 추천 분량·예상 길이(윤서 #131~#134), 버튼 정렬(찬민 #135)
- 11/13: 팀 피드백 반영(#136), 남은 시간·CC 버튼(윤서 #137, #144, #145), 코드 리뷰 묶음(#138~#143, #146, #147), 목차 AI·드래그(#148, #150, #151), 장면 시간 구간(#149), 나만의 용어 사전(#152~#154), Google 버튼(#155), AI 도우미(#156~#160)
- 11/14: 대본 수정 사용성(찬민 #161), 도우미 되돌리기(#162, #163, #166), PPT 라벨 제목(#164), `RENDER_EPOCH`(#165), 작업 중 알림·둘러보기 카드(윤서 #167), 남은 시간 문구 해요체 통일(한울 #174)

### 2026-11-05
- **로그인 1단계(PR #91)** 구현(Claude Code, 브랜치 `feat/auth-login`), Merge, 공개 서버에 적용(`AUTH_REQUIRED=1`). Supabase JWT Signing Keys가 ES256(ECC P-256)인 것과 JWKS 200 확인. `.env`에 로그인 변수 추가
- 터미널 붙여넣기가 꼬여 `.env`가 여러 번 깨짐(중복 줄, 숨은 문자로 `SUPABASE_URL` 길이 81). 백업(`tmp/env.bak2`~`env.bak5`)과 VS Code 직접 편집으로 복구. 이후 `.env`는 VS Code로 고치기로 함
- 관리자 계정과 일반 계정으로 로그인 시험: 관리자는 전체 작업 4개, 일반 계정은 마이페이지 비어 있고 공개 예시 2개만 보임(소유자 분리 확인). 예시 작업 `afc1243e…`, `4bb2130a…`를 `assign_owner … public`으로 공개
- `.env` 편집 화면 스크린샷으로 키 값이 노출돼 Anthropic·ElevenLabs 키 재발급, 서버 재시작 후 영상 생성 확인(Anthropic 200, ElevenLabs voices 200, `user_read` 권한 없음). `WEB_ADMIN_TOKEN`과 `AUTH_URL_SECRET` 교체는 남음
- 담당자·팀원은 일반 계정 공유로 결정. Handoff v1.6 작성

### 2026-11-01 ~ 11-04
- 자동 진짜 실행(`WEB_REAL_AUTO`)과 하루 한도, 진짜 음성 영상의 대본 수정, 웹 스타일 설명형 고정, 자막 burn 고정
- 목소리를 한국어 목소리로 교체(후보 3개를 직접 듣고 선택), 발음 사전 보강
- 마커 순서 허용(#89), 담당자 문서의 `internal_error` 수정(#90, 긴 낱말 2줄 규칙, `scenes_gen_failed` 안내)
- 공개 사이트(`publish.sh auto`, Caddy + Cloudflare 무료 터널)로 담당자가 사용해 보고 피드백. 팀 추가 수정사항을 정하고 담당을 나눔(11/4)

### 2026-10-31 (이어서)
- PR #72(윤서, 못 고치는 이유·오류 문구·새 문장 ×) 확인과 Merge
- **웹 진짜 실행 구현과 직접 확인**: 예상 → 틀린 해시 거절 → 승인 → 3분 30초 만에 진짜 영상, 예약 1,596자. 첫 시도는 도입 장면 길이 11자 초과로 `script_gen_failed`(음성 전이라 환불), 길이 경고 통과를 서버에 고정한 뒤 성공. 시험 중 터미널 변수가 섞여 작업을 두 번 만든 일이 있어 스크립트(`tmp/real_test.sh`)로 바꿈
- 소리를 들어 보고 발음 사전에 `7700`(칠칠백으로 읽힘)과 `넣` 활용형 추가, 높낮이는 모델 편차라 기록만
- 대본 수정 화면 Enter 건은 보류


### 2026-10-30 ~ 10-31
- PR #69(PPT 분석 개선)를 팀 덱 `api_adult`로 확인하고(10장 → 12씬, 건너뜀 0장) 영상으로 표·도형 슬라이드를 직접 봄, Merge
- PR #70(대본 수정 화면, 윤서) 확인과 Merge, 서버 API가 없어 "작업을 찾을 수 없습니다"가 뜨는 것까지 확인
- 대본 수정 웹 API(흐름 A)와 흐름 B 지원을 직접 구현하고 서버와 화면을 켜서 확인: good_deck 씬 2개 수정, 문서 영상 씬 1 수정, `deck.pptx` 노트 갱신
- 시험 중 알게 된 것: 서버를 다시 켜지 않으면 옛 코드로 돌아 `flow_not_supported`가 나옴, `pytest`가 켜진 서버와 겹치면 가끔 실패(1회, 재현 안 됨), 명령의 자리 표시를 그대로 입력하지 않기
- 윤서 님에게 수정 화면 문구 두 가지를 요청하고 답을 받음


### 2026-10-28 ~ 10-30
- 점검 보고서와 회귀 세트(PR #61), 목차 직접 고치기(PR #62, 화면에서 직접 확인), 씬 하나 수정 서버 기능(PR #63, 기존·설명형·자막에서 직접 확인) 확인과 Merge
- 프롬프트 상한 5,000자(PR #64, 테스트 3개 기준값 갱신), 추출 개선(PR #65), 대본 품질(PR #66, 진짜 Claude로 main과 이후를 같은 목차로 측정) 확인과 Merge
- 수정 기능 범위 정리(웹 API는 채진, 화면은 윤서, AI로 다시 쓰기와 진짜 음성은 조장), 은석 님 말투 질문 답
- CLAUDE.md 대본 말투 기준을 C1안으로 갱신(PR 병합 확인 필요)

### 2026-10-26 ~ 10-27
- 웹: 문서로 만들기 화면과 서버 API, 갤러리, 업로드 화면 디자인(PR #56) 확인과 Merge
- 자막: 자막 파일과 화면 자막(PR #57) 확인(진짜 목소리로 싱크 확인)과 Merge
- 구조 그림 Workflow v0.4와 Workflow.md 갱신. 수정 기능과 대본 검토를 하나로, 점검 보고서는 개발용 점검으로
- 대본 말투 개선 요청 접수(은석), 브랜치로 진행

### 2026-10-23 ~ 10-24
- 흐름 A에 설명형 스타일(`--style explainer`), 아이콘 자동 선택
- 흐름 B: 참고 자료 읽기, 목차와 사람 승인, 목차로 장면과 영상, PPT 내보내기
- 흐름 B 진짜 실행으로 회사 규칙 8/8, 첫 실행의 도입 장면 실패를 찾아 고침
- ElevenLabs Starter 가입, 목소리 피드백 수집
- 목소리 설정 도구와 비교 도구, 쉼 실험(제외), 대본 쉼표 규칙, 테스트 `.env` 격리, 한국어 발음 사전. 최종 목소리 결정

### 2026-10-22 ~ 10-23
- 역할 7개 영역, 노션 가이드. 설명형 렌더러 5종, 아이콘 226개, 전환. 서버 등록, 발음 사전, 렌더 설정. 공용 서버 부하 사고와 규칙

### 2026-10-17 ~ 10-21
- 파이프라인 뼈대, 기존 템플릿 8종, 진짜 대본과 음성 연결, `deck_to_video`, 웹, 팀 덱 실제 시험