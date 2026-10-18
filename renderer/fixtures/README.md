# fixtures

서버 없이 템플릿을 만들 때 쓰는 props 예시. 서버가 렌더러에 넘기는 props 와 같은 모양이다 (타입: `src/types.ts`).

```bash
pnpm make-wav                                              # public/audio/test.wav 생성 (git 제외)
npx remotion studio src/index.ts                           # Studio 에서 Props 에 fixtures/*.json 내용을 붙여 넣기
npx remotion still src/index.ts TitleBullets out.png --props=fixtures/title_bullets_4.json --frame=45
```

- 강조 대상 id 는 `e1..eN`. `cues` 의 `target` 이 이 id 와 같으면 그 항목을 강조한다.
- 항목 수 범위는 `server/media/templates.py` 의 표가 기준이다: title_bullets 1~4, image_focus 0~3(+그림), steps 2~4, cards 2~4, section_title 0.
- 새 템플릿의 fixture 는 그 템플릿을 구현하는 PR 에서 함께 추가한다.
