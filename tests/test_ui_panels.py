"""Pencere düğmeleri: her komut yazılı mesajla aynı yoldan doğru işe gider; paneller okunurken çökmez."""
from commands import route
from ui import panels


def test_every_button_routes_to_its_intent():
    wrong = [(cmd, intent, route(cmd).name) for _s, _g, _l, cmd, intent, _o in panels.CATALOG
             if route(cmd).name != intent]
    assert wrong == []


def test_catalog_shape():
    cat = panels.catalog()
    secs = {s for s, _ in panels.SECTIONS}
    assert len(cat) >= 90 and all(c["sec"] in secs for c in cat)
    assert len({(c["sec"], c["label"]) for c in cat}) == len(cat)        # aynı bölümde aynı etiket yok


class _Store:
    def read(self):
        return {"sabah": {"steps": [{}, {}]}}

    def timers(self):
        return [{"at": None}, {"at": 2_000_000_000, "label": "Fatura"}]

    def watches(self):
        return [{"folder": "İndirilenler"}]


class _Timers:
    def pending(self):
        return [{"id": 1, "kind": "task", "at": 2_000_000_000, "label": "Toplantım var"}]


class _Bot:
    routines = skills = _Store()
    tasks = None
    changes = None


def test_source_sections_never_raise(monkeypatch):
    monkeypatch.setattr(panels, "pc", lambda: {"volume": 30})          # gerçek sistemi okumadan
    monkeypatch.setattr(panels, "music", lambda: {"now": None})
    monkeypatch.setattr(panels, "_recent_files", lambda limit=6: [])
    src = panels.Source(_Bot(), _Timers())
    bell = src("bell")
    assert bell["items"][0]["label"] == "Toplantım var" and bell["skills"][0]["label"] == "Fatura"
    assert src("file")["watches"] == ["İndirilenler"]
    assert src("auto")["routines"] == [{"name": "sabah", "steps": 2}]
    assert "cpu" in src("pulse") and "facts" in src("mem") and src("nope")["ms"] >= 0
