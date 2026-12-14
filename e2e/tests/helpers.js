// 시나리오가 같이 쓰는 동작. 요소는 화면 문구와 role 로 고른다 (data-testid 없음).
// 각 시나리오는 자기 파일을 새로 올려 자기 작업을 만든다 (다른 시나리오의 결과에 기대지 않는다).
// 파일은 지우지 않는다: 작업 폴더·렌더 출력은 이번 실행의 임시 폴더에 있고 global-teardown 이 지운다.
import { setTimeout as sleep } from 'node:timers/promises'
import { fileURLToPath } from 'node:url'
import { test as base, expect } from '@playwright/test'

export { expect }

export const FIXTURES = {
  pptx: fileURLToPath(new URL('../fixtures/e2e_two_slides.pptx', import.meta.url)),
  txt: fileURLToPath(new URL('../fixtures/e2e_short_doc.txt', import.meta.url)),
}

// 영상 하나를 다 만들 때까지 기다리는 상한 (이 서버에서 PPT 2장은 약 1분 20초)
export const RENDER_TIMEOUT = 8 * 60_000
const SETTLE_TIMEOUT = 4 * 60_000
const BUSY_STATES = ['pending', 'running']

// jobs: 이 시나리오가 만든 작업 id 목록. 시나리오가 끝나면(실패해도) 그 작업이 돌고 있으면 취소하고,
// 영상 뒤 미리보기 그림(ffmpeg)까지 끝나길 기다린다: 다음 시나리오의 렌더와 겹치지 않게 (공용 서버, 렌더는 한 번에 하나)
export const test = base.extend({
  jobs: async ({ request }, use) => {
    const ids = []
    await use(ids)
    for (const id of ids) await settle(request, id)
  },
})

async function settle(request, id) {
  const until = Date.now() + SETTLE_TIMEOUT
  let cancelled = false
  while (Date.now() < until) {
    const res = await request.get(`/api/jobs/${encodeURIComponent(id)}`).catch(() => null)
    if (!res || res.status() === 404) return
    if (res.ok()) {
      const j = await res.json()
      const editing = Boolean(j.edit && j.edit.state === 'running') // 대본 수정 다시 만들기는 취소할 수 없다: 끝나길 기다린다
      if (BUSY_STATES.includes(j.state) && !editing && !cancelled) {
        await request.post(`/api/jobs/${encodeURIComponent(id)}/cancel`).catch(() => null)
        cancelled = true
      }
      const previews = ((j.result && j.result.lectures) || []).some((l) => l && l.preview_pending)
      if (!BUSY_STATES.includes(j.state) && !editing && !previews) return
    }
    await sleep(2000)
  }
  console.warn(`[e2e] 작업 정리를 기다리다 멈췄어요 (${Math.round(SETTLE_TIMEOUT / 1000)}초)`)
}

export function jobIdOf(page) {
  const m = /#job=([^&]+)/.exec(new URL(page.url()).hash)
  if (!m) throw new Error('주소에 #job= 이 없어요')
  return decodeURIComponent(m[1])
}

export async function openHome(page) {
  await page.goto('/')
  await expect(page.getByRole('tab', { name: '문서로 만들기', exact: true })).toBeVisible()
}

// PPT로 만들기: 파일을 넣고 [영상 만들기]. 만든 작업 id 를 돌려준다
export async function uploadDeck(page) {
  await page.getByRole('tab', { name: 'PPT로 만들기', exact: true }).click()
  await page.getByLabel('PPTX 파일 선택', { exact: true }).setInputFiles(FIXTURES.pptx)
  const make = page.getByRole('button', { name: '영상 만들기', exact: true })
  await expect(make).toBeEnabled()
  await make.click()
  await expect(page).toHaveURL(/#job=/)
  return jobIdOf(page)
}

// 결과 화면(영상 받기 링크)이 뜰 때까지. 실패 화면([다시 시도])이 먼저 뜨면 바로 실패한다 (상한까지 기다리지 않게)
export async function waitForResult(page) {
  const download = page.getByRole('link', { name: '영상 받기 (1강)', exact: true })
  const failed = page.getByRole('button', { name: '다시 시도', exact: true })
  await expect(download.or(failed).first()).toBeVisible({ timeout: RENDER_TIMEOUT })
  await expect(download, '영상 만들기가 실패했어요 (실패 화면)').toBeVisible()
  return download
}

// 화면의 <video> 가 하나이고 영상 길이(duration)가 0보다 큰지. 영상 주소를 돌려준다
export async function expectPlayableVideo(page) {
  const video = page.locator('video')
  await expect(video).toHaveCount(1)
  await expect
    .poll(() => video.evaluate((v) => (v.error ? -v.error.code : Number.isFinite(v.duration) ? v.duration : 0)), {
      message: '영상 길이를 읽지 못했어요 (음수면 MediaError 코드)',
      timeout: 60_000,
    })
    .toBeGreaterThan(0)
  const src = await video.getAttribute('src')
  expect(src).toMatch(/\/api\/jobs\/[^/]+\/lectures\/1\/video/)
  return src
}

export const versionOf = (url) => new URL(url, 'http://e2e.invalid').searchParams.get('v')
