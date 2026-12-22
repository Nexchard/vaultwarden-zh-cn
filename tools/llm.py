"""OpenAI-compatible chat client + the JSON contract gate for one batch of units."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

from extract import SLOT_RE, slots_of

UA = "vaultwarden-zh-sync/1.0 (+https://github.com/Nexchard/vaultwarden-zh-cn)"


class LLMError(RuntimeError):
    pass


class BadBatch(LLMError):
    """The model answered, but the answer broke the contract (missing keys / slots)."""

    def __init__(self, message, bad_items=()):
        super().__init__(message)
        self.bad_items = list(bad_items)


def _endpoint() -> tuple[str, str, str, dict]:
    base = os.environ.get("LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")
    model = os.environ.get("LLM_MODEL", "deepseek-chat")
    key = os.environ.get("LLM_API_KEY", "")
    if not key:
        raise LLMError("LLM_API_KEY is not set")
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
        "User-Agent": UA,
    }
    extra = os.environ.get("LLM_EXTRA_HEADERS", "").strip()
    if extra:
        headers.update(json.loads(extra))
    return base, model, key, headers


def chat(messages: list[dict], *, temperature: float = 0.0, json_mode: bool = True,
         timeout: int = 240, retries: int = 3, model: str | None = None) -> str:
    base, default_model, _key, headers = _endpoint()
    url = f"{base}/chat/completions"
    payload = {"model": model or default_model, "temperature": temperature, "messages": messages}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}

    last = None
    for attempt in range(retries):
        body = dict(payload)
        try:
            req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.load(r)
            return data["choices"][0]["message"]["content"]
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:300]
            except Exception:  # pragma: no cover
                pass
            last = f"HTTP {e.code}: {detail}"
            if e.code == 400 and json_mode:
                # endpoint may not support response_format — try once without it
                payload.pop("response_format", None)
                json_mode = False
                continue
            if e.code in (401, 403):
                raise LLMError(last) from e
        except Exception as e:  # network, timeout, bad JSON
            last = f"{type(e).__name__}: {e}"
        time.sleep(2 * (attempt + 1))
    raise LLMError(f"chat failed after {retries} attempts: {last}")


def parse_json_object(content: str, n_items: int) -> dict[str, str]:
    txt = content.strip()
    txt = re.sub(r"^```(?:json)?\s*|\s*```$", "", txt).strip()
    out = json.loads(txt)
    if isinstance(out, list):
        if len(out) != n_items:
            raise ValueError(f"list length {len(out)} != {n_items}")
        out = {str(i): v for i, v in enumerate(out)}
    if not isinstance(out, dict):
        raise ValueError("not a JSON object")
    return {str(k): v for k, v in out.items()}


def translate_batch(items: list[dict], system_prompt: str) -> dict[str, str]:
    """items: [{i, file, kind, ctx, src, slots}] → {str(i): zh}.

    Gate: every i present, non-empty, and the ⟦n⟧ slot set unchanged.
    Raises BadBatch with the offending items so the caller can degrade them.
    """
    user = json.dumps(items, ensure_ascii=False)
    last_kind = None
    for attempt in range(2):
        content = chat([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user},
        ])
        try:
            out = parse_json_object(content, len(items))
        except Exception as e:
            last_kind = f"bad json: {e}"
            continue

        missing = [it for it in items if not str(out.get(str(it["i"]), "")).strip()]
        if missing:
            last_kind = f"missing keys: {[it['i'] for it in missing][:8]}"
            continue

        bad = []
        for it in items:
            zh = str(out[str(it["i"])])
            if sorted(slots_of(zh)) != sorted(slots_of(it["src"])):
                bad.append(it)
            elif "\n" in zh:
                bad.append(it)
        if bad:
            raise BadBatch(f"slot/newline violation in {len(bad)} units", bad)
        return out
    raise BadBatch(f"contract not met: {last_kind}", items)


def translate_degraded(text: str, system_prompt: str, ctx: str, file: str) -> str:
    """Last resort: no slots, single plain string."""
    out = translate_batch(
        [{"i": 0, "file": file, "kind": "text", "ctx": ctx[:80], "src": text, "slots": []}],
        system_prompt,
    )
    zh = str(out["0"])
    if SLOT_RE.search(zh):
        raise BadBatch("slots introduced into a slotless string")
    return zh
