// 목차 편집의 자료에서 고르기: 고른 원문 조각이 핵심 내용이 되고, 저장 본문에 source 로 가고, 표시는 "자료에서 고름"
import test from 'node:test'
import assert from 'node:assert/strict'
import { draftMark, draftToBody, dropBlankNew, newPicked, validateDraft, LIMITS } from './outlineEdit.js'
import { pointMarkLabel } from './format.js'

const item = { id: 'c7', label: 'a.md 12줄', text: '비밀번호를 5번 연속 틀리면 계정이 30분 동안 잠긴다. 풀려면 내선 7700에 전화한다.', suggestion: '비밀번호를 5번 연속 틀리면 계정이 30분 동안 잠긴다' }

test('newPicked: 첫 문장이 글, 조각이 출처, 표시는 자료에서 고름', () => {
  const p = newPicked(item)
  assert.equal(p.text, item.suggestion)
  assert.equal(p.from, null)
  assert.equal(p.source, 'c7')
  assert.deepEqual(p.sources, ['a.md 12줄'])
  assert.equal(draftMark(p), 'picked')
  assert.equal(draftMark({ ...p, text: '줄여 쓴 문장' }), 'picked') // 고쳐도 출처는 그 조각
  assert.equal(pointMarkLabel('picked'), '자료에서 고름')
})

test('draftToBody: 고른 항목만 source 를 보낸다', () => {
  const draft = { title: 't', objectives: [{ key: 'o', text: 'o' }], sections: [{ key: 's', title: 's', points: [
    { key: 'a', text: '원래 항목', from: 'S1.P1', before: '원래 항목', sources: [], mark: null },
    newPicked(item),
  ] }] }
  const body = draftToBody(draft, 'h')
  assert.deepEqual(body.sections[0].points, [
    { text: '원래 항목', from: 'S1.P1' },
    { text: item.suggestion, from: null, source: 'c7' },
  ])
})

test('고른 항목은 고치지 않으면 길이 상한을 넘어도 화면 검사를 통과, 고치면 상한', () => {
  const long = { ...item, suggestion: '가'.repeat(LIMITS.point + 5) }
  const mk = (p) => ({ title: 't', objectives: [{ key: 'o', text: 'o' }], sections: [{ key: 's', title: 's', points: [p] }] })
  const view = { title: 't', objectives: ['o'], sections: [{ title: 's' }] }
  const p = newPicked(long)
  assert.equal(validateDraft(mk(p), view), null)
  assert.equal(validateDraft(mk({ ...p, text: p.text + '나' }), view).code, 'outline_too_long')
  assert.equal(dropBlankNew(mk({ ...p, text: ' ' })).sections[0].points.length, 0) // 비우면 저장할 때 뺀다
})
