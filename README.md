# Outflow

Сайт для аналитика банка. Он загружает CSV с переводами, ставит каждой операции и каждому счёту риск от 0 до 100, называет причины и показывает на графе, как деньги шли через посредников. Риск только подсказывает, что проверить первым. Решение принимает человек.

- Готовый сайт: https://outflow-trace.vercel.app
- Видео: https://youtu.be/6aAc7Hkr0Xk
- Подробное описание решения: [Outflow_Paradox_final.pdf](Outflow_Paradox_final.pdf)

## Как запустить

Нужен Python 3.9 или новее. На GitHub нажмите **Code → Download ZIP** и распакуйте архив.

### Windows

Самый простой способ: откройте распакованную папку и дважды нажмите на `start.bat`. Он сам установит библиотеки и откроет сайт. Первый запуск занимает несколько минут.

Через PowerShell: откройте папку, где лежит `app.py`, нажмите на адресную строку Проводника, напишите `powershell` и нажмите Enter. Затем вводите команды по одной:

```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

Если команда `python` не найдена, в первой строке напишите `py` вместо `python`.

### macOS и Linux

Откройте терминал в папке, где лежит `app.py`, и вводите команды по одной:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py
```

Если на Ubuntu или Debian появилась ошибка про `venv`, выполните `sudo apt install python3-venv` и повторите.

### Дальше

Откройте http://localhost:8501. Данные кейса уже загружены. Свой файл добавляется кнопкой «Загрузить CSV». Остановить программу: Ctrl+C.

## Файлы

- `data/transactions.csv` – демо-данные кейса от организаторов, 1000 операций.
- `results.csv` – оценка риска для всех 1000 операций. Создать заново: `.venv\Scripts\python make_results.py` (на macOS и Linux `.venv/bin/python make_results.py`).
- `data/demo.csv` – наш вымышленный файл, чтобы проверить загрузку новых данных.
- `data/crypto_demo.csv` – вымышленный файл криптопереводов для раздела «Крипта».
- `requirements.txt` – библиотеки: Flask, pandas, NetworkX, Matplotlib, fpdf2, pytest.

## Что использовали

Код писали с помощью Claude Code. Текст кнопки «Объяснить этот счёт» на нашем сайте пишет Gemini. Для запуска у себя ключ не нужен: без него тот же текст собирается по готовым шаблонам. Баллы риска Gemini не считает.

## Команда «Парадокс»

| Имя | Роль |
|---|---|
| Abdirazakova Akbota, капитан | алгоритмы |
| Bulatov Tair | сервер |
| Zhubanyshova Nesibeli | интерфейс |
| Akkaiyr Aldiyar | данные и защита |
