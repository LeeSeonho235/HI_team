// ③ 대본 수정: PPT 로 영상을 만든 뒤 → 대본 수정 화면 → 문장 하나 고치기 → [이대로 만들기] → 새 영상 버전
import { RENDER_TIMEOUT, expect, expectPlayableVideo, openHome, test, uploadDeck, versionOf, waitForResult } from './helpers.js'

// 고칠 문장: 시험 PPT 의 장면 1(강조 마커가 없는 제목 장면) mock 대본의 3번째 문장 "천천히 하나씩 짚어 볼게요."
// mock 대본은 실행마다 같다. 길이를 늘리지 않고 마커 없는 문장으로 바꾼다 (검사에서 막히지 않게)
const LINE = 3
const NEW_SENTENCE = '차근차근 함께 살펴볼게요.'

test('대본 수정: 문장 하나 고치고 이대로 만들기 → 새 영상 버전', async ({ page, jobs }) => {
  await openHome(page)
  jobs.push(await uploadDeck(page))
  const firstLink = await waitForResult(page)
  const before = await firstLink.getAttribute('href')
  const beforeSrc = await expectPlayableVideo(page)
  expect(versionOf(before)).toBeTruthy()

  await page.getByRole('button', { name: '대본 수정하기', exact: true }).click()
  await page.getByRole('button', { name: `${LINE}번째 문장 고치기`, exact: true }).click()
  const field = page.getByRole('textbox', { name: `${LINE}번째 문장 고치기`, exact: true })
  await expect(field).toBeVisible()
  await field.fill(NEW_SENTENCE)
  await page.getByRole('button', { name: `${LINE}번째 문장 고치기 완료`, exact: true }).click()
  const follow = page.getByRole('list', { name: /^따라 읽기/ })
  await expect(follow.getByText(NEW_SENTENCE, { exact: true })).toBeVisible()

  await page.getByRole('button', { name: '이대로 만들기', exact: true }).click()

  // 다 다시 만들면 최종 영상 화면으로 바뀐다. 검사에서 막히거나 오류가 나면(role=alert) 바로 실패한다
  const finalLink = page.getByRole('link', { name: '최종 영상 받기 (1강)', exact: true })
  const problem = page.getByRole('alert')
  await expect(finalLink.or(problem).first()).toBeVisible({ timeout: RENDER_TIMEOUT })
  await expect(finalLink, '대본 수정 다시 만들기가 막혔거나 실패했어요').toBeVisible()

  const after = await finalLink.getAttribute('href')
  expect(versionOf(after)).toBeTruthy()
  expect(versionOf(after), '영상 버전이 바뀌어야 해요').not.toBe(versionOf(before))
  const afterSrc = await expectPlayableVideo(page)
  expect(afterSrc).not.toBe(beforeSrc)
})
