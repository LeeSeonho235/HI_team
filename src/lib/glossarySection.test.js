import { test } from 'node:test'
import assert from 'node:assert/strict'
import { GLOSSARY_HASH } from './glossaryEdit.js'
import { GLOSSARY_SECTION_ID, glossaryAction, scrollToGlossary, showGlossarySection, viewFromHash } from './glossarySection.js'

test('영역은 로그인한 사람이 메인에 있을 때만 보인다', () => {
  assert.equal(showGlossarySection({ loggedIn: true, home: true }), true)
  assert.equal(showGlossarySection({ loggedIn: false, home: true }), false) // 로그인 안 함 (로그인이 꺼진 서버도 loggedIn 은 false)
  assert.equal(showGlossarySection({ loggedIn: true, home: false }), false) // 대본 수정·결과·마이페이지 등
  assert.equal(showGlossarySection({ loggedIn: false, home: false }), false)
  assert.equal(showGlossarySection({}), false)
})

test('버튼: 영역이 보이면 그 자리로 내려가고, 아니면 메인으로 간다', () => {
  assert.equal(glossaryAction(true), 'scroll')
  assert.equal(glossaryAction(false), 'home')
})

test('예전 주소 #glossary 는 메인으로 열고 영역으로 내려가기를 기다린다', () => {
  assert.deepEqual(viewFromHash(GLOSSARY_HASH), { view: 'home', jump: true })
  assert.deepEqual(viewFromHash(''), { view: 'home', jump: false })
  assert.deepEqual(viewFromHash('#job=0123456789abcdef0123456789abcdef'), { view: 'home', jump: false })
  assert.deepEqual(viewFromHash('#mypage', 'mine'), { view: 'mine', jump: false }) // 마이페이지는 그대로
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

test('영역이 아직 없으면 (로그인 전 등) 아무것도 하지 않는다', () => {
  const a = fakeDoc(false)
  assert.equal(scrollToGlossary(a.doc, fakeWin(false)), false)
  assert.deepEqual(a.calls, [])
})
