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
