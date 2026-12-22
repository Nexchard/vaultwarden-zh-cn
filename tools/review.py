"""Second-pass review of freshly translated units.

Two layers:
1. residue(): deterministic lint — Latin words left in the Chinese text that are
   not brand names / acronyms / identifiers (catches "Sends" mistook for a noun).
2. LLM reviewer: reads en + zh (+ residue hint), answers per unit ok / flag with
   an optional revised translation. Suggestions are slot-checked and residue-
   checked before they replace the translation.

Runs only on units translated in this sync (never on TM hits). Advisory: a
reviewer outage degrades to status="unreviewed" and never fails the sync.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import extract as E  # noqa: E402
import llm  # noqa: E402
import terms  # noqa: E402

PROMPT_PATH = HERE.parent / "prompts" / "review-zh-CN.md"
BATCH_UNITS = 30
_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:[._+@-][A-Za-z0-9]+)*")
_ID_CHAR = re.compile(r"[0-9._+@-]")
_CAMEL = re.compile(r"[a-z][A-Z]")
_ENTITY = re.compile(r"&[A-Za-z]+;")
ISSUES = {"untranslated", "mistranslation", "term", "awkward"}


def log(*a):
    print(*a, flush=True)


def keep_words() -> set[str]:
    """Lower-cased words that may stay in English: do_not_translate + keep_english."""
    g = json.loads(terms.GLOSSARY_PATH.read_text(encoding="utf-8"))
    names = list(g.get("do_not_translate", [])) + list(g.get("keep_english", []))
    out: set[str] = set()
    for s in names:
        for w in re.findall(r"[A-Za-z][A-Za-z0-9]*", s):
            out.add(w.lower())
    return out


def residue(zh: str, keep: set[str] | None = None) -> list[str]:
    """Latin words in a Chinese unit that are neither names nor identifiers.

    Tokens containing digits or ._+@- are identifiers (userId, github.com,
    argon2, verify-recover-delete); all-caps tokens are acronyms/env vars
    (HTTPS, DNS, ADMIN_TOKEN); everything else must be in keep_words
    (Vaultwarden, WebAuthn, Web, SMTP …). The rest is a suspect leftover —
    e.g. a verb the translator mistook for a proper noun.
    """
    keep = keep_words() if keep is None else keep
    out: list[str] = []
    for tok in _TOKEN.findall(_ENTITY.sub(" ", zh)):
        if len(tok) < 3:  # "to", "in", "A" … too noisy to be a signal
            continue
        if _ID_CHAR.search(tok) or _CAMEL.search(tok) or tok.upper() == tok or tok.lower() in keep:
            continue
        if tok not in out:
            out.append(tok)
    return out


def load_system() -> tuple[str, str]:
    src = PROMPT_PATH.read_text(encoding="utf-8")
    m = re.match(r"#\s*prompt:\s*(\S+)\s*\n", src)
    version = m.group(1) if m else "v0"
    body = src[m.end():] if m else src
    gt, _dnt = terms.load()
    g = json.loads(terms.GLOSSARY_PATH.read_text(encoding="utf-8"))
    body = body.replace("{{TERMS}}", json.dumps(gt, ensure_ascii=False))
    body = body.replace("{{KEEP}}", ", ".join(g.get("keep_english", [])))
    return version, body.strip()


def _review_enabled() -> bool:
    return os.environ.get("LLM_STUB") != "1" and os.environ.get("LLM_REVIEW", "1") != "0"


def review_batch(items: list[dict], system: str) -> dict[str, dict]:
    """{str(i): verdict}. Contract: every i present, value an object with bool `ok`."""
    last = ""
    for _ in range(2):
        content = llm.chat(
            [{"role": "system", "content": system},
             {"role": "user", "content": json.dumps(items, ensure_ascii=False)}],
            model=(os.environ.get("LLM_REVIEW_MODEL") or None),
        )
        try:
            out = llm.parse_json_object(content, len(items))
        except Exception as e:  # noqa: BLE001
            last = f"bad json: {e}"
            continue
        bad = [it["i"] for it in items
               if not isinstance(out.get(str(it["i"])), dict)
               or not isinstance(out[str(it["i"])].get("ok"), bool)]
        if bad:
            last = f"missing/invalid verdicts: {bad[:8]}"
            continue
        return {str(it["i"]): out[str(it["i"])] for it in items}
    raise llm.BadBatch(f"review contract not met: {last}", items)


def _valid_suggestion(suggest: object, src: str, keep: set[str]) -> bool:
    if not isinstance(suggest, str):
        return False
    s = suggest.strip()
    if not s or "\n" in s or s == src:
        return False
    if sorted(E.slots_of(s)) != sorted(E.slots_of(src)):
        return False
    return not residue(s, keep)


def review(payload: list[dict], zh_map: dict[str, str]) -> tuple[dict[str, str], list[dict]]:
    """Review newly translated units → (final zh_map, rows).

    payload rows are sync's {i, file, kind, ctx, src, slots}; zh_map is {str(i): zh}.
    row: {i, file, en, zh_old, zh_new, status, issue, note, residue}
    status: ok | fixed (auto-revised) | flag (needs human) | unreviewed.
    """
    if not payload or not _review_enabled():
        return zh_map, []
    _ver, system = load_system()
    keep = keep_words()
    final = dict(zh_map)
    rows: list[dict] = []

    for k in range(0, len(payload), BATCH_UNITS):
        batch = payload[k:k + BATCH_UNITS]
        items = []
        for it in batch:
            zh = final[str(it["i"])]
            items.append({
                "i": it["i"], "file": it["file"], "kind": it.get("kind", "text"),
                "en": it["src"], "zh": zh, "ctx": str(it.get("ctx", ""))[:60],
                "residue": residue(zh, keep),
            })
        try:
            verdicts = review_batch(items, system)
        except Exception as e:  # noqa: BLE001 — reviewer down must not fail the sync
            log(f"  review: batch failed, {len(batch)} units left unreviewed ({type(e).__name__}: {e})")
            for it, row in zip(batch, items):
                rows.append({"i": it["i"], "file": it["file"], "en": it["src"],
                             "zh_old": row["zh"], "zh_new": row["zh"], "status": "unreviewed",
                             "issue": "", "note": "", "residue": row["residue"]})
            time.sleep(2)
            continue

        for it, item in zip(batch, items):
            v = verdicts[str(it["i"])]
            zh = final[str(it["i"])]
            res = item["residue"]
            issue = str(v.get("issue") or "").strip()
            note = str(v.get("note") or "").strip()
            new_zh, status = zh, "ok"
            if v["ok"] is not True:
                if _valid_suggestion(v.get("suggest"), it["src"], keep):
                    new_zh, status = str(v["suggest"]).strip(), "fixed"
                    res = residue(new_zh, keep)
                    final[str(it["i"])] = new_zh
                else:
                    status = "flag"
            elif res:
                status = "flag"
                issue = issue or "residue"
                note = ((note + " ") if note else "") + \
                    f"规则检出未译英文 {res}，AI 认为可保留 — 请人工确认"
            rows.append({"i": it["i"], "file": it["file"], "en": it["src"],
                         "zh_old": zh, "zh_new": new_zh, "status": status,
                         "issue": issue, "note": note, "residue": res})
    return final, rows
