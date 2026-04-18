#!/bin/bash
set -e

# Запускаем виртуальный X-сервер, чтобы headed Chrome работал без монитора
# BROWSER_HEADLESS=false (дефолт). Qrator и kad.arbitr режут headless
Xvfb :99 -screen 0 1280x1024x24 -nolisten tcp &
export DISPLAY=:99

exec python -m bankruptcy_parser "$@"
