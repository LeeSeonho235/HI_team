// 실행: npm test  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import test from 'node:test'
import { readFileSync } from 'node:fs'
import {
  computeStages, deckEstimateText, deckLengthLine, rebuildRemainingText, remainingTimeText, lectureFinishMs, editLimitText, errorText, failureCode, knownErrorText, realAutoNotice, realEditNotice, recommendText, formatBytes, formatCounts, formatDuration, formatElapsed,
  jobHash, sceneRanges, lectureElapsedMs, stageElapsedMs, parseHash, parseJobHash, splitDocFiles, validateDocFiles, validateFile, videoKeyOf,
  VISIBILITY_OPTIONS, JOB_UNAVAILABLE_TEXT, canCopyLink, isLinkViewer, shareLink, visibilityOption,
  JOB_UNAVAILABLE_HINTS, JOB_UNAVAILABLE_TITLE, isJobUnavailable, showNewButton,
} from './format.js'

const ID = 'a'.repeat(32)

test('formatBytes / formatDuration / formatElapsed', () => {
  assert.equal(formatBytes(512), '512B')
  assert.equal(formatBytes(2048), '2.0KB')
  assert.equal(formatBytes(5 * 1024 * 1024), '5.0MB')
  assert.equal(formatBytes(-1), '')
  assert.equal(formatDuration(193.567), '3분 14초')
  assert.equal(formatDuration(45), '45초')
  assert.equal(formatDuration(null), '-')
  assert.equal(formatElapsed(65_000), '1:05')
  assert.equal(formatElapsed(-5), '0:00')
})

test('validateFile uses config limits', () => {
  const config = { max_upload_mb: 30 }
  assert.equal(validateFile(null, config), null)
  assert.equal(validateFile({ name: 'a.PPTX', size: 100 }, config), null)
  assert.match(validateFile({ name: 'a.pdf', size: 100 }, config), /pptx/)
  assert.match(validateFile({ name: 'a.pptx', size: 31 * 1024 * 1024 }, config), /30MB/)
  assert.equal(validateFile({ name: 'a.pptx', size: 30 * 1024 * 1024 }, config), null)
})

test('computeStages always gives four stages in order', () => {
  const empty = computeStages(null)
  assert.deepEqual(empty.map((s) => s.key), ['import', 'scenes', 'script', 'lecture'])
  assert.ok(empty.every((s) => s.state === 'pending' && s.stateLabel === '대기'))
  const job = {
    stages: { import: { state: 'done' }, scenes: { state: 'done' }, script: { state: 'running' }, lecture: { state: 'pending' } },
  }
  assert.deepEqual(computeStages(job).map((s) => s.stateLabel), ['완료', '완료', '진행 중', '대기'])
})

test('scene progress shows only for the running lecture stage', () => {
  const running = { stages: { lecture: { state: 'running' } }, progress: { stage: 'lecture', scene: 3, scene_count: 7 } }
  assert.equal(computeStages(running)[3].sceneText, '3/7')
  const other = { stages: { script: { state: 'running' } }, progress: { stage: 'script', scene: 1, scene_count: 7 } }
  assert.equal(computeStages(other)[3].sceneText, undefined)
  assert.equal(computeStages({ stages: { lecture: { state: 'done' } }, progress: running.progress })[3].sceneText, undefined)
})

test('stageElapsedMs: 대본 단계도 경과 시간을 잰다', () => {
  const now = Date.parse('2026-01-01T00:02:00Z')
  assert.equal(stageElapsedMs({ stages: { script: { started_at: '2026-01-01T00:00:00Z', finished_at: null } } }, 'script', now), 120000)
  assert.equal(stageElapsedMs({ stages: {} }, 'script', now), null)
})

test('lectureElapsedMs and failureCode', () => {
  const start = '2026-10-21T00:00:00+00:00'
  const now = Date.parse('2026-10-21T00:01:05+00:00')
  assert.equal(lectureElapsedMs({ stages: { lecture: { started_at: null } } }, now), null)
  assert.equal(lectureElapsedMs({ stages: { lecture: { started_at: start } } }, now), 65_000)
  assert.equal(lectureElapsedMs({ stages: { lecture: { started_at: start, finished_at: '2026-10-21T00:00:10+00:00' } } }, now), 10_000)
  const failed = { stages: { script: { state: 'done' }, lecture: { state: 'failed', error: 'render_failed' } } }
  assert.equal(failureCode(failed), 'render_failed')
  assert.equal(failureCode({ stages: {} }), null)
})

test('errorText, formatCounts, job hash', () => {
  assert.match(errorText('busy'), /다른 작업이 실행 중/)
  assert.equal(errorText('weird_code'), '알 수 없는 오류가 났어요. 새로고침하거나 잠시 뒤 다시 시도해 주세요 (코드: weird_code)')
  assert.equal(errorText('script_too_large'), '대본이 너무 길어요')
  assert.equal(errorText('flow_not_supported'), '문서로 만든 영상의 대본 수정은 곧 지원돼요')
  assert.match(errorText('real_edit_not_supported'), /진짜 목소리/)
  assert.match(errorText('not_done'), /만드는 중/)
  const tooWide = '목차 글 일부가 화면에 들어가지 않아요. 해당 항목을 줄이거나 나눠서 다시 올려 주세요.'
  assert.equal(errorText('scenes_gen_failed'), tooWide)
  assert.equal(errorText('scenes_failed'), tooWide)
  assert.equal(knownErrorText('scenes_failed'), tooWide)
  assert.equal(formatCounts({ steps: 2, cards: 1 }), 'steps 2, cards 1')
  assert.equal(formatCounts({}), '-')
  assert.equal(parseJobHash(`#job=${ID}`), ID)
  assert.equal(parseJobHash('#job=../etc'), null)
  assert.equal(parseJobHash(''), null)
  assert.equal(jobHash(ID), `#job=${ID}`)
  assert.equal(jobHash(null), '')
})

test('parseHash / jobHash keep the screen in the URL', () => {
  assert.deepEqual(parseHash(`#job=${ID}`), { jobId: ID, view: null })
  assert.deepEqual(parseHash(`#job=${ID}&view=edit`), { jobId: ID, view: 'edit' })
  assert.equal(parseJobHash(`#job=${ID}&view=edit`), ID)
  assert.deepEqual(parseHash(`#job=${ID}&view=final`), { jobId: ID, view: 'final' })
  assert.deepEqual(parseHash(`#job=${ID}&view=outline`), { jobId: ID, view: 'outline' })
  assert.equal(jobHash(ID, 'outline'), `#job=${ID}&view=outline`)
  assert.deepEqual(parseHash(`#job=${ID}&view=nope`), { jobId: null, view: null })
  assert.deepEqual(parseHash(''), { jobId: null, view: null })
  assert.deepEqual(parseHash('#mypage'), { jobId: null, view: 'mine' })
  assert.equal(parseJobHash('#mypage'), null)
  assert.equal(jobHash(ID, 'edit'), `#job=${ID}&view=edit`)
  assert.equal(jobHash(null, 'edit'), '')
})

test('computeStages follows the doc flow (6 stages) when flow is doc', () => {
  const job = { flow: 'doc', stages: { sources: { state: 'done' }, outline: { state: 'done' }, review: { state: 'pending' } } }
  const stages = computeStages(job)
  assert.deepEqual(stages.map((s) => s.key), ['sources', 'outline', 'review', 'scenes', 'script', 'lecture'])
  assert.deepEqual(stages.map((s) => s.label).slice(0, 3), ['문서 읽기', '목차 만들기', '목차 확인'])
  assert.equal(computeStages({ flow: 'unknown' }).length, 4) // 모르는 흐름은 deck
})

test('validateDocFiles: optional files, extensions, count and total size', () => {
  const doc = { extensions: ['.txt', '.md', '.markdown', '.pdf'], max_files: 2, max_upload_mb: 1 }
  assert.equal(validateDocFiles([], doc), null)
  assert.equal(validateDocFiles([{ name: 'a.PDF', size: 10 }, { name: 'b.md', size: 10 }], doc), null)
  assert.match(validateDocFiles([{ name: 'a.docx', size: 10 }], doc), /a\.docx/)
  assert.match(validateDocFiles([{ name: 'a.md', size: 1 }, { name: 'b.md', size: 1 }, { name: 'c.md', size: 1 }], doc), /2개/)
  assert.match(validateDocFiles([{ name: 'a.pdf', size: 1024 * 1024 + 1 }], doc), /1MB/)
})

test('splitDocFiles: PPT and unsupported formats are separated for the guide', () => {
  const names = ['a.pdf', 'b.PPTX', 'c.ppt', 'd.docx', 'e.md', 'f.hwp']
  const { accepted, pptx, other } = splitDocFiles(names.map((name) => ({ name })))
  assert.deepEqual(accepted.map((f) => f.name), ['a.pdf', 'e.md'])
  assert.deepEqual(pptx.map((f) => f.name), ['b.PPTX', 'c.ppt'])
  assert.deepEqual(other.map((f) => f.name), ['d.docx', 'f.hwp'])
  assert.deepEqual(splitDocFiles(null), { accepted: [], pptx: [], other: [] })
})

test('estimate_exceeded: 하루 한도 소진과 자료가 너무 긴 경우를 나눈다', () => {
  const daily = '오늘 만들 수 있는 영상을 다 만들었어요. 내일 다시 시도해 주세요'
  const long = '자료가 너무 길어요. 자료를 줄이거나 나눠서 다시 만들어 주세요'
  assert.equal(errorText('estimate_exceeded', ['daily_chars_exceeded']), daily)
  assert.equal(errorText('estimate_exceeded', ['daily_jobs_exceeded']), daily)
  assert.match(errorText('estimate_exceeded', ['max_scenes_exceeded']), /장면 수.*분량/) // 씬 수 초과는 "자료가 너무 길어요"가 아니라 씬 수·분량으로 안내
  assert.equal(errorText('estimate_exceeded', ['max_chars_exceeded']), long)
  assert.equal(errorText('estimate_exceeded', ['max_chars_exceeded', 'daily_chars_exceeded']), daily) // 하루 한도가 하나라도 있으면 내일 안내
  assert.equal(errorText('estimate_exceeded'), long)
  assert.equal(knownErrorText('estimate_exceeded', ['daily_jobs_exceeded']), daily)
  assert.match(errorText('real_not_configured'), /소리 있는 영상을 만들 수 없어요/)
  assert.match(errorText('estimate_timeout'), /시간이 너무 오래/)
})

test('realAutoNotice: 켜진 서버에서만 안내한다', () => {
  assert.equal(realAutoNotice(null), null)
  assert.equal(realAutoNotice({ mode: 'mock' }), null)
  assert.equal(realAutoNotice({ real_auto: { max_chars: 2500, max_scenes: 12 } }), '소리 있는 영상으로 만들어져요 (한 번에 최대 2,500자 사용)')
  assert.equal(realAutoNotice({ real_auto: { max_chars: 0, max_scenes: 0 } }), '소리 있는 영상으로 만들어져요') // 한도가 꺼진 서버는 한도 문구를 숨긴다
})

test('진짜 음성 영상의 대본 수정 안내와 한도 문구', () => {
  assert.equal(realEditNotice({ real: true }) !== null, true)
  assert.equal(realEditNotice({ editable: true }), null)
  assert.doesNotMatch(realEditNotice({ real: true, limits: { real_daily_unlimited: true } }), /하루 사용량/) // 하루 한도가 꺼진 서버는 사용량 안내를 숨긴다
  assert.equal(realEditNotice(null), null)
  assert.match(errorText('edit_chars_exceeded'), /목소리로 읽을 글자 수/)
  assert.match(errorText('edit_count_exceeded'), /횟수/)
  assert.equal(editLimitText([]), null)
  assert.match(editLimitText(['edit_chars_exceeded']), /목소리로 읽을 글자 수/)
  assert.match(editLimitText(['daily_chars_exceeded']), /오늘/)
  assert.match(editLimitText(['edit_count_exceeded', 'daily_chars_exceeded']), /횟수/)
})

test('사용자별 하루 한도(user_*)는 전체 하루 한도와 다른 문구', () => {
  assert.match(errorText('estimate_exceeded', ['user_chars_exceeded']), /내 계정/)
  assert.match(errorText('estimate_exceeded', ['user_jobs_exceeded']), /내 계정/)
  assert.doesNotMatch(errorText('estimate_exceeded', ['daily_chars_exceeded']), /내 계정/)
  assert.match(errorText('login_required'), /로그인/)
  assert.match(errorText('forbidden'), /권한|사용할 수 없/)
})

test('읽는 법(발음) 수정 오류 문구', () => {
  assert.match(errorText('glossary_invalid'), /읽는 법/)
  assert.match(errorText('glossary_too_large'), /낱말/)
})

test('videoKeyOf: 서명 주소를 다시 받아 주소만 바뀌면 key 가 같다 (<video> 를 새로 만들지 않는다)', () => {
  const path = '/api/jobs/abc/lectures/1/video'
  const a = `${path}?exp=1793870000&sig=${'a'.repeat(64)}`
  const b = `${path}?exp=1793872700&sig=${'b'.repeat(64)}` // 45분 뒤 다시 받은 서명 주소
  assert.notEqual(a, b)
  assert.equal(videoKeyOf(a, '18a-10'), videoKeyOf(b, '18a-10'))
  assert.equal(videoKeyOf(`${path}?v=18a-10`, '18a-10'), videoKeyOf(a, '18a-10')) // 로그인이 꺼진 서버의 ?v= 도 key 에는 안 들어간다
})

test('videoKeyOf: 다시 만들기·덮어쓰기(버전이 바뀜)와 다른 강의는 key 가 달라 새로 불러온다', () => {
  const path = '/api/jobs/abc/lectures/1/video'
  const signed = `${path}?exp=1793870000&sig=${'a'.repeat(64)}`
  assert.notEqual(videoKeyOf(signed, '18a-10'), videoKeyOf(signed, '18b-12')) // 같은 이름 파일을 덮어씀
  assert.notEqual(videoKeyOf(signed, '18a-10'), videoKeyOf('/api/jobs/abc/lectures/2/video', '18a-10'))
  assert.equal(videoKeyOf(undefined, '1'), '')
  assert.equal(videoKeyOf(path, undefined), `${path}#`) // 버전이 없는 예전 응답도 그대로 동작
})

test('docLengthMode: 계산 전·추천 정상·10분 초과·추천 실패', async () => {
  const { docLengthMode } = await import('./format.js')
  assert.equal(docLengthMode({ ready: false, rec: { minutes: 3, points: 5, over: false } }), 'loading') // 앞 파일의 추천이 남아 있어도
  assert.equal(docLengthMode({ ready: true, rec: { minutes: 3, points: 5, over: false } }), 'auto')
  assert.equal(docLengthMode({ ready: true, rec: { minutes: 10, points: 22, over: true } }), 'over')
  assert.equal(docLengthMode({ ready: true, rec: { minutes: null, reason: 'pdf_scanned' } }), 'manual')
  assert.equal(docLengthMode({ ready: true, rec: null }), 'manual') // 요청 실패
})

test('recommendText: 모드별 한 줄, 추천이 없으면 빈 문자열 (틀린 "약 4분"을 보이지 않는다)', () => {
  assert.equal(recommendText('loading'), '분량을 계산하고 있어요…')
  assert.equal(recommendText('auto', { minutes: 3, points: 5, over: false }), '3분 이내 영상으로 만들어져요')
  assert.equal(recommendText('over', { minutes: 10, points: 22, over: true }), '내용이 많아 일부만 담겨요')
  assert.equal(recommendText('manual', { minutes: null, reason: 'pdf_scanned' }), '')
  assert.equal(recommendText('manual', null), '')
})

test('lectureFinishMs: 대본 글자 수(일의 양)로 끝날 때를 어림한다, 없으면 씬 수로', () => {
  // 짧은 도입(100) 뒤 긴 본문(300) 두 개: 씬 수로 나누면 1분 → 씬 하나 1분 → 3분 끝, 일의 양으로는 1분 / 100 x 700 = 7분
  const p = { stage: 'lecture', scene: 1, scene_count: 3, work_done: 100, work_total: 700 }
  assert.equal(lectureFinishMs(p, 60000), 420000)
  assert.equal(lectureFinishMs({ scene: 1, scene_count: 3 }, 60000), 180000) // 예전 서버
  assert.equal(lectureFinishMs({ scene: 0, scene_count: 3, work_done: 0, work_total: 700 }, 5000), null) // 아직 끝난 씬 없음
  assert.equal(lectureFinishMs(null, 5000), null)
})

test('remainingTimeText: 해요체 남은 시간, 정확히 분 단위면 0초를 쓰지 않는다, 10초 미만은 곧 끝나요', () => {
  assert.equal(remainingTimeText(0), '곧 끝나요')
  assert.equal(remainingTimeText(9), '곧 끝나요')
  assert.equal(remainingTimeText(9.9), '곧 끝나요')
  assert.equal(remainingTimeText(10), '약 10초 남았어요')
  assert.equal(remainingTimeText(40), '약 40초 남았어요')
  assert.equal(remainingTimeText(60), '약 1분 남았어요')
  assert.equal(remainingTimeText(145), '약 2분 25초 남았어요')
  assert.equal(remainingTimeText(180), '약 3분 남았어요')
  assert.equal(remainingTimeText(142), '약 2분 25초 남았어요') // 5초 단위로 올림
  assert.equal(remainingTimeText(178), '약 3분 남았어요') // 올림해서 딱 3분이 되어도 0초는 쓰지 않는다
})

test('remainingTimeText: 계산 전(null·undefined·NaN)은 열심히 작업하고 있어요', () => {
  assert.equal(remainingTimeText(null), '열심히 작업하고 있어요')
  assert.equal(remainingTimeText(undefined), '열심히 작업하고 있어요')
  assert.equal(remainingTimeText(NaN), '열심히 작업하고 있어요')
})

test('남은 시간 문구는 remainingTimeText 한 곳에서만 만든다 (진행 화면·대본 수정 후 다시 만들기)', () => {
  const read = (f) => readFileSync(new URL(f, import.meta.url), 'utf8')
  const panel = read('../components/ProgressPanel.jsx')
  assert.match(panel, /remainingTimeText\(remaining\)/)
  assert.doesNotMatch(panel, /남은 시간 (약|계산)|곧 끝나요|남았어요/)
  assert.doesNotMatch(read('../components/SceneEditor.jsx'), /남은 시간 약|곧 끝나요|남았어요/)
})

test('rebuildRemainingText: 장면 수 x 30초에서 지난 시간을 빼며 줄어든다, 10초 아래면 곧 끝나요', () => {
  const t0 = 1_000_000
  assert.equal(rebuildRemainingText({ kind: 'glossary', scenes: [3, 5], queue: [], startedAt: t0 }, t0), '약 1분 남았어요')
  assert.equal(rebuildRemainingText({ kind: 'glossary', scenes: [3, 5], queue: [], startedAt: t0 }, t0 + 22_000), '약 40초 남았어요')
  assert.equal(rebuildRemainingText({ kind: 'glossary', scenes: [3], queue: [], startedAt: t0 }, t0 + 40_000), '곧 끝나요') // 어림보다 오래 걸려도 음수가 되지 않는다
  // 고친 장면 하나씩: 지금 장면 + 뒤 장면 2개 + 낡은 장면 묶음 [4, 6]
  assert.equal(rebuildRemainingText({ scene: 1, queue: [{ n: 2 }, { n: 7 }], staleBatches: [[4, 6]], startedAt: t0 }, t0 + 10_000), '약 2분 20초 남았어요')
  assert.equal(rebuildRemainingText(null, t0), '')
})

test('deckEstimateText: 계산 중·약 몇 분, 어림하지 못했으면 빈 문자열', () => {
  assert.equal(deckEstimateText('loading'), '예상 길이를 계산하고 있어요…')
  assert.equal(deckEstimateText({ slides: 7, minutes: 4 }), '약 4분 영상으로 만들어져요')
  assert.equal(deckEstimateText({ slides: 7, minutes: null }), '')
  assert.equal(deckEstimateText(null), '')
})

test('readProgressText: 글자 없는 PDF를 읽는 동안만 쪽 수 문구', async () => {
  const { readProgressText } = await import('./format.js')
  assert.equal(readProgressText({ progress: { stage: 'read', pages_done: 3, pages_total: 11 } }), '글자를 읽는 중이에요 (3/11쪽)')
  assert.equal(readProgressText({ progress: { stage: 'sources' } }), '')
  assert.equal(readProgressText({}), '')
  assert.equal(readProgressText({ progress: { stage: 'read', pages_done: 1, pages_total: 0 } }), '')
})

test('읽기 오류 문구', () => {
  assert.match(errorText('read_failed'), /글자를 읽는 중 문제가 생겼어요/)
  assert.match(errorText('read_limit_exceeded'), /오늘 읽을 수 있는 쪽 수/)
})

test('lengthHintText: 넘칠 때만 안내, 권장 분량이 없으면 버튼 없음', async () => {
  const { lengthHintText } = await import('./format.js')
  assert.equal(lengthHintText(undefined), null)
  assert.equal(lengthHintText({ over: false, recommended_minutes: 3 }), null)
  assert.deepEqual(lengthHintText({ over: true, recommended_minutes: 3 }),
    { text: '항목이 많아 3분 이상을 권장해요. 분량을 늘리거나 항목을 줄여 주세요.', minutes: 3, button: '3분으로 바꾸기' })
  // 업로드 화면과 같은 형식 + 실제 항목이 어림보다 많으면 이유
  assert.deepEqual(lengthHintText({ over: true, minutes: 4, points: 9, estimated_points: 8, recommended_minutes: 5 }),
    { text: '5분을 추천해요 · 핵심 내용 9개 (4분에는 다 담기지 않아요, 자료 글자 수로 어림한 8개보다 실제 항목이 1개 더 많아요). 분량을 늘리거나 항목을 줄여 주세요.', minutes: 5, button: '5분으로 바꾸기' })
  assert.deepEqual(lengthHintText({ over: true, minutes: 3, points: 5, estimated_points: 5, recommended_minutes: 4 }),
    { text: '4분을 추천해요 · 핵심 내용 5개 (3분에는 다 담기지 않아요). 분량을 늘리거나 항목을 줄여 주세요.', minutes: 4, button: '4분으로 바꾸기' })
  assert.match(lengthHintText({ over: true, points: 30, recommended_minutes: null }).text, /30개는 10분에도/)
  assert.deepEqual(lengthHintText({ over: true, recommended_minutes: null }), { text: '항목이 너무 많아요. 항목을 줄여 주세요.', minutes: null })
})

test('outlineEditHasDoneButtons: 열어 둔 섹션을 지우면 따로 버튼이 필요하다', async () => {
  const { outlineEditHasDoneButtons } = await import('./format.js')
  const open = new Set(['a'])
  assert.equal(outlineEditHasDoneButtons({ allOpen: false, objectivesOpen: false, sections: [{ key: 'a' }, { key: 'b' }], openKeys: open }), true)
  assert.equal(outlineEditHasDoneButtons({ allOpen: false, objectivesOpen: false, sections: [{ key: 'b' }], openKeys: open }), false) // 직접 추가한 섹션만 열었다가 지움
  assert.equal(outlineEditHasDoneButtons({ allOpen: false, objectivesOpen: false, sections: [], openKeys: open }), false)
  assert.equal(outlineEditHasDoneButtons({ allOpen: true, objectivesOpen: true, sections: [], openKeys: new Set() }), true)
  assert.equal(outlineEditHasDoneButtons({ allOpen: false, objectivesOpen: true, sections: [], openKeys: new Set() }), true)
})

test('sceneKindName: 화면 종류 이름, 모르는 id 는 일반 화면', async () => {
  const { sceneKindName } = await import('./format.js')
  assert.equal(sceneKindName('explain_lines'), '설명 화면')
  assert.equal(sceneKindName('nope'), '일반 화면')
  assert.equal(sceneKindName(undefined), '일반 화면')
})

test('sceneRanges: 누적 시간 구간 + 장면 길이', () => {
  assert.deepEqual(sceneRanges([]), [])
  assert.deepEqual(sceneRanges(undefined), [])
  assert.deepEqual(sceneRanges([{ duration_sec: 26 }]), ['0:00~0:26 (26초)'])
  assert.deepEqual(sceneRanges([{ duration_sec: 26 }, { duration_sec: 27 }]), ['0:00~0:26 (26초)', '0:26~0:53 (27초)'])
  assert.deepEqual(sceneRanges([{ duration_sec: 50 }, { duration_sec: 50 }, { duration_sec: 100 }]), ['0:00~0:50 (50초)', '0:50~1:40 (50초)', '1:40~3:20 (1분 40초)'])
  assert.deepEqual(sceneRanges([{ duration_sec: 60 }]), ['0:00~1:00 (1분)'])
  // 소수점 초: 누적한 뒤 반올림해 앞 장면의 끝과 다음 장면의 시작이 같고, 괄호의 길이는 보이는 두 시각의 차이
  assert.deepEqual(sceneRanges([{ duration_sec: 10.4 }, { duration_sec: 10.4 }]), ['0:00~0:10 (10초)', '0:10~0:21 (11초)'])
  assert.deepEqual(sceneRanges([{ duration_sec: 59.6 }, { duration_sec: 0.4 }]), ['0:00~1:00 (1분)', '1:00~1:00 (0초)'])
  assert.deepEqual(sceneRanges([{}, { duration_sec: 5 }]), ['0:00~0:00 (0초)', '0:00~0:05 (5초)'])
})

test('목차를 만들지 못했을 때 안내 문구 (outline_failed)', () => {
  assert.equal(errorText('outline_failed'), '목차를 만들지 못했어요. 잠시 뒤 다시 시도해 주세요')
})

test('autoMinutes: auto 는 늘 추천값, over 는 직접 고르기 전까지만, manual·loading 은 그대로', async () => {
  const { autoMinutes } = await import('./format.js')
  const ok = { minutes: 3, points: 5, over: false }
  const over = { minutes: 10, points: 22, over: true }
  assert.equal(autoMinutes({ mode: 'auto', rec: ok, picked: false, current: 4 }), 3)
  assert.equal(autoMinutes({ mode: 'auto', rec: ok, picked: false, current: 3 }), null) // 이미 같다
  assert.equal(autoMinutes({ mode: 'auto', rec: ok, picked: true, current: 7 }), 3) // 이어 만들기·돌아가기로 채운 이전 분량도 덮어쓴다
  assert.equal(autoMinutes({ mode: 'over', rec: over, picked: false, current: 6 }), 10)
  assert.equal(autoMinutes({ mode: 'over', rec: over, picked: true, current: 6 }), null) // 이 파일들에서 직접 고름
  assert.equal(autoMinutes({ mode: 'manual', rec: null, picked: false, current: 4 }), null)
  assert.equal(autoMinutes({ mode: 'loading', rec: ok, picked: false, current: 4 }), null)
})

test('outlineEditAllOpen: 섹션 추가 → 삭제해도 남은 섹션·항목은 계속 고칠 수 있다', async () => {
  const { outlineEditAllOpen, outlineEditHasDoneButtons } = await import('./format.js')
  const orig = [{ key: 'a' }, { key: 'b' }]
  const added = { key: 'new' }
  // 1) "+ 섹션 추가"로 연 편집: 새 섹션만 입력 칸
  const openKeys = new Set(['new'])
  assert.equal(outlineEditAllOpen({ focus: 'new-section', sections: [...orig, added], openKeys }), false)
  // 2) 그 섹션 삭제: 열린 박스가 없어지면 전체 편집으로 (원래 섹션들이 입력 칸 + 버튼)
  assert.equal(outlineEditAllOpen({ focus: 'new-section', sections: orig, openKeys }), true)
  assert.equal(outlineEditHasDoneButtons({ allOpen: true, objectivesOpen: true, sections: orig, openKeys }), true)
  // 연필로 연 섹션이 남아 있거나 학습 목표 박스면 그대로 박스 편집
  assert.equal(outlineEditAllOpen({ focus: 0, sections: orig, openKeys: new Set(['a']) }), false)
  assert.equal(outlineEditAllOpen({ focus: 'objectives', sections: orig, openKeys: new Set() }), false)
  assert.equal(outlineEditAllOpen({ focus: null, sections: orig, openKeys: new Set() }), true)
})

test('showLengthHint: 만들 때 허용 개수를 넘으면 늘, 그 이하(2분 4개)는 always 가 켜진 때만', async () => {
  const { showLengthHint, errorText } = await import('./format.js')
  const soft = { over: true, over_budget: false, points: 4, minutes: 2, recommended_minutes: 3 }
  const hard = { ...soft, over_budget: true, points: 5 }
  assert.equal(showLengthHint(soft, false), false) // 지금처럼 끈 상태: 처음 만든 2분 4개 목차에는 안 뜬다
  assert.equal(showLengthHint(soft, true), true)
  assert.equal(showLengthHint(hard, false), true) // 허용 개수 초과는 끈 상태에서도 뜬다
  assert.equal(showLengthHint({ ...hard, over: false }, true), false)
  assert.equal(showLengthHint(null, true), false)
  assert.equal(showLengthHint(undefined, false), false)
  // 응답 형식 실패는 "목차 글이 안 들어가요"가 아니라 AI 답을 못 읽었다는 뜻의 문구
  assert.match(errorText('scenes_response_invalid'), /AI의 답을 읽지 못했어요/)
  assert.notEqual(errorText('scenes_response_invalid'), errorText('scenes_failed'))
})

test('deckLengthLine: PPT 예상 길이 줄은 문서 화면처럼 접혀 있다가 펼쳐진다', () => {
  // 파일을 넣기 전: 접힘 (예전에는 빈 줄 높이를 남겼다)
  assert.deepEqual(deckLengthLine({ est: null, estimating: false, slow: false, last: null }).open, false)
  // 어림하는 중 (빠르면 아무것도 안 보이게 접어 둔다), 오래 걸리면 회색 "계산하고 있어요"
  assert.equal(deckLengthLine({ est: null, estimating: true, slow: false, last: null }).open, false)
  const loading = deckLengthLine({ est: null, estimating: true, slow: true, last: null })
  assert.deepEqual(loading, { shown: { text: '예상 길이를 계산하고 있어요…', tone: 'loading', minutes: null }, open: true })
  // 길이가 나오면 연분홍 "약 N분"
  const ok = deckLengthLine({ est: { slides: 9, minutes: 4 }, estimating: false, slow: false, last: loading.shown })
  assert.deepEqual(ok, { shown: { text: '약 4분 영상으로 만들어져요', tone: 'ok', minutes: 4 }, open: true })
  // 다른 파일로 다시 어림하는 동안: 앞 줄을 그대로 펼쳐 둔다 (접혔다 펼쳐지며 [영상 만들기]가 흔들리지 않게)
  assert.deepEqual(deckLengthLine({ est: null, estimating: true, slow: false, last: ok.shown }), { shown: ok.shown, open: true })
  // 파일을 빼거나 어림하지 못하면 접고, 접히는 동안 마지막 글은 남긴다
  assert.deepEqual(deckLengthLine({ est: null, estimating: false, slow: false, last: ok.shown }), { shown: ok.shown, open: false })
  assert.deepEqual(deckLengthLine({ est: { slides: 3, minutes: null }, estimating: false, slow: false, last: null }).open, false)
})


// ---------------------------------------------------------------- 공개 범위: 링크 공개
const LINK_JOB = 'b'.repeat(32)

test('[링크 복사] 주소는 사이트 주소 + 경로 + #job 만 (서명·토큰·이메일·?… 없음)', () => {
  assert.equal(shareLink('https://edu.example.com', '/', LINK_JOB), `https://edu.example.com/#job=${LINK_JOB}`)
  assert.equal(shareLink('http://localhost:3007', '/app/', LINK_JOB), `http://localhost:3007/app/#job=${LINK_JOB}`)
  const url = shareLink('https://edu.example.com', '/', LINK_JOB)
  assert.ok(!/[?&](exp|sig|code|token|access_token)=|@/.test(url))
  assert.equal(shareLink('https://edu.example.com', undefined, LINK_JOB), `https://edu.example.com/#job=${LINK_JOB}`)
  for (const bad of ['', 'x', LINK_JOB.toUpperCase(), `${LINK_JOB}&view=edit`, null]) assert.equal(shareLink('https://edu.example.com', '/', bad), '', String(bad))
  for (const bad of ['', 'javascript:', 'https://edu.example.com/path', 'https://a@b.example', null]) assert.equal(shareLink(bad, '/', LINK_JOB), '', String(bad))
})

test('공개 범위 세 칸과 설명 한 줄', () => {
  assert.deepEqual(VISIBILITY_OPTIONS.map((o) => o.value), ['private', 'link', 'public'])
  assert.equal(visibilityOption('public').hint, '로그인한 누구나 둘러보기에서 영상, 대본, 원본 자료, PPT를 볼 수 있어요')
  assert.equal(visibilityOption('link').label, '링크 공개')
  assert.equal(visibilityOption(undefined).value, 'private') // 값이 없으면 나만 보기 (서버와 같다)
  assert.equal(visibilityOption('everyone').value, 'private')
})

test('[링크 복사]는 만든 사람·관리자에게 링크 공개·전체 공개일 때만', () => {
  const mine = { job_id: LINK_JOB, visibility: 'link', can_edit: true, kind: 'upload' }
  assert.equal(canCopyLink(mine, 'link'), true)
  assert.equal(canCopyLink(mine, 'public'), true)
  assert.equal(canCopyLink(mine, 'private'), false)
  assert.equal(canCopyLink({ ...mine, can_edit: false }, 'link'), false) // 링크 받은 사람
  assert.equal(canCopyLink({ ...mine, kind: 'example' }, 'public'), false)
  assert.equal(canCopyLink({ job_id: LINK_JOB, kind: 'upload' }, 'public'), false) // 로그인이 꺼진 서버 (visibility 가 없다)
})

test('링크로 받은 사람: 링크 공개이고 고칠 수 없을 때만', () => {
  assert.equal(isLinkViewer({ visibility: 'link', can_edit: false }), true)
  assert.equal(isLinkViewer({ visibility: 'link', can_edit: true }), false)
  assert.equal(isLinkViewer({ visibility: 'public', can_edit: false }), false) // 전체 공개를 보는 사람은 지금 그대로
  assert.equal(isLinkViewer({}), false) // 로그인이 꺼진 서버
})

test('영상을 열 수 없을 때 문구는 영상이 있는지 말하지 않는다', () => {
  assert.ok(JOB_UNAVAILABLE_TEXT.startsWith('이 영상을 열 수 없어요'))
  assert.ok(!/없는 영상|존재|삭제|비공개|나만 보기/.test(JOB_UNAVAILABLE_TEXT))
})


test('영상을 열 수 없을 때(404)만 안내 화면, 인터넷 끊김 같은 다른 오류는 예전처럼 오류 글', () => {
  assert.equal(isJobUnavailable({ status: 404, code: 'job_not_found' }), true) // 없는 영상과 볼 수 없는 영상(링크 공개를 나만 보기로 바꿈)이 같다
  assert.equal(isJobUnavailable({ status: 0, code: 'network_error' }), false)
  assert.equal(isJobUnavailable({ status: 500, code: 'internal_error' }), false)
  assert.equal(isJobUnavailable({ status: 401, code: 'login_required' }), false) // 로그인 화면이 맡는다
  assert.equal(isJobUnavailable({ status: 403, code: 'forbidden' }), false) // 허용 안 된 계정 안내가 맡는다
  assert.equal(isJobUnavailable(null), false)
})

test('열 수 없을 때 안내 화면: 제목, 확인할 내용 두 줄 (영상이 있는지 말하지 않는다)', () => {
  assert.equal(JOB_UNAVAILABLE_TITLE, '이 영상을 열 수 없어요')
  assert.equal(JOB_UNAVAILABLE_HINTS.length, 2)
  for (const line of JOB_UNAVAILABLE_HINTS) assert.ok(!/없는 영상|존재|삭제|비공개|나만 보기/.test(line), line)
  assert.ok(JOB_UNAVAILABLE_TEXT.startsWith(JOB_UNAVAILABLE_TITLE))
})

test('결과 화면의 [새로 만들기]: 링크로 받은 사람에게는 없고, 나머지는 예전 그대로', () => {
  const mine = { kind: 'upload', visibility: 'link', can_edit: true }
  assert.equal(showNewButton(mine, false), true) // 만든 사람·관리자
  assert.equal(showNewButton(mine, true), false) // [자료 추가해서 새로 만들기]가 있으면 예전처럼 뺀다
  assert.equal(showNewButton({ kind: 'example' }, true), true) // 예시는 예전처럼 남긴다
  assert.equal(showNewButton({ kind: 'upload', visibility: 'public', can_edit: false }, false), true) // 전체 공개 영상을 보는 사람
  assert.equal(showNewButton({ kind: 'upload' }, false), true) // 로그인이 꺼진 서버
  assert.equal(showNewButton({ kind: 'upload', visibility: 'link', can_edit: false }, false), false) // 링크로 받은 사람
})
