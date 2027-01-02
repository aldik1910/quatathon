"""Чтение CSV и проверка данных. Все ошибки понятны человеку без программирования.

Главное правило: если значение можно понять по-разному, строку пропускаем и говорим об этом.
Молча угадывать нельзя, иначе оценки риска будут посчитаны по неверным данным.
"""
from __future__ import annotations  # чтобы запись «dict | None» понимал и Python 3.9
import csv
import io

import pandas as pd

from .columns import MAX_COLUMNS, NEEDED, OPTIONAL, describe, guess, mistake, rename, split_choice
from .excel import ExcelError, excel_to_csv
from .rules import CITIES

REQUIRED = [
    "transaction_id", "timestamp", "sender_account", "receiver_account",
    "amount", "channel", "city", "sender_account_age_days",
]
DOT_DATES = ("%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M")  # так даты пишет русский Excel
MAX_AMOUNT = 1e13
MAX_NAME = 100


class DataError(ValueError):
    """Файл нельзя обработать. Текст ошибки показываем пользователю."""


class NeedColumns(DataError):
    """Таблица есть, но колонки названы иначе. Страница покажет их и попросит человека сопоставить."""

    def __init__(self, text: str, raw: pd.DataFrame):
        super().__init__(text)
        self.found = describe(raw)


def plain(content: bytes) -> bytes:
    """Таблицу Excel превращаем в CSV, остальное возвращаем как есть."""
    if content.startswith(b"\xd0\xcf\x11\xe0"):   # так начинаются и старые .xls, и файлы под паролем
        raise DataError("Это старый формат Excel (.xls) или файл с паролем. Откройте его и сохраните как .xlsx или CSV без пароля.")
    if not content.startswith(b"PK\x03\x04"):
        return content
    try:
        return excel_to_csv(content)
    except ExcelError as error:
        raise DataError(str(error)) from None


def _decode(content: bytes) -> str:
    content = plain(content)
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        encodings = ["utf-16"]
    else:
        encodings = ["utf-8-sig", "cp1251"]
    for encoding in encodings:
        try:
            text = content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "\x00" not in text:
            return text
    raise DataError("Это не текстовый файл. Нужна таблица в формате CSV.")


def _without_long_rows(text: str, separator: str, broken: list) -> str:
    """Убирает строки, где полей больше, чем колонок, и складывает их в broken."""
    rows = [row for row in csv.reader(io.StringIO(text), delimiter=separator) if row]
    broken += [row for row in rows if len(row) > len(rows[0])]
    good = io.StringIO()
    csv.writer(good, delimiter=separator).writerows(row for row in rows if len(row) <= len(rows[0]))
    return good.getvalue()


def _read_table(text: str) -> tuple[pd.DataFrame, int]:
    """Таблица из текста и число строк, где полей больше, чем колонок."""
    if text.count('"') % 2:  # иначе строки после такой кавычки пропали бы незаметно
        raise DataError("В файле есть незакрытая кавычка. Исправьте её, иначе часть строк потеряется.")
    header = text.lstrip().splitlines()[0]
    separator = max(",;\t", key=header.count)
    options = {"sep": separator, "dtype": str, "keep_default_na": False, "index_col": False}
    try:
        return pd.read_csv(io.StringIO(text), **options), 0
    except pd.errors.EmptyDataError as error:
        raise DataError("Файл пустой.") from error
    except (pd.errors.ParserError, csv.Error, ValueError):
        pass
    broken = []
    try:  # медленный способ: пропускает только испорченные строки
        if int(pd.__version__.split(".")[0]) < 3:  # старый pandas не пропускает длинные строки, а молча обрезает их
            text = _without_long_rows(text, separator, broken)
        table = pd.read_csv(io.StringIO(text), engine="python", on_bad_lines=broken.append, **options)
    except (pd.errors.ParserError, csv.Error, ValueError) as error:
        raise DataError("Не получилось прочитать таблицу. Проверьте, что это CSV с одинаковым числом колонок в строках.") from error
    return table, len(broken)


def parse_dates(raw: pd.Series) -> tuple[pd.Series, bool]:
    """2026-11-14 03:12:45 или 14.11.2026 03:12. Другие записи неоднозначны, их не угадываем.

    Дата без времени тоже не подходит: она стала бы полночью, и перевод выглядел бы ночным.
    """
    zone = r"(?<=\d{2}:\d{2})\s*(?:Z|[+-]\d{2}:?\d{2})$"
    has_zone = raw.str.contains(zone, regex=True).any()
    local = raw.str.replace(zone, "", regex=True)
    dates = pd.to_datetime(local, format="ISO8601", errors="coerce").where(local.str.match(r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}"))
    for template in DOT_DATES:
        dates = dates.fillna(pd.to_datetime(local, format=template, errors="coerce"))
    return dates.where(dates.dt.year.between(2000, 2100)), bool(has_zone)


def parse_amounts(raw: pd.Series) -> pd.Series:
    """1000, 1 000, 1000,50 и 1,000.50. Запись 1,000 неоднозначна (тысяча или один), её пропускаем."""
    text = raw.str.replace(r"[\s₸]", "", regex=True)
    unclear = text.str.fullmatch(r"\d{1,3}(?:,\d{3})+")
    both = text.str.fullmatch(r"\d{1,3}(?:,\d{3})+\.\d+")
    text = text.where(~both, text.str.replace(",", "")).str.replace(",", ".")
    return pd.to_numeric(text.where(~unclear), errors="coerce")


def read_text_table(content: bytes) -> tuple[pd.DataFrame, int]:
    """Любой CSV: таблица из текста с именами колонок маленькими буквами и число испорченных строк."""
    if not content.strip():
        raise DataError("Файл пустой.")
    text = _decode(content)
    if not text.strip():
        raise DataError("Файл пустой.")
    raw, broken = _read_table(text)
    raw.columns = [str(column).strip().lower() for column in raw.columns]
    return raw, broken


def _same_spelling(df: pd.DataFrame) -> int:
    """acc0001 и ACC0001 - один счёт: берём запись, которая встретилась первой. Возвращает число исправленных ячеек."""
    accounts = ["sender_account", "receiver_account"]
    known, fixed = {}, 0
    for name in pd.unique(df[accounts].to_numpy().ravel()):
        known.setdefault(name.casefold(), name)
    for column in accounts:
        usual = df[column].map(lambda name: known[name.casefold()])
        fixed += int((usual != df[column]).sum())
        df[column] = usual
    cities = {city.casefold(): city for city in CITIES}
    df["city"] = df["city"].map(lambda city: cities.get(city.casefold(), city))
    df["channel"] = df["channel"].str.lower()
    return fixed


def _names(ids, limit: int = 5) -> str:
    ids = list(dict.fromkeys(ids))
    return ", ".join(ids[:limit]) + (f" и ещё {len(ids) - limit}" if len(ids) > limit else "")


def repeated_numbers(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Повторный номер операции бывает по двум причинам, и поступаем мы по-разному.

    Вся строка одинаковая: это копия, считаем её один раз, иначе сумма удвоится. Номер тот же, а перевод другой:
    ошибка в номере, а деньги настоящие. Такой перевод оставляем под номером «T1 (2)», чтобы он не потерялся молча.
    """
    warnings = []
    copy = df.duplicated()
    if copy.any():
        warnings.append(f"Одинаковые строки посчитали один раз. Лишних копий: {copy.sum()}, номера: {_names(df.loc[copy, 'transaction_id'])}.")
        df = df[~copy].copy()
    again = df["transaction_id"].duplicated()
    if again.any():
        numbers = df.loc[again, "transaction_id"]
        warnings.append(f"Один номер стоит у разных переводов: {_names(numbers)}. Мы проверили их все, а к повторным номерам "
                        "добавили (2), (3) и так далее. Уточните правильные номера.")
        taken, renamed, count = set(df["transaction_id"]), [], {}
        for number in numbers:
            place = count.get(number, 2)
            while f"{number} ({place})" in taken:
                place += 1
            count[number] = place + 1
            renamed.append(f"{number} ({place})")
            taken.add(renamed[-1])
        df.loc[again, "transaction_id"] = renamed
    return df, warnings


def _only_optional_missing(raw: pd.DataFrame) -> dict | None:
    """Главные колонки названы как надо, не хватает только необязательных: открываем файл сразу, спрашивать не о чем.

    Если недостающая колонка похожа на одну из лишних, например city на «Город», пусть ответит человек.
    """
    names = list(raw.columns)
    missing = [column for column in REQUIRED if column not in names]
    if not missing or not set(missing) <= set(OPTIONAL) or len(set(names)) < len(names) or any(f"{column}.1" in names for column in REQUIRED):
        return None
    extra = [i for i, name in enumerate(names) if name not in REQUIRED]
    if set(guess([names[i] for i in extra])) & set(missing):
        return None
    return {column: names.index(column) for column in REQUIRED if column in names}


def load_csv(content: bytes) -> tuple[pd.DataFrame, list[str]]:
    """Возвращает чистую таблицу и список предупреждений о пропущенных строках."""
    content, choice = split_choice(content)
    raw, broken = read_text_table(content)
    warnings = []
    if choice is None:
        choice = _only_optional_missing(raw)
    if choice is not None:
        wrong = mistake(raw, choice)
        if wrong:
            raise NeedColumns(wrong, raw)
        raw = rename(raw, choice)
        if choice.get("transaction_id") is None:
            warnings.append("В файле нет номеров операций. Мы пронумеровали строки сами: N1, N2 и так далее. Одинаковые строки считаем разными переводами.")
        if choice.get("channel") is None or choice.get("city") is None:
            warnings.append("Без колонок канала и города правило «Карта в двух городах» не работает.")
    missing = [column for column in REQUIRED if column not in raw.columns]
    if "sender_account" in missing and {"to_wallet", "wallet"} & set(raw.columns):
        raise DataError("Вы выбрали файл с криптопереводами. Нажмите «Загрузить файл», внизу окна есть ссылка «Открыть «Крипту»».")
    if missing:
        text = ("Это не таблица с транзакциями. В первой строке нужны колонки: " + ", ".join(REQUIRED) if len(missing) == len(REQUIRED)
                else "В файле не хватает колонок: " + ", ".join(missing))
        if len(NEEDED) <= raw.shape[1] <= MAX_COLUMNS and len(raw):
            raise NeedColumns(text, raw)
        raise DataError(text)
    twice = [c for c in REQUIRED if list(raw.columns).count(c) > 1 or f"{c}.1" in raw.columns]
    if twice:
        raise DataError("Колонка встречается дважды: " + ", ".join(twice) + ". Оставьте одну.")

    df = raw[REQUIRED].fillna("").apply(lambda column: column.str.strip())
    df["timestamp"], has_zone = parse_dates(df["timestamp"])
    df["amount"] = parse_amounts(df["amount"])
    age = pd.to_numeric(df["sender_account_age_days"], errors="coerce")
    df["sender_account_age_days"] = age.where(age.between(0, 100_000))

    names = df[["transaction_id", "sender_account", "receiver_account"]]
    problems = {
        "нет номера операции или счёта": names.eq("").any(axis=1),
        f"номер длиннее {MAX_NAME} символов": names.apply(lambda c: c.str.len() > MAX_NAME).any(axis=1),
        "непонятная дата или нет времени": df["timestamp"].isna(),
        "непонятная или неположительная сумма": ~df["amount"].between(0, MAX_AMOUNT, inclusive="right"),
    }
    bad = pd.concat(problems, axis=1).any(axis=1)
    details = [f"{name}: {mask.sum()}" for name, mask in problems.items() if mask.any()]
    if broken:
        details.append(f"лишние поля в строке: {broken}")

    df = df[~bad].copy()
    if df.empty:
        reason = f" Причины: {'; '.join(details)}." if details else ""
        raise DataError("В файле нет ни одной корректной транзакции." + reason)

    fixed = _same_spelling(df)
    if fixed:
        warnings.append(f"Один и тот же счёт записан большими и маленькими буквами. Считаем его одним счётом, исправлено мест: {fixed}.")
    if details:
        warnings.append(f"Пропущено строк с ошибками: {bad.sum() + broken}. Причины: {'; '.join(details)}.")
    df, repeated = repeated_numbers(df)
    warnings += repeated
    if has_zone:
        warnings.append("В датах указан часовой пояс. Мы его не учитываем и берём время как написано.")
    if df["sender_account_age_days"].isna().any():
        warnings.append("Возраст счёта не указан или неверный, операций: "
                        f"{df['sender_account_age_days'].isna().sum()}. Правило о новых счетах для них не работает.")
    df[["channel", "city"]] = df[["channel", "city"]].replace("", "не указан")
    return df.sort_values("timestamp", kind="stable").reset_index(drop=True), warnings
