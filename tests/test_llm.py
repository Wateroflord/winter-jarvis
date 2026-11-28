import json

import jarvis.llm as llm


class FakeResp:
    status_code = 200

    def __init__(self, chunks):
        self.lines = [json.dumps(c).encode() for c in chunks]
        self.text = ""

    def iter_lines(self):
        yield from self.lines

    def raise_for_status(self):
        pass

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Cfg(dict):
    def get(self, k, d=None):
        return super().get(k, d)


def test_stream_sentences(monkeypatch):
    parts = ["Добрый вечер", ", сэр. Сейчас в Кракове", " холодно! А что", " ещё нужно?"]
    chunks = [{"message": {"content": p}} for p in parts] + [{"done": True, "eval_count": 20, "eval_duration": 1e9}]
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResp(chunks))
    o = llm.Ollama(Cfg(llm_model="x"))
    got = []
    ans = o.chat("привет", lambda n, a: "", on_sentence=got.append)
    assert ans == "Добрый вечер, сэр. Сейчас в Кракове холодно! А что ещё нужно?"
    assert got == ["Добрый вечер, сэр.", "Сейчас в Кракове холодно!", "А что ещё нужно?"]


def test_stream_tool_call(monkeypatch):
    calls = [[{"message": {"content": "", "tool_calls": [{"function": {"name": "open_app", "arguments": {"name": "Steam"}}}]}},
              {"done": True}],
             [{"message": {"content": "Открыл Steam."}}, {"done": True}]]
    monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResp(calls.pop(0)))
    o = llm.Ollama(Cfg(llm_model="x"))
    ran = []
    ans = o.chat("открой стим", lambda n, a: ran.append((n, {k: v for k, v in a.items() if k != "_turn"})) or "ok")
    assert ran == [("open_app", {"name": "Steam"})]
    assert ans == "Открыл Steam."


def test_system_prompt_persona_memory():
    class Mem:
        def prompt_block(self):
            return "Что ты знаешь о пользователе:\n- Зовут Макс"
    o = llm.Ollama(Cfg(llm_model="x", llm_persona="sassy", address="бро", home_city="Краков"), memory=Mem())
    v = o.system_prompt("RTX", "voice")
    assert "дерзкий" in v and "бро" in v and "Краков" in v and "Зовут Макс" in v and "ГОЛОСОМ" in v
    c = o.system_prompt("RTX", "chat")
    assert "ТЕКСТОВОМ" in c and "ГОЛОСОМ" not in c
    o2 = llm.Ollama(Cfg(llm_model="x"))
    assert "британской иронией" in o2.system_prompt()
    names = [t["function"]["name"] for t in o2._body([], mode="voice")["tools"]]
    assert "weather" in names and "remember" in names and "type_text" in names


def test_tools_unique_and_turns_grow(monkeypatch):
    names = [t["function"]["name"] for t in llm.TOOLS]
    assert len(names) == len(set(names))
    for n in ("send_winter_chat", "morning_briefing", "look_at_screen", "say_translation", "listen_foreign",
              "open_unity_project", "unity_build", "open_roblox_place", "dev_errors"):
        assert n in names
    turns = []
    for _ in range(2):
        calls = [[{"message": {"content": "", "tool_calls": [{"function": {"name": "news", "arguments": {}}}]}},
                  {"done": True}], [{"message": {"content": "ок"}}, {"done": True}]]
        monkeypatch.setattr(llm.requests, "post", lambda *a, **k: FakeResp(calls.pop(0)))
        llm.Ollama(Cfg(llm_model="x")).chat("новости", lambda n, a: turns.append(a["_turn"]) or "ok")
    assert turns[1] > turns[0]
