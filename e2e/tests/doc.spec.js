// ② 문서: TXT 올리기 → 목차 확인 화면 → 승인([영상 만들기]) → 결과 화면에 영상
import { FIXTURES, expect, expectPlayableVideo, jobIdOf, openHome, test, waitForResult } from './helpers.js'

test('TXT 올리기 → 목차 확인 → 승인 → 결과 화면에 재생되는 영상', async ({ page, jobs }) => {
  await openHome(page)
  await expect(page.getByRole('tab', { name: '문서로 만들기', exact: true })).toHaveAttribute('aria-selected', 'true')
  await page.getByLabel('문서 파일 선택', { exact: true }).setInputFiles(FIXTURES.txt)

  const makeOutline = page.getByRole('button', { name: '목차 만들기', exact: true })
  await expect(makeOutline).toBeEnabled({ timeout: 30_000 }) // 추천 분량 계산이 끝나야 켜진다
  await makeOutline.click()
  await expect(page).toHaveURL(/#job=/)
  jobs.push(jobIdOf(page))

  await expect(page.getByRole('heading', { name: '목차 확인', exact: true })).toBeVisible({ timeout: 60_000 })
  const approve = page.getByRole('button', { name: '영상 만들기', exact: true })
  await expect(approve).toBeEnabled()
  await approve.click()

  await waitForResult(page)
  await expectPlayableVideo(page)
})
