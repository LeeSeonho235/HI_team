import { test } from 'node:test'
import assert from 'node:assert/strict'
import { GLOSSARY_HASH } from './glossaryEdit.js'
import { parseHash } from './format.js'
import { GLOSSARY_SECTION_ID, isEditScreen, scrollToGlossary, showGlossarySection, viewFromHash } from './glossarySection.js'

const ID = '0123456789abcdef0123456789abcdef'
const done = { job_id: ID, state: 'done' }

test('대본 수정 화면: 끝난 작업을 view=edit 로 열었을 때만', () => {
  assert.equal(isEditScreen({ jobId: ID, job: done, jobView: 'edit' }), true)
  assert.equal(isEditScreen({ jobId: ID, job: done, jobView: null }), false) // 결과 화면
  assert.equal(isEditScreen({ jobId: ID, job: done, jobView: 'final' }), false) // 최종 영상
  assert.equal(isEditScreen({ jobId: ID, job: { ...done, state: 'running' }, jobView: 'edit' }), false) // 진행
  assert.equal(isEditScreen({ jobId: ID, job: { ...done, state: 'review' }, jobView: 'edit' }), false) // 목차 확인
  assert.equal(isEditScreen({ jobId: ID, job: null, jobView: 'edit' }), false) // 작업을 불러오는 중
  assert.equal(isEditScreen({ jobId: null, job: null, jobView: null }), false) // 메인·마이페이지
  assert.equal(isEditScreen({ jobId: ID, job: done, jobView: 'edit', forbidden: true }), false) // 허용 목록에 없는 계정
})

test('영역과 버튼은 로그인한 사람이 대본 수정 화면에 있을 때만', () => {
  assert.equal(showGlossarySection({ loggedIn: true, editScreen: true }), true)
  assert.equal(showGlossarySection({ loggedIn: false, editScreen: true }), false) // 로그인 안 함 (로그인이 꺼진 서버도 loggedIn 은 false)
  assert.equal(showGlossarySection({ loggedIn: true, editScreen: false }), false) // 메인·진행·결과·마이페이지 등
  assert.equal(showGlossarySection({}), false)
})

test('예전 주소 #glossary 는 메인으로만 (마이페이지는 그대로)', () => {
  assert.equal(viewFromHash(parseHash(GLOSSARY_HASH).view), 'home')
  assert.equal(viewFromHash(parseHash('').view), 'home')
  assert.equal(viewFromHash(parseHash(`#job=${ID}&view=edit`).view), 'home') // 작업 화면은 jobId 가 정한다
  assert.equal(viewFromHash(parseHash('#mypage').view), 'mine')
  assert.equal(viewFromHash(), 'home')
  assert.notEqual(`#${GLOSSARY_SECTION_ID}`, GLOSSARY_HASH) // 같으면 브라우저가 해시만 보고 먼저 점프한다
})

function fakeDoc(found) {
  const calls = []
  const el = { scrollIntoView: (o) => calls.push(o) }
  return { calls, doc: { getElementById: (id) => (found && id === GLOSSARY_SECTION_ID ? el : null) } }
}
const fakeWin = (reduce) => ({ matchMedia: (q) => ({ matches: reduce && q.includes('reduce') }) })

test('영역으로 부드럽게 내려간다 (움직임 줄이기를 켜면 바로)', () => {
  const a = fakeDoc(true)
  assert.equal(scrollToGlossary(a.doc, fakeWin(false)), true)
  assert.deepEqual(a.calls, [{ behavior: 'smooth', block: 'start' }])
  const b = fakeDoc(true)
  scrollToGlossary(b.doc, fakeWin(true))
  assert.deepEqual(b.calls, [{ behavior: 'auto', block: 'start' }])
  const c = fakeDoc(true)
  scrollToGlossary(c.doc, {}) // matchMedia 가 없는 브라우저
  assert.deepEqual(c.calls, [{ behavior: 'smooth', block: 'start' }])
})

test('영역이 없으면 아무것도 하지 않는다', () => {
  const a = fakeDoc(false)
  assert.equal(scrollToGlossary(a.doc, fakeWin(false)), false)
  assert.deepEqual(a.calls, [])
})
