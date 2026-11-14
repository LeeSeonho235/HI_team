import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  ASSIST_UNDO_CONFIRM, ASSIST_UNDO_LABEL, ASSIST_UNDO_NOTICE, PHOTO_MISMATCH_TEXT, assistErrorText, noticeLines, photoHint, photoNoteText, showRemovePhoto, undoInfo,
} from './assist.js'
import { errorText, knownErrorText, responseErrorCode } from './format.js'

const BANNED = /claude|anthropic|openrouter|gpt|openai|gemini|클로드|앤트로픽/i
const VERSION_TEXT = '화면과 서버 버전이 맞지 않을 수 있어요. 새로고침해 주세요'
const src = (f) => readFileSync(new URL(f, import.meta.url), 'utf8')

// ---- 되돌리기

test('되돌리기 문구', () => {
  assert.equal(ASSIST_UNDO_LABEL, '이전 모습으로 되돌리기')
  assert.equal(ASSIST_UNDO_CONFIRM, '그 뒤에 고친 내용도 사라져요. 되돌릴까요?')
  assert.equal(ASSIST_UNDO_NOTICE, '이전 모습으로 되돌렸어요. 영상을 확인해 보세요')
  for (const t of [ASSIST_UNDO_LABEL, ASSIST_UNDO_CONFIRM, ASSIST_UNDO_NOTICE, photoHint(true), photoHint(false)]) assert.ok(!BANNED.test(t) && /[가-힣]/.test(t))
})

test('저장본이 있는 장면만 되돌리기 정보가 나온다 (없으면 예전 동작)', () => {
  const list = [{ n: 2, changed: false }, { n: 5, changed: true }]
  assert.deepEqual(undoInfo(list, 2), { n: 2, changed: false })
  assert.deepEqual(undoInfo(list, 5), { n: 5, changed: true })
  assert.equal(undoInfo(list, 3), null)
  for (const none of [undefined, null, [], 'x', {}]) assert.equal(undoInfo(none, 2), null) // 저장본이 없는 작업·이 기능 이전 작업: 응답에 목록이 없다
})

test('[사진 빼기]는 사진 장면에서 저장본이 없을 때만 보인다', () => {
  const photo = { kind: 'photo' }
  assert.equal(showRemovePhoto(photo, null), true) // 대체 수단
  assert.equal(showRemovePhoto(photo, { n: 2, changed: false }), false)
  assert.equal(showRemovePhoto({ kind: 'text' }, null), false)
  assert.equal(showRemovePhoto({ kind: 'none' }, null), false)
  assert.equal(showRemovePhoto(null, null), false)
  assert.match(photoHint(false), /\[사진 빼기\]/)
  assert.match(photoHint(true), /\[이전 모습으로 되돌리기\]/)
  assert.ok(!/사진 빼기/.test(photoHint(true)))
})

test('되돌리기 오류 문구는 쉬운 한국어이고 이름이 없다', () => {
  for (const code of ['assist_undo_none', 'assist_undo_changed', 'assist_too_long']) {
    const t = knownErrorText(code)
    assert.ok(t, code)
    assert.equal(assistErrorText(code), t)
    assert.ok(!BANNED.test(t) && /[가-힣]/.test(t) && !t.includes(code) && t !== VERSION_TEXT)
  }
})

test('되돌리기는 화면의 도우미 영역과 편집 화면에 연결돼 있다', () => {
  const panel = src('../components/AssistPanel.jsx')
  assert.match(panel, /undoAssist\(jobId, target\.n, force\)/)
  assert.match(panel, /if \(undo\.changed && !force\)/) // 직접 고친 뒤에는 먼저 묻는다
  assert.match(panel, /ASSIST_UNDO_CONFIRM/)
  assert.match(panel, /showRemovePhoto\(support, undo\)/)
  const api = src('../api.js')
  assert.match(api, /undoAssist = \(jobId, n, force = false\) => assistRequest\(jobId, n, 'assist\/undo', force \? \{ force: true \} : \{\}\)/)
  const editor = src('../components/SceneEditor.jsx')
  assert.match(editor, /undoList=\{data\.assist_undo\}/)
  assert.match(editor, /onUndone=\{\(n\) => startAssistRebuild\(n, true\)\}/) // 되돌린 뒤 그 장면으로 이동·강조
  assert.match(editor, /assistTarget\.current = n/)
  assert.match(editor, /isTopNotice\(notice\)/) // 안내는 영상 바로 위 (#161 의 자리)
  assert.ok(!BANNED.test(panel))
})

// ---- 오류 문구 점검: 답이 잘렸을 때, 버전 불일치는 진짜 모양 오류에만

test('답이 잘리면 정해진 문구가 나온다 (모델·회사 이름 없음)', () => {
  assert.equal(errorText('assist_too_long'), '도우미 답이 너무 길어서 완성하지 못했어요. 한 번 더 시도해 주세요')
  assert.notEqual(errorText('assist_too_long'), VERSION_TEXT)
})

test('서버가 코드를 주면 그 코드, 코드 없는 서버 오류(5xx)는 서버 문제, 버전 불일치 문구는 모양 오류(4xx·성공)에만', () => {
  assert.equal(responseErrorCode({ error: 'assist_too_long' }, 502), 'assist_too_long')
  assert.equal(responseErrorCode({ error: 'assist_unavailable', message: 'x' }, 502), 'assist_unavailable')
  for (const status of [500, 502, 503, 504]) {
    assert.equal(responseErrorCode(null, status), 'internal_error') // 중간 장치가 HTML 로 바꾼 오류 화면 등
    assert.notEqual(errorText(responseErrorCode(null, status)), VERSION_TEXT)
  }
  for (const status of [400, 404, 422, 200]) assert.equal(errorText(responseErrorCode(null, status)), VERSION_TEXT)
  assert.equal(responseErrorCode({}, undefined), 'bad_response')
  assert.equal(errorText('bad_request'), VERSION_TEXT) // 진짜 모양 오류 문구는 그대로
  assert.equal(errorText('bad_response'), VERSION_TEXT)
})

test('도우미가 낼 수 있는 서버 코드는 모두 버전 불일치가 아닌 맞는 문구가 있다', () => {
  const codes = ['assist_not_configured', 'assist_unavailable', 'assist_prompt_invalid', 'assist_invalid', 'assist_limit_exceeded', 'assist_unsupported', 'assist_too_long',
    'assist_image_type', 'assist_image_too_large', 'assist_image_pixels', 'assist_image_invalid', 'assist_no_photo', 'assist_undo_none', 'assist_undo_changed',
    'proposal_not_found', 'proposal_stale', 'edit_busy', 'rate_limited', 'scene_out_of_range', 'not_done', 'real_edit_not_supported', 'internal_error', 'network_error']
  for (const c of codes) {
    const t = knownErrorText(c)
    assert.ok(t, c)
    assert.notEqual(t, VERSION_TEXT, c)
    assert.ok(!BANNED.test(t), c)
  }
})

// ---- 관련 없는 사진 알림

test('photo_note 가 있을 때만 옅은 안내가 나온다 (막지 않는다)', () => {
  assert.equal(PHOTO_MISMATCH_TEXT, '사진이 이 장면 내용과 달라 보여요. 그래도 적용하시겠어요?')
  assert.equal(photoNoteText({ photo_note: '사진이 고양이예요' }), PHOTO_MISMATCH_TEXT) // AI 가 쓴 글이 아니라 정해 둔 문구
  for (const p of [null, undefined, {}, { photo_note: '' }, { photo_note: '   ' }, { photo_note: null }, { photo_note: 3 }]) assert.equal(photoNoteText(p), '')
  assert.ok(!BANNED.test(PHOTO_MISMATCH_TEXT))
  assert.deepEqual(noticeLines({ photo_note: '달라요', notes: [] }), []) // 기존 안내 줄은 그대로 (알림은 따로 보인다)
  const panel = src('../components/AssistPanel.jsx')
  assert.match(panel, /photoNoteText\(proposal\) && <p className="assist-photo-note"/)
  assert.match(panel, /onClick=\{apply\}>\{applying/) // [적용]은 photo_note 에 상관없이 그대로 가능
  assert.ok(!/photo_note/.test(panel.split('onClick={apply}')[0].split('assist-photo-note')[1] || ''))
})
