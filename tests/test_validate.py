import json

import extract as E
import validate as V

EN_EMAIL = (
    "Welcome\n<!---------------->\nThank you for creating an account at {{url}}.\n\n"
    "If you did not request this, ignore this email.\n{{> email/email_footer_text }}\n"
)

EN_HTML = '<div class="a"><p>Hello <b>world</b></p>{{#if x}}<span>Bye</span>{{/if}}</div>'


def stub(en: str):
    units = E.extract(en)
    zh = en
    for u in sorted(units, key=lambda x: -x.start):
        zh = zh[:u.start] + E.restore("中" + u.protected, u.slots) + zh[u.end:]
    tm = {u.key: {"src": u.protected, "zh": "中" + u.protected, "n_slots": len(u.slots)} for u in units}
    return zh, tm


def build(tmp_path, files: dict[str, tuple[str, str]]):
    """files: {rel: (en, zh)} → returns root path"""
    tm = {}
    for rel, (en, zh) in files.items():
        (tmp_path / ".upstream" / "templates" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / "templates" / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ".upstream" / "templates" / rel).write_text(en, encoding="utf-8")
        (tmp_path / "templates" / rel).write_text(zh, encoding="utf-8")
        _, t = stub(en)
        tm.update(t)
    (tmp_path / "i18n").mkdir(parents=True, exist_ok=True)
    (tmp_path / "i18n" / "zh-CN.json").write_text(
        json.dumps({"entries": tm}, ensure_ascii=False), encoding="utf-8"
    )
    return tmp_path


def test_good_build_passes(tmp_path):
    zh, _ = stub(EN_EMAIL)
    zh2, _ = stub(EN_HTML)
    root = build(tmp_path, {"email/welcome.hbs": (EN_EMAIL, zh), "admin/x.hbs": (EN_HTML, zh2)})
    errs, _warns = V.check(root, verbose=False)
    assert errs == []


def test_handlebars_dropped(tmp_path):
    zh, _ = stub(EN_EMAIL)
    root = build(tmp_path, {"email/welcome.hbs": (EN_EMAIL, zh.replace("{{url}}", ""))})
    errs, _ = V.check(root, verbose=False)
    assert any(e.startswith("V2") for e in errs)


def test_tag_changed(tmp_path):
    zh, _ = stub(EN_HTML)
    root = build(tmp_path, {"admin/x.hbs": (EN_HTML, zh.replace("<b>", "<i>"))})
    errs, _ = V.check(root, verbose=False)
    assert any(e.startswith("V3") for e in errs)


def test_separator_missing(tmp_path):
    zh, _ = stub(EN_EMAIL)
    root = build(tmp_path, {"email/welcome.hbs": (EN_EMAIL, zh.replace("<!---------------->", ""))})
    errs, _ = V.check(root, verbose=False)
    assert any(e.startswith("V5") for e in errs)


def test_leftover_slot(tmp_path):
    zh, _ = stub(EN_EMAIL)
    root = build(tmp_path, {"email/welcome.hbs": (EN_EMAIL, zh + "⟦0⟧")})
    errs, _ = V.check(root, verbose=False)
    assert any(e.startswith("V6") for e in errs)


def test_unexpected_file(tmp_path):
    zh, _ = stub(EN_EMAIL)
    root = build(tmp_path, {"email/welcome.hbs": (EN_EMAIL, zh)})
    (root / "templates" / "extra.hbs").write_text("x", encoding="utf-8")
    errs, _ = V.check(root, verbose=False)
    assert any(e.startswith("V1") for e in errs)


def test_scss_not_allowed(tmp_path):
    zh, _ = stub(EN_EMAIL)
    root = build(tmp_path, {"email/welcome.hbs": (EN_EMAIL, zh)})
    (root / "templates" / "scss").mkdir(parents=True)
    (root / "templates" / "scss" / "vaultwarden.scss.hbs").write_text("x", encoding="utf-8")
    errs, _ = V.check(root, verbose=False)
    assert any("scss" in e for e in errs)


def test_missing_tm_entry(tmp_path):
    zh, _ = stub(EN_EMAIL)
    root = build(tmp_path, {"email/welcome.hbs": (EN_EMAIL, zh)})
    (root / "i18n" / "zh-CN.json").write_text('{"entries": {}}', encoding="utf-8")
    errs, _ = V.check(root, verbose=False)
    assert any(e.startswith("V7") for e in errs)
