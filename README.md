# Vaultwarden 中文模板

Vaultwarden 管理面板（admin）与邮件模板的简体中文翻译。**跟随上游 release 自动同步**，不手工维护。

- 当前同步上游：[1.38.0](https://github.com/dani-garcia/vaultwarden/releases/tag/1.38.0)（2026-12-22 01:33 UTC）
- 文件数：74（admin 6 / email 67 / 404 1）

## 这仓库是什么

上游 [dani-garcia/vaultwarden](https://github.com/dani-garcia/vaultwarden) 的管理后台模板和邮件模板是硬编码英文的（没有 i18n 机制），想中文化只能替换模板文件。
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
i18n/zh-CN.json         翻译记忆：{sha1(原文): {src, zh, tag}}
glossary.json           术语表 + 不译清单 + keep_english（允许保留英文的词）
.upstream/              英文基线快照 + state.json（当前 tag / commit / 文件哈希）
prompts/zh-CN.md        翻译用的 system prompt（有版本号）
prompts/review-zh-CN.md 译文复核的 system prompt（次轮 AI 审查 + 修订）
tools/                  extract / llm / review / validate / sync / report
```

## 自动同步怎么工作

`daily 03:17 UTC` 或手动 `workflow_dispatch`：取上游最新 release tag → 抽单元 → 查翻译记忆（命中直接填）→ 未命中批量送 LLM → **新译文再送 LLM 复核**（可自动修订，存疑的列在 PR 正文待人工确认）→ 以英文原文件为底稿写回 → 跑硬校验 → 开 PR（正文有中英对照表 + 复核结果）。复核 prompt 在 `prompts/review-zh-CN.md`（版本号 `# prompt: vN`）。详见 `.github/workflows/sync.yml`。

## 许可

AGPL-3.0，与上游一致（翻译模板属衍生作品），见 LICENSE 与 NOTICE.md。
