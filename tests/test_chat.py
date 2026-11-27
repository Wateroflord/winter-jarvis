from datetime import datetime, timezone

from jarvis.winterchat import WinterChat, format_items, pb_date


def test_pb_date():
    assert pb_date(datetime(2026, 11, 6, 7, 0, tzinfo=timezone.utc)) == "2026-11-06 07:00:00.000Z"


def test_format_and_read_aloud():
    res = {"items": [
        {"id": "2", "chat": "c2", "created": "2099-01-01 10:00:01.000Z", "text": "го в доту",
         "expand": {"author": {"name": "Кирилл"}, "chat": {"name": "Пацаны", "is_group": True}}},
        {"id": "1", "chat": "c1", "created": "2099-01-01 10:00:00.000Z", "text": "", "files": ["a.png"],
         "expand": {"author": {"username": "max"}, "chat": {"is_group": False}}},
        {"id": "0", "chat": "muted", "created": "2099-01-01 09:00:00.000Z", "text": "spam",
         "expand": {"author": {"name": "Бот"}}},
    ]}
    items = format_items(res, {"muted"})
    assert [i["who"] for i in items] == ["Кирилл", "max"]
    assert items[1]["text"] == "📎 файл"
    wc = WinterChat()
    wc.status = "ok"
    wc.messages = items
    text = wc.read_aloud()
    assert text.startswith("max пишет")
    assert "Кирилл в группе Пацаны пишет: го в доту" in text
    assert wc.read_aloud() == "Новых сообщений нет."
