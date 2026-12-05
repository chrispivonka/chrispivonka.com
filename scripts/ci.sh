#!/usr/bin/env bash
# Repository-specific CI check, run by the shared pipeline (custom-checks): spelling.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
pipx run --spec "codespell>=2,<3" codespell --ignore-words .codespellignore --skip ".git,node_modules,.venv,venv,__tests__,package-lock.json"
