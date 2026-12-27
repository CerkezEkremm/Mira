"""İnternet komutlarının yönlendirmesi (ağa çıkmadan)."""
import pytest

from commands import route


@pytest.mark.parametrize("text,name,args", [
    ("araştır bugün Galatasaray maçı kaç kaç bitti", "research", {"query": "bugün galatasaray maçı kaç kaç bitti"}),
    ("Sezen Aksu araştır", "research", {"query": "sezen aksu"}),
    ("internette en iyi laptop ara", "research", {"query": "en iyi laptop"}),
    ("İstanbul'da bugün hava nasıl?", "weather", {"city": "istanbul", "day": 0}),
    ("Ankara için hava durumu", "weather", {"city": "ankara", "day": 0}),
    ("izmirde hava nasıl", "weather", {"city": "izmir", "day": 0}),
    ("hava durumu nasıl", "weather", {"city": "", "day": 0}),
    ("dolar kaç", "fx", {"name": "dolar"}),
    ("euro ne kadar", "fx", {"name": "avro"}),
])
def test_route(text, name, args):
    it = route(text)
    assert (it.name, it.args) == (name, args)


def test_not_research():
    assert route("bu arada bir şeye bakar mısın").name == "chat"
