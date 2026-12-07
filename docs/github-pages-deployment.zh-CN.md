# GitHub Pages 部署指南（Quant Detective 直觉化决策终端）

仓库现已在 `site/index.html`（含 `site/.nojekyll`）提供零构建依赖、零后端依赖的静态交易决策与辅导终端。

## 一、启用方式（两种任选）

1. **GitHub Actions 官方静态部署（推荐）**
   - 在仓库 **Settings → Pages → Build and deployment → Source** 选择 **GitHub Actions**，并新建 `.github/workflows/deploy-pages.yml`（最小权限模板如下）：

```yaml
name: Deploy Quant Detective Site to GitHub Pages

on:
  push:
    branches: [main]
    paths: ["site/**", ".github/workflows/deploy-pages.yml"]
  workflow_dispatch:

permissions:
  contents: read
  pages: write
  id-token: write

concurrency:
  group: "pages"
  cancel-in-progress: false

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/configure-pages@v5
      - uses: actions/upload-pages-artifact@v3
        with:
          path: site
  deploy:
    needs: build
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - id: deployment
        uses: actions/deploy-pages@v4
```

2. **本地或自托管一键预览**
   - 直接用浏览器打开 `site/index.html`，或运行 `python -m http.server 8080 --directory site`。
   - 支持点击页面内 **导入 scan.json** 直接加载 `QD_WATCH_OUTPUT` 或 `signal_ledger.jsonl` 的真实运行产物。
