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
    ans = o.chat("открой стим", lambda n, a: ran.append((n, a)) or "ok")
    assert ran == [("open_app", {"name": "Steam"})]
    assert ans == "Открыл Steam."
