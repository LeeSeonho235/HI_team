---
version: 0.1
name: EduStudio-web
description: |
  PPT를 올려 강의 영상을 만드는 웹 화면의 디자인 시스템. Pinterest의 화면 문법(흰 상단 바, 큰 헤드라인,
  알약 모양 버튼, 크림색 카드, 메이슨리 카드 그리드, 필터 칩)을 빌려오고, 포인트 색은 영상 템플릿과 같은
  버건디(#A50034) 하나만 쓴다. 장식(그라데이션, 그림자, 테두리)은 거의 없고, 카드 자체가 화면을 채운다.

colors:
  primary: "#A50034"          # 버건디 — 주요 버튼, 로고, 진행 중 표시에만
  primary-pressed: "#88002b"
  primary-pale: "#f6e3ea"     # 버건디 연한 배경 (드롭존 활성, 썸네일 톤)
  on-primary: "#ffffff"
  ink: "#111111"              # 제목, 버튼 글자
  body: "#33332e"             # 본문
  mute: "#6b6b66"             # 보조 정보
  ash: "#91918c"              # 비활성 글자, placeholder
  stone: "#c8c8c1"            # 점선 테두리
  hairline: "#e5e5e0"         # 1px 구분선
  canvas: "#ffffff"           # 페이지 바탕, 상단 바
  surface-card: "#f1f1ee"     # 카드·입력·보조 버튼 바탕
  surface-pressed: "#e2e2dc"
  surface-dark: "#1f1f1c"     # 영상 플레이어 바탕
  on-dark: "#ffffff"
  thumb-1: "#f6e3ea"          # 카드 썸네일 톤 (순서대로 돌려 씀)
  thumb-2: "#e6ecf5"
  thumb-3: "#eaf1e3"
  thumb-4: "#f5eedf"
  focus: "#435ee5"
  success: "#103c25"
  success-pale: "#c7f0da"
  error: "#9e0a0a"
  warn-bg: "#fff4d6"
  warn-text: "#6b4a00"

typography:
  font: "Pretendard, Inter, -apple-system, system-ui, sans-serif"
  display: { size: 56px, weight: 700, lineHeight: 1.1, letterSpacing: -1.6px }  # 첫 화면 헤드라인
  heading-xl: { size: 28px, weight: 700, lineHeight: 1.2, letterSpacing: -0.8px } # 섹션 제목
  heading-md: { size: 18px, weight: 600, lineHeight: 1.3 }                        # 카드 제목
  body-md: { size: 16px, weight: 400, lineHeight: 1.5 }
  body-sm: { size: 14px, weight: 400, lineHeight: 1.4 }
  button: { size: 16px, weight: 600, lineHeight: 1 }
  caption: { size: 12px, weight: 600, lineHeight: 1.3 }

rounded:
  md: 16px     # 카드, 드롭존, 진행 단계
  lg: 32px     # 큰 카드(업로드 카드, 영상)
  full: 9999px # 모든 버튼, 칩, 배지, 로고

spacing: { xs: 4px, sm: 8px, md: 12px, lg: 16px, xl: 24px, xxl: 32px, section: 56px }

layout:
  nav-height: 64px
  page-width: 1200px
  focus-width: 720px     # 업로드·진행·결과 카드 폭
  grid-gap: 16px
  grid-columns: { desktop: 4, tablet: 3, mobile-landscape: 2, mobile: 1 }
---

# Design.md — 웹 화면 디자인

> v0.1 · 화면 구조는 `Wireframe.md`, 이 문서는 **보이는 모양**(색·글자·모양·컴포넌트)을 정한다.
> 실제 값은 `src/styles.css`의 `:root` 변수에 있고, 이 문서와 같아야 한다. 컴포넌트(.jsx)에는 색과 크기를 직접 쓰지 않는다.

## 1. 방향

**"Pinterest처럼 가볍게, 영상 템플릿과 같은 버건디로."**

- 흰 바탕 + 크림색 카드. 그림자·테두리·그라데이션으로 꾸미지 않는다.
- 색은 버건디 **하나**. 화면 한 구역에 버건디 버튼은 최대 1개.
- 모든 버튼·칩은 **알약 모양**. 카드는 16px, 큰 카드는 32px 모서리. 각진 요소 없음.
- 위계는 색이 아니라 **글자 크기와 굵기**로 만든다.
- 작업 목록은 줄 목록이 아니라 **카드 그리드(메이슨리)**. 카드 높이가 조금씩 달라 Pinterest처럼 엇갈린다.

## 2. 화면 구성

```
┌──────────────────────────────────────────────────────────┐
│ [LG CNS]                                                 │  ← top-nav (흰색, 고정, 아래 1px 선). 로고를 누르면 업로드 화면
├──────────────────────────────────────────────────────────┤
│        PPT를 올리면,                                        │  ← hero (업로드 화면에서만)
│        강의 영상이 돼요                                     │
│   ┌────────────────────────────────────────────┐          │
│   │  ┌ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┐  │          │  ← upload-card (32px)
│   │    여기에 .pptx를 끌어다 놓거나 [파일 선택]   │          │     + dropzone (점선)
│   │  └ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ┘  │          │
│   │                         [ 영상 만들기 ]    │          │
│   └────────────────────────────────────────────┘          │
│                                                          │
│ 둘러보기               (전체) (내 작업)                     │  ← gallery + filter-chip
│ ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐                      │
│ │      │ │      │ │      │ │      │                      │  ← pin-card 메이슨리
│ │      │ └──────┘ │      │ │      │                      │
│ └──────┘ ┌──────┐ └──────┘ └──────┘                      │
└──────────────────────────────────────────────────────────┘
```

작업을 고르면 hero가 사라지고 같은 자리에 **진행 카드** 또는 **결과 카드**가 뜬다. 갤러리는 항상 아래에 있다.

## 3. 컴포넌트

| 이름 | 모양 | 쓰는 곳 |
|---|---|---|
| `top-nav` | 높이 64px, `canvas`, 아래 1px `hairline`, 스크롤해도 위에 고정 | 모든 화면 |
| `logo` | LG CNS 로고 이미지(`src/assets/lgcns-logo.png`, 투명 바탕 · 글자 `ink`), 높이 40px | top-nav 왼쪽 |
| `hero` | 가운데 정렬, `display` 제목 | 업로드 화면 맨 위 |
| `button-primary` | `primary` 바탕, 흰 글자, 높이 48px, 알약, 좌우 20px | 영상 만들기(카드 오른쪽 아래), 다시 시도 |
| `button-secondary` | `surface-card` 바탕, `ink` 글자, 나머지 같음 | 보조 동작 |
| `button-hover-primary` | 평소엔 `button-secondary`, 마우스를 올리면 `primary` 바탕 + 흰 글자 | 파일 선택 |
| `button-disabled` | 회색 버튼은 `surface-card` 바탕 + `ash` 글자 · 버건디 버튼은 버건디 그대로 40% 흐리게 | 누를 수 없을 때 |
| `filter-chip` | `surface-card` 알약, 높이 40px · 선택되면 `ink` 바탕 + 흰 글자 | 갤러리 필터, 강의 선택 |
| `upload-card` | `surface-card` 바탕, 32px 모서리, 안쪽 32px | 업로드·진행·결과 |
| `dropzone` | 16px 모서리, 2px 점선 `stone`, `canvas` 바탕 · 끌어다 놓는 중엔 `primary` 점선 + `primary-pale` | 업로드 카드 안 |
| `pin-card` | 썸네일(16px 모서리, 높이 제각각) + 아래 제목 `heading-md` + 상태 `body-sm` `mute`. 테두리·그림자 없음 | 갤러리 |
| `pin-thumb` | `thumb-1~4` 톤을 순서대로, 안에 강의 이름을 크게. 비율은 3:4 · 1:1 · 4:5 · 2:3을 순서대로 | pin-card 위쪽 |
| `overlay-pill` | 흰 알약, `caption`, 썸네일 왼쪽 위에 겹침 | 상태(완료·진행 중), "예시 · 웹이 만든 것이 아님" |
| `stage-row` | `canvas`, 16px 모서리 · 진행 중이면 안쪽 2px `primary` 선 | 진행 카드 |
| `video-frame` | `surface-dark` 바탕, 32px 모서리 | 결과 카드 |
| `notice` | `warn-bg` / `warn-text`, 16px 모서리 | mock 모드 안내 |

- **포커스**: 키보드로 이동하면 바깥 4px `focus` 파란 링. 마우스 클릭에는 안 보인다.
- **눌림**: 버튼은 누르는 동안 한 단계 진한 색(`primary-pressed`, `surface-pressed`).
- **hover**: `button-hover-primary`(파일 선택)만 마우스를 올리면 버건디로 바뀐다. 나머지 버튼은 hover 효과 없음.
- **등장 모션**: 첫 화면 헤드라인은 두 줄이 차례로 **아래에서 32px 떠오르며 살짝(블러 2px) 선명해진다**(1.4초, 느린 감속 `cubic-bezier(0.22, 1, 0.36, 1)`, 줄 사이 0.3초). 업로드 카드가 그 뒤를 따른다. 기기에서 '움직임 줄이기'를 켠 사용자에게는 모션 없이 바로 보여 준다.
- **빈 갤러리**: 카드가 없으면 빈 썸네일 모양(옅은 크림색)을 깔고 안내 문구를 띄운다. 비어 보이지 않게.

## 4. 반응형

| 폭 | 변화 |
|---|---|
| 1024px 이상 | 갤러리 4열 |
| 768–1023px | 갤러리 3열 |
| 480–767px | 갤러리 2열, hero 제목 40px |
| 480px 미만 | 갤러리 1열, hero 제목 32px, 상단 바 버튼은 "+"만 |

## 5. 하지 말 것

- 버건디 말고 다른 강조색을 추가하지 않는다 (상태 표시용 성공·오류 색은 예외).
- 카드에 그림자나 테두리를 넣지 않는다.
- 각진 버튼, 16px·32px·알약 외의 모서리 값을 만들지 않는다.
- 예시 결과에서 **"웹이 만든 것이 아님" 표시를 빼지 않는다** (실제 기능과 혼동 방지).

## 6. 참고

- 화면 문법 참고: Pinterest 웹 (홈, 검색 결과). 이전 분석본은 백업 폴더에 보관.
- 폰트: Pretendard (OFL, 상업 이용 가능) — 영상 템플릿과 같은 폰트.
