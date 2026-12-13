#!/usr/bin/env bash
# Builds https://max-sixty.github.io/sparkjoy/ into _site/: the essay, docs/when-to-compact.md, as
# its front page and docs/cost-model.md beside it. pandoc reads them as GitHub-flavored Markdown,
# maths included, so the docs stay the one source and read the same here as on GitHub. The pages
# workflow runs this on each push to main; to preview, run it and then
# `python3 -m http.server -d _site`.
set -euo pipefail
cd "$(dirname "$0")/.."

out=_site
rm -rf "$out"
mkdir -p "$out"

# page <doc> <output> <description>
page() {
  pandoc "$1" --from gfm --to html5 --standalone --syntax-highlighting none \
    --math-method katex:https://cdn.jsdelivr.net/npm/katex@0.19.1/dist/ \
    --template site/template.html --lua-filter site/filter.lua \
    --metadata pagetitle="$(sed -n '1s/^# //p' "$1")" \
    --metadata description="$3" \
    --metadata url="https://max-sixty.github.io/sparkjoy/${2%index.html}" \
    --output "$out/$2"
}

page docs/when-to-compact.md index.html \
  "What compacting costs in Claude Code, when it pays off, and a small open-source plugin that lets the model decide when to compact."
page docs/cost-model.md cost-model.html \
  "This model weighs the cost of keeping a growing context against the cost of compacting it, and derives sparkjoy's turn-end and idle thresholds."

cp site/style.css site/og.png assets/icon.svg assets/logo-light.svg assets/logo-dark.svg "$out/"
