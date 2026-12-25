import { test } from 'node:test'
import assert from 'node:assert/strict'
import { browseJobs, cardMeta, compareNames, madeJobs, myPageJobs, publicFirst } from './galleryView.js'

const mine = { job_id: 'a', scope: 'mine', visibility: 'public', owner: 'me@x.com', state: 'done' }
const mineSecret = { job_id: 'b', scope: 'mine', visibility: 'private', owner: 'me@x.com', state: 'done' }
const theirs = { job_id: 'c', scope: 'public', visibility: 'public', owner: 'you@x.com', state: 'done' }
const other = { job_id: 'd', scope: 'other', visibility: 'private', owner: 'z@x.com', state: 'done' }
const example = { job_id: 'e', scope: 'public', visibility: 'private', kind: 'example', state: 'done' }

const ids = (jobs) => browseJobs(jobs, true).map((j) => j.job_id)
test('둘러보기: 내 공개 포함', () => assert.deepEqual(ids([mine]), ['a']))
test('둘러보기: 내 비공개 제외', () => assert.deepEqual(ids([mineSecret]), []))
test('둘러보기: 남의 공개 포함', () => assert.deepEqual(ids([theirs]), ['c']))
test('둘러보기: 남의 비공개 제외', () => assert.deepEqual(ids([other, { ...theirs, job_id: 'f', visibility: 'private' }]), []))
test('둘러보기: 예시 포함', () => assert.deepEqual(ids([example]), ['e']))
test('둘러보기: 빈 목록', () => assert.deepEqual(ids([]), []))
test('둘러보기: 섞여 있어도 중복 없이 한 번씩', () => {
  assert.deepEqual(ids([mine, mineSecret, theirs, other, example, mine, theirs]), ['a', 'c', 'e'])
})
test('로그인이 꺼진 서버는 그대로', () => {
  const jobs = [{ job_id: 'x' }, mine]
  assert.equal(browseJobs(jobs, false), jobs)
})
test('둘러보기 카드: 공개 배지와 이메일, 예시는 예시 배지', () => {
  assert.deepEqual(cardMeta(theirs, 'browse'), { badge: { text: '🌐', label: '전체 공개', tone: 'public' }, owner: 'you@x.com' })
  assert.deepEqual(cardMeta(mine, 'browse'), { badge: { text: '🌐', label: '전체 공개', tone: 'public' }, owner: '내 영상' })
  assert.deepEqual(cardMeta(example, 'browse'), { badge: { text: '예시', tone: 'example' }, owner: null })
})
test('마이페이지 카드: 공개/나만 보기 배지, 내 이메일은 안 붙인다', () => {
  assert.deepEqual(cardMeta(mine, 'mine'), { badge: { text: '🌐', label: '전체 공개', tone: 'public' }, owner: null })
  assert.deepEqual(cardMeta(mineSecret, 'mine'), { badge: { text: '🔒', label: '나만 보기', tone: 'private' }, owner: null })
  assert.equal(cardMeta(other, 'mine').owner, 'z@x.com') // 관리자가 보는 남의 작업
  assert.equal(cardMeta(theirs, 'mine').owner, 'you@x.com') // 관리자가 보는 남의 공개 영상
})
const myIds = (jobs, admin) => myPageJobs(jobs, true, admin).map((j) => j.job_id)
test('마이페이지: 일반 사용자는 내 영상만 (전체 공개·나만 보기 모두)', () => {
  assert.deepEqual(myIds([mine, mineSecret, theirs, other, example], false), ['a', 'b'])
})
test('마이페이지: 관리자는 남의 공개·나만 보기까지 모두, 예시는 빼고', () => {
  assert.deepEqual(myIds([mine, mineSecret, theirs, other, example, theirs], true), ['a', 'b', 'c', 'd'])
})
test('마이페이지: 로그인이 꺼진 서버는 그대로', () => {
  const jobs = [{ job_id: 'x' }]
  assert.equal(myPageJobs(jobs, false, false), jobs)
})
test('mode 없음: 예전 동작', () => {
  assert.equal(cardMeta(mineSecret).badge, null)
  assert.equal(cardMeta(mineSecret).owner, null)
  assert.equal(cardMeta(theirs).owner, 'you@x.com')
})
test('madeJobs: 다 만든 것만, 예시는 둘러보기에서만', () => {
  const running = { job_id: 'r', state: 'running' }
  assert.deepEqual(madeJobs([theirs, example, running], 'browse').map((j) => j.job_id), ['c', 'e'])
  assert.deepEqual(madeJobs([theirs, example, running], 'mine').map((j) => j.job_id), ['c'])
})
const byName = (names) => [...names].sort(compareNames)
test('가나다순: 앞의 이모지·기호는 빼고 비교 (🎤 인터뷰는 ㅇ 자리)', () => {
  assert.deepEqual(byName(['🎤 인터뷰', '하하', '가나', '사내 보안']), ['가나', '사내 보안', '🎤 인터뷰', '하하'])
  assert.deepEqual(byName(['"자료"', '[공개] 보고서', '(예시) 발표', '아이']), ['[공개] 보고서', '아이', '(예시) 발표', '"자료"']) // 공개 → 아이 → 예시 → 자료
})
test('가나다순: 숫자 → 한글 → 영어, 숫자는 크기순', () => {
  assert.deepEqual(byName(['AI 기초', '가나', '10월', '2월', '🌐 abc']), ['2월', '10월', '가나', '🌐 abc', 'AI 기초'])
})
test('가나다순: 이모지 빼고 같으면 원래 제목으로, 이모지만 있는 제목은 맨 뒤', () => {
  assert.deepEqual(byName(['🎤 인터뷰', '인터뷰', '🎤🎤', '가']), byName(['인터뷰', '🎤🎤', '가', '🎤 인터뷰']))
  assert.equal(byName(['🎤🎤', '가', 'Z']).at(-1), '🎤🎤')
  assert.equal(byName(['🎤 인터뷰', '인터뷰']).length, 2)
})
test('가나다순: 제목 중간·끝의 이모지는 그대로 (AI 기초 🎤 는 A 자리)', () => {
  assert.deepEqual(byName(['AI 기초 🎤', '가나']), ['가나', 'AI 기초 🎤'])
})
test('[🌐] 정렬: 전체 공개를 앞에, 각 묶음 안은 받은 순서(최신순) 그대로', () => {
  const jobs = [
    { job_id: 'p1', visibility: 'private' }, { job_id: 'u1', visibility: 'public' }, { job_id: 'p2' },
    { job_id: 'u2', visibility: 'public' }, { job_id: 'p3', visibility: 'private' },
  ]
  assert.deepEqual(publicFirst(jobs).map((j) => j.job_id), ['u1', 'u2', 'p1', 'p2', 'p3'])
  assert.deepEqual(publicFirst([]), [])
})


test('링크 공개 영상: 마이페이지에만 🔗 로 나오고 둘러보기에는 없다', () => {
  const mine = { job_id: 'l1', scope: 'mine', visibility: 'link', owner: 'me@example.com', kind: 'upload' }
  const theirs = { job_id: 'l2', scope: 'other', visibility: 'link', owner: 'you@example.com', kind: 'upload' } // 관리자에게만 오는 줄
  assert.deepEqual(browseJobs([mine, theirs], true), [])
  assert.deepEqual(myPageJobs([mine, theirs], true, false).map((j) => j.job_id), ['l1'])
  assert.deepEqual(myPageJobs([mine, theirs], true, true).map((j) => j.job_id), ['l1', 'l2'])
  assert.deepEqual(cardMeta(mine, 'mine'), { badge: { text: '🔗', label: '링크 공개', tone: 'link' }, owner: null })
  assert.deepEqual(cardMeta(theirs, 'mine'), { badge: { text: '🔗', label: '링크 공개', tone: 'link' }, owner: 'you@example.com' })
  assert.deepEqual(publicFirst([mine, { job_id: 'p', visibility: 'public' }]).map((j) => j.job_id), ['p', 'l1']) // [🌐] 정렬은 전체 공개만 앞으로
})
