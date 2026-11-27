import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import {
  ASSIST_BASE_HINT, ASSIST_BASE_LABEL, ASSIST_DRAFT_STALE, ASSIST_UNDO_DRAFT_WHY, assistBase, draftsAfterAssist, proposalFresh, undoBlockedWhy,
} from './assistDraft.js'
import { ASSIST_UNDO_DRAFT_NOTICE } from './assist.js'
import { errorText, knownErrorText } from './format.js'

const BANNED = /claude|anthropic|openrouter|gpt|openai|gemini|클로드|앤트로픽/i
const VERSION_TEXT = '화면과 서버 버전이 맞지 않을 수 있어요. 새로고침해 주세요'
const src = (f) => readFileSync(new URL(f, import.meta.url), 'utf8')

test('assistBase: 그 장면의 고친 대본만 (없으면 null)', () => {
  const drafts = { 2: '{{e1}}고친 글이에요.', 5: '다른 장면' }
  assert.equal(assistBase(drafts, 2), '{{e1}}고친 글이에요.')
  assert.equal(assistBase(drafts, 5), '다른 장면')
  assert.equal(assistBase(drafts, 3), null)
  for (const d of [null, undefined, {}, { 2: null }, { 2: 3 }]) assert.equal(assistBase(d, 2), null)
  assert.equal(assistBase(Object.create({ 2: '상속' }), 2), null) // 자기 속성만
})

test('proposalFresh: 제안을 받은 뒤 그 장면을 더 고치면 무효', () => {
  const p = { proposal_id: 'x', base: 'A' }
  assert.equal(proposalFresh(p, { 2: 'A' }, 2), true)
  assert.equal(proposalFresh(p, { 2: 'A 더 고침' }, 2), false)
  assert.equal(proposalFresh(p, {}, 2), false) // 고친 대본을 되돌렸다
  assert.equal(proposalFresh(p, { 2: 'A', 3: '다른 장면을 고쳐도' }, 2), true) // 다른 장면은 상관없다
  const plain = { proposal_id: 'y', base: null }
  assert.equal(proposalFresh(plain, {}, 2), true)
  assert.equal(proposalFresh(plain, { 3: '다른 장면' }, 2), true)
  assert.equal(proposalFresh(plain, { 2: '새로 고침' }, 2), false) // 바탕 없이 받은 뒤 그 장면을 고쳤다
  assert.equal(proposalFresh({ proposal_id: 'z' }, {}, 2), true) // base 가 없는 제안 = 고친 대본 없이 받은 것
  assert.equal(proposalFresh(null, {}, 2), false)
})

test('undoBlockedWhy: 대상 장면에 고친 대본이 있을 때만 되돌리기를 막는다', () => {
  assert.equal(undoBlockedWhy({ 2: 'A' }, 2), ASSIST_UNDO_DRAFT_WHY)
  assert.equal(undoBlockedWhy({ 3: 'A' }, 2), '')
  assert.equal(undoBlockedWhy({}, 2), '')
})

test('draftsAfterAssist: 적용 성공이면 바탕 글을 지우고, 실패면 그대로', () => {
  const drafts = { 2: 'A', 4: 'B' }
  assert.deepEqual(draftsAfterAssist(drafts, 2, { ok: true, base: 'A' }), { 4: 'B' })
  assert.equal(draftsAfterAssist(drafts, 2, { ok: false, base: 'A' }), drafts) // 실패: 같은 객체
  assert.equal(draftsAfterAssist(drafts, 2, { ok: true, base: null }), drafts) // 바탕 없이 적용
  assert.equal(draftsAfterAssist(drafts, 2, { ok: true, base: '다른 글' }), drafts) // 그 사이 다른 글이면 지우지 않는다
  assert.deepEqual(drafts, { 2: 'A', 4: 'B' }) // 받은 객체는 바꾸지 않는다
})

test('draftsAfterAssist: 되돌리기 성공이면 고쳤던 대본을 다시 살린다', () => {
  const drafts = { 4: 'B' }
  assert.deepEqual(draftsAfterAssist(drafts, 2, { ok: true, undo: true, restore: 'A' }), { 2: 'A', 4: 'B' })
  assert.equal(draftsAfterAssist(drafts, 2, { ok: false, undo: true, restore: 'A' }), drafts) // 되돌리기 실패: 살리지 않는다
  assert.equal(draftsAfterAssist(drafts, 2, { ok: true, undo: true, restore: null }), drafts) // 바탕 없이 적용했던 장면
  assert.equal(draftsAfterAssist(drafts, 2, { ok: true, undo: true, restore: '  ' }), drafts)
  const busy = { 2: '지금 고친 글' }
  assert.equal(draftsAfterAssist(busy, 2, { ok: true, undo: true, restore: 'A' }), busy) // 이미 고친 대본이 있으면 덮어쓰지 않는다
  assert.deepEqual(draftsAfterAssist(undefined, 2, { ok: true, undo: true, restore: 'A' }), { 2: 'A' })
})

test('문구: 한국어이고 모델·회사 이름이 없다. 새 서버 코드는 맞는 문구가 있다', () => {
  for (const t of [ASSIST_BASE_HINT, ASSIST_BASE_LABEL, ASSIST_DRAFT_STALE, ASSIST_UNDO_DRAFT_WHY, ASSIST_UNDO_DRAFT_NOTICE]) {
    assert.ok(!BANNED.test(t) && /[가-힣]/.test(t), t)
  }
  const t = knownErrorText('assist_base_invalid')
  assert.ok(t && t !== VERSION_TEXT && !BANNED.test(t))
  assert.equal(errorText('assist_base_invalid'), t)
})

test('화면 연결: 막힘은 장면별, 고친 대본을 base_script 로 보내고 되돌리면 살린다', () => {
  const editor = src('../components/SceneEditor.jsx')
  assert.match(editor, /disabled=\{busy \|\| checking\}\n/) // 고친 대본이 있다고 도우미 전체를 막지 않는다
  assert.ok(!/disabled=\{busy \|\| checking \|\| pendingDrafts\}/.test(editor))
  assert.match(editor, /drafts=\{allDrafts\} onPrepare=\{saveDrafts\}/)
  assert.match(editor, /const now = saveDrafts\(\) \|\| draftsRef\.current/) // 다른 장면으로 옮기기 전에 입력 중인 글을 남긴다
  assert.match(editor, /draftsAfterAssist\(draftsRef\.current, rebuilding\.scene/)
  const panel = src('../components/AssistPanel.jsx')
  assert.match(panel, /baseScript: base/)
  assert.match(panel, /onUndoDraft\(n, /)
  assert.match(panel, /disabled=\{blocked \|\| Boolean\(undoWhy\)\}/)
  const api = src('../api.js')
  assert.match(api, /base_script: baseScript/)
  assert.match(api, /form\.append\('base_script'/)
})
