// 둘러보기·마이페이지 카드: 어떤 작업을 보여 주고 어떤 배지·이메일을 붙일지 (로그인이 켜진 서버의 scope, visibility, owner 기준)

// 둘러보기: 남이 만든 공개 영상 + 내 공개 영상 + 예시. 내 비공개 영상과 관리자에게만 보이는 남의 비공개 작업(other)은 뺀다.
// 같은 job_id는 한 번만. 로그인이 꺼진 서버는 그대로 전부.
export function browseJobs(jobs, authRequired) {
  if (!authRequired) return jobs
  const seen = new Set()
  return jobs.filter((j) => {
    const ok =
      (j.scope === 'public' && (j.kind === 'example' || j.visibility === 'public')) ||
      (j.scope === 'mine' && j.visibility === 'public')
    if (!ok || seen.has(j.job_id)) return false
    seen.add(j.job_id)
    return true
  })
}

// 마이페이지: 일반 사용자는 내가 만든 작업만 (전체 공개·나만 보기 모두). 관리자는 모두의 작업 (남의 공개 영상 scope public, 남의 나만 보기 other 까지).
// 예시는 빼고 (madeJobs 도 뺀다), 같은 job_id 는 한 번만. 로그인이 꺼진 서버는 그대로 전부.
export function myPageJobs(jobs, authRequired, admin) {
  if (!authRequired) return jobs
  const seen = new Set()
  return jobs.filter((j) => {
    const ok = j.scope === 'mine' || (admin && j.kind !== 'example' && (j.scope === 'other' || j.scope === 'public'))
    if (!ok || seen.has(j.job_id)) return false
    seen.add(j.job_id)
    return true
  })
}

// 카드에 그릴 것: { badge: { text, label?, tone } | null, owner: 이메일 | null }
// 공개 범위는 아이콘만 (🌐 전체 공개 / 🔗 링크 공개 / 🔒 나만 보기): text 는 아이콘, label 은 마우스를 올리면 뜨는 글·화면 낭독기가 읽는 이름
// mode: 'browse' 둘러보기 | 'mine' 마이페이지 | 없음(로그인이 꺼진 서버: 예전과 같다)
const PUBLIC = { text: '🌐', label: '전체 공개', tone: 'public' }
const PRIVATE = { text: '🔒', label: '나만 보기', tone: 'private' }
const LINK = { text: '🔗', label: '링크 공개', tone: 'link' } // 링크가 있는 사람만 (둘러보기에는 나오지 않는다)

export function cardMeta(j, mode) {
  const isPublic = j.visibility === 'public'
  if (mode === 'browse') {
    if (j.kind === 'example') return { badge: { text: '예시', tone: 'example' }, owner: null }
    return { badge: PUBLIC, owner: j.scope === 'mine' ? '내 영상' : j.owner || null }
  }
  if (mode === 'mine') {
    return {
      badge: isPublic ? PUBLIC : j.visibility === 'link' ? LINK : PRIVATE,
      owner: j.scope !== 'mine' && j.owner ? j.owner : null, // 관리자가 보는 남의 작업(공개·나만 보기)만 만든 사람
    }
  }
  return {
    badge: isPublic ? PUBLIC : null,
    owner: j.owner && (isPublic || j.scope === 'other') ? j.owner : null,
  }
}

// 갤러리가 카드로 만드는 작업: 다 만든 영상. 예시는 둘러보기에서만 (그 밖에는 예전처럼 뺀다)
export function madeJobs(jobs, mode) {
  return jobs.filter((j) => j.state === 'done' && (mode === 'browse' || j.kind !== 'example'))
}

// 가나다순: 제목 앞에 붙은 이모지·기호(🎤, ", [, ( 등)는 빼고 비교한다 ("🎤 인터뷰"는 ㅇ 자리).
// 순서는 숫자 → 한글 → 영어 (ko 정렬 그대로). 앞을 빼고 같은 제목이면 원래 제목으로 한 번 더 비교해 순서가 늘 같다.
// 이모지·기호만으로 된 제목은 뺄 글자가 없어 맨 뒤에 둔다.
const LEADING_MARKS = /^[^\p{L}\p{N}]+/u
const nameKey = (name) => name.replace(LEADING_MARKS, '')
const ko = (a, b) => a.localeCompare(b, 'ko', { numeric: true })

export function compareNames(a, b) {
  const ka = nameKey(a)
  const kb = nameKey(b)
  if (!ka !== !kb) return ka ? -1 : 1
  return ko(ka, kb) || ko(a, b)
}

// 마이페이지 [🌐] 정렬: 전체 공개 영상을 앞에, 나만 보기 영상을 뒤에. 각 묶음 안의 순서는 받은 그대로 (갤러리는 최신순으로 넘긴다)
export function publicFirst(jobs) {
  return [...jobs.filter((j) => j.visibility === 'public'), ...jobs.filter((j) => j.visibility !== 'public')]
}
