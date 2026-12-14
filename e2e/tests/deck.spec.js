// ① PPT: 올리기 → 진행 표시 → 결과 화면 → 영상 재생 가능(duration > 0), "영상 받기" 링크
import { expect, expectPlayableVideo, openHome, test, uploadDeck, waitForResult } from './helpers.js'

test('PPT 올리기 → 진행 → 결과 화면에 재생되는 영상과 받기 링크', async ({ page, jobs }) => {
  await openHome(page)
  jobs.push(await uploadDeck(page))

  await expect(page.getByRole('progressbar', { name: '전체 진행', exact: true })).toBeVisible({ timeout: 30_000 })

  const download = await waitForResult(page)
  await expect(download).toHaveAttribute('href', /\/api\/jobs\/[^/]+\/lectures\/1\/video/)
  await expect(page.getByRole('button', { name: '대본 수정하기', exact: true })).toBeVisible()
  await expectPlayableVideo(page)
})
