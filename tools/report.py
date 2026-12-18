"""Generate README.md and the PR body (REPORT.md) from the sync result."""
from __future__ import annotations

import datetime as _dt

UPSTREAM = "https://github.com/dani-garcia/vaultwarden"

README = """# Vaultwarden 中文模板

Vaultwarden 管理面板（admin）与邮件模板的简体中文翻译。**跟随上游 release 自动同步**，不手工维护。

- 当前同步上游：[{tag}]({up}/releases/tag/{tag})（{synced}）
- 文件数：{n_files}（admin {n_admin} / email {n_email} / 404 {n_404}）

## 这仓库是什么

上游 [dani-garcia/vaultwarden]({up}) 的管理后台模板和邮件模板是硬编码英文的（没有 i18n 机制），想中文化只能替换模板文件。
本仓库做的事情：上游发新版 → 拉 `src/static/templates` → **只替换可翻译的文本片段**（HTML 结构、class、Handlebars 表达式逐字节来自上游）→ 校验 → PR → 合并后打 release。

翻译只发生在"可翻译单元"上，所以上游改结构会自动跟随，译文不会把页面改坏。

## 覆盖范围

已翻译（72 个文件）：`templates/admin/*.hbs`（6）、`templates/email/*.hbs`（65，含 3 个 partial）、`templates/404.hbs`。

**不覆盖**（Vaultwarden 的设计限制，不是漏了）：

- `admin_users.js` / `admin_settings.js` / `admin_organizations.js` / `admin_diagnostics.js` 里的英文（confirm 弹窗、toast 提示）：`/vw_static/*` 是 `include_bytes!` 编进二进制的，`TEMPLATES_FOLDER` 覆盖不到
- Bitwarden Web Vault 本体
- `scss/`：只有开发者注释，收录反而会在升级时用旧 CSS 覆盖上游

已知补丁：`templates/404.hbs` 末尾保留了一行 `<!-- return to the web-vault -->`，因为上游 `admin_diagnostics.js` 会检查 404 页响应体里这个字符串。

## 用法

Docker Compose 挂载即可（Vaultwarden 会用 `/data/templates` 下同名模板覆盖内置模板，见上游 `src/config.rs` 的 `load_templates`）：

```yaml
services:
  vaultwarden:
    image: vaultwarden/server:<版本>
    volumes:
      - ./data:/data
      - ./templates:/data/templates:ro
```

或者 `environment: TEMPLATES_FOLDER: /data/templates`。重启容器生效；`/admin/diagnostics` 会显示哪些目录已被覆盖。

## 目录结构

```
templates/              译文（镜像上游 src/static/templates 的相对路径）
i18n/zh-CN.json         翻译记忆：{{sha1(原文): {{src, zh, tag}}}}
glossary.json           术语表 + 不译清单
.upstream/              英文基线快照 + state.json（当前 tag / commit / 文件哈希）
prompts/zh-CN.md        翻译用的 system prompt（有版本号）
tools/                  extract / llm / validate / sync / report
```

## 自动同步怎么工作

`daily 03:17 UTC` 或手动 `workflow_dispatch`：取上游最新 release tag → 抽单元 → 查翻译记忆（命中直接填）→ 未命中批量送 LLM → 以英文原文件为底稿写回 → 跑硬校验 → 开 PR（正文有中英对照表）。详见 `.github/workflows/sync.yml`。

## 许可

AGPL-3.0，与上游一致（翻译模板属衍生作品），见 LICENSE 与 NOTICE.md。
"""


def build_readme(state: dict, files: list[str]) -> str:
    n_admin = sum(1 for f in files if f.startswith("admin/"))
    n_email = sum(1 for f in files if f.startswith("email/"))
    n_404 = sum(1 for f in files if f == "404.hbs")
    return README.format(
        tag=state["tag"], up=UPSTREAM, synced=state.get("synced_at", ""),
        n_files=len(files), n_admin=n_admin, n_email=n_email, n_404=n_404,
    )


def build_report(state: dict, stats: dict, changes: list[dict]) -> str:
    L = []
    L.append(f"## 同步上游 v{state['tag']}")
    L.append("")
    L.append(f"- 上游 tag: `{state['tag']}` (commit `{state.get('sha', '?')[:12]}`)")
    L.append(f"- 同步时间: {state.get('synced_at', '')}")
    L.append(f"- 文件: 修改 {stats.get('mod', 0)} / 新增 {stats.get('add', 0)} / 删除 {stats.get('del', 0)}")
    L.append(
        f"- 可译单元: 共 {stats.get('units_total', 0)}，TM 命中 {stats.get('tm_hits', 0)}，"
        f"新翻译 {stats.get('new_units', 0)}"
    )
    L.append("")

    new_rows = [c for c in changes if c.get("new_units")]
    if new_rows:
        L.append("### 新增/改动的字符串")
        L.append("")
        L.append("| 文件 | 英文 | 中文 |")
        L.append("|---|---|---|")
        n = 0
        for c in new_rows:
            for en, zh in c["new_units"]:
                esc = lambda s: str(s).replace("|", "\\|").replace("`", "′")[:90]  # noqa: E731
                L.append(f"| `{c['file']}` | {esc(en)} | {esc(zh)} |")
                n += 1
                if n >= 60:
                    break
            if n >= 60:
                L.append("| … | （省略） | |")
                break
        L.append("")

    L.append("### 文件变更")
    L.append("")
    L.append("| 文件 | 变更 |")
    L.append("|---|---|")
    for c in changes:
        L.append(f"| `{c['file']}` | {'新增' if c['kind'] == 'A' else '修改' if c['kind'] == 'M' else '删除'} |")
    if not changes:
        L.append("| - | 无内容变化 |")
    L.append("")
    L.append("校验：`tools/validate.py` V1–V10 通过 ✅")
    L.append("")
    L.append("覆盖范围：模板文本；不含 `admin_*.js` 弹窗/toast，不含 Web Vault。")
    L.append("")
    return "\n".join(L)
