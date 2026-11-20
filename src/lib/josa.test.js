import test from 'node:test'
import assert from 'node:assert/strict'
import { hasBatchim, eulReul, eunNeun, iGa, withEulReul } from './josa.js'

test('받침 있음/없음', () => {
  assert.equal(hasBatchim('분포'), false)
  assert.equal(hasBatchim('순서'), false)
  assert.equal(hasBatchim('값'), true)
  assert.equal(hasBatchim('자료'), false)
  assert.equal(hasBatchim('표현'), true)
  assert.equal(eulReul('주소 분포를 확인하는 순서'), '를')
  assert.equal(eulReul('데이터 분석'), '을')
  assert.equal(eunNeun('순서'), '는')
  assert.equal(iGa('값'), '이')
})

test('숫자·영문 끝', () => {
  assert.equal(eulReul('장면 1'), '을') // 일
  assert.equal(eulReul('장면 2'), '를') // 이
  assert.equal(eulReul('방법 3'), '을') // 삼
  assert.equal(eulReul('방법 10'), '을') // 영
  assert.equal(eulReul('방법 5'), '를') // 오
  assert.equal(eulReul('df'), '를') // 에프
  assert.equal(eulReul('countplot'), '를') // 티
  assert.equal(eulReul('Address1'), '을') // 일
  assert.equal(eulReul('column'), '을') // 엔
  assert.equal(eulReul('chart'), '를')
  assert.equal(eulReul('SQL'), '을') // 엘
})

test('따옴표·괄호 끝은 건너뛴다', () => {
  assert.equal(eulReul("'주소 분포'"), '를')
  assert.equal(eulReul('"값"'), '을')
  assert.equal(eulReul('순서(순)'), '을')
  assert.equal(eulReul('분포 (개요)'), '를')
  assert.equal(eulReul('[표]'), '를')
  assert.equal(eulReul('“집합”'), '을')
})

test('판정할 수 없으면 을(를)', () => {
  assert.equal(eulReul(''), '을(를)')
  assert.equal(eulReul('***'), '을(를)')
  assert.equal(eulReul(null), '을(를)')
  assert.equal(eulReul('漢'), '을(를)')
})

test('withEulReul', () => {
  assert.equal(withEulReul('순서'), '순서를')
  assert.equal(withEulReul('값'), '값을')
})

test('숫자 값(장면 번호)도 받는다', () => {
  assert.equal(eulReul(1), '을')
  assert.equal(eulReul(2), '를')
  assert.equal(eulReul(10), '을')
  assert.equal(eulReul(12), '를')
})
