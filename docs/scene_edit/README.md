# 대본 수정 화면 넘겨받기 (③ 수정 기능 → ① 웹 화면)

> 2026-10-29 · 작성 임채진(③) · 받는 사람 이윤서(①)
> 이 폴더만 읽으면 화면 작업을 시작할 수 있게 정리했다. API는 구현됐다(`server/api/scene_edit.py`, 아래 표가 구현 기준). 바뀌면 이 문서를 고치고 알린다.

## 한 줄 요약

결과 영상을 보고 **씬 하나의 대본을 고치면 그 씬만 다시 만들어 강의에 반영**하는 화면이다.
서버 기능은 끝났고(CLI로 확인), 남은 것은 **웹 API(③)**와 **화면(①)**이다.

## 이 폴더

| 파일 | 내용 |
|------|------|
| `README.md` | 이 문서: 결정 사항, 역할, API 계약, 화면 명세 |
| `prototype.html` | 클릭해 볼 수 있는 시안. 브라우저로 열면 된다. 검사와 저장은 흉내만 낸다 |
| `sample_scenes.json` | `GET /api/jobs/{id}/scenes` 응답 예시. good_deck을 mock으로 만든 실제 결과에서 뽑았다(씬 3, 5는 고친 상태) |

## 이미 된 것

- `server/pipeline/edit_scene.py`: 씬 N 대본 교체 → 규칙 검사 → 그 씬만 음성(mock)과 화면 다시 → 강의 재조립. 나머지 씬은 캐시를 쓴다(`render_cache=True`)
- 원래 대본은 `edits/original_scenes.json`에 한 번 보관하고, 수정마다 `edits/scripts/NNNN.json`(전후 대본)과 `edits/history.json`(숫자만)을 남긴다
- CLI: `python -m pipeline.edit_scene <결과 폴더> --scene N --script-file F [--dry-run]`
- 테스트 43개(`server/tests/test_edit_scene.py`). 웹에서 만든 PPT 작업 폴더(`tmp/jobs/<id>`)에도 그대로 쓸 수 있다

## 결정된 것 (조장, 10/29)

1. 대본 본문은 **편집 화면용 API에서만** 보낸다. 작업 목록, 상태 응답에는 넣지 않는다(웹은 로그인이 없고 팀 안에서만 쓴다)
2. 이번에는 **사람이 직접 고치기**만 만든다: 고치기 → 검사 → 그 씬만 다시 만들기
3. **AI로 다시 쓰기는 다음 단계**다. 개발은 가짜 응답으로, 진짜 연결은 조장이 한다

## 역할

| 누가 | 할 일 | 파일 |
|------|------|------|
| ③ 임채진 | 웹 API 3개 + 작업 상태에 `edit` 필드 | `server/api/` |
| ① 이윤서 | 대본 수정 화면, 요청 함수, 스타일, 버튼 위치 | `src/components/SceneEditor.jsx`(새 파일), `src/api.js`, `src/lib/`, `src/styles.css`의 새 구획, 붙일 곳(`ResultPanel.jsx` 등) |

①은 `server/`를 고치지 않는다. API가 생기기 전에는 아래 "가짜 모드"로 개발한다.

## API 계약 (초안)

모든 응답의 오류는 지금처럼 `{"error": "<code>"}` + HTTP 상태다(`src/api.js`의 `ApiError.code`).

### 1. `GET /api/jobs/{id}/scenes` — 편집 화면을 열 때

응답은 `sample_scenes.json` 모양이다. 주요 필드:

| 필드 | 뜻 |
|------|------|
| `editable`, `reason` | 고칠 수 있는지. `false`면 `reason`: `not_done`(아직 만드는 중), `real_edit_not_supported`(등록한 예시, 그리고 자동 진짜 실행 `WEB_REAL_AUTO`가 꺼진 서버의 진짜 음성 결과. 켜진 서버는 진짜 음성 결과도 `editable: true`다). 문서로 만든 영상(흐름 B)도 이제 고칠 수 있다(`flow_not_supported`는 더 오지 않는다. 목차 확인 대기·승인 뒤 만드는 중은 `not_done`). 이때 `scenes`, `lectures`는 빈 목록이고 대본은 나가지 않는다 |
| `lectures[]` | `n`, `video_url`, `duration_sec` |
| `scenes[].items` | 강조 항목 이름. 순서대로 `e1, e2, …`. 그림이 있는 화면은 첫 항목이 `"그림"` |
| `scenes[].script` | 지금 대본(`{{e1}}` 마커 포함) |
| `scenes[].original_script`, `edited` | 처음 대본, 고친 적 있는지 |
| `scenes[].chars`, `target_chars` | 마커를 뺀 글자 수, 목표 글자 수 |
| `scenes[].lecture`, `start_sec`, `duration_sec` | 몇 강의 몇 초부터인지 |
| `scenes[].cues[]` | `{marker: "e2", t: 2.34}`: 씬 시작 후 몇 초에 그 항목이 강조되는지 |
| `scenes[].sentences[]` | `{text, start, end}`: 지금 영상 속 문장마다 씬 시작 후 몇 초부터 몇 초까지 말하는지 (씬 폴더 `timing.json`의 글자별 시각, 없으면 음성 길이로 어림, 그것도 없으면 빈 목록). 문장 나누기는 자막과 같고 긴 문장도 나누지 않는다. `text`는 마커를 뺀 문장. 화면은 **고치지 않은 문장의 원래 음성**을 이 구간만큼 영상으로 들려준다 |
| `edits.history[]` | 수정 기록(숫자만) |
| `limits` | `length_tolerance` 0.1, `max_length_ratio` 2.0, `sentence_max_chars` 50. 진짜 음성 영상이면 `real_edit_max_chars`(한 번에 새로 부를 음성 글자, 기본 600), `real_edit_max_count`(작업당 수정 횟수, 기본 5)가 더해진다 |
| `real` | 진짜 음성으로 만든 영상이면 `true` (없으면 mock 영상). 있으면 화면이 "고친 씬만 음성을 다시 만들고 그만큼 하루 사용량이 줄어요"를 알린다 |

### 2. `POST /api/jobs/{id}/scenes/{n}/check` — [검사]

요청 `{"script": "<마커 포함 대본>"}` (JSON). 저장하지 않는다.

```json
{ "ok": true, "changed": true, "chars": 187, "target_chars": 200,
  "errors": [],
  "warnings": [{ "kind": "sentence_too_long", "sentence": 3, "chars": 58, "max": 50 }] }
```

- `ok: false`면 `errors`에 이유가 있다. `changed: false`면 바뀐 게 없다(저장할 필요 없음)
- 진짜 음성 영상이면 `tts: {"mode": "real", "new_chars": 87, "exceeded": []}`가 더해진다. `new_chars`는 이 대본으로 ElevenLabs에 새로 보낼 글자(캐시에 있는 씬은 안 센다. 규칙에 맞지 않는 대본은 `null`), `exceeded`는 넘은 상한 코드 `edit_chars_exceeded`, `edit_count_exceeded`, `daily_chars_exceeded`(비면 고칠 수 있다). 호출은 하지 않는다. 하루 사용량 숫자는 싣지 않는다. mock 영상의 응답에는 `tts` 키가 없다
- 응답에 대본 문장은 없고 **숫자만** 온다. 문구는 화면이 만든다(아래 표)

### 3. `POST /api/jobs/{id}/scenes/{n}/edit` — [저장하고 이 씬 다시 만들기]

요청은 check와 같다(`{"script": ...}` 하나만, 다른 필드와 쿼리는 400). `202 {"job_id": "...", "state": "running"}`을 바로 돌려주고 뒤에서 다시 만든다(30초쯤). 바뀐 게 없으면 다시 만들지 않고 `200 {"job_id", "state": "done", "changed": false}`.

- 진행은 지금처럼 `GET /api/jobs/{id}`를 폴링한다. `state`가 `running` → `done`이 되면 `GET …/scenes`를 다시 불러 영상과 기록을 새로 고친다
- `GET /api/jobs/{id}`에 `edit: {state, scene, error}`가 추가된다(수정한 적이 없으면 키가 없다). 202를 돌려주기 전에 `running`으로 기록하므로 첫 폴링부터 보인다. 실패하면 `edit.state: "failed"`, `edit.error`에 코드가 오고 **작업의 `state`는 `done`으로 되돌아가 있다**(영상과 결과가 그대로 나간다). 대본도 고치기 전으로 돌아가 있다. 서버가 다시 켜지며 끊긴 수정은 `error: "interrupted"`
- **고치면 대본만 바뀐다.** 화면에 보이는 글(제목, 키워드)은 그대로다. 흐름 B는 성공 직후 PPT 받기 파일(`deck.pptx`)의 슬라이드 노트도 새 대본으로 다시 내보낸다(실패해도 수정은 성공, 옛 파일 유지). 수정이 끝난 흐름 B 작업은 목차를 다시 고칠 수 없다. 이 사실은 GET scenes 응답에 필드로 알리지 않는다(화면 문구는 ①과 나중에 맞춘다)

### 4. `POST /api/jobs/{id}/scenes/{n}/speak` — 고친 문장 하나 미리듣기 (스피커 버튼)

요청 `{"text": "<문장 하나, 마커 없이>"}` (JSON, 다른 필드·쿼리는 400). 응답은 **음성 바이트**다: 진짜 음성 작업은 `audio/mpeg`, mock 작업은 길이만 맞춘 무음 `audio/wav`.
헤더 `X-Speak-Mode: real|mock`, `X-Speak-Cached: 1|0`, `Cache-Control: no-store`. 영상·대본·작업 상태는 바꾸지 않는다(동기 호출, 렌더 슬롯을 쓰지 않는다).

- 목소리·설정·발음 사전(용어집 포함)은 영상과 같다. 앞뒤 문장은 넘기지 않는다(그래서 씬 안에서 읽을 때와 억양이 조금 다를 수 있다)
- 같은 글이 TTS 캐시에 있으면 호출·차감 없이 돌려준다(`X-Speak-Cached: 1`). 화면도 문장 글 기준으로 캐시해 같은 글은 다시 요청하지 않는다
- 진짜 음성 작업(자동 모드 서버만)에서 새로 부르면 **하루 사용량(`REAL_DAILY_CHARS`)에서 차감**한다(키 `<작업>:say:…`, 시작 횟수에 세지 않는다). **작업당 수정 횟수(5회)에는 세지 않는다**. 보내기 전 실패는 환불, 보낸 뒤 실패는 환불하지 않는다(대본 수정과 같다)
- 설정(`server/api/settings.py`): `SPEAK_MAX_CHARS_PER_JOB`(작업당 미리듣기 글자 합계, 기본 0 = 제한 없음, 작업 폴더 `speak_usage.json`에 글자 수만 기록), `SPEAK_RATE_PER_MIN`(IP 당 분당 요청 수, 기본 10, 캐시·mock 도 센다)
- 오류: `speak_too_long` 413(200자 초과), `speak_limit_exceeded` 400(작업당 상한), `speak_failed` 502(음성 공급자 오류), `rate_limited` 429, 그리고 check 와 같은 `scene_out_of_range`, `not_done`, `real_edit_not_supported`, `estimate_exceeded`(하루 한도, 호출 0회), `real_not_configured`
- 문장은 응답·로그·기록 파일에 남기지 않는다
- 음성 글자와 TTS 옵션은 영상 씬 음성과 **같은 함수**(`pipeline.scene.speech_request`)로 만든다. 목소리(주소), 출력 형식, 모델, 목소리 설정이 같고 글만 다른 것을 테스트로 고정했다(`test_preview_request_matches_the_video_request_except_the_text`). 결과 파일에는 `voice_id`만 남아 영상을 만든 뒤 서버 설정이 바뀌면 "수정 전"(옛 설정)과 다를 수 있지만, [이대로 만들기]도 같은 새 설정을 쓴다
- **앞뒤 문장 맥락은 아직 넘기지 않는다**: ElevenLabs 에 `previous_text`/`next_text`가 있고(공식 문서 확인 11/9) 우리 코드도 씬 사이에 쓸 수 있지만(`ELEVENLABS_CONTEXT_CHARS`, 기본 꺼짐), 공식 문서에 이 글자의 과금 여부가 없고 앞뒤 글이 캐시 키에 들어가 이웃 문장이 바뀌면 같은 문장도 다시 부른다. 과금을 키 관리자가 확인한 뒤 설정으로 넣을지 정한다 (그 전에는 넣지 않음)

### 5. `GET /api/jobs/{id}/scenes/{n}/audio` — 지금 영상의 씬 음성 파일

고치지 않은 문장과 "수정 전" 문장의 원래 음성을 듣는 데 쓴다. 화면은 이 파일을 받아 `sentences`의 구간(씬 기준 초, 씬 음성은 씬 0초부터 시작)만 재생한다. 영상을 만들 때 쓴 TTS 바이트 그대로이고(영상 속 소리는 이것을 AAC 로 인코딩하고 씬 끝을 페이드한 것), 진짜 음성 작업은 `audio/mpeg`, mock 작업은 무음 `audio/wav`. `Cache-Control: no-store`. 쿼리는 400 `unsupported_param`, 파일이 없으면 404 `scene_audio_not_found`, 그 밖에는 check 와 같은 오류. 로그인이 켜진 서버에서는 대본처럼 소유자와 관리자만 받는다(서명 주소 없음, 화면이 토큰을 실어 받는다)

**"음성은 씬 단위" 규칙(docs/CLAUDE.md 2번)의 예외인 이유**: 미리듣기 음성은 사람이 고친 문장을 [이대로 만들기] 전에 귀로 확인하는 **임시 음성**이다. 영상·작업 폴더에 저장하지 않고 영상 조립에도 쓰지 않는다. 영상에 들어가는 음성은 지금처럼 [이대로 만들기]에서 씬 단위로 다시 만든다. 씬 전체를 미리 만들면(최종 음성 캐시를 데울 수 있지만) 문장을 고칠 때마다 씬 전체 글자(약 250자)를 다시 내야 해서, 한 문장(약 40자)만 부르는 쪽이 하루 사용량을 덜 쓴다(11/9 결정, 류한울).

### 오류 코드와 문구 예시

| code | 언제 | 문구 예시 |
|------|------|------|
| `script_invalid` | 검사에서 거절(edit 요청) | 저장할 수 없어요. 검사 결과를 확인해 주세요 |
| `busy` | 다른 작업이 렌더 중(렌더 슬롯 하나, 429) | 다른 영상을 만드는 중이에요. 잠시 뒤에 다시 눌러 주세요 |
| `edit_busy` | 같은 작업을 이미 고치는 중 | 이 영상을 다시 만드는 중이에요 |
| `scene_out_of_range` | 없는 씬 번호 | 씬을 찾을 수 없어요 |
| `real_edit_not_supported`, `flow_not_supported`, `not_done` | `editable: false`인데 check/edit 요청 (`not_editable` 대신 `reason` 코드를 그대로 쓴다) | 진짜 음성으로 만든 영상은 아직 고칠 수 없어요 / 문서로 만든 영상은 아직 고칠 수 없어요 / 아직 영상을 만드는 중이에요 |
| `script_too_large` | 대본이 8192바이트를 넘음 | 대본이 너무 길어요 |
| `edit_chars_exceeded` | 진짜 음성 영상: 한 번에 새로 부를 글자 상한(600자) 초과, 호출 0회 (400) | 한 번에 다시 만들 수 있는 음성 글자 수를 넘었어요. 대본을 줄이거나 나눠서 고쳐 주세요 |
| `edit_count_exceeded` | 진짜 음성 영상: 작업당 수정 횟수(5회) 소진, 호출 0회 (400) | 이 영상은 진짜 음성으로 고칠 수 있는 횟수를 다 썼어요 |
| `estimate_exceeded` | 진짜 음성 영상: 서버 하루 글자 한도 초과, `exceeded: ["daily_chars_exceeded"]`, 호출 0회 (400) | 오늘 만들 수 있는 영상을 다 만들었어요. 내일 다시 시도해 주세요 |
| `real_not_configured` | 진짜 음성 영상: 서버에 키·보이스가 없음 (503) | 지금은 소리 있는 영상을 만들 수 없어요. 관리자에게 알려 주세요 |
| `rate_limited`, `network_error` | 지금과 같음 | 지금 화면의 문구를 그대로 쓴다 |

HTTP 상태: `script_invalid` 422, `edit_busy`와 `editable: false` 이유 3개 409, `busy` 429, `scene_out_of_range` 404, `script_too_large` 413, `edit_chars_exceeded`와 `edit_count_exceeded`와 `estimate_exceeded` 400, `real_not_configured` 503, 모양이 틀린 요청 `bad_request` 400, 알 수 없는 쿼리 `unsupported_param` 400.

### 검사 결과 `kind`

| kind | 구분 | 숫자 | 문구 예시 |
|------|------|------|------|
| `empty_script` | 거절 | | 대본이 비어 있어요 |
| `too_long` | 거절 | `chars`, `max`, `target` | 410자예요. 목표 200자의 두 배(400자)를 넘으면 저장할 수 없어요 |
| `marker_format`, `marker_duplicate`, `marker_set`, `marker_order` | 거절 | | 강조 표시가 맞지 않아요. 처음 대본으로 되돌린 뒤 다시 고쳐 주세요 (칸 나누기를 쓰면 생기지 않는다) |
| `length_out_of_range` | 경고 | `chars`, `target`, `min`, `max`, `direction` | 187자예요. 목표는 180~220자예요. 저장은 할 수 있어요 |
| `sentence_too_long` | 경고 | `sentence`, `chars`, `max` | 3번째 문장이 58자예요 (50자 권장) |

## 화면 명세 (시안 기준)

1. **들어가기**: 결과 화면에 [대본 수정] 버튼. 위치는 ①이 정한다
2. **씬 목록**: 번호, 제목, `chars/target_chars`, `수정됨`, `경고` 표시. 다시 만드는 동안은 누를 수 없다
3. **영상**: 고른 씬의 `start_sec`으로 이동해 재생
4. **대본 칸**: 대본을 강조 항목별 칸으로 나눈다
   - 칸 0 = 도입(첫 마커 앞, 비워도 됨), 칸 N = `{{eN}}` 뒤부터 다음 마커 앞까지
   - 칸 제목: `① 포장 강조 시작`처럼 `items[N-1]`
   - 저장할 때 칸을 이어 붙이며 마커를 자동으로 넣는다. 사용자는 `{{ }}`를 보지도 쓰지도 않는다
   - 칸을 누르면 영상을 `start_sec + cues[N-1].t`로 옮긴다(그 항목이 강조되는 순간)
   - 항목 칸이 비면 경고(말없이 강조만 지나감). 칸에 화면 글(`items`)이 없으면 "참고"만(저장은 막지 않음, 서버 검사에는 없음)
5. **바로 보이는 숫자**: 타자 칠 때마다 글자 수/목표, 긴 문장 수, 빈 칸 수, "저장 안 됨"
6. **[검사]** → 거절(빨강)/경고(노랑)/통과(초록). 통과해야 [저장] 버튼이 켜진다. 검사 뒤 글을 바꾸면 다시 꺼진다
7. **[저장하고 이 씬 다시 만들기]** → 진행 표시(30초쯤), 그동안 칸과 씬 목록 잠금 → 끝나면 영상 새로 고침, 기록 추가
8. **[처음 대본으로]**: `original_script`를 칸에 불러온다(검사, 저장은 따로)
9. **저장 안 하고 다른 씬이나 닫기**: 화면 안에서 "저장하지 않은 수정이 있어요 [계속 고치기] [버리고 이동]". `confirm()`은 쓰지 않는다
10. **입력하는 대로 반영 (11/9, 같은 날 줄임)**: 따라 읽기에서 문장을 고치는 동안 전체 대본과 씬 카드("문장 N개 고침", 서버에 저장된 대본과 비교한 아직 만들지 않은 수정)가 바로 바뀐다. 영상 위 자막은 바꾸지 않는다(영상 실시간 자막·배지 대신 "수정 부분 들어보기"로 방향을 바꿈). 입력 중에는 TTS를 부르지 않는다. 완료(✓·Enter)나 다른 문장·씬을 누르면 화면 안 수정본에 넣는다(서버 저장은 [이대로 만들기])
11. **문장 스피커와 반영 (11/9)**: 연필 앞 스피커. 고치지 않은 문장은 씬 음성 파일(`GET …/audio`)에서 `sentences` 구간만 잘라 재생한다(WebAudio 라 문장 끝에서 정확히 멈춘다. 영상은 멈춰 둔다). 재생은 `src/lib/voicePlayer.js` 하나가 맡는다. 가짜 모드는 원래 문장과 고친 문장을 모두 브라우저 음성으로 읽고 `#scene-edit-speak-error`로 실패 화면을 본다
12. **고친 문장 흐름 (11/9)**: 고치고 완료 → 문장 아래 줄에 [미리 듣기] → `POST …/speak` 새 음성을 **끝까지** 들으면 "들어봄"과 [반영] → [반영]을 누르면 "수정됨". 끝까지 듣지 않으면 [반영]이 생기지 않는다
    - 어느 단계든 되돌리기(↺, 새 문장은 ×)를 할 수 있고, "들어봄"에서는 다시 고칠 수 있다(글이 바뀌면 다시 [미리 듣기]). "수정됨"은 되돌린 뒤에 고친다
    - **[이대로 만들기]에는 "수정됨" 문장만 들어간다**. 반영하지 않은 고친 문장은 저장된 문장으로 되돌리고 새 문장은 빼서 보낸다(`lib/sentenceVoice.appliedScript`). 지운 문장은 들을 음성이 없어 바로 들어간다. 반영은 씬 번호와 문장 글 기준, "들어봄"은 문장 글 기준(같은 글이면 같은 음성)
    - [이대로 만들기] 아래 "반영 전 수정 N개 · 수정됨 N개", 씬 카드는 "수정됨 N개"(만들 때 들어가는 수정)와 "반영 전 N개"
    - 반영 전 수정이 있을 때 [이대로 만들기]는 "아직 반영하지 않은 수정이 N개 있어요" 확인 상자([반영한 것만 만들기]/[계속 수정하기]), [돌아가기]도 같은 제목으로 묻는다
    - 고친 문장 배지는 문장 아래 줄에 두어 좁은 화면에서도 찌그러지지 않고 문장이 줄 폭을 다 쓴다

칸 나누기 함수(시안과 같은 동작, `src/lib/`에 두고 `node --test`로 확인 권장):

```js
// "{{e1}}" 앞은 도입, "{{eN}}" 뒤부터 다음 마커 전까지가 N번 칸
export function splitScript(script, n) {
  const parts = script.split(/\{\{e[1-9][0-9]*\}\}/)
  while (parts.length < n + 1) parts.push('')
  return parts.slice(0, n + 1)
}
export const joinScript = (parts) => parts.map((p, i) => (i === 0 ? '' : `{{e${i}}}`) + p).join('')
```

good_deck 씬 7개 모두 `joinScript(splitScript(s, items.length)) === s`인 것을 확인했다. 테스트에도 이 왕복을 넣어 두면 좋다.

## 다음에 할 일 (11/9 기준, 이번 브랜치에서는 하지 않음)

- **수정 부분 들어보기 영역**: 모든 씬의 고친 문장을 모아 문장마다 [수정 전](원래 음성)·[수정 후](새 음성) 버튼. `voicePlayer`·`originalClip`·`newVoiceClip`을 그대로 쓴다
- **바뀐 부분만 이어 듣기**: 수정 후 음성을 차례로 (`voicePlayer.play(clips, {gap})`). 문장 조각은 끝 여운이 제각각이라(Architecture 5-2 끝, 10/24 실험) 조각 사이 쉼을 일정하게 넣어야 한다
- **앞뒤 문장 맥락 (`SPEAK_CONTEXT`, 넣지 않음)**: `previous_text`/`next_text` 과금 여부(공식 문서에 없음)와 캐시 키 문제를 키 관리자가 확인한 뒤 정한다 (위 4절)
- 진짜 음성 서버에서 원래 음성 구간 재생·반영 흐름을 직접 확인 (이번에는 가짜 모드와 mock·가짜 공급자 테스트만)
- **반영 전 수정이 있을 때 검사 결과 목록이 안 보일 수 있다**: [반영한 것만 만들기]로 만들다 검사에서 막히면, 검사한 대본(반영한 것만)과 화면의 대본(반영 전 포함)이 달라 `checkFresh`가 거짓이 되어 그 씬의 빨간 항목 목록이 나오지 않는다 (`SceneEditor.makeAsIs`의 `setCheck`). 검사한 대본을 함께 기억해 비교하거나, 막힌 씬의 반영 전 수정을 먼저 알려 주는 방법 중에서 정한다
- **문장을 지운 수정은 반영 없이 만들기에 들어간다**: 지운 문장은 들을 새 음성이 없어 `appliedScript`가 그대로 둔다(반영한 것으로 친다). 지운 문장도 "수정 전" 음성만 들어 보고 [반영]하게 할지 정한다

## 바꾸지 않았으면 하는 것 (기능 때문에)

- 칸 나누기 구조(마커가 깨지는 것을 막는다)
- 검사를 통과해야 저장
- 다시 만드는 동안 잠금(서버는 렌더를 한 번에 하나만 한다)
- 대본은 이 화면에서만 보여 주기

## ①이 정할 것

- [대본 수정] 버튼 위치, 결과 영역 안에서 바뀔지 / 팝업 / 전체 화면
- 색, 간격, 문구, 모바일 배치(시안은 좁으면 씬 목록이 가로로 바뀐다)
- `styles.css`의 "대본 수정" 구획(색과 크기는 기존 변수만, `.jsx`에는 쓰지 않는다)

## 개발 방법

- **가짜 모드**: API가 들어오기 전에는 `sample_scenes.json`을 돌려주는 가짜 함수로 화면을 만든다. 예: `VITE_SCENE_EDIT_FAKE=1 npm run dev`일 때만 가짜 함수를 쓰고, 기본값은 진짜 API. check는 화면의 간단한 규칙으로 흉내 내고 edit는 몇 초 뒤 성공으로 끝낸다
- **영상**: 가짜 모드의 `video_url`은 내 서버 작업 번호라 다른 사람 서버에서는 안 열린다. 자기 웹에서 good_deck.pptx를 한 번 올려 만든 작업 번호로 바꿔 쓰면 된다
- **확인**: `npm run build`, `npm run lint`, `npm test`(칸 나누기 테스트). 화면은 브라우저로 직접 확인
- **규칙**: 웹은 항상 mock. `--llm real`, `--tts real` 금지. 렌더 중에는 pytest나 다른 렌더를 돌리지 않는다(공용 서버). PR은 화면 파일만 담는다
