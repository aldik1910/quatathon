"""Считает числа для раздела «Проверка» заранее, чтобы аналитик не ждал: python make_check.py

Запускайте после изменения правил или проверки. Если забыть, об этом скажет tests/test_app.py.
"""
import json

from app import CHECK, quality

CHECK.write_text(json.dumps(quality(), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
print(f"Записано: {CHECK}")
