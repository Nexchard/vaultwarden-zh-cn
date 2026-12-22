import json

import pytest

import llm
import report as R
import review


def item(i=0, src="Your Vaultwarden Sends Verification Code",
         file="email/sends_otp.hbs", kind="text"):
    return {"i": i, "file": file, "kind": kind, "ctx": "", "src": src, "slots": []}


# ---------------------------------------------------------------- residue lint
def test_residue_flags_verb_kept_as_noun():
    assert review.residue("您的 Vaultwarden Sends 验证码") == ["Sends"]
    assert review.residue("你的 Vaultwarden 验证码") == []


def test_residue_allows_brands_acronyms_identifiers():
    zh = ("请访问 GitHub 上的 wiki，或用 ADMIN_TOKEN 配置 SMTP/HTTPS、IPv4 与 userId、"
          "github.com、config.json 运行 `vaultwarden hash`；连接用 Websocket，值可为 true。")
    assert review.residue(zh) == []


def test_residue_flags_plain_english_words():
    assert set(review.residue("Failed to load settings")) == {"Failed", "load", "settings"}


# ---------------------------------------------------------------- AI reviewer
@pytest.fixture(autouse=True)
def _no_stub(monkeypatch):
    monkeypatch.delenv("LLM_STUB", raising=False)
    monkeypatch.delenv("LLM_REVIEW", raising=False)
    monkeypatch.delenv("LLM_REVIEW_MODEL", raising=False)


def _fake_chat(verdicts):
    calls = []

    def chat(messages, **kw):
        calls.append((messages, kw))
        return json.dumps(verdicts)

    return chat, calls


def test_review_applies_valid_suggestion(monkeypatch):
    fake, _calls = _fake_chat({"0": {"ok": False, "issue": "untranslated",
                                     "note": "Sends 是动词", "suggest": "你的 Vaultwarden 验证码"}})
    monkeypatch.setattr(review.llm, "chat", fake)
    final, rows = review.review([item()], {"0": "您的 Vaultwarden Sends 验证码"})
    assert final["0"] == "你的 Vaultwarden 验证码"
    assert rows[0]["status"] == "fixed"
    assert rows[0]["zh_old"] == "您的 Vaultwarden Sends 验证码"
    assert rows[0]["zh_new"] == "你的 Vaultwarden 验证码"
    assert rows[0]["issue"] == "untranslated"


def test_review_payload_carries_residue_hint(monkeypatch):
    fake, calls = _fake_chat({"0": {"ok": True}})
    monkeypatch.setattr(review.llm, "chat", fake)
    review.review([item()], {"0": "您的 Vaultwarden Sends 验证码"})
    sent = json.loads(calls[0][0][1]["content"])
    assert sent[0]["en"] == "Your Vaultwarden Sends Verification Code"
    assert sent[0]["zh"] == "您的 Vaultwarden Sends 验证码"
    assert sent[0]["residue"] == ["Sends"]


def test_review_rejects_suggestion_that_drops_slot(monkeypatch):
    src = "Click ⟦0⟧here⟦1⟧ to continue"
    fake, _ = _fake_chat({"0": {"ok": False, "issue": "term", "note": "x",
                                "suggest": "点击⟦0⟧这里继续"}})
    monkeypatch.setattr(review.llm, "chat", fake)
    final, rows = review.review([item(src=src)], {"0": "点击⟦0⟧这里⟦1⟧继续"})
    assert final["0"] == "点击⟦0⟧这里⟦1⟧继续"
    assert rows[0]["status"] == "flag"


def test_review_rejects_suggestion_with_newline_or_residue(monkeypatch):
    for bad in ("第一行\n第二行", "你的 Vaultwarden Sends 验证码"):
        fake, _ = _fake_chat({"0": {"ok": False, "issue": "untranslated", "note": "x",
                                    "suggest": bad}})
        monkeypatch.setattr(review.llm, "chat", fake)
        final, rows = review.review([item()], {"0": "您的 Vaultwarden Sends 验证码"})
        assert final["0"] == "您的 Vaultwarden Sends 验证码"
        assert rows[0]["status"] == "flag"


def test_review_flag_without_suggestion_keeps_translation(monkeypatch):
    fake, _ = _fake_chat({"0": {"ok": False, "issue": "mistranslation", "note": "意思反了"}})
    monkeypatch.setattr(review.llm, "chat", fake)
    final, rows = review.review([item()], {"0": "原文译文"})
    assert final["0"] == "原文译文"
    assert rows[0]["status"] == "flag"
    assert rows[0]["note"] == "意思反了"


def test_review_ok_but_residue_flags(monkeypatch):
    fake, _ = _fake_chat({"0": {"ok": True}})
    monkeypatch.setattr(review.llm, "chat", fake)
    final, rows = review.review([item()], {"0": "您的 Vaultwarden Sends 验证码"})
    assert final["0"] == "您的 Vaultwarden Sends 验证码"
    assert rows[0]["status"] == "flag"
    assert "Sends" in rows[0]["note"]


def test_review_contract_violation_marks_unreviewed(monkeypatch):
    calls = []

    def chat(messages, **kw):
        calls.append(1)
        return "{}"  # missing every i → contract not met, retried once

    monkeypatch.setattr(review.llm, "chat", chat)
    final, rows = review.review([item()], {"0": "译文"})
    assert final["0"] == "译文"
    assert rows[0]["status"] == "unreviewed"
    assert len(calls) == 2


def test_review_llm_error_never_fails_sync(monkeypatch):
    def chat(messages, **kw):
        raise llm.LLMError("HTTP 500")

    monkeypatch.setattr(review.llm, "chat", chat)
    final, rows = review.review([item()], {"0": "译文"})
    assert final["0"] == "译文"
    assert rows[0]["status"] == "unreviewed"


def test_review_model_override(monkeypatch):
    fake, calls = _fake_chat({"0": {"ok": True}})
    monkeypatch.setattr(review.llm, "chat", fake)
    monkeypatch.setenv("LLM_REVIEW_MODEL", "stronger-model")
    review.review([item()], {"0": "你的 Vaultwarden 验证码"})
    assert calls[0][1]["model"] == "stronger-model"


def test_review_skipped_when_disabled_or_no_payload(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("chat must not be called")

    monkeypatch.setattr(review.llm, "chat", boom)
    assert review.review([], {}) == ({}, [])
    monkeypatch.setenv("LLM_REVIEW", "0")
    assert review.review([item()], {"0": "x"}) == ({"0": "x"}, [])


# ---------------------------------------------------------------- report
def test_report_renders_review_sections():
    state = {"tag": "1.38.0", "sha": "d9c15a57f626", "synced_at": "2026-12-22"}
    stats = {"units_total": 459, "tm_hits": 454, "new_units": 5, "mod": 1, "add": 2, "del": 0}
    rows = [
        {"i": 0, "file": "email/sends_otp.hbs", "en": "Your Vaultwarden Sends Verification Code",
         "zh_old": "您的 Vaultwarden Sends 验证码", "zh_new": "你的 Vaultwarden 验证码",
         "status": "fixed", "issue": "untranslated", "note": "Sends 是动词"},
        {"i": 1, "file": "admin/users.hbs", "en": "Enable user",
         "zh_old": "启用用户", "zh_new": "启用用户",
         "status": "flag", "issue": "term", "note": "术语表要求 User → 用户"},
        {"i": 2, "file": "admin/users.hbs", "en": "Role", "zh_old": "角色", "zh_new": "角色",
         "status": "unreviewed", "issue": "", "note": ""},
    ]
    body = R.build_report(state, stats, [], rows)
    assert "### AI 复核（本次新译单元）" in body
    assert "复核 3 条：通过 0 · 自动修订 1 · 待人工确认 1 · 未复核 1" in body
    assert "#### 自动修订" in body and "Sends 是动词" in body
    assert "#### ⚠ 待人工确认" in body
    assert "#### 未复核" in body
