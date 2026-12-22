#!/usr/bin/env python3
"""Sync Vaultwarden admin/email templates from upstream and translate the text units.

  fetch upstream tarball → extract units → TM lookup → LLM for misses →
  rebuild on top of the English source → validate → write files/state/report.

Read-only on upstream. Every write lands in this repo.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import extract as E  # noqa: E402
import llm  # noqa: E402
import report as R  # noqa: E402
import review as RV  # noqa: E402
import terms  # noqa: E402
import validate as V  # noqa: E402

REPO = HERE.parent
UPSTREAM = "dani-garcia/vaultwarden"
UA = "vaultwarden-zh-sync/1.0 (+https://github.com/Nexchard/vaultwarden-zh-cn)"
BATCH_UNITS = 30
BATCH_CHARS = 4000
EXTRA = {"404.hbs": "<!-- return to the web-vault -->"}


def log(*a):
    print(*a, flush=True)


def http_get(url: str, timeout: int = 180) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def gh_token() -> str:
    return os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""


def api_json(url: str):
    headers = {"User-Agent": UA}
    tok = gh_token()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read())
    except Exception as e:  # noqa: BLE001
        log(f"  (api) {url}: {e}")
        return None


def latest_tag() -> str:
    """Latest upstream release tag without the GitHub API.

    Anonymous api.github.com calls get 60 req/h per IP, and hosted runners share
    egress IPs → HTTP 403 rate limit exceeded. The releases/latest page 302s to
    /releases/tag/<tag> and carries no such quota.
    """
    url = f"https://github.com/{UPSTREAM}/releases/latest"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            m = re.search(r"/releases/tag/([^/?#]+)", r.geturl())
        if m:
            return urllib.parse.unquote(m.group(1))
        log(f"  (latest) {url}: no tag in redirect ({r.geturl()})")
    except Exception as e:  # noqa: BLE001
        log(f"  (latest) {url}: {e}")
    rel = api_json(f"https://api.github.com/repos/{UPSTREAM}/releases/latest")
    if rel and rel.get("tag_name"):
        return rel["tag_name"]
    raise SystemExit("cannot resolve latest upstream release")


def ref_sha(ref: str) -> str:
    """Commit sha for a tag/ref via git ls-remote (no API quota); "" if unknown."""
    try:
        p = subprocess.run(
            ["git", "ls-remote", "--tags", f"https://github.com/{UPSTREAM}",
             f"refs/tags/{ref}", f"refs/tags/{ref}^{{}}"],
            capture_output=True, text=True, timeout=60, check=False)
        if p.returncode == 0 and p.stdout.strip():
            rows = [ln.split() for ln in p.stdout.splitlines() if ln.strip()]
            peeled = [sha for sha, name in rows if name.endswith("^{}")]
            return (peeled or [rows[0][0]])[0]
    except Exception as e:  # noqa: BLE001
        log(f"  (sha) git ls-remote {ref}: {e}")
    info = api_json(f"https://api.github.com/repos/{UPSTREAM}/commits/{ref}")
    return (info or {}).get("sha", "")


def resolve_ref(ref: str | None) -> tuple[str, str]:
    """→ (tag, sha). Empty ref = latest release."""
    tag = ref or latest_tag()
    return tag, ref_sha(tag)


def fetch_templates(ref: str) -> tuple[dict[str, str], str]:
    """→ ({rel: text}, resolved_ref). Tries refs/tags/<ref> then plain <ref>."""
    last = None
    for suffix in (f"refs/tags/{ref}", ref):
        url = f"https://codeload.github.com/{UPSTREAM}/tar.gz/{suffix}"
        try:
            data = http_get(url)
            break
        except urllib.error.HTTPError as e:
            last = e
            data = None
    if not data:
        raise SystemExit(f"cannot download upstream tarball for {ref}: {last}")

    out: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            p = m.name.split("/", 1)[1] if "/" in m.name else m.name
            if not p.startswith("src/static/templates/") or not p.endswith(".hbs"):
                continue
            rel = p[len("src/static/templates/"):]
            if rel.startswith("scss/"):
                continue  # comments only, and overriding scss on an old version breaks the UI
            out[rel] = tf.extractfile(m).read().decode("utf-8")
    if not out:
        raise SystemExit("no templates found in upstream tarball")
    return out, ref


def load_prompt() -> tuple[str, str]:
    """prompts/zh-CN.md → (version, system prompt with glossary injected)."""
    src = (REPO / "prompts" / "zh-CN.md").read_text(encoding="utf-8")
    m = re.match(r"#\s*prompt:\s*(\S+)\s*\n", src)
    version = m.group(1) if m else "v0"
    body = src[m.end():] if m else src
    gt, dnt = terms.load()
    body = body.replace("{{TERMS}}", json.dumps(gt, ensure_ascii=False, indent=0).replace("\n", " "))
    body = body.replace("{{DNT}}", ", ".join(dnt))
    return version, body.strip()


def ctx_of(text: str, u) -> str:
    before = " ".join(text[max(0, u.start - 80):u.start].split())
    return before[-60:]


def sha256_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def using_stub() -> bool:
    return os.environ.get("LLM_STUB") == "1"


def translate(items: list[dict], system: str) -> dict[str, str]:
    """items: llm payload rows → {i: zh}; degrades broken units to slotless pieces."""
    out: dict[str, str] = {}
    if using_stub():
        return {str(it["i"]): "中" + it["src"] for it in items}

    todo = list(items)
    for _round in range(3):
        if not todo:
            break
        pending: list[dict] = []
        for k in range(0, len(todo), BATCH_UNITS):
            batch = todo[k:k + BATCH_UNITS]
            # respect the char budget
            chunk, size = [], 0
            for it in batch:
                if chunk and size + len(it["src"]) > BATCH_CHARS:
                    pending.append(it)
                    continue
                chunk.append(it)
                size += len(it["src"])
            if not chunk:
                continue
            try:
                res = llm.translate_batch(chunk, system)
                out.update(res)
            except llm.BadBatch as e:
                bad_ids = {it["i"] for it in e.bad_items} or {it["i"] for it in chunk}
                for it in chunk:
                    if it["i"] in bad_ids:
                        pending.append(it)
                    else:
                        # valid ones from a partially good batch are re-requested next round
                        pending.append(it)
                log(f"  batch rejected ({e}); retrying {len(pending)} units")
        todo = pending
        if todo:
            time.sleep(3)

    for it in todo:  # last resort: split at slots, translate each text piece alone
        zh = degrade(it, system)
        out[str(it["i"])] = zh
    return out


def degrade(it: dict, system: str) -> str:
    parts = E.SLOT_RE.split(it["src"])
    texts = [p for p in parts if p.strip()]
    outs = [llm.translate_degraded(t.strip(), system, it.get("ctx", ""), it["file"]) for t in texts]
    buf, k = [], 0
    for i, seg in enumerate(parts):
        if seg.strip():
            buf.append(outs[k])
            k += 1
        if i < len(parts) - 1:
            buf.append(f"⟦{i}⟧")
    zh = "".join(buf)
    if "\n" in zh or sorted(E.slots_of(zh)) != sorted(E.slots_of(it["src"])):
        raise SystemExit(f"degraded translation still invalid for {it['file']}: {zh[:80]!r}")
    return zh


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="", help="upstream tag or commit (default: latest release)")
    ap.add_argument("--force-all", action="store_true", help="ignore the translation memory")
    ap.add_argument("--dry-run", action="store_true", help="write to --out instead of the repo")
    ap.add_argument("--out", default=".dryrun", help="output root for --dry-run")
    args = ap.parse_args()

    out_root = (REPO / args.out) if args.dry_run else REPO
    state_path = out_root / ".upstream" / "state.json"
    tm_path = out_root / "i18n" / "zh-CN.json"
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    tm: dict = {}
    if tm_path.exists():
        tm = json.loads(tm_path.read_text(encoding="utf-8")).get("entries", {})

    tag, sha = resolve_ref(args.ref or None)
    log(f"upstream: {tag} ({sha[:12] or '?'})")

    if not args.force_all and state.get("tag") == tag and not args.dry_run:
        log("already in sync — nothing to do")
        gh_out(changed=False, tag=tag)
        return 0

    files, tag = fetch_templates(tag)
    log(f"upstream templates: {len(files)} files")

    prompt_version, system = load_prompt()
    _gt, dnt = terms.load()
    skip = terms.make_skip(dnt)

    # ---- extract units + TM lookup ------------------------------------------------
    per_file: dict[str, list] = {}
    old_keys = set(tm.keys())
    misses: list[tuple[str, object]] = []
    hits = 0
    for rel in sorted(files):
        text = files[rel]
        units = E.extract(text, skip=skip)
        per_file[rel] = units
        for u in units:
            if (not args.force_all) and u.key in tm and str(tm[u.key].get("zh", "")).strip():
                hits += 1
            else:
                misses.append((rel, u))
    log(f"units: {hits + len(misses)} (tm hit {hits}, to translate {len(misses)})")

    # ---- translate misses ---------------------------------------------------------
    payload = [
        {"i": i, "file": rel, "kind": u.kind, "ctx": ctx_of(files[rel], u),
         "src": u.protected, "slots": u.slots}
        for i, (rel, u) in enumerate(misses)
    ]
    zh_map: dict[str, str] = {}
    review_rows: list[dict] = []
    if payload:
        zh_map = translate(payload, system)
        zh_map, review_rows = RV.review(payload, zh_map)
        if review_rows:
            n_fixed = sum(r["status"] == "fixed" for r in review_rows)
            n_flag = sum(r["status"] == "flag" for r in review_rows)
            n_unrev = sum(r["status"] == "unreviewed" for r in review_rows)
            log(f"review: {len(review_rows)} units (ok {len(review_rows) - n_fixed - n_flag - n_unrev}, "
                f"fixed {n_fixed}, flag {n_flag}, unreviewed {n_unrev})")
            for r in review_rows:
                if r["status"] == "fixed":
                    log(f"  [fixed] {r['file']}: {r['zh_old'][:40]!r} → {r['zh_new'][:40]!r}"
                        f" ({r['issue']}: {r['note'][:60]})")
                elif r["status"] == "flag":
                    log(f"  [flag]  {r['file']}: {r['zh_old'][:50]!r} ({r['issue']}: {r['note'][:60]})")
        for i, (rel, u) in enumerate(misses):
            zh = zh_map[str(i)]
            tm[u.key] = {"src": u.protected, "zh": zh, "n_slots": len(u.slots), "tag": tag,
                         "prompt": prompt_version}

    # ---- rebuild ------------------------------------------------------------------
    old_tpl = out_root / "templates"
    new_files: dict[str, str] = {}
    changes: list[dict] = []
    new_unit_rows: list[tuple[str, str, str]] = []

    for rel in sorted(files):
        en = files[rel]
        text = en
        rows = []
        for u in sorted(per_file[rel], key=lambda x: -x.start):
            entry = tm.get(u.key)
            if not entry:
                continue
            zh = str(entry["zh"])
            if u.key not in old_keys:
                rows.append((u.protected, zh))
                new_unit_rows.append((rel, u.protected, zh))
            text = text[:u.start] + E.restore(zh, u.slots) + text[u.end:]

        # post-processing patches (must stay byte-stable so re-runs are no-ops)
        extra = EXTRA.get(rel)
        if extra and extra not in text:
            text = text.rstrip("\n") + "\n" + extra + "\n"

        new_files[rel] = text
        old = (old_tpl / rel).read_text(encoding="utf-8") if (old_tpl / rel).exists() else None
        if old is None:
            changes.append({"file": rel, "kind": "A", "new_units": rows[:40]})
        elif old != text:
            changes.append({"file": rel, "kind": "M", "new_units": rows[:40]})

    for p in sorted(old_tpl.rglob("*.hbs")) if old_tpl.is_dir() else []:
        rel = p.relative_to(old_tpl).as_posix()
        if rel not in new_files:
            changes.append({"file": rel, "kind": "D", "new_units": []})

    # ---- write --------------------------------------------------------------------
    tpl_dir = out_root / "templates"
    base_dir = out_root / ".upstream" / "templates"
    tpl_dir.mkdir(parents=True, exist_ok=True)
    base_dir.mkdir(parents=True, exist_ok=True)
    for rel, text in new_files.items():
        for d in (tpl_dir / rel, base_dir / rel):
            d.parent.mkdir(parents=True, exist_ok=True)
        (tpl_dir / rel).write_text(text, encoding="utf-8")
        (base_dir / rel).write_text(files[rel], encoding="utf-8")
    # remove stale files
    for root in (tpl_dir, base_dir):
        for p in sorted(root.rglob("*.hbs")):
            rel = p.relative_to(root).as_posix()
            if rel not in new_files:
                p.unlink()

    tm_doc = {"version": 1, "prompt": prompt_version,
              "entries": {k: tm[k] for k in sorted(tm, key=lambda k: tm[k].get("src", ""))}}
    tm_path.parent.mkdir(parents=True, exist_ok=True)
    tm_path.write_text(json.dumps(tm_doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    state = {
        "tag": tag,
        "sha": sha,
        "synced_at": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()),
        "prompt": prompt_version,
        "files": {rel: sha256_text(txt) for rel, txt in sorted(new_files.items())},
    }
    (out_root / ".upstream").mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    stats = {"units_total": hits + len(misses), "tm_hits": hits, "new_units": len(misses),
             "mod": sum(c["kind"] == "M" for c in changes), "add": sum(c["kind"] == "A" for c in changes),
             "del": sum(c["kind"] == "D" for c in changes)}
    (out_root / "UPSTREAM_VERSION").write_text(tag + "\n", encoding="utf-8")
    (out_root / "README.md").write_text(R.build_readme(state, sorted(new_files)), encoding="utf-8")
    (out_root / "REPORT.md").write_text(R.build_report(state, stats, changes, review_rows), encoding="utf-8")

    # ---- validate -----------------------------------------------------------------
    errs, warns = V.check(out_root)
    log(f"validate: {len(errs)} errors, {len(warns)} warnings")
    for e in errs[:30]:
        log("  ERROR", e)

    changed = bool(changes) or state.get("tag") != tag
    gh_out(changed=changed, tag=tag)
    log(f"done. changed={changed}  report={out_root / 'REPORT.md'}")
    return 1 if errs else 0


def gh_out(**kv):
    path = os.environ.get("GITHUB_OUTPUT")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as f:
        for k, v in kv.items():
            f.write(f"{k}={str(v).lower() if isinstance(v, bool) else v}\n")


if __name__ == "__main__":
    sys.exit(main())
