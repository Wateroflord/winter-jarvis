"""Джарвис — голосовой помощник для ПК с HUD в стиле Тони Старка. Всё работает локально и бесплатно."""

try:  # номер сборки подставляет GitHub Actions (jarvis/_build.py)
    from ._build import BUILD  # type: ignore
except Exception:  # noqa: BLE001
    BUILD = 0

VERSION = f"1.0.{BUILD}"
APP_TITLE = "Джарвис"
