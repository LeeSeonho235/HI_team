// 실행: npm test  (Node 내장 테스트 러너, 의존성 없음)
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import {
  checkMessage, countChars, cueTime, draftStats, fakeCheck, formatClock, formatDuration, joinScript, lengthDeltaSec, lengthRange, reasonText,
  baseLines, circledToMarkers, editedCount, liveScript, nextNoCue, removeCueTitle, removeSentence, markersToCircled, replaceSentence, replaceWholeScript, sentenceAt, sentenceTimeline, slotNotes, splitScript,
} from './sceneScript.js'

const sample = JSON.parse(readFileSync(new URL('../../docs/scene_edit/sample_scenes.json', import.meta.url), 'utf8'))

test('splitScript / joinScript: 샘플 씬 7개 모두 왕복하면 그대로', () => {
  assert.equal(sample.scenes.length, 7)
  for (const s of sample.scenes) {
    const parts = splitScript(s.script, s.items.length)
    assert.equal(parts.length, s.items.length + 1)
    assert.equal(joinScript(parts), s.script, `씬 ${s.n}`)
    assert.equal(joinScript(splitScript(s.original_script, s.items.length)), s.original_script, `씬 ${s.n} 처음 대본`)
  }
})

test('splitScript / joinScript: 순서를 바꾼 대본도 칸에 넣었다 빼면 번호가 그대로 (다시 매기지 않는다)', () => {
  const reordered = '도입. {{e2}}나를 먼저 봐요. {{e1}}가는 다음이에요.'
  const parts = splitScript(reordered, 2)
  assert.deepEqual(parts, ['도입. ', '나를 먼저 봐요. ', '가는 다음이에요.'])
  assert.deepEqual(parts.ids, ['e2', 'e1'])
  assert.equal(joinScript(parts), reordered) // 예전에는 {{e1}}나를 … {{e2}}가는 … 로 바뀌어 다른 항목이 강조됐다
  // 전체 대본 칸에서 순서를 바꾼 뒤 칸에 넣는 흐름 (SceneEditor.editWhole: replaceWholeScript → splitScript → joinScript)
  const edited = replaceWholeScript('도입. {{e1}}가. {{e2}}나.', '도입. ②나 먼저. ①가.').script
  assert.equal(joinScript(splitScript(edited, 2)), '도입. {{e2}}나 먼저. {{e1}}가.')
  // 한 문장 안에서 바꾼 뒤도 같다 (editLine: replaceSentence → splitScript)
  const two = '도입. {{e1}}가와 {{e2}}나를 봐요.'
  const line = sentenceTimeline(two, 10, [])[1]
  assert.equal(joinScript(splitScript(replaceSentence(two, line, '②나와 ①가를 봐요.').script, 2)), '도입. {{e2}}나와 {{e1}}가를 봐요.')
  // 빈 칸으로 채울 때도 대본에 있는 번호는 그대로, 없는 번호를 뒤에
  assert.equal(joinScript(splitScript('{{e2}}나', 2)), '{{e2}}나{{e1}}')
  assert.equal(joinScript(['도입', '가', '나']), '도입{{e1}}가{{e2}}나') // 번호 없는 칸 목록은 예전처럼 차례대로
})

test('slotNotes: 순서를 바꾼 칸은 그 칸의 항목 이름으로 안내한다', () => {
  const parts = splitScript('{{e2}}둘째 이야기. {{e1}}', 2)
  const notes = slotNotes(parts, ['첫째', '둘째'])
  assert.deepEqual(notes.map((x) => x.text), ['① 첫째 뒤에 말이 없어요. 말없이 강조만 지나가요'])
})

test('splitScript: 도입 칸, 모자란 칸은 빈 칸으로 채운다', () => {
  assert.deepEqual(splitScript('안녕 {{e1}}가 {{e2}}나', 2), ['안녕 ', '가 ', '나'])
  assert.deepEqual(splitScript('{{e1}}가', 3), ['', '가', '', ''])
  assert.deepEqual(splitScript('마커 없음', 0), ['마커 없음'])
  assert.equal(joinScript(['', '가', '']), '{{e1}}가{{e2}}')
})

test('countChars: 마커와 앞뒤 공백을 뺀다 (서버 chars 와 같다)', () => {
  assert.equal(countChars('  {{e1}}가나 {{e2}}다  '), 4)
  for (const s of sample.scenes) assert.equal(countChars(s.script), s.chars, `씬 ${s.n}`)
})

test('lengthRange / draftStats', () => {
  assert.deepEqual(lengthRange(200), { min: 180, max: 220, hardMax: 400 })
  const st = draftStats(['', '가'.repeat(60) + '.', ''], { target_chars: 200 })
  assert.equal(st.chars, 61)
  assert.equal(st.lengthLevel, 'warn')
  assert.equal(st.longSentences, 1)
  assert.equal(st.emptySlots, 1)
  assert.equal(draftStats(['가'.repeat(401)], { target_chars: 200 }).lengthLevel, 'err')
})

test('lengthDeltaSec: 글자당 시간으로 어림', () => {
  const scene = { script: '{{e1}}' + '가'.repeat(100), duration_sec: 20 }
  assert.equal(lengthDeltaSec(scene, 140), 8)
  assert.equal(lengthDeltaSec(scene, 70), -6)
  assert.equal(lengthDeltaSec(scene, 100), 0)
  assert.equal(lengthDeltaSec({ script: '', duration_sec: 20 }, 50), 0)
})

test('slotNotes: 말 없는 강조는 경고, 화면 글이 없는 부분은 참고 (그림은 제외)', () => {
  const notes = slotNotes(['도입', '', '다른 말', '그 말'], ['포장', '주소 확인', '그림'])
  assert.deepEqual(notes.map((n) => n.level), ['warn', 'info'])
  assert.match(notes[0].text, /① 포장 뒤에 말이 없어요/)
  assert.match(notes[1].text, /주소 확인/)
})

test('fakeCheck: 서버 check 응답 모양', () => {
  const scene = { script: '{{e1}}원래', target_chars: 10 }
  assert.deepEqual(fakeCheck('   ', scene).errors, [{ kind: 'empty_script' }])
  assert.equal(fakeCheck('가'.repeat(21), scene).errors[0].kind, 'too_long')
  const r = fakeCheck('{{e1}}가나다', scene)
  assert.equal(r.ok, true)
  assert.equal(r.changed, true)
  assert.equal(r.warnings[0].kind, 'length_out_of_range')
  assert.equal(fakeCheck('{{e1}}원래', scene).changed, false)
})

test('checkMessage: README 의 문구', () => {
  assert.equal(checkMessage({ kind: 'too_long', chars: 410, target: 200, max: 400 }),
    '410자예요. 목표 200자의 두 배(400자)를 넘으면 저장할 수 없어요')
  assert.equal(checkMessage({ kind: 'sentence_too_long', sentence: 3, chars: 58, max: 50 }), '3번째 문장이 58자예요 (50자 권장)')
  assert.match(checkMessage({ kind: 'marker_order' }), /순서를 바꿀 수 없어요/) // 거절 (그 밖의 화면)
  assert.match(checkMessage({ kind: 'marker_order' }, 'warn'), /저장은 되지만/) // 경고 (steps·checklist·definition·설명형)
  assert.equal(checkMessage({ kind: 'new_kind' }), '검사 항목: new_kind')
})

test('cueTime / formatClock / reasonText', () => {
  const s = sample.scenes[4] // 씬 5: 시작 124.033, e2 는 2.34초
  assert.equal(cueTime(s, 0), 124.033)
  assert.equal(cueTime(s, 2), 124.033 + 2.34)
  assert.equal(cueTime(sample.scenes[0], 1), 0) // 항목이 없는 씬은 씬 시작
  assert.equal(formatClock(124.4), '2:04')
  assert.equal(formatDuration(42.4), '42초')
  assert.equal(formatDuration(60), '1분')
  assert.equal(formatDuration(65.2), '1분 5초')
  assert.match(reasonText('flow_not_supported'), /문서로/)
  assert.match(reasonText('unknown'), /unknown/)
})

test('sentenceTimeline: 강조 시간을 기준점으로 문장 시간을 어림한다', () => {
  const tl = sentenceTimeline('도입. {{e1}}가나다라. 마바사아.', 10, [{ marker: 'e1', t: 4 }])
  assert.deepEqual(tl.map((s) => [s.text, s.slot]), [['도입.', 0], ['가나다라.', 1], ['마바사아.', 1]])
  assert.equal(tl[0].start, 0)
  assert.equal(tl[1].start, 4) // 마커 위치 = 강조 시간
  assert.ok(tl[1].end < tl[2].start + 1e-9 && tl[2].end === 10)
  // 마커가 문장 중간에 있으면 문장 대부분이 든 칸
  assert.deepEqual(sentenceTimeline('앞 {{e1}}가나다라마바.', 5, []).map((x) => x.slot), [1])
  for (const s of sample.scenes) {
    const t = sentenceTimeline(s.script, s.duration_sec, s.cues)
    assert.ok(t.length > 0, `씬 ${s.n}`)
    t.forEach((x, i) => {
      assert.ok(x.start <= x.end, `씬 ${s.n} 문장 ${i + 1}`)
      if (i > 0) assert.ok(t[i - 1].start <= x.start, `씬 ${s.n} 순서`)
    })
  }
})

test('sentenceAt', () => {
  const tl = [{ start: 0, end: 2 }, { start: 2, end: 5 }]
  assert.equal(sentenceAt(tl, 1), 0)
  assert.equal(sentenceAt(tl, 3), 1)
  assert.equal(sentenceAt(tl, -1), -1)
  assert.equal(sentenceAt(tl, 9), -1)
  assert.equal(sentenceAt([], 1), -1)
})

test('sentenceTimeline: 원문 위치 (from/to) 로 문장을 되찾을 수 있다', () => {
  const script = '도입. 이어서 {{e1}}가나다예요. {{e2}}'
  const tl = sentenceTimeline(script, 10, [])
  assert.deepEqual(tl.map((x) => x.raw), ['도입.', '이어서 {{e1}}가나다예요.']) // 마커만 남은 조각은 문장이 아니다
  for (const x of tl) assert.equal(script.slice(x.from, x.to), x.raw)
})

test('replaceWholeScript: 글은 고치고 강조 표시는 지킨다 (순서는 바꿔도 된다)', () => {
  const script = '도입. {{e1}}가. {{e2}}나.'
  assert.equal(replaceWholeScript(script, '새 도입. ①가 고침. ②나.').script, '새 도입. {{e1}}가 고침. {{e2}}나.')
  assert.equal(replaceWholeScript(script, '①②').script, '{{e1}}{{e2}}') // 말 없는 강조는 경고만 (검사가 본다)
  assert.match(replaceWholeScript(script, '도입. 가. ②나.').error, /강조를 뺄 수 없어요/) // 빼기 규칙을 안 주면(예전 화면) 빼기를 막는다
  // 순서 바꾸기: 개수·번호가 같으면 통과 (마커 id 는 그대로, 자리만 바뀐다. 화면 종류별 경고·거절은 서버 검사가 한다)
  assert.equal(replaceWholeScript(script, '②나 먼저. ①가.').script, '{{e2}}나 먼저. {{e1}}가.')
  assert.equal(replaceWholeScript(script, '도입. ①②가. 나.').script, '도입. {{e1}}{{e2}}가. 나.') // 다른 문장으로 옮겨도 된다
  assert.match(replaceWholeScript(script, '①가. ①나.').error, /새로 넣거나 번호를 바꿀 수 없어요/) // 번호가 바뀌면 (②를 지우고 ①을 더함) 안 된다
  assert.match(replaceWholeScript(script, '①가. ②나. ③다.').error, /강조 표시/)
  assert.equal(replaceWholeScript('강조 없음.', '고친 글.').script, '고친 글.')
})

test('markersToCircled / circledToMarkers / replaceSentence', () => {
  assert.equal(markersToCircled('이어서 {{e2}}부분 교체'), '이어서 ②부분 교체')
  assert.equal(circledToMarkers('이어서 ②부분 교체'), '이어서 {{e2}}부분 교체')
  const script = '{{e1}}역할 분담부터 볼게요. 이어서 {{e2}}부분 교체를 볼게요.'
  const [, line] = sentenceTimeline(script, 10, [])
  assert.equal(replaceSentence(script, line, '다음은 ②부분 교체예요.').script, '{{e1}}역할 분담부터 볼게요. 다음은 {{e2}}부분 교체예요.')
  // 마침표를 지워도 다음 문장과 붙지 않고 그 줄에 남는다
  const merged = replaceSentence('첫 문장이에요. 둘째 문장이에요.', sentenceTimeline('첫 문장이에요. 둘째 문장이에요.', 10, [])[0], '첫 문장 고침').script
  assert.equal(merged, '첫 문장 고침. 둘째 문장이에요.')
  assert.deepEqual(sentenceTimeline(merged, 10, []).map((l) => l.text), ['첫 문장 고침.', '둘째 문장이에요.'])
  assert.match(replaceSentence(script, line, '다음은 부분 교체예요.').error, /강조를 뺄 수 없어요/)
  assert.match(replaceSentence(script, line, '①②').error, /강조 표시/)
  const two = '도입. {{e1}}가와 {{e2}}나를 봐요.' // 한 문장 안에서 순서 바꾸기는 된다
  const [, both] = sentenceTimeline(two, 10, [])
  assert.equal(replaceSentence(two, both, '②나와 ①가를 봐요.').script, '도입. {{e2}}나와 {{e1}}가를 봐요.')
  assert.match(replaceSentence(script, line, '②').error, /비울 수 없어요/)
  const [first] = sentenceTimeline('도입이에요. {{e1}}가', 5, [])
  assert.equal(replaceSentence('도입이에요. {{e1}}가', first, '').script, ' {{e1}}가') // 강조 없는 문장은 지울 수 있다
  for (const s of sample.scenes) { // 고치지 않고 다시 넣으면 대본 그대로
    let out = s.script
    for (const l of sentenceTimeline(s.script, s.duration_sec, s.cues).reverse()) out = replaceSentence(out, l, markersToCircled(l.raw)).script
    assert.equal(out, s.script, `씬 ${s.n}`)
  }
})

test('baseLines: 바뀐 문장만 저장된 문장과 짝짓고, 나누거나 합친 곳은 null', () => {
  const tl = (s) => sentenceTimeline(s, 10, [])
  const base = tl('하나예요. 둘이에요. 셋이에요.')
  assert.deepEqual(baseLines(tl('하나예요. 둘 고침. 셋이에요.'), base), [null, '둘이에요.', null])
  assert.deepEqual(baseLines(tl('하나 고침. 둘 고침. 셋이에요.'), base), ['하나예요.', '둘이에요.', null])
  assert.deepEqual(baseLines(tl('하나예요. 둘. 나눔. 셋이에요.'), base), [null, null, null, null])
  assert.deepEqual(baseLines(base, base), [null, null, null])
})

test('removeSentence: 문장을 빼고 앞뒤를 한 칸으로 잇는다. 강조 표시가 있으면 오류', () => {
  const s = '하나예요. 새 문장. 셋이에요.'
  const lines = sentenceTimeline(s, 10, [])
  assert.equal(removeSentence(s, lines[1]).script, '하나예요. 셋이에요.')
  assert.equal(removeSentence(s, lines[2]).script, '하나예요. 새 문장.')
  assert.equal(removeSentence(s, lines[0]).script, '새 문장. 셋이에요.')
  const m = '앞이에요. {{e1}}강조 문장.'
  assert.ok(removeSentence(m, sentenceTimeline(m, 10, [{ t: 1 }])[1]).error)
})

test('editedCount: 저장된 대본과 비교해 고친·새·지운 문장 수', () => {
  const saved = '하나예요. 둘이에요. {{e1}}셋이에요.'
  assert.equal(editedCount(saved, saved), 0)
  assert.equal(editedCount(undefined, saved), 0) // 고쳐 둔 대본이 없는 씬
  assert.equal(editedCount('하나예요. 둘이라요. {{e1}}셋이에요.', saved), 1) // 하나 고침
  assert.equal(editedCount('하나예요. 둘이라요. {{e1}}셋이라요.', saved), 2)
  assert.equal(editedCount('하나예요. 새 문장. 둘이에요. {{e1}}셋이에요.', saved), 1) // 하나 더함
  assert.equal(editedCount('하나예요. {{e1}}셋이에요.', saved), 1) // 하나 지움
  assert.equal(editedCount('하나라요. {{e1}}셋이에요.', saved), 2) // 하나 고치고 하나 지움
})

test('liveScript: 입력 중인 글을 미리 반영 (강조 표시가 깨지면 그대로)', () => {
  const s = '하나예요. {{e1}}둘이에요.'
  const lines = sentenceTimeline(s, 10, [{ t: 5 }])
  assert.equal(liveScript(s, lines[0], '하나라요'), '하나라요. {{e1}}둘이에요.') // 끝맺음은 replaceSentence 처럼 다시 붙인다
  assert.equal(liveScript(s, lines[1], '① 둘이라요.'), '하나예요. {{e1}} 둘이라요.')
  assert.equal(liveScript(s, lines[1], '둘이라요.'), s) // ① 을 지우면 미리 보기도 그대로
  assert.equal(liveScript(s, undefined, 'x'), s)
})

test('강조 빼기: 뺄 수 있는 화면이면 removed 로 알려 확인창을 띄우고, 막힌 화면은 안내', () => {
  const script = '도입. {{e1}}가. {{e2}}나. {{e3}}다.'
  const free = { noCue: [], removable: 'free' }
  assert.deepEqual(replaceWholeScript(script, '도입. ①가. 나. ③다.', free), { script: '도입. {{e1}}가. 나. {{e3}}다.', removed: ['e2'] })
  assert.deepEqual(replaceWholeScript(script, '도입. ①가. 나. ③다.', { noCue: [], removable: 'blocked' }), { error: '이 화면은 강조를 뺄 수 없어요' })
  // 뺐던 강조(no_cue)를 다시 넣는 것은 된다 (확인창 없음), 새 번호는 안 된다
  assert.deepEqual(replaceWholeScript('도입. {{e1}}가. 나.', '도입. ①가. ②나.', { noCue: ['e2'], removable: 'free' }), { script: '도입. {{e1}}가. {{e2}}나.' })
  assert.match(replaceWholeScript('도입. {{e1}}가. 나.', '도입. ①가. ③나.', { noCue: ['e2'], removable: 'free' }).error, /새로 넣거나/)
  // 한 문장 고치기에서도 같다 + 빼기와 순서 바꾸기를 같이
  const line = sentenceTimeline(script, 10, [])[2]
  assert.deepEqual(replaceSentence(script, line, '나는 그냥 말해요.', free), { script: '도입. {{e1}}가. 나는 그냥 말해요. {{e3}}다.', removed: ['e2'] })
  assert.deepEqual(replaceWholeScript(script, '도입. ③다 먼저. ①가. 나.', free).removed, ['e2'])
  assert.equal(removeCueTitle(['e3']), '③ 강조를 뺄까요?')
  assert.equal(removeCueTitle(['e2', 'e3']), '②③ 강조를 뺄까요?')
})

test('nextNoCue: 뺀 것을 더하고 대본에 다시 나온 것은 뺀다 (원래 대본으로 되돌리면 비워진다)', () => {
  assert.deepEqual(nextNoCue([], ['e3'], '{{e1}}가 {{e2}}나 다'), ['e3'])
  assert.deepEqual(nextNoCue(['e3'], ['e1'], '가 {{e2}}나 다'), ['e1', 'e3'])
  assert.deepEqual(nextNoCue(['e3'], [], '{{e1}}가 {{e2}}나 {{e3}}다'), []) // 원래 대본(마커가 다 있음)
  assert.deepEqual(nextNoCue(['e10', 'e2'], [], ''), ['e2', 'e10']) // 번호 차례대로
})

test('splitScript: 일부러 뺀 강조는 빈 칸으로 다시 붙이지 않는다 (지운 마커가 끝에 되살아나지 않게)', () => {
  const removed = '도입. {{e1}}가. 나. {{e3}}다.'
  assert.equal(joinScript(splitScript(removed, 3, ['e2'])), removed)
  assert.deepEqual(splitScript(removed, 3, ['e2']).ids, ['e1', 'e3'])
  assert.equal(joinScript(splitScript(removed, 3)), '도입. {{e1}}가. 나. {{e3}}다.{{e2}}') // skip 이 없으면 예전처럼 빈 칸을 붙인다
  assert.equal(joinScript(splitScript('가 나 다', 3, ['e1', 'e2', 'e3'])), '가 나 다') // 전부 뺌
})

test('checkMessage: 강조 빼기 문구', () => {
  assert.match(checkMessage({ kind: 'cue_removed', count: 1 }, 'warn'), /강조를 뺀 항목이 1개/)
  assert.match(checkMessage({ kind: 'cue_remove_not_allowed' }), /강조를 뺄 수 없어요/)
  assert.match(checkMessage({ kind: 'no_cue_invalid' }), /강조를 뺀 항목 정보/)
})
