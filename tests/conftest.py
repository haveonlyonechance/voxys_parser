from __future__ import annotations

import os

# Обязательный ENV для Settings, подставляем до импорта модулей приложения
os.environ.setdefault(
    "DATABASE_URL",
    "sqlite:///file:test_only?mode=memory&cache=shared&uri=true",
)
