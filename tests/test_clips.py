"""Клипы: выбор кусков кольцевого буфера, звук в памяти, команды ffmpeg — без Windows и без ffmpeg."""
from datetime import datetime
from pathlib import Path

import numpy as np

from jarvis import clips, router


def test_pick_segments_covers_clip():
    now = 1000.0
    # Куски по 2 с: последний ещё пишется (изменён только что), самые старые — давно перезаписаны.
    files = [(Path(f"seg_{i:03d}.ts"), now - 0.3 - 2 * k) for k, i in enumerate(range(30))]
    chosen = clips.pick_segments(files, now, 30)
    assert len(chosen) == 16
    assert [c[1] for c in chosen] == sorted(c[1] for c in chosen)
    assert chosen[-1][1] == now - 0.3
    assert 30 <= clips.clip_duration(chosen, now) <= 34


def test_pick_segments_skips_stale_and_short_start():
    now = 500.0
    files = [(Path("old.ts"), now - 300), (Path("a.ts"), now - 3.5), (Path("b.ts"), now - 1.5)]
    chosen = clips.pick_segments(files, now, 30)
    assert [c[0].name for c in chosen] == ["a.ts", "b.ts"]
    assert clips.pick_segments([], now, 30) == []
    assert clips.clip_duration([], now) == 0


def test_wrap_holds_more_than_clip():
    for s in (15, 30, 60, 120):
        assert clips.wrap_for(s) * clips.SEG >= s + 8


def test_record_args_nvenc_ring():
    name, fps, args = clips.encoders(60)[0]
    assert name == "NVENC" and "h264_nvenc" in args and args[args.index("-g") + 1] == "120"
    cmd = clips.record_args("ffmpeg", Path("ring"), 30, fps, args, monitor=1)
    assert "ddagrab=output_idx=1:framerate=60:draw_mouse=1" in cmd
    assert cmd[cmd.index("-segment_wrap") + 1] == str(clips.wrap_for(30))
    assert cmd[-1].endswith("seg_%03d.ts") and "-an" in cmd
    assert [e[0] for e in clips.encoders(60)] == ["NVENC", "AMF", "x264"]
    assert clips.encoders(60)[2][1] == 30  # на процессоре — 30 к/с


def test_concat_list_quotes():
    txt = clips.concat_list([Path("C:/a/0.ts"), Path("C:/it's/1.ts")])
    assert txt.splitlines()[0] == "file 'C:/a/0.ts'"
    assert "it'\\''s" in txt


def test_audio_ring_keeps_last_seconds():
    ring = clips.AudioRing(2, rate=10)  # 20 кадров
    ring.add(np.arange(15, dtype=np.float32))  # моно → стерео
    assert ring.last(1).shape == (10, 2)
    ring.add(np.arange(100, 110, dtype=np.float32))
    last = ring.last(2)
    assert last.shape == (20, 2)
    assert last[-1, 0] == 109 and last[0, 0] == 5
    assert ring.last(100).shape == (20, 2)


def test_write_wav(tmp_path):
    p = tmp_path / "a.wav"
    clips.write_wav(p, np.zeros((480, 2), dtype=np.float32), rate=48000)
    assert p.stat().st_size > 1900


def test_clip_name():
    assert clips.clip_name(datetime(2026, 11, 29, 21, 5, 7)) == "Клип 2026-11-29 21-05-07.mp4"


def test_clip_intent():
    for t in ["сохрани клип", "клипани", "скинь клип", "сохрани момент", "збережи кліп"]:
        assert router.match(t).name == "clip", t
    assert router.match("включи клип imagine dragons на ютубе").name != "clip"
    assert router.match("скриншот").name == "screenshot"
