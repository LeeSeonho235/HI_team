# fixtures

서버 없이 템플릿을 만들 때 쓰는 props 예시. 서버가 렌더러에 넘기는 props 와 같은 모양이다 (타입: `src/types.ts`).

```bash
pnpm make-wav                                              # public/audio/test.wav 생성 (git 제외)
npx remotion studio src/index.ts                           # Studio 에서 Props 에 fixtures/*.json 내용을 붙여 넣기
npx remotion still src/index.ts TitleBullets out.png --props=fixtures/title_bullets_4.json --frame=45
```

- 강조 대상 id 는 `e1..eN`. `cues` 의 `target` 이 이 id 와 같으면 그 항목을 강조한다.
- 항목 수 범위는 `server/media/templates.py` 의 표가 기준이다: title_bullets 1~4, image_focus 0~3(+그림), steps 2~4, cards 2~4, section_title 0 (+선택 label). `big_statement` 1, `definition` 2, `checklist` 2~4 는 렌더러(R1)에만 있고 서버 계약에는 아직 없다 (S1 에서 추가).
- `image_focus_*.json` 은 시험용 그림을 `public/images/fixture_*.png` 에서 읽는다. 그림은 우리가 생성한 단색 도형 png 이고 git 에는 없으니 먼저 `pnpm make-images` 로 만든다 (외부 이미지·저작물은 쓰지 않는다).
  `npx remotion still src/index.ts Scene out.png --props=fixtures/image_focus_3.json --frame=48` (컴포지션 `Scene` 은 `template` 으로 레이아웃을 고르고, `TitleBullets` 컴포지션도 그대로 있다).
- `image_focus_0`(그림만), `image_focus_3`(캡션 3개), `image_focus_wide_2`(가로로 긴 그림 1716×362, stack 레이아웃), `image_focus_wide_small_2`(858×181 작은 가로 그림, 확대 상한 확인), `image_focus_portrait_1`(세로로 긴 그림).
- `Scene` 컴포지션은 마지막 8프레임에 페이드 아웃을 얹는다(`TitleBullets` 컴포지션에는 없다). 프레임 해시 비교는 이 차이를 감안한다.
- `steps_2/3/4`, `cards_2/3/4`, `section_title`(라벨 있음), `section_title_nolabel`. `steps_4`와 `cards_4`는 15자 키워드(공백 없는 것 포함)를 넣은 줄바꿈 최악의 경우다.
- 샘플 강의(`samples/templates_example.json`)가 읽는 그림은 `pnpm make-images ../samples/media` 로 만든다 (git 제외).
- `Scene` 컴포지션은 `theme`(팔레트 ID, 선택)를 받는다. 생략하면 기본 팔레트(버건디).
- 새 템플릿의 fixture 는 그 템플릿을 구현하는 PR 에서 함께 추가한다.
- `big_statement_1`(짧은 문장), `big_statement_worst_1`(띄어쓰기 없는 한글 40자), `big_statement_worst_spaced_1`(띄어쓰기 있는 40자): 큐 e1 하나.
- `definition_2`(보통), `definition_worst_2`(용어 15자 + 정의 45자): 큐 e1 용어, e2 정의.
- `checklist_2/3/4`, `checklist_worst_4`(24자 항목 4개): 큐가 시작되면 칸에 체크가 그려지고 유지된다. 이 세 템플릿의 글자 크기는 글자 수 단계 함수이고 한도는 big_statement 40, definition 용어 15·정의 45, checklist 24다 (최악 fixture PNG 로 확인한 시작값).
- `title_bullets_2`(항목 2개), `title_bullets_worst_4`(15자 항목 4개): 세로 밀도 개선(D3) 측정용. `title_bullets` 의 `Scene` 경로는 `layouts/TitleBulletsV2.tsx`, `TitleBullets` 컴포지션 ID 는 기존 레이아웃을 쓴다.
- 설명형(explainer) `explain_lines`, `explain_fanout`: 렌더러에만 있고 서버 계약에는 아직 없다(`Scene.tsx`의 `LAYOUTS`가 아니라 `src/explainer/layouts.tsx`의 `EXPLAINER_LAYOUTS`, 서버 PR에서 합친다). 글 길이 한도는 글자 수가 아니라 줄 수이고, 글자 크기는 단계 중 들어가는 가장 큰 값, 계약 한도는 가장 작은 단계로 들어가는지다(`src/explainer/textBudget.ts`, 규칙과 예시 표는 `docs/Architecture.md` 7장): `explain_lines` 본문 48px 에서 문장당 2줄·합계 6줄 / `explain_fanout` 중심 개념 56->48->42px 2줄(단어 중간 끊김 없이), 항목 48->44->40px 한 줄 / 제목 60px 한 줄. 아이콘은 `src/icons/lucide.ts` 허용 목록(271개, 분야와 뜻은 `src/icons/catalog.json`, 다시 만들기는 `scripts/extract-lucide.mjs`)만, 목록 밖·빈 값·`null`이면 아이콘 없음.
- `ex_lines_api_3`(API 강의 예시, 밑줄 핵심어, 경고 문장), `ex_lines_1`(아이콘 없음), `ex_lines_badicon_3`(목록 밖·빈 아이콘 이름), `ex_lines_fit_6`(합계 6줄: 공백 없는 56자 2줄, 28자 1줄 포함), `ex_lines_limit_6`(한도에 딱 맞음: 공백 없는 64자 2줄, 32자 1줄, 한 글자만 더해도 거절), `ex_lines_over_7`(합계 7줄, 서버 계약에서 거절될 입력: 렌더러는 40px 로 줄여 덜 넘치게만 한다).
- `ex_fanout_api_3`(중심 "API" -> 날씨 앱, 지도, 결제), `ex_fanout_2`, `ex_fanout_longhub_3`(띄어쓰기 없는 12자 중심 개념 -> 42px 한 줄), `ex_fanout_fit_4`(12자 중심 개념, 14자 항목 -> 44px), `ex_fanout_limit_4`(가장 작은 단계에 딱 맞음: 12자+11자 중심 개념 42px 2줄, 16자 항목 40px), `ex_fanout_over_4`(13자 낱말 중심 개념: 42px 에서도 한 줄에 안 들어가 서버 계약에서 거절될 입력).
- 설명형 2차 `explain_table`(체크 표), `explain_flow`(흐름), `explain_callout`(강조): 마찬가지로 `EXPLAINER_LAYOUTS`에만 있다. 한도 함수는 `tableStep`, `flowStep`, `calloutBadgeStep`, `calloutStep`(규칙과 예시 표는 `docs/Architecture.md` 7장).
- `ex_table_api_3`(REST·GraphQL·gRPC 비교, 칸 체크·엑스·빈칸), `ex_table_limit_4`(가장 작은 단계에 딱 맞음: 행 이름 15자 40px, 열 이름 6자 32px), `ex_table_over_4`(행 16자, 열 7자: 서버 계약에서 거절될 입력), `ex_table_longword_2`(띄어쓰기 없는 13자 행 이름, 9자 열 이름 2개, warn 행의 엑스는 빨강).
- 글 칸 표(`texts`, cells 대신 칸마다 짧은 글): `ex_table_text_numbers_3`(영상 제작 한도 12장면·5번·3편, 숫자 강조), `ex_table_text_long_2`(숫자로 시작하는 칸이 두 줄이라 장면 전체에서 숫자 강조가 꺼짐), `ex_table_text_long_3`(열 3개, 30MB·100장까지 등 숫자 강조와 글 칸 섞임), `ex_table_text_long_4`(열 4개, 행 4개). 숫자 강조(`numberEmphasis`)는 표시만 바꾸고 계약 계산(`tableTextStep`)은 그대로다: 숫자로 시작하는 칸이 모두 숫자 폭 1.25배로 셌을 때 한 줄에 들어가야 켜고, 하나라도 넘으면 그 장면 전체를 평소처럼 그린다. 4행 fixture 는 마지막 행이 다 나온 뒤인 160프레임에서 본다.
- `ex_flow_api_3`(앱 -> 서버 -> 데이터베이스, 아이콘), `ex_flow_limit_4`(4단계 40px 2줄, 7자 낱말, 마지막 단계 warn), `ex_flow_over_4`(8자 낱말: 거절될 입력), `ex_flow_longword_2`(띄어쓰기 없는 12자 단계 2개, 아이콘 없음).
- `ex_callout_warn_2`(`badge` "주의", `tone` warn, 문장 2개와 밑줄), `ex_callout_info_1`(`badge` "중요", `tone` 생략 = info), `ex_callout_limit_2`(라벨 12자 64px, 문장 64자 x 2 = 48px 4줄), `ex_callout_over_2`(라벨 13자, 문장 65자: 거절될 입력, 40px 로 덜 넘치게만), `ex_callout_longword_1`(띄어쓰기 없는 긴 낱말 문장). 강조 라벨은 `label`(제목 위 섹션 라벨)이 아니라 `badge` 키다.
- 설명형 `explain_contrast`(전/후 비교, `src/explainer/ExplainContrast.tsx`): 왼쪽 잘못된 예(e1, 회색 테두리, 옅은 회색 배경) → 가운데 화살표 → 오른쪽 올바른 예(e2, 포인트 색 테두리, 포인트 색 8% 배경). 칸 라벨 `labels`(마커 없음, 없으면 "잘못된 예"/"올바른 예", 40px 한 줄)와 아이콘(없으면 `x`/`circle-check`). 한도 함수 `contrastStep`(48→44→40px, 글 폭 688px, 칸마다 3줄, 단어 중간 끊김 없이)·`contrastLabelStep`(글 폭 604px 한 줄). 상자 높이는 3줄 기준 고정 332px(위 462, 아래 794, 막대 아래 816 — 그려진 마지막 줄 y 815).
- `ex_contrast_api_2`(비밀번호 보관, 라벨·아이콘 기본값), `ex_contrast_icons_2`(자리 비울 때, 라벨 "이러면 위험"/"이렇게", 아이콘 monitor/lock), `ex_contrast_box_2`(무거운 상자 들기, 아이콘 x/circle-check), `ex_contrast_limit_2`(가장 작은 단계에 딱 맞음: 62자·60자 문장이 40px 3줄, 라벨 14.4em·13.9em), `ex_contrast_over_2`(왼쪽 40px 4줄: 서버 계약에서 거절될 입력, 상자 밖은 잘림), `ex_contrast_longword_2`(띄어쓰기 없는 "Windows+L화면잠금단축키" → 40px), `sub_lift_80_contrast_2`(`ex_contrast_limit_2` + 자막 최대 `scale 0.8, lift 70`, 2줄 자막: 내용 아래 끝 815, 2줄 띠 윗변 867, 겹치지 않음).
- 설명형 `explain_checklist`(체크리스트, `src/explainer/ExplainChecklist.tsx`): 제목 아래 확인 항목 3~5개(`bullets`, 선택 필드 없음)가 자기 큐 시각에 위에서 아래로 하나씩 나타나고, 8프레임 뒤 항목 앞의 빈 동그라미가 포인트 색 `circle-check` 로 켜진다(10프레임). 한도 함수 `checklistStep`(48→44px, 글 폭 1360px, 항목당 2줄·합계 7줄, 넘으면 40px). 항목 간격 28px. 파일: `ex_checklist_meeting_4`(4개 1줄), `ex_checklist_min_3`(3개), `ex_checklist_limit_5`(5개 합계 7줄 48px), `ex_checklist_44_5`(48px 에서 3줄이던 항목이 있어 44px), `ex_checklist_over_5`(합계 9줄: 서버 계약에서 거절될 입력, 40px 로 덜 넘치게만).
- 설명형 장면 사이 전환(`src/explainer/SlideTransition.tsx`): 설명형 5종은 기본으로 씬 시작 0~16프레임에 내용 전체가 오른쪽에서 밀려 들어오고(17부터 제자리), 마지막 18프레임(`N−18..N−1`)에 왼쪽으로 밀려 나간다(거리 1920px, 곡선 sin, 배경 흰색 고정). 밀려 나갈 때는 끝 8프레임 페이드 아웃을 쓰지 않는다. 그래서 `ex_*` 의 프레임 해시는 이 두 구간이 전환 전과 다르고, 그 사이 프레임은 같다. `slideIn: false` 면 제자리에서 시작(전환 전과 같음), `slideOut: false` 면 기존 페이드 아웃.
- `ex_flow_api_3_noslide`(`ex_flow_api_3` + `slideIn`·`slideOut` false: 전환 전 `ex_flow_api_3` 과 프레임까지 같아야 한다), `ex_lines_api_3_inonly`(`ex_lines_api_3` + `slideOut` false: 들어오기만, 끝은 페이드 아웃).
- 자막(`src/subtitle/Subtitle.tsx`, props `subtitles: [{start, end, lines}]`, 씬 기준 초, 서버가 나눈 1~2줄을 그대로 그림): `sub_title_bullets_3`(1줄 0.2~2.0초, 2줄 2.0~5.2초), `sub_big_statement_1`(진한 배경 위 25자+26자 2줄), `sub_section_title`(어두운 배경 1줄), `sub_ex_lines_api_3`(설명형 전환 중에도 자막은 제자리). `subtitles`가 없거나 비어 있으면 기존 fixture 와 프레임이 같다.
- 자막 크기(`subtitleStyle: {scale}`, 0.8~1.4, 없으면 1): 글자·줄 높이·안쪽 여백·모서리에 배율을 곱하고 아래 여백 28은 그대로다. 1줄 띠 윗변 = 1080 − 28 − 84 × 배율(0.8 → 984.8, 1.0 → 968, 1.2 → 951.2, 1.4 → 934.4). 서버가 1을 넘으면 한 줄 글자 수를 floor(34 / 배율)로 줄인다. `sub_scale_{80,100,120,140}_fanout_4`(내용이 가장 아래까지 오는 `ex_fanout_limit_4` 위, 공백 있는 줄과 공백 없는 줄을 글자 수 상한만큼), `sub_scale_{default,80,140}_slide_image`(그림이 띠 윗변 위까지만 줄어든다), `sub_scale_{80,100}_image_focus`(그림 장면은 100% 이하만). `sub_scale_100_*`(배율 1)은 `subtitleStyle`이 없을 때와 프레임이 같다.
- 자막 위치(`subtitleStyle: {lift}`, 띠를 위로 올리는 px, 없거나 0이면 기존과 같다): 1줄 띠 윗변 = 1080 − 28 − lift − 84 × 배율, 최대 lift = floor(138 − 84 × 배율)를 5 단위로 내림(1.0 → 50, 1.4 → 20, 0.8 → 70)이라 윗변이 914 밑에 있다. 넘으면 렌더러가 최대로 자른다. `sub_lift_0_fanout_4`(lift 0 = `sub_scale_100_fanout_4`와 프레임이 같다), `sub_lift_{80,100,140}_fanout_4`(크기별 최대), `sub_lift_100_slide_image`(그림이 올라간 띠 위까지만 줄어든다).
