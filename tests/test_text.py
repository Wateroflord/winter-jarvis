import pytest

from jarvis.text import clean_for_speech, is_hallucination, normalize, parse_duration, say_duration, split_wake


@pytest.mark.parametrize("text,found,rest", [
    ("Джарвис, открой стим", True, "открой стим"),
    ("Эй, Джарвис, открой Steam.", True, "открой Steam"),
    ("джарвиз громкость 50", True, "громкость 50"),
    ("Жарвис, сколько времени?", True, "сколько времени"),
    ("Открой дискорд, Джарвис", True, "Открой дискорд"),
    ("Джарвис.", True, ""),
    ("Джарвис", True, ""),
    ("Слушай, Джарвис, включи музыку", True, "включи музыку"),
    ("Jarvis, пауза", True, "пауза"),
    ("Джервіс, відкрий телеграм", True, "відкрий телеграм"),
    ("Открой стим", False, "Открой стим"),
    ("я вчера смотрел кино про железного человека и там был такой джарвис", False, None),
    ("", False, ""),
])
def test_split_wake(text, found, rest):
    f, r = split_wake(text)
    assert f == found
    if rest is not None:
        assert r == rest


def test_custom_wake_word():
    f, r = split_wake("Пятница, открой стим", ["пятница"])
    assert f and r == "открой стим"


@pytest.mark.parametrize("text,sec", [
    ("поставь таймер на 5 минут", 300),
    ("таймер на пять минут", 300),
    ("таймер на двадцать пять секунд", 25),
    ("напомни через полчаса", 1800),
    ("таймер на полторы минуты", 90),
    ("таймер на час", 3600),
    ("таймер на час двадцать минут", 4800),
    ("постав таймер на десять хвилин", 600),
    ("нагадай через півгодини", 1800),
    ("таймер на минуту", 60),
    ("таймер на 2 часа", 7200),
    ("таймер", None),
    ("громкость 50", None),
])
def test_parse_duration(text, sec):
    assert parse_duration(text) == sec


def test_say_duration():
    assert say_duration(300) == "5 минут"
    assert say_duration(61) == "1 минуту 1 секунду"
    assert say_duration(3600 * 2 + 120) == "2 часа 2 минуты"
    assert say_duration(22) == "22 секунды"


def test_normalize():
    assert normalize("П'ять, Ёлки!") == "пять елки"
    assert normalize("  Громкость   50%  ") == "громкость 50%"


def test_hallucinations():
    assert is_hallucination("Продолжение следует...")
    assert is_hallucination("Субтитры сделал DimaTorzok")
    assert is_hallucination("   ")
    assert not is_hallucination("Джарвис, открой стим")


def test_clean_for_speech():
    assert clean_for_speech("**Привет!** Вот [ссылка](http://x.y) 😀") == "Привет! Вот ссылка"
    assert clean_for_speech("<think>хм</think>Готово") == "Готово"
