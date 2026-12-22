#!/usr/bin/env python3
"""Offline hard checks: templates/** (zh) vs .upstream/templates/** (en baseline).

No network, no LLM. Exit code 1 on any error. Run by sync.py and by CI.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import extract as E  # noqa: E402
import review as RV  # noqa: E402
import terms  # noqa: E402

ROOT = HERE.parent

HBS_RE = re.compile(r"\{\{\{?.*?\}?\}\}", re.S)
TAG_RE = re.compile(r"<[^>]*>", re.S)
SEP = "<!---------------->"
ATTR_NORM = re.compile(r'\b(title|alt|placeholder|aria-label|value)\s*=\s*"[^"]*"', re.I)


def hbs_seq(t: str) -> list[str]:
    return HBS_RE.findall(t)


def tag_seq(t: str) -> list[str]:
    """Real tags only (HTML comments and <script>/<style> blocks excluded)."""
    return [ATTR_NORM.sub(r'\1=""', x.raw) for x in E.tokenize(t) if x.kind == "tag"]


def opaque_blocks(t: str) -> list[str]:
    return [x.raw for x in E.tokenize(t) if x.kind == "comment" and x.raw.startswith(("<style", "<script"))]


def load_tm(tm_path: Path) -> dict:
    if not tm_path.exists():
        return {}
    return json.loads(tm_path.read_text(encoding="utf-8")).get("entries", {})


def check(root: Path | None = None, verbose: bool = True):
    root = Path(root) if root else ROOT
    TPL = root / "templates"
    BASE = root / ".upstream" / "templates"
    TM_PATH = root / "i18n" / "zh-CN.json"
    errs: list[str] = []
    warns: list[str] = []
    tm = load_tm(TM_PATH)
    _gt, dnt = terms.load()
    skip = terms.make_skip(dnt)

    if not BASE.is_dir():
        return ["missing .upstream/templates baseline (run tools/sync.py first)"], []

    base_files = {p.relative_to(BASE).as_posix() for p in BASE.rglob("*.hbs")}
    tpl_files = {p.relative_to(TPL).as_posix() for p in TPL.rglob("*") if p.is_file()} if TPL.is_dir() else set()

    for f in sorted(tpl_files - base_files):
        errs.append(f"V1 unexpected file in templates/: {f}")
    for f in sorted(base_files - tpl_files):
        errs.append(f"V1 missing file in templates/: {f}")
    for f in sorted(tpl_files):
        if f.startswith("scss/") or not f.endswith(".hbs"):
            errs.append(f"V1 scss/ or non-hbs must not be shipped: {f}")

    for rel in sorted(base_files & tpl_files):
        en = (BASE / rel).read_text(encoding="utf-8")
        zh = (TPL / rel).read_text(encoding="utf-8")

        # V2 handlebars token sequence identical
        a, b = hbs_seq(en), hbs_seq(zh)
        if a != b:
            errs.append(f"V2 {rel}: handlebars sequence differs ({len(a)} vs {len(b)} tokens)")

        # V3 tag sequence identical (attribute text values normalised) + style/script blocks byte-identical
        a2, b2 = tag_seq(en), tag_seq(zh)
        if a2 != b2:
            diff = next((i for i, (x, y) in enumerate(zip(a2, b2)) if x != y), min(len(a2), len(b2)))
            errs.append(f"V3 {rel}: tag sequence differs at tag #{diff}")
        if opaque_blocks(en) != opaque_blocks(zh):
            errs.append(f"V3 {rel}: <style>/<script> block changed")

        # V6 stray slot markers
        if "⟦" in zh:
            errs.append(f"V6 {rel}: leftover ⟦n⟧ slot marker")

        # V4 structural pass: lenient extraction (no letter filter, no DNT skip) on both sides
        eu = E.extract(en, letters=False)
        zu = E.extract(zh, letters=False)
        if len(eu) != len(zu):
            errs.append(f"V4 {rel}: unit count differs ({len(eu)} en vs {len(zu)} zh)")
        else:
            for x, y in zip(eu, zu):
                if sorted(E.slots_of(x.protected)) != sorted(E.slots_of(y.protected)):
                    errs.append(f"V4 {rel}: slots differ for unit {x.protected[:50]!r}")

        # V7 / V10 production pass: exactly the units sync would translate
        for x in E.extract(en, skip=skip):
            e = tm.get(x.key)
            if not e or not str(e.get("zh", "")).strip():
                errs.append(f"V7 {rel}: no TM entry for {x.protected[:50]!r}")
            elif str(e["zh"]) == x.protected:
                warns.append(f"V10 {rel}: untranslated? {x.protected[:70]!r}")
            else:
                for tok in RV.residue(str(e["zh"])):
                    warns.append(f"V11 {rel}: leftover English {tok!r} in {str(e['zh'])[:60]!r}")

        # V5 email separator / subject rules
        if SEP in en:
            if zh.count(SEP) != 1:
                errs.append(f"V5 {rel}: separator count {zh.count(SEP)} != 1")
            else:
                subject = zh.split(SEP)[0].strip()
                if "\n" in subject or not subject:
                    errs.append(f"V5 {rel}: bad subject line {subject!r}")
                if not zh.split(SEP)[1].strip():
                    errs.append(f"V5 {rel}: empty body")

    # V9 diagnostics page coupling
    p404 = TPL / "404.hbs"
    if p404.exists() and "return to the web-vault" not in p404.read_text(encoding="utf-8"):
        errs.append("V9 templates/404.hbs: missing 'return to the web-vault' (admin_diagnostics.js check)")

    # V8 pybars3 compile
    try:
        from pybars import Compiler  # type: ignore

        comp = Compiler()
        for rel in sorted(tpl_files):
            if not rel.endswith(".hbs"):
                continue
            try:
                comp.compile((TPL / rel).read_text(encoding="utf-8"))
            except Exception as e:  # noqa: BLE001
                errs.append(f"V8 {rel}: pybars compile failed: {e}")
    except ImportError:
        warns.append("V8 skipped: pybars3 not installed")

    if verbose:
        print(f"validate: {len(base_files)} files, {len(errs)} errors, {len(warns)} warnings")
        for e in errs:
            print("  ERROR", e)
        for w in warns[:20]:
            print("  warn ", w)
        if len(warns) > 20:
            print(f"  ... and {len(warns) - 20} more warnings")
    return errs, warns


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=None, help="repo root (default: parent of tools/)")
    args = ap.parse_args()
    errors, _ = check(args.root)
    sys.exit(1 if errors else 0)
