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
    rng = np.random.default_rng(5)
    t = np.arange(SR * 20) / SR
    talk = 0.2 * np.sin(2 * np.pi * 200 * t) * (np.sin(2 * np.pi * 1.5 * t) > -0.3)  # речь с короткими паузами
    sig = np.concatenate([(rng.standard_normal(SR) * 0.002), talk]).astype(np.float32)
    seg = Segmenter(5, max_s=5)
    out = [p for p in (seg.feed(f) for f in frames(sig)) if p is not None]
    assert len(out) >= 2


def test_constant_noise_is_not_endless_speech():
    rng = np.random.default_rng(3)
    quiet = (rng.standard_normal(SR * 2) * 0.002).astype(np.float32)
    loud = (rng.standard_normal(SR * 30) * 0.05).astype(np.float32)  # включили вентилятор / игру
    sig = np.concatenate([quiet, loud])
    seg = Segmenter(5)
    out = [p for p in (seg.feed(f) for f in frames(sig)) if p is not None]
    assert len(out) <= 2, [len(p) / SR for p in out]
    assert not seg.in_speech


def test_speech_over_noise_still_detected():
    rng = np.random.default_rng(4)
    noise = (rng.standard_normal(SR * 8) * 0.02).astype(np.float32)
    t = np.arange(int(SR * 1.5)) / SR
    speech = (0.25 * np.sin(2 * np.pi * 200 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * t))).astype(np.float32)
    sig = noise.copy()
    sig[SR * 5:SR * 5 + len(speech)] += speech
    seg = Segmenter(5)
    out = [p for p in (seg.feed(f) for f in frames(sig)) if p is not None]
    assert len(out) == 1


def test_normalize_phrase():
    from jarvis.audio import normalize_phrase
    quiet = (np.sin(np.arange(16000) / 10) * 0.01).astype(np.float32)
    out = normalize_phrase(quiet)
    assert 0.15 < np.max(np.abs(out)) <= 0.61
    loud = (np.sin(np.arange(16000) / 10) * 0.8).astype(np.float32)
    assert np.array_equal(normalize_phrase(loud), loud)
    zero = np.zeros(100, dtype=np.float32)
    assert np.array_equal(normalize_phrase(zero), zero)
