"""Таблица Excel (.xlsx) превращается в обычный CSV, дальше её читает тот же код, что и любой CSV."""
from __future__ import annotations
import csv
import io
import zipfile
from datetime import date, datetime, time

MAX_ROWS = 100_000
MAX_UNPACKED = 200 * 1024 * 1024   # внутри .xlsx архив: маленький файл может распаковаться в огромный


class ExcelError(ValueError):
    """Таблицу нельзя прочитать. Текст ошибки показываем человеку."""


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat(sep=" ", timespec="seconds")
    if isinstance(value, (date, time, bool)):
        return str(value)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, int) and abs(value) >= 10 ** 15:
        raise ExcelError("В таблице есть числа длиннее 15 цифр. Excel меняет в них последние цифры, и разные счета могут стать одним. Сделайте колонки со счетами текстовыми или сохраните файл как CSV.")
    return str(value)


def excel_to_csv(content: bytes) -> bytes:
    """Берём первый лист, где есть хотя бы две строки. Формулы читаем как их последний результат."""
    from openpyxl import load_workbook   # нужна только тем, кто загрузил Excel
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as packed:
            if sum(part.file_size for part in packed.infolist()) > MAX_UNPACKED:
                raise ExcelError("Таблица Excel слишком большая. Сохраните её как CSV или разделите на части.")
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        for sheet in book.worksheets:
            sheet.reset_dimensions()   # размер листа в файле бывает записан неверно
            table, out = io.StringIO(), 0
            writer, width = csv.writer(table, lineterminator="\n"), 0
            for row in sheet.iter_rows(values_only=True):
                cells = [_text(value).strip() for value in row]
                while cells and not cells[-1]:
                    cells.pop()
                if not cells:
                    continue
                width = width or len(cells)   # первая непустая строка это названия колонок
                writer.writerow(cells + [""] * (width - len(cells)))
                out += 1
                if out > MAX_ROWS + 1:
                    raise ExcelError("Таблица Excel слишком большая. Сохраните её как CSV или разделите на части.")
            if out > 1:
                return table.getvalue().encode()
    except ExcelError:
        raise
    except Exception:   # повреждённый файл ломается в разных местах библиотеки
        raise ExcelError("Таблицу Excel не получилось прочитать: она повреждена или закрыта паролем. Сохраните её как CSV и загрузите снова.") from None
    raise ExcelError("В таблице Excel нет строк с переводами.")
