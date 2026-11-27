import numpy as np

from jarvis.audio import FRAME, SR, Segmenter


def frames(sig):
    for i in range(0, len(sig) - FRAME + 1, FRAME):
        yield sig[i:i + FRAME]


def test_segmenter_finds_phrase():
    rng = np.random.default_rng(1)
    noise = (rng.standard_normal(SR * 2) * 0.002).astype(np.float32)
    t = np.arange(int(SR * 1.2)) / SR
    speech = (0.2 * np.sin(2 * np.pi * 220 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)
    sig = np.concatenate([noise, speech, noise])
    seg = Segmenter(5)
    out = [p for p in (seg.feed(f) for f in frames(sig)) if p is not None]
    assert len(out) == 1
    assert 1.0 < len(out[0]) / SR < 2.4


def test_segmenter_ignores_click_and_noise():
    rng = np.random.default_rng(2)
    sig = (rng.standard_normal(SR * 3) * 0.003).astype(np.float32)
    sig[SR:SR + 200] = 0.5  # щелчок
    seg = Segmenter(5)
    out = [p for p in (seg.feed(f) for f in frames(sig)) if p is not None]
    assert out == []


def test_segmenter_cuts_long_phrase():
    t = np.arange(SR * 20) / SR
    sig = (0.2 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)
    seg = Segmenter(5, max_s=5)
    out = [p for p in (seg.feed(f) for f in frames(sig)) if p is not None]
    assert len(out) >= 3
