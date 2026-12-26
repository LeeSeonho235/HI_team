import { test } from 'node:test'
import assert from 'node:assert/strict'
import { errorText, knownErrorText } from './format.js'

// 서버(server/api/uploads.py ERROR_MESSAGES, 파이프라인 ERROR_IDS·EditError)와 화면(api.js)이 보낼 수 있는 코드: 모두 사람이 읽는 문장이 있어야 한다
const CODES = [
  'bad_request', 'bad_response', 'internal_error', 'admin_required', 'bad_form', 'bad_subtitle', 'unsupported_param', 'missing_file',
  'pptx_not_found', 'real_disabled', 'estimate_changed', 'lecture_not_found', 'approve_body_too_large', 'subtitles_not_found',
  'real_source_invalid', 'edits_out_of_sync', 'result_invalid', 'script_empty', 'render_failed', 'tts_failed', 'llm_failed',
  'unexpected_error',
  // 위 목록 밖에서 찾은 코드
  'bad_subtitles', 'interrupted', 'auth_not_configured', 'max_scenes_exceeded', 'max_chars_exceeded', 'script_gen_failed',
  'script_input_invalid', 'script_limit_exceeded', 'slides_input_invalid', 'slides_limit_exceeded', 'scene_input_invalid',
  'scenes_input_invalid', 'scene_failed', 'outline_not_approved', 'pptx_failed', 'concat_failed', 'lecture_param_invalid',
  'llm_error', 'invalid_json', 'result_missing', 'result_unreadable', 'status_unreadable', 'input_missing', 'input_mismatch',
  'stale_selection', 'unsupported_change', 'script_file_invalid', 'subtitle_not_burned', 'glossary_empty', 'bad_glossary',
  'bad_placement', 'image_not_found', 'screen_invalid', 'assist_edit_invalid', 'bad_viewers', 'viewers_too_many',
]

test('서버·화면 오류 코드는 모두 한국어 문장으로 보인다', () => {
  for (const code of CODES) {
    const text = knownErrorText(code)
    assert.ok(text, `${code} 문구가 없다`)
    assert.equal(errorText(code), text)
    assert.ok(!text.includes(code), `${code} 문구에 코드가 그대로 들어 있다`)
    assert.match(text, /[가-힣]/, `${code} 문구가 한국어가 아니다`)
  }
})

test('버전이 어긋났을 수 있는 응답은 새로고침을 안내한다', () => {
  for (const code of ['bad_request', 'bad_response']) assert.equal(errorText(code), '화면과 서버 버전이 맞지 않을 수 있어요. 새로고침해 주세요')
})
