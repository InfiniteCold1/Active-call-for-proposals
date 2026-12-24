name: Update funding calls

on:
  schedule:
    - cron: "30 0 */3 * *"
  workflow_dispatch:
  push:
    paths:
      - ".github/workflows/update.yml"
      - "merge_calls.py"

permissions:
  contents: write

jobs:
  update:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0

      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Run merge script
        run: python merge_calls.py

      - name: Auto-commit calls.json
        uses: stefanzweifel/git-auto-commit-action@v5
        with:
          commit_message: "Update calls.json"
          file_pattern: calls.json
