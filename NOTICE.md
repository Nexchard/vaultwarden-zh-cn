# 归属声明

本仓库 `templates/` 目录是 [dani-garcia/vaultwarden](https://github.com/dani-garcia/vaultwarden) 的 `src/static/templates/` 的简体中文译本（衍生作品）。

- 上游仓库：<https://github.com/dani-garcia/vaultwarden>（AGPL-3.0）
- 本仓库许可：AGPL-3.0，见 `LICENSE`；翻译模板作为衍生作品沿用上游许可
- 英文基线：`.upstream/templates/`，与 `.upstream/state.json` 里记录的 tag 一一对应
- 结构未改：HTML 标记、属性、`<style>`/`<script>` 块、Handlebars 表达式全部来自上游原文；只替换了用户可见的文本片段（`tools/extract.py` 的 "unit"）
- 唯一的结构性补丁：`404.hbs` 末尾一行 `<!-- return to the web-vault -->`，因为上游 `admin_diagnostics.js` 会检查 404 页响应体是否包含这个字符串
- 翻译由自动化流水线生成（`tools/` + `.github/workflows/sync.yml`），误译欢迎提 issue 或 PR

本项目与 Vaultwarden 上游、Bitwarden, Inc. 均无关联，也不代表其立场。
