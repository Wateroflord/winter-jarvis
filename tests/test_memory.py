from jarvis.memory import Memory


class Store:
    def __init__(self):
        self.d = {}

    def load(self):
        return self.d

    def save(self, d):
        self.d = d


def test_memory_add_forget():
    m = Memory(Store())
    assert m.add("меня зовут Макс") == "запомнил: Меня зовут Макс"
    assert m.add("Меня зовут Макс.") == "уже помню"
    m.add("люблю пиццу с ананасами")
    assert "Макс" in m.prompt_block() and "пиццу" in m.prompt_block()
    assert m.forget("про пиццу").startswith("забыл: Люблю пиццу")
    assert "пиццу" not in m.prompt_block()
    assert m.forget("всё") == "забыл всё (1)"
    assert m.prompt_block() == ""
