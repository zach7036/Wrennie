import threading
import time

import numpy as np
import pytest

from wrennie.audio.files import duration_seconds, opus_supported, pick_codec, read_mono, write_clip
from wrennie.audio.resample import resample
from wrennie.audio.ring import AudioGone, RingBuffer


def test_ring_wraps_and_keeps_absolute_indices():
    ring = RingBuffer(10)
    ring.write(np.arange(7))
    ring.write(np.arange(7, 15))
    assert (ring.start, ring.end) == (5, 15)
    np.testing.assert_array_equal(ring.read(5, 15), np.arange(5, 15))
    np.testing.assert_array_equal(ring.read(9, 12), [9, 10, 11])


def test_ring_refuses_overwritten_and_future_samples():
    ring = RingBuffer(10)
    ring.write(np.arange(15))
    with pytest.raises(AudioGone):
        ring.read(0, 3)
    with pytest.raises(ValueError):
        ring.read(10, 16)


def test_ring_oversized_write_keeps_the_newest():
    ring = RingBuffer(10)
    ring.write(np.arange(3))
    ring.write(np.arange(3, 28))
    assert ring.end == 28
    np.testing.assert_array_equal(ring.read(18, 28), np.arange(18, 28))


def test_ring_wait_for():
    ring = RingBuffer(100)
    threading.Timer(0.05, lambda: ring.write(np.ones(10))).start()
    assert ring.wait_for(5, timeout=2)
    assert not ring.wait_for(50, timeout=0.05)


@pytest.mark.parametrize(
    ("src", "dst"), [(44100, 48000), (48000, 32000), (32000, 48000), (16000, 48000), (48000, 48000)]
)
def test_resample_preserves_a_tone(src, dst):
    freq, amp = 1000.0, 0.5
    x = amp * np.sin(2 * np.pi * freq * np.arange(src) / src)
    y = resample(x, src, dst)
    assert abs(len(y) - dst) <= 1
    mid = y[dst // 4 : 3 * dst // 4]
    spectrum = np.abs(np.fft.rfft(mid * np.hanning(len(mid))))
    peak = np.argmax(spectrum) * dst / len(mid)
    assert abs(peak - freq) < 4
    assert abs(np.max(np.abs(mid)) - amp) < 0.02


def test_resample_removes_what_the_new_rate_cannot_hold():
    x = 0.5 * np.sin(2 * np.pi * 12000 * np.arange(48000) / 48000)
    y = resample(x, 48000, 16000)
    assert np.sqrt(np.mean(y[4000:-4000] ** 2)) < 0.01


def test_clip_round_trip(tmp_path):
    audio = (0.3 * np.sin(2 * np.pi * 2000 * np.arange(48000 * 2) / 48000)).astype(np.float32)
    codec = pick_codec("opus", 48000)
    assert codec == ("opus" if opus_supported() else "flac")
    path = tmp_path / "clip.opus"
    size = write_clip(path, audio, 48000, codec)
    assert size > 0 and path.exists() and not path.with_name("clip.opus.part").exists()
    assert abs(duration_seconds(path) - 2.0) < 0.05
    back = read_mono(path, 48000)
    assert abs(len(back) - len(audio)) < 48000 * 0.05


def test_pick_codec_falls_back_for_odd_rates():
    assert pick_codec("opus", 44100) == "flac"
    assert pick_codec("wav", 44100) == "wav"


def test_streams_find_ffmpeg_and_reconnect(monkeypatch, tmp_path):
    import sys
    import types

    from wrennie.audio import sources
    from wrennie.audio.sources import ProcessSource, find_tool

    monkeypatch.setenv("WRENNIE_FFMPEG", str(tmp_path / "my-ffmpeg"))
    assert find_tool("ffmpeg") == str(tmp_path / "my-ffmpeg")
    monkeypatch.delenv("WRENNIE_FFMPEG")
    monkeypatch.setattr(sources.shutil, "which", lambda name: None)
    bundled = types.SimpleNamespace(get_ffmpeg_exe=lambda: "/bundled/ffmpeg")
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", bundled)
    assert find_tool("ffmpeg") == "/bundled/ffmpeg"  # a computer without ffmpeg uses the packaged one
    assert find_tool("arecord") is None

    http = ProcessSource.stream("Pi", "http://birdnetpi.local/stream").command
    assert http[:1] == ["ffmpeg"] and "-reconnect_streamed" in http and "-rw_timeout" in http
    rtsp = ProcessSource.stream("Cam", "rtsp://camera.local/audio").command
    assert rtsp[rtsp.index("-rtsp_transport") + 1] == "tcp" and "-timeout" in rtsp


def test_a_streams_address_is_never_in_what_went_wrong():
    """Some cameras take their password in the middle of the address, and ffmpeg names the address."""
    import sys

    from wrennie.audio.sources import ProcessSource, SourceError

    address = "http://cam.local/hunter2/live"
    source = ProcessSource.stream("Gate", address)
    says = f"import sys; print('{address}: Connection refused', file=sys.stderr)"
    source.command = [sys.executable, "-c", says, "-i", address]
    source.open()
    with pytest.raises(SourceError) as failed:
        for _ in range(100):  # (what it said may come a moment after it stopped)
            try:
                source.read(4800)
            except SourceError as exc:
                if "refused" in str(exc):
                    raise
                time.sleep(0.05)
    source.close()
    assert "http://…: Connection refused" in str(failed.value) and "hunter2" not in str(failed.value)


def test_a_stream_delay_dates_sound_when_it_was_made():
    from wrennie.runtime import make_source
    from wrennie.settings import Source

    late = make_source(
        Source(name="Pi", kind="stream", url="http://birdnetpi.local/stream", delay_s=2.5), 48000
    )
    on_time = make_source(Source(name="Pi", kind="stream", url="http://birdnetpi.local/stream"), 48000)
    assert late.delay_ms == 2500 and on_time.delay_ms == 0
    assert late.settings_key != on_time.settings_key  # changing the delay restarts the stream
    mic = make_source(Source(name="Mic", kind="alsa", delay_s=3), 48000)
    assert mic.delay_ms == 0  # a microphone on the station is never behind
