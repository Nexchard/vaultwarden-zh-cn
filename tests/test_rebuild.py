import pathlib
import re

import extract as E

ROOT = pathlib.Path(__file__).resolve().parents[1]
HBS = re.compile(r"\{\{\{?.*?\}?\}\}", re.S)
TAG = re.compile(r"<[^>]*>", re.S)


def test_restore_double_digit_slots():
    slots = [f"<s{i}>" for i in range(11)]
    zh = "".join(f"⟦{i}⟧" for i in reversed(range(11)))
    assert E.restore(zh, slots) == "".join(f"<s{i}>" for i in reversed(range(11)))


def test_restore_leaves_unknown_tokens():
    assert E.restore("a⟦0⟧b", ["<x>"]) == "a<x>b"


def test_slots_of():
    assert E.slots_of("⟦0⟧x⟦10⟧⟦2⟧") == [0, 10, 2]


def test_roundtrip_over_baseline():
    """Applying a fake (stub) translation to every baseline file must preserve
    the handlebars and tag sequences exactly."""
    base = ROOT / ".upstream" / "templates"
    files = sorted(base.rglob("*.hbs"))
    if not files:
        return  # baseline not synced yet (unit tests only)
    for f in files:
        en = f.read_text(encoding="utf-8")
        zh = en
        for u in sorted(E.extract(en), key=lambda u: -u.start):
            zh = zh[:u.start] + E.restore("中" + u.protected, u.slots) + zh[u.end:]
        assert HBS.findall(en) == HBS.findall(zh), f
        assert TAG.findall(en) == TAG.findall(zh), f
        assert "⟦" not in zh, f
