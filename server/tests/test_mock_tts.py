import io
import wave

import pytest

from providers.tts.mock import SEC_PER_CHAR, MockTTS

TEXT = "먼저 물리 계층부터 볼게요."


def synth(text=TEXT):
    return MockTTS().synthesize(text, voice_id="v", settings={})


def test_one_timestamp_per_char():
    r = synth()
    assert r.char_timestamps is not None
    assert [t.char for t in r.char_timestamps] == list(TEXT)


def test_timestamps_monotonic_and_contiguous():
    ts = synth().char_timestamps
    assert ts[0].start == 0
    for prev, cur in zip(ts, ts[1:]):
        assert cur.start == prev.end
        assert cur.end > cur.start


def test_last_end_equals_duration():
    r = synth()
    assert r.char_timestamps[-1].end == pytest.approx(r.duration_sec)
    assert r.duration_sec == pytest.approx(len(TEXT) * SEC_PER_CHAR)


def test_longer_text_is_proportionally_longer():
    assert synth(TEXT * 3).duration_sec == pytest.approx(synth().duration_sec * 3)


def test_deterministic():
    assert synth() == synth()


def test_free():
    assert synth().cost_usd == 0.0


def test_audio_is_valid_wav():
    r = synth()
    with wave.open(io.BytesIO(r.audio_bytes)) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(r.duration_sec, abs=0.01)
