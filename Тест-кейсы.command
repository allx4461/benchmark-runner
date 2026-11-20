#!/bin/zsh
# Двойной клик в Finder — открывает страницу запуска тест-кейсов в браузере.
cd "$(dirname "$0")" || exit 1
exec python3 -m case_runner serve --open
