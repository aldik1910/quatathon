"""ИИ-ассистент: короткая справка по счёту, всегда черновик для аналитика.

Модели передаём только посчитанные признаки. Номера счетов и операций заменяем кодами [С1], [О1],
а настоящие подставляем обратно уже у себя. Ответ проверяем: в нём не должно быть кода или суммы, которых не было
в признаках, обвинения и чужих фактов, например суммы одной операции рядом с номером другой. Если ошибка есть,
один раз просим исправить, потом показываем справку по правилам. Без ключа или интернета справка тоже по правилам.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import json
import logging
import os
import queue
import re
import threading
import time
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pandas as pd

from .advice import age_span
from .cases import Case
from .claims import wrong_age, wrong_count, wrong_empty, wrong_percent
from .gaps import without_minutes, wrong_gap
from .lang import CITY_IN_KAZAKH
from .rules import money, plural
from .scoring import NO_SIGNS, level

KEY = "GEMINI_API_KEY"
URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MODELS = ("gemini-3.5-flash", "gemini-3.1-flash-lite")  # у обеих есть бесплатный лимит
TRY_NEXT = (404, 429, 500, 503)  # модель убрали, лимит кончился, сервер занят
REFUSALS = {**dict.fromkeys((400, 401, 403), "Gemini не принял ключ или запрос"), 429: "Бесплатный лимит Gemini пока исчерпан"}
TIMEOUT = 12          # секунд на одну модель
SECOND_AFTER = 5      # если модель молчит столько секунд, спрашиваем и следующую: берём ответ, который придёт раньше
PAUSE = 1             # модель отказала: столько секунд ждём перед вторым кругом
PATIENCE = 24         # дольше этого ответа не ждём, показываем справку по правилам
RETRY_BEFORE = 10     # исправить ответ просим, только если первый пришёл быстрее: аналитик не должен ждать долго
MAX_TOKENS = 4000     # вместе с размышлениями модели
MAX_OPERATIONS = 8
MAX_CASES = 5
ACCUSING = re.compile(r"\w*(?:винов|мошенник|преступ|заблокир|заморо[зж]|арест|кінәлі|алаяқ|қылмыс|\bұры\b|бұғатта|қамауға|укра[влд]|краж|крад[её]|похи[тщ]|\bвор(?:а|у|ом|ы|ов|ам|ами|овств\w*|овал\w*|ует)?\b|обманщи|афер|жулик|злоумышл|ограб|обокра|\bкрал|стащил|ворова|незаконн|заңсыз|присвоил|отмы[влт]|обманул[аи]?\b(?!\s+ли\b)|\bалда(?:ды|ған)\b|\bұрл[аы]|жымқыр)\w*", re.IGNORECASE)
# В признаках новым бывает только получатель. Если модель назвала новым отправителя, она перепутала стороны
NEW_SENDER = re.compile(r"отправител\w*(?:\s+(?:является|был|была|оказался|оказалась|тоже|также|[-–—]))*\s+нов\w*\b(?!\s+получател)"
                      r"|\bнов\w*\s+отправител|\bжаңа\s+жіберуші|\bжіберуші\w*\s+(?:де\s+)?жаңа\b(?!\s+алушы)", re.IGNORECASE)
CODE = re.compile(r"\[[СО]\d+\]")
AMOUNT = re.compile(r"\d{1,3}(?:\s\d{3})+(?!\d)|\d+")
SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
CLOCK = re.compile(r"\b0?(\d{1,2}:\d{2})\b")
TIMES = re.compile(r"(?:\bв\s+(?=\d+\s+раз)|\b(?=\d+\s+есе))(\d+)")
# Чья это обычная сумма. «Обычный счёт [С1]» и «обычно [С1] платит из Астаны» это о другом
USUAL = re.compile(r"(?:обычн(?!о\b|\w*\s+сч[её]т)\w*(?:\s+(?!на\b)\w+){0,3}|обычно\s+(?:у|для)(?:\s+\w+)?)\s+(\[С\d+\])", re.IGNORECASE)
USUAL_KAZAKH = re.compile(r"(\[С\d+\])\s+(?:шотындағы|шотының|үшін)\s+(?:\w+\s+)?әдеттегі", re.IGNORECASE)
SENT_TO = re.compile(r"(\[С\d+\])\s+(?:отправил|перев[её]л|перечислил|прислал|направил|послал|передал|скинул)\w*[^.;]*?\s(?:на|для|счёту|счету)\s+(?:счёт\s+|счет\s+)?(\[С\d+\])", re.IGNORECASE)
GOT_FROM = re.compile(r"(\[С\d+\])\s+получил\w*[^.;]*?\sот\s+(?:счёта\s+|счета\s+)?(\[С\d+\])", re.IGNORECASE)
# То же без слов «на счёт»: «[С1] сразу перевёл 5 000 ₸ [С2]», «от [С1] к [С2]», «[С1] → [С2]», «[С1] [С2] шотына жіберді», «[С1]-дан [С2]-ға»
GAVE = [re.compile(pattern, re.IGNORECASE) for pattern in (
    r"(?<!\bот )(?<!\bна )(?<!\bдля )(\[С\d+\])\s+(?:(?:сразу|затем|потом|тут же|дальше|далее|уже|сам|также|ночью)\s+)*(?:отправил|перев[её]л|перечислил|передал|послал|прислал|направил|скинул|(?:о|за)платил|пополнил|вернул|(?:сделал|совершил)\w*\s+перевод)\w*"
    r"(?:\s+(?:\d[\d\s]*₸|деньги|средства|сумму|их|сразу|затем|потом|клиенту|получателю|владельцу|сч[её]т|в адрес|в пользу|на имя))*\s+(\[С\d+\])",
    r"\b(?:перевод|плат[её]ж)\w*\s+(?:от\s+)?(\[С\d+\])\s+(?:в адрес|в пользу|на имя|на|для)\s+(?:сч[её]т[а]?\s+)?(\[С\d+\])",
    r"\bот\s+(?:сч[её]та\s+)?(\[С\d+\])\s+(?:\w+\s+){0,2}?(?:получил|поступил|приш[её]?л)\w*\s+(?:на\s+)?(?:сч[её]т\w*\s+)?(\[С\d+\])",
    r"(\[С\d+\])\s+(?:шотының\s+)?иесі\s+(\[С\d+\])\s+(?:шотының\s+)?иесіне\b",
    r"\b(?:от|со?)\s+(?:сч[её]та\s+)?(\[С\d+\])\s+(?:к|на|в адрес)\s+(?:сч[её]т[ау]?\s+)?(\[С\d+\])",
    r"(\[С\d+\])\s*(?:→|->|=>|➔)\s*(?=(\[С\d+\]))",
    r"(\[С\d+\])\s+(\[С\d+\])\s+шотына\b[^.;,]*?\s(?:жібер|аудар)",
    r"(\[С\d+\])\s*-?\s*(?:дан|ден|тан|тен|нан|нен)\s+(\[С\d+\])\s*-?\s*(?:ға|ге|қа|ке|на|не)\b")]
# А здесь сначала получатель: «поступили [С2] от [С1]», «[С2] [С1] шотынан алды»
TOOK = [re.compile(pattern, re.IGNORECASE) for pattern in (
    r"(?:поступил|приш[её]?л|зачисл)\w*\s+(?:на\s+)?(?:сч[её]т\w*\s+)?(\[С\d+\])\s+(?:\d[\d\s]*₸\s+)?от\s+(?:сч[её]та\s+)?(\[С\d+\])",
    r"(\[С\d+\])\s+(\[С\d+\])\s+шотынан\b[^.;,]*?\s(?:алды|алған)\b")]
# Отправитель операции. «Первый отправитель» и «вернулись к отправителю» это начало всей схемы, он может быть другим
SENDER = re.compile(r"(?<!перв\w\w )(?<!перв\w\w\w )(?<!алғашқы )\b(?:отправитель|жіберуші)\s+(?:сч[её]т\w*\s+)?(\[С\d+\])", re.IGNORECASE)
NIGHT = re.compile(r"\bноч|\bтүн(?:де|гі)", re.IGNORECASE)
# Сумма, названная прямо у операции: «[О1] на 5 000 ₸», «5 000 ₸ ([О1])», «в операции [О1] [С1] отправил 5 000 ₸»
ITS_AMOUNT = (re.compile(r"(?P<code>\[О\d+\])\s+на\s+(?:сумму\s+)?(?P<sum>\d[\d\s]*)₸"), re.compile(r"(?P<sum>\d[\d\s]*)₸\s*\((?P<code>\[О\d+\])\)"),
              re.compile(r"\bоперации\s+(?P<code>\[О\d+\])\s+(?:счёт\s+)?\[С\d+\]\s+(?:отправил|перев[её]л)\w*\s+(?P<sum>\d[\d\s]*)₸", re.IGNORECASE))
# И её стороны: «в операции [О1] [С1] отправил … на счёт [С2]»
ITS_SIDES = re.compile(r"\bоперации\s+(\[О\d+\])\s+(?:счёт\s+)?" + SENT_TO.pattern, re.IGNORECASE)
# Кто сделал операцию: «совершал ли владелец [С1] перевод [О1]», «[С1] сделал перевод [О1]», «первый отправитель совершил перевод [О1]»
_DID = r"(?:соверш[аи]л|сделал|делал|инициировал|пров[её]л|проводил)\w*"
DID = (re.compile(_DID + r"\s+(?:ли\s+)?(?:(?:владел|клиент)\w*\s+)?(?:сч[её]т\w*\s+)?(?P<who>\[С\d+\])\s+(?:\w+\s+){0,2}(?P<code>\[О\d+\])", re.IGNORECASE),
       re.compile(r"(?P<who>\[С\d+\])[^.;\[]{0,30}?\s" + _DID + r"\s+(?:\w+\s+){0,3}(?P<code>\[О\d+\])", re.IGNORECASE))
FIRST_DID = re.compile(r"перв\w+\s+отправител\w+(?P<who>\s+\[С\d+\])?[^.;\[]*?\s" + _DID + r"[^.;\[]*?(?P<code>\[О\d+\])", re.IGNORECASE)
LIVED = re.compile(r"полугод|\b(?:обычн|стар)\w*\s+сч[её]т|жарты жыл|алты ай|\b(?:кәдімгі|қарапайым|ескі)\s+шот", re.IGNORECASE)   # факт «обычный счёт» в пользу клиента
FIRST = re.compile(r"\bперв|\bалғашқы|\bбірінші", re.IGNORECASE)
# «Получил средства, которые позже участвовали в схеме»: верно для посредника, но не для того, с кого схема началась
PASSED_ON = re.compile(r"(?:(?P<who>\[С\d+\])[^.;\[]{0,40}?)?(?:\b(?:получ[аие]\w*|поступ[аи]\w*|при(?:ш|й|х)\w+|зачисл\w+)\s+(?:\w+\s+){0,2}?(?:средств|ден[ье]г|сумм|перевод)\w*[^.;]{0,20}?\bкотор\w+|\bчуж\w+\s+(?:средств|ден[ье]г)\w*)"
                       r"|(?:(?P<owner>\[С\d+\])\s+(?:шотына\s+)?)?\b(?:алған|түскен)\s+(?:ақша|қаражат)\w*[^.;]*?\b(?:схема|әрі қарай|тізбе)", re.IGNORECASE)
# По-казахски сторону показывает окончание: «[С1] шотынан» это с него, «[С2] шотына» на него
KAZAKH_SIDE = re.compile(r"(\[С\d+\])\s+шот(ынан|ына|ы)\b")
# Здесь начинается рассказ о другом переводе: «… алды, ал [С3] шотына …»
KAZAKH_BREAK = re.compile(r", ал\b|→|\b(?:алды|алып|түсті|түсіп|жіберді|аударды|аударып|кейін|соң)\b")
VICTIM = re.compile(r"зардап\s+шек|жәбірлен|құрбан|пострада|жертв", re.IGNORECASE)
# Официальные названия схем. Слева как их пишет ИИ, справа как об этом сказано в фактах. Просто «цепочка переводов» не название
SCHEMES = {"Цепочка посредников": ("Делдалдар тізбегі", r"цепочк\w* посредник|делдалдар тізбег", r"цепочк\w* посредник"),
           "Кольцо": ("Шеңбер", r"[«\"]кольц|шеңбер", r"кольц|по кругу"),
           "Разделили и собрали": ("Бөліп, қайта жинау", r"разделили и собрали|бөліп,? қайта жинау", r"разделили"),
           "Сбор и вывод": ("Жинап, шығарып алу", r"сбор\w* и вывод|жинап,? шығарып алу", r"сбор и вывод|% вывели"),
           "Ночная серия": ("Түнгі серия", r"ночн\w+ сери|түнгі серия", r"ночная серия|серия из"),
           "Дробление": ("Бөлшектеу", r"[«\"](?:дроблен|бөлшектеу)", r"дроблен"),
           "Раздача": ("Тарату", r"[«\"](?:раздач|тарату)", r"раздач"),
           "Сеть посредников": ("Делдалдар желісі", r"сет\w+ посредник|делдалдар желі", r"сеть посредников"),
           "Накопил и вывел": ("Жинақтап, шығарып алу", r"накопил\w* и вывел|жинақтап,? шығарып алу", r"накопил и вывел"),
           "Карта в двух городах": ("Екі қаладағы карта", r"карт\w* в двух городах|екі қаладағы карта", r"карта в двух городах|карта:")}
# Период «с 5 по 30 ноября», «05.11.2026 мен 30.11.2026 аралығында», «7–28 қараша»
MONTHS = {name: i % 12 + 1 for i, name in enumerate("янв фев мар апр мая июн июл авг сен окт ноя дек қаң ақп нау сәу мам мау шіл там қыр қаз қар жел".split())}
_DAY = (r"(\d{1,2})(?:\.(\d{2})(?:\.\d{2,4})?(?!\d)|\s+((?:" + "|".join(MONTHS) + r")\w*))?(?:\s+\d{4}\b)?"
        r"(?:\s*(?:года\b|г\.|жыл\w*))?(?:\s*-?(?:дан|ден|тан|тен|нан|нен|ға|ге|қа|ке)\b)?")
PERIODS = [re.compile(pattern.replace("DAY", _DAY), re.IGNORECASE) for pattern in (
    r"\bсо?\s+DAY\s+(?:по|до)\s+DAY", r"\bмежду\s+DAY\s+и\s+DAY", r"(?<![\d.:])DAY\s*[-–—]\s*DAY",
    r"(?<![\d.:])DAY\s+[мбп]ен\s+DAY\s*(?:\w+\s+)?аралығ", r"(?<![\d.:])DAY\s+(?:бастап\s+)?DAY\s+дейін")]
# Отдельная дата: «24.11.2026», «24 ноября», «24 қарашада». Месяц нужен целиком: «5 қаражат» это не «5 қараша»
MONTH_NAMES = ("январ феврал март апрел ма[йя]\\b июн июл август сентябр октябр ноябр декабр "
               "қаңтар ақпан наурыз сәуір мамыр маусым шілде тамыз қыркүйек қазан қараша желтоқсан").split()
DATE = re.compile(r"(?<![\d.:])(\d{1,2})(?:\.(0[1-9]|1[0-2])(?:\.\d{2,4})?(?!\d)|\s+(" + "|".join(MONTH_NAMES) + r"))", re.IGNORECASE)
MONTH_ONLY = re.compile(r"\b(?:в|за|весь)\s+(" + "|".join(MONTH_NAMES) + r")|\b(" + "|".join(MONTH_NAMES[12:]) + r")\s+ай", re.IGNORECASE)
OTHER_DATES = ((re.compile(r"\b\d{4}-(\d{2})-(\d{2})\b"), r"\2.\1"), (re.compile(r"\b(\d{1,2})/(\d{2})/\d{4}\b"), r"\1.\2"))   # «2026-11-24» и «24/11/2026»
# «Фактов в пользу клиента нет», хотя в подсказке они есть
NO_GOOD = re.compile(r"(?:пайдасына|пайдаға)[^.]{0,60}\bжоқ\b|\bв\s+пользу[^.]{0,60}\b(?:нет|не найдено|отсутств\w+)\b|\b(?:фактов|данных)\s+в\s+пользу", re.IGNORECASE)
IN_HOURS = re.compile(r"\d\s*(?:сағат\s+ішінде|ч\b|час)", re.IGNORECASE)
LATIN_CODE = re.compile(r"\[\s*([CСOО])\s*(\d+)\s*\]")   # Gemini иногда пишет [C1] латинской буквой
BARE_CODE = re.compile(r"(?<![\w\[])([CСOО])(\d{1,3})(?![\w\]])")   # или забывает скобки: «в операции О1»
IS_LIVED = re.compile(r"(\[С\d+\])(?:\s+шот\w*)?(?:\s*[-–—]|\s+это|\s+является)?\s+(?:кәдімгі\s+шот|(?:обычн|стар)\w*\s+сч[её]т)", re.IGNORECASE)
KAZAKH_OPERATION = re.compile(r"(\[О\d+\])\s+операция\w*(?:\s+(?:бойынша|арқылы))?[^,;\[]*$", re.IGNORECASE)
# «Новый получатель» значит, что ему не платил этот отправитель, а не что он сам никому не платил
IDLE_RECEIVER = re.compile(r"\bалушы(?:сы)?\b[^.;]{0,30}?\bбұрын\S*\s+(?:\w+\s+){0,2}аударым жасама", re.IGNORECASE)
# «[С2] новый получатель для [С1]»: платил [С1], а не наоборот
NEW_FOR = re.compile(r"(\[С\d+\])\s*(?:[-–—]|это|является)?\s*нов\w+\s+получател\w+\s+для\s+(?:отправител\w+\s+|сч[её]та\s+)?(\[С\d+\])", re.IGNORECASE)
# «Новым получателем стал [С2]», «[С2] оказался новым получателем», «получатель [С2] новый»
IS_NEW = [re.compile(pattern, re.IGNORECASE) for pattern in (
    r"\bнов\w+\s+получател\w+\s+(?:(?:стал|является|оказался|был|это|[-–—])\s+)?(?:сч[её]т\s+)?(\[С\d+\])",
    r"(\[С\d+\])\s+(?:(?:стал|является|оказался|был|это|[-–—])\s+)?нов\w+\s+получател", r"\bполучател\w+\s+(?:сч[её]т\s+)?(\[С\d+\])\s+(?:(?:является|оказался|был|[-–—])\s+)?нов(?:ый|ым)\b",
    r"\bжаңа\s+алушы\w*\s+(?:[-–—]\s+)?(\[С\d+\])", r"(\[С\d+\])\s+(?:шоты\s+)?(?:[-–—]\s+)?жаңа\s+алушы")]
CITY_NAMES = "Астана Алматы Шымкент Караганда Актобе Тараз Павлодар Уральск Атырау Костанай Актау Кызылорда Кокшетау Туркестан Талдыкорган Петропавловск Жезказган Экибастуз".split()
CITIES = re.compile(r"из города (\w+), а обычно .* из города (\w+)\.")
RECEIVER = re.compile(r"(?:получател|алушы)\w*\s+(?:счёт\w*\s+|счет\w*\s+)?(\[С\d+\])", re.IGNORECASE)

RULES = """Ты помогаешь аналитику банка. По готовым признакам напиши короткую справку о счёте на русском языке.

Ответь тремя короткими абзацами без заголовков и разметки:
1. Что произошло: суммы, время и порядок событий.
2. Почему риск такой: объясни признаки простыми словами.
3. Что проверить человеку: какие вопросы задать и какое честное объяснение возможно. Если в сообщении есть подсказка к делу, возьми из неё вопрос и назови факты в пользу клиента.

Правила:
- Используй только факты из сообщения. Ничего не додумывай и не считай новых сумм.
- Ссылайся на операции и счета их кодами точно как в тексте, например [О1] и [С1].
- Сумму, получателя и слова «в N раз выше» пиши рядом с кодом именно той операции, к которой они относятся.
- Не путай стороны перевода. В строке «[С1] отправил 1 000 ₸ на [С2]» отправитель [С1], а получатель [С2].
- Обычная сумма всегда относится к отправителю операции, а не к получателю.
- «Получатель новый» значит, что отправитель раньше не переводил деньги этому получателю. Отправителя новым не называй.
- Операцию сделал только её отправитель. Чужой перевод, город или ночное время владельцу счёта не приписывай.
- Период переводов бери только из слов «с … по …» в начале сообщения. По датам главных операций его не считай: там не все переводы.
- Схемой называй только дело из раздела «Дела с этим счётом». Если такого дела нет, опиши признак обычными словами, без названия схемы.
- Обычными и давними называй только те счета, которые так названы в подсказке.
- Никого не обвиняй и не предлагай ограничивать счёт. Слов «мошенник», «виновен», «преступник» и «заблокировать» в справке быть не должно, даже о других людях. Решение принимает аналитик.
- Не больше 120 слов."""

# Казахская справка: правила те же, но слова для проверки ответа другие
KAZAKH = """

Жауапты тек қазақ тілінде жаз: сауатты, қысқа, қарапайым сөздермен. Напиши ответ только на грамотном казахском языке. Дополнительные правила:
- Слова: перевод это «аударым», счёт «шот», отправитель «жіберуші», получатель «алушы», риск «тәуекел», схема «схема».
- Падеж ставь у слова «шот», а не у кода: «[С1] шотынан», «[С2] шотына», «[О1] операциясында».
- «В N раз выше обычной» пиши как «әдеттегіден N есе көп».
- «Получатель новый» пиши как «жіберуші бұл алушыға бұрын ақша аудармаған». Не пиши, что сам получатель раньше не делал переводов.
- Деньги пришли на счёт: «шотына түсті». Деньги ушли со счёта: «шотынан жіберілді». Не называй входящий перевод исходящим.
- «Обычный счёт» пиши как «кәдімгі шот», «первый отправитель» как «алғашқы жіберуші».
- «Может быть пострадавшим» пиши как «зардап шеккен болуы мүмкін», но только если это есть в подсказке и только о том, о ком там сказано. Слов с «алаяқ», «кінәлі» и «қылмыс» в справке быть не должно.
- «Всего» в подсказке это сумма за весь файл. Не пиши, что она пришла или ушла за несколько часов.
- «В N раз» пиши только о том переводе, у которого это написано. Это сравнение с обычной суммой его отправителя.
- Фактов в пользу клиента, которых нет в подсказке, не придумывай. Если их нет, так и напиши.
- Коды переписывай точно как в подсказке. В каждом абзаце о переводах ставь код операции, например «[О1] операциясында».
- Каждую операцию называй отдельно, без диапазонов вроде «[О1]–[О5]».
- Справку читает аналитик, а не владелец счёта: не пиши «шотыңыз» и «сіздің».
- Названия схем: Цепочка посредников «Делдалдар тізбегі», Кольцо «Шеңбер», Разделили и собрали «Бөліп, қайта жинау», Сбор и вывод «Жинап, шығарып алу», Ночная серия «Түнгі серия», Дробление «Бөлшектеу», Раздача «Тарату», Сеть посредников «Делдалдар желісі», Накопил и вывел «Жинақтап, шығарып алу», Карта в двух городах «Екі қаладағы карта», Необычная сумма «Әдеттен тыс сома». Название пиши, только если такое дело есть в подсказке: один ночной перевод это «түнгі аударым», а не «Түнгі серия».
- Период «с 05.11.2026 по 30.11.2026» пиши как «05.11.2026 мен 30.11.2026 аралығында»."""
ONLY_KAZAKH = re.compile(r"[әғқңөұүһі]", re.IGNORECASE)


@dataclass
class Draft:
    text: str
    by_ai: bool
    note: str   # почему справка не от ИИ, пусто если от ИИ
    checked: str = ""  # что в ответе ИИ сверено с файлом
    fixed: str = ""    # за что программа отклонила первый ответ, если ИИ его исправил
    refused: str = ""  # сам отклонённый ответ: нужен только для замера, аналитику его не показываем


class Codes:
    """Замена настоящих номеров кодами и обратно."""

    def __init__(self):
        self.code, self.real = {}, {}

    def add(self, letter: str, name: str) -> str:
        if (letter, name) not in self.code:
            number = sum(kind == letter for kind, _ in self.code) + 1
            code = f"[{letter}{number}]"
            self.code[letter, name], self.real[code] = code, name
        return self.code[letter, name]

    def hide(self, text: str) -> str:
        names = {name: code for (_, name), code in self.code.items()}
        if not names:
            return text
        longest = sorted(names, key=len, reverse=True)
        found = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, longest)) + r")(?!\w)")
        return found.sub(lambda match: names[match.group(1)], text)

    def show(self, text: str) -> str:
        return CODE.sub(lambda match: self.real[match.group()], text)


def collect(account: str, info, rows: pd.DataFrame, cases: list[Case], advice: dict | None = None) -> dict:
    """Факты о счёте, которые уже посчитаны: оценка, причины, главные операции, дела и подсказки к ним (advice.py)."""
    top = rows.sort_values(["risk_score", "amount"], ascending=False).head(MAX_OPERATIONS).sort_values("timestamp")
    mine = [case for case in cases if account in case.accounts][:MAX_CASES]
    parts = {"all": rows, "sent": rows[rows["sender_account"] == account], "received": rows[rows["receiver_account"] == account],
             **{case.key: rows[rows["transaction_id"].isin(case.tx_ids)] for case in mine}}
    every = list(rows.itertuples(index=False))
    ages = {name: age_span([row for row in every if row.sender_account == name]) for row in every for name in (row.sender_account, row.receiver_account)}
    for case in mine:
        ages.update((advice or {}).get(case.key, {}).get("ages", {}))
    return {"account": account, "info": info, "ages": ages, "rows": list(top.itertuples(index=False)), "cases": mine, "advice": advice or {},
            "periods": {name: (part["timestamp"].min(), part["timestamp"].max()) for name, part in parts.items() if len(part)}}


def _period(facts: dict, name: str) -> str:
    """Первый и последний перевод. Модель видит только главные операции и сама период не узнает."""
    if name not in facts["periods"]:
        return ""
    first, last = (f"{day:%d.%m.%Y}" for day in facts["periods"][name])
    return f", с {first} по {last}" if first != last else f", {first}"


def _hints(facts: dict, case: Case) -> list[str]:
    """Подсказка к делу: факты за и против клиента и что у него спросить. Те же строки аналитик видит под схемой."""
    advice = facts["advice"].get(case.key)
    if not advice:
        return []
    lines = [f"Настораживает: {text}" for text in advice["bad"]] + [f"В пользу клиента: {text}" for text in advice["good"]] + [f"Что спросить: {advice['ask']}"]
    return [_named(line, advice["first"], advice["lived"]) for line in lines]


def _named(line: str, first: str, lived: list[str]) -> str:
    """Человек видит схему и понимает, о ком речь. Модели называем счёт прямо, иначе она припишет факт не тому."""
    line = re.sub(r"(первого отправителя|Спросите отправителя|Позвоните владельцу счёта)", rf"\1 {first}", line)
    line = line.replace("этот счёт", f"первый отправитель {first}").replace("Первый перевод сделан", f"Первый перевод сделал {first}")
    return re.sub(r"(Обычные счета: \d+ из \d+ получателей)", rf"\1 ({', '.join(lived)})", line)


def _describe(row) -> str:
    return (f"{row.transaction_id}, {row.timestamp:%d.%m.%Y %H:%M}: {row.sender_account} отправил {money(row.amount)} "
            f"на {row.receiver_account}, риск {row.risk_score}")


def _operation(row) -> str:
    """Операция со всеми её причинами: по ним видно, к чему относится каждый признак."""
    # На экране ясно, о чьём счёте речь. Модели пишем прямо, иначе она может приписать обычную сумму получателю
    reasons = "; ".join(row.reasons).replace("обычной для счёта", f"обычной для отправителя {row.sender_account}")
    return f"{_describe(row)}. Причины: {reasons}"


def _facts(facts: dict, codes: Codes) -> str:
    """Сообщение для модели, где вместо номеров стоят коды."""
    info = facts["info"]
    codes.add("С", facts["account"])
    for row in facts["rows"]:
        codes.add("О", row.transaction_id)
        codes.add("С", row.sender_account)
        codes.add("С", row.receiver_account)
    for case in facts["cases"]:
        for name in case.accounts:
            codes.add("С", name)
    lines = [f"Счёт {facts['account']}: риск {info.risk_score} из 100, уровень {level(info.risk_score)}.",
             f"Отправил {info.sent_count} раз, всего {money(info.sent_sum)}{_period(facts, 'sent')}. "
             f"Получил {info.received_count} раз, всего {money(info.received_sum)}{_period(facts, 'received')}.",
             f"Все переводы счёта: {_period(facts, 'all')[2:]}.",
             "Причины оценки:", *[f"- {reason}" for reason in info.reasons],
             "Главные операции:", *[f"- {_operation(row)}" for row in facts["rows"]]]
    if facts["cases"]:
        lines.append("Дела с этим счётом:")
        for case in facts["cases"]:
            lines += [f"- {case.kind}: {case.story}", *[f"  {hint}" for hint in _hints(facts, case)]]
    return codes.hide("\n".join(lines))


def by_rules(facts: dict) -> str:
    """Справка без ИИ: те же факты, собранные в три абзаца."""
    info, rows, cases = facts["info"], facts["rows"], facts["cases"]
    risky = [row for row in rows if row.risk_score >= 70]
    if cases:
        happened = " ".join(case.story for case in cases[:2])
    else:
        happened = (f"{facts['account']} отправил деньги {plural(info.sent_count, 'раз', 'раза', 'раз')} "
                    f"и получил {plural(info.received_count, 'раз', 'раза', 'раз')}.")
    if risky:
        happened += " Операции с высоким риском: " + ", ".join(row.transaction_id for row in risky) + "."
    if info.reasons == [NO_SIGNS]:
        why = f"Риск {info.risk_score} из 100, {level(info.risk_score)}. Явных признаков риска у счёта не найдено."
    else:
        why = f"Риск {info.risk_score} из 100, {level(info.risk_score)}. Причины: " + "; ".join(info.reasons) + "."
    advice = [facts["advice"][case.key] for case in cases[:2] if case.key in facts["advice"]]
    if advice:
        good = list(dict.fromkeys(text for one in advice for text in one["good"]))
        check = " ".join([*dict.fromkeys(one["ask"] for one in advice), *(["В пользу клиента: " + " ".join(good)] if good else []), "Решение принимает аналитик."])
    elif risky or info.risk_score >= 40:
        check = ("Проверьте назначение переводов и спросите владельца, он ли их делал. Возможно честное объяснение: "
                 "крупная покупка, помощь родным или общий сбор денег. Решение принимает аналитик.")
    else:
        check = "Отдельная проверка не обязательна. Если счёт встретился в другом деле, посмотрите его связи на графе."
    return f"{happened}\n\n{why}\n\n{check}"


def _numbers(text: str) -> set[str]:
    return {re.sub(r"\s", "", found) for found in AMOUNT.findall(CODE.sub(" ", text))}


NO_LINKS = "в ответе нет ссылок на операции"
WRONG_AGE, WRONG_EMPTY = "возраст счёта указан неверно", "сказано, что других операций нет, а они есть"


def _people(facts: dict, codes: Codes) -> tuple[dict, list[dict]]:
    """Возраст счетов и у кого есть другие операции, вместо номеров коды."""
    def named(names) -> list[str]:
        return [codes.code["С", name] for name in names if ("С", name) in codes.code]
    ages = {codes.code["С", name]: span for name, span in facts["ages"].items() if ("С", name) in codes.code}
    return ages, [{name: named(facts["advice"][case.key][name]) for name in ("busy", "empty")} for case in facts["cases"] if case.key in facts["advice"]]


def _right(wrong: str, facts: dict, codes: Codes) -> str:
    """Чтобы со второй попытки ИИ не гадал и не сделал другую ошибку, вместе с отказом присылаем верные данные."""
    ages, cases = _people(facts, codes)
    known = [f"{code} {span[1]} дн." for code, span in ages.items() if span and span[1] < 365]
    parts = [f"Возраст новых счетов: {', '.join(known)} О возрасте других счетов не пиши." if known else "О возрасте счетов в днях не пиши."]
    parts += [f"Другие операции есть у {', '.join(case['busy'])}. Нет у {', '.join(case['empty']) or 'никого'}." for case in cases if case["busy"]]
    if wrong == NO_LINKS:
        parts.append("Каждую операцию называй её кодом в квадратных скобках, например [О1].")
    return " " + " ".join(parts)


def mixed_up(answer: str, facts: dict, codes: Codes) -> str:
    """Не приписал ли ИИ факты одной операции другой. Пустая строка - всё на своих местах.

    Проверяем по предложениям: сумма, «в N раз» и получатель должны относиться к операциям из того же предложения.
    """
    info = facts["info"]
    totals = _numbers(f"{money(info.sent_sum)}; {money(info.received_sum)}")
    rows = {codes.code["О", row.transaction_id]: row for row in facts["rows"]}
    pairs = {(codes.code["С", row.sender_account], codes.code["С", row.receiver_account]) for row in facts["rows"]}
    message, owner = _facts(facts, codes), codes.code["С", facts["account"]]
    amounts = [row.amount for row in facts["rows"]] + [info.sent_sum, info.received_sum]
    if wrong_percent(answer, message, amounts):
        return "процент указан неверно"
    if wrong_count(answer, message, set(range(4)) | {int(info.sent_count + info.received_count)}):
        return "количество указано неверно"
    ages, groups = _people(facts, codes)
    for sentence in SENTENCE.split(answer):
        if wrong_age(sentence, ages, owner):
            return WRONG_AGE
        if wrong_empty(sentence, groups, owner):
            return WRONG_EMPTY
        if _wrong_period(sentence, facts, rows):
            return "период переводов указан неверно"
        # Ошибкой считаем только точный переворот: остальные пары могут быть из дела, а не из главных операций
        said = SENT_TO.findall(sentence) + [pair for pattern in GAVE for pair in pattern.findall(sentence)] + [(sender, receiver) for pattern in (GOT_FROM, *TOOK) for receiver, sender in pattern.findall(sentence)]
        if any((receiver, sender) in pairs and (sender, receiver) not in pairs for sender, receiver in said):
            return "в ответе перепутаны отправитель и получатель"
        if any((receiver, sender) in pairs and (sender, receiver) not in pairs for receiver, sender in NEW_FOR.findall(sentence)):
            return "новым назван не тот счёт"
        for found in (match for pattern in ITS_AMOUNT for match in pattern.finditer(sentence)):
            # Общая сумма счёта тоже есть в данных, поэтому сверяем именно с этой операцией
            if found["code"] in rows and _numbers(found["sum"]) != _numbers(money(rows[found["code"]].amount)):
                return f"сумма не относится к операции {found['code']}"
        for code, sender, receiver in ITS_SIDES.findall(sentence):
            if code in rows and (sender, receiver) != (codes.code["С", rows[code].sender_account], codes.code["С", rows[code].receiver_account]):
                return f"счёт не тот, что в операции {code}"
        for found in (match for pattern in DID for match in pattern.finditer(sentence)):
            if found["code"] in rows and found["who"] != codes.code["С", rows[found["code"]].sender_account]:
                return f"операцию {found['code']} сделал не {found['who']}"
        # Общая сумма счёта собиралась весь месяц, а не за часы одного дела
        if IN_HOURS.search(sentence) and (totals - {n for row in facts["rows"] for n in _numbers(money(row.amount))}) & _numbers(sentence):
            return "общая сумма счёта приписана нескольким часам"
        wrong = _wrong_in_kazakh(sentence, codes, rows, pairs) or _wrong_person(sentence, facts, codes, rows)
        if wrong:
            return wrong
        named = [code for code in dict.fromkeys(CODE.findall(sentence)) if code in rows]
        senders = {codes.code["С", rows[code].sender_account] for code in named or rows}
        if {*USUAL.findall(sentence), *USUAL_KAZAKH.findall(sentence)} - senders:
            return "обычная сумма приписана не отправителю"

        def known(some: list[str]) -> str:
            ids = {rows[code].transaction_id for code in some}
            stories = [" ".join([case.story, *_hints(facts, case)]) for case in facts["cases"] if ids & set(case.tx_ids)]
            return codes.hide(" ".join([_operation(rows[code]) for code in some] + stories))
        # Часто назван номер одной операции, а вторую видно только по сумме. Если не видно ничего, дата должна быть хотя бы у этого счёта
        meant = named + [code for code, row in rows.items() if code not in named and _numbers(money(row.amount)) <= _numbers(sentence)]
        if other := _wrong_moment(sentence, known(meant) if meant else message):
            return f"{other} не от операции {' и '.join(meant)}" if meant else f"{other} не от переводов этого счёта"
        if wrong_gap(sentence, rows, meant, lambda name: codes.code["С", name], known(meant) if meant else message, message):
            return "промежуток времени указан неверно"
        if {code for pattern in IS_NEW for code in pattern.findall(sentence)} & ({sender for sender, _ in pairs} - {receiver for _, receiver in pairs}):
            return "новым назван не тот счёт"
        if not named:
            continue
        about = known(named)
        label = " и ".join(named)
        if {n for n in _numbers(sentence) if len(n) >= 4} - _numbers(about) - totals:
            return f"сумма не относится к операции {label}"
        if set(TIMES.findall(sentence)) - set(TIMES.findall(about)):
            return f"слова «в N раз» не относятся к операции {label}"
        receivers = {codes.code["С", rows[code].receiver_account] for code in named}
        if set(SENDER.findall(sentence)) - senders:
            return f"отправитель указан не тот, что в операции {label}"
        if set(RECEIVER.findall(sentence)) - receivers:
            return f"получатель указан не тот, что в операции {label}"
        if {code for code in CODE.findall(sentence) if code.startswith("[С")} - set(CODE.findall(about)) - {codes.code["С", facts["account"]]}:
            return f"счёт не участвует в операции {label}"
    return ""


def _wrong_period(sentence: str, facts: dict, rows: dict) -> bool:
    """Период должен быть периодом всех переводов счёта, отправленных, полученных или одного дела."""
    known = {tuple((day.day, day.month) for day in period) for period in facts["periods"].values()}
    days = {(rows[code].timestamp.day, rows[code].timestamp.month) for code in CODE.findall(sentence) if code in rows}
    for day, number, name, last, last_number, last_name in (found for pattern in PERIODS for found in pattern.findall(sentence)):
        month = int(last_number or 0) or MONTHS.get(last_name[:3].lower())
        if not month:   # «7–8 дней» это не даты
            continue
        said = (int(day), int(number or 0) or MONTHS.get(name[:3].lower()) or month), (int(last), month)
        if said not in known and not set(said) <= days:
            return True
    return False


def _days(text: str) -> set[tuple]:
    """Отдельные даты. Периоды «с 5 по 30 ноября» сначала убираем, их проверяет _wrong_period."""
    for pattern, plain in OTHER_DATES:
        text = pattern.sub(plain, text)
    for pattern in PERIODS:
        text = pattern.sub(lambda found: " " if found[5] or found[6] else found[0], text)
    return {(int(day), int(number or 0) or _month(name)) for day, number, name in DATE.findall(text)}


def _month(name: str) -> int:
    return next(i % 12 + 1 for i, month in enumerate(MONTH_NAMES) if re.match(month, name.lower()))


def _wrong_moment(sentence: str, about: str) -> str:
    """Дата и время должны быть от той же операции, а не просто встречаться где-то в файле."""
    days = _days(about)
    if _days(sentence) - days or {_month(one or two) for one, two in MONTH_ONLY.findall(sentence)} - {month for _, month in days}:
        return "дата"
    if NIGHT.search(sentence) and not NIGHT.search(about) and not any(int(clock.split(":")[0]) < 6 for clock in CLOCK.findall(about)):
        return "время"
    return "время" if set(CLOCK.findall(sentence)) - set(CLOCK.findall(about)) else ""


def _kazakh_sides(sentence: str) -> list[tuple]:
    """Кто кому платил в казахском предложении: отправитель, получатель, начало и конец этой части."""
    found, pairs, i = list(KAZAKH_SIDE.finditer(sentence)), [], 0
    while i + 1 < len(found):
        one, two = found[i], found[i + 1]
        kinds, between = (one[2], two[2]), sentence[one.end():two.start()]
        # За счётом-получателем идёт ещё одно «шотына» из той же фразы: тогда пара начинается со второго счёта
        longer = i + 2 < len(found) and found[i + 2][2] == "ына" and not KAZAKH_BREAK.search(sentence[two.end():found[i + 2].start()])
        if kinds == ("ынан", "ына") and not KAZAKH_BREAK.search(between) or kinds == ("ы", "ына") and "," not in between:
            pairs.append((one[1], two[1], one.start(), two.end()))
        elif kinds in (("ына", "ынан"), ("ы", "ынан")) and "," not in between and not longer:
            pairs.append((two[1], one[1], one.start(), two.end()))
        else:
            i += 1
            continue
        i += 2
    return pairs


def _wrong_in_kazakh(sentence: str, codes: Codes, rows: dict, known: set) -> str:
    """Те же ошибки, что и в русском ответе: стороны, получатель и сумма операции."""
    for sender, receiver, start, end in _kazakh_sides(sentence):
        if (receiver, sender) in known and (sender, receiver) not in known:
            return "в ответе перепутаны отправитель и получатель"
        operation = KAZAKH_OPERATION.search(sentence[:start])
        if operation and operation[1] in rows:
            row = rows[operation[1]]
            if (sender, receiver) != (codes.code["С", row.sender_account], codes.code["С", row.receiver_account]):
                return f"счёт не тот, что в операции {operation[1]}"
            after = re.match(r"\s*(?:\d[\d\s]*₸)?", sentence[end:])[0]
            sums = re.findall(r"(\d[\d\s]*)₸", CODE.sub(";", sentence[operation.end(1):end]) + after)
            if len(sums) == 1 and _numbers(sums[0]) != _numbers(money(row.amount)):
                return f"сумма не относится к операции {operation[1]}"
    return "новым назван не тот счёт" if IDLE_RECEIVER.search(sentence) else ""


def _wrong_person(sentence: str, facts: dict, codes: Codes, rows: dict) -> str:
    """Подсказка говорит о первом отправителе и об обычных счетах. Не приписал ли ИИ эти слова кому-то другому."""
    advice, owner = [facts["advice"][case.key] for case in facts["cases"] if case.key in facts["advice"]], codes.code["С", facts["account"]]
    firsts = {codes.code["С", one["first"]] for one in advice}
    for found in FIRST_DID.finditer(sentence):
        if firsts and found["code"] in rows and codes.code["С", rows[found["code"]].sender_account] not in firsts:
            return f"операцию {found['code']} сделал не первый отправитель"
    used = {code for code in CODE.findall(sentence) if code.startswith("[С")}
    if advice and LIVED.search(sentence):
        known = {codes.code["С", name] for one in advice for name in one["lived"]} | {codes.code["С", name] for one in advice for text in one["good"] for name in re.findall(r"\w+", text) if ("С", name) in codes.code}
        if used - known - firsts - {owner} or set(IS_LIVED.findall(sentence)) - known:
            return "обычным назван счёт, о котором это не известно"
    # Схема началась с этого счёта, и рискованных поступлений на него нет: чужие деньги он дальше не передавал
    if advice and firsts == {owner} and not any(codes.code["С", row.receiver_account] == owner and row.risk_score >= 40 for row in rows.values()):
        if any((found["who"] or found["owner"] or owner) == owner for found in PASSED_ON.finditer(sentence)):
            return "деньги схемы были у самого счёта, на него они не поступали"
    if owner not in firsts and not used & firsts and not FIRST.search(sentence):
        for one in advice:
            for cities in (found.groups() for found in map(CITIES.search, one["bad"]) if found):
                if all(city[:-1].lower() in sentence.lower() or CITY_IN_KAZAKH.get(city, city).lower() in sentence.lower() for city in cities):
                    return "город первого отправителя приписан другому счёту"
    return ""


def _cities(text: str) -> set[str]:
    """Города в любом падеже, на русском и казахском."""
    # С большой буквы и только с окончаниями городов: «Оралдан» это Уральск, а «оралды» значит «вернулся»
    return {city for city in CITY_NAMES for name in {city.removesuffix("а"), CITY_IN_KAZAKH.get(city, city).capitalize()}
            if re.search(rf"\b{name}(?:а|ы|е|у|ой|[дт][ае](?:н|ғы|гі)?|[ғгқк][ае]|[нд][ыі]ң)?\b", text)}


def _codes(answer: str) -> str:
    """Буквы в кодах делаем русскими: по виду латинские такие же. Забытые скобки возвращаем."""
    answer = BARE_CODE.sub(r"[\1\2]", answer)
    return LATIN_CODE.sub(lambda code: f"[{'С' if code[1] in 'CС' else 'О'}{code[2]}]", answer)


def problem(answer: str, facts: str, codes: Codes) -> str:
    """Что не так с ответом модели. Пустая строка - ответ можно показать."""
    used = set(CODE.findall(answer))
    if not answer.strip():
        return "ответ пустой"
    if used - set(codes.real) or "[" in CODE.sub("", answer):   # «[О2–О6]» в настоящие номера не превратить
        return "ответ ссылается на операцию или счёт, которых нет в данных"
    if not any(code.startswith("[О") for code in used) and any(code.startswith("[О") for code in codes.real):
        return NO_LINKS
    if {n for n in _numbers(without_minutes(answer)) if len(n) >= 3} - _numbers(facts):
        return "в ответе есть число, которого нет в данных"
    if set(CLOCK.findall(answer)) - set(CLOCK.findall(facts)):
        return "в ответе есть время, которого нет в данных"
    if _cities(answer) - _cities(facts):
        return "в ответе есть город, которого нет в данных"
    if VICTIM.search(answer) and not VICTIM.search(facts):
        return "пострадавшим назван тот, о ком это не известно"
    if NO_GOOD.search(answer) and "В пользу клиента" in facts:
        return "не названы факты в пользу клиента, хотя они есть"
    for says, known in (scheme[1:] for scheme in SCHEMES.values()):
        if re.search(says, answer, re.IGNORECASE) and not re.search(known, facts, re.IGNORECASE):
            return "названа схема, которой у этого счёта нет"
    accusing = ACCUSING.search(answer)
    if accusing:
        return f"ответ похож на обвинение: «{accusing.group().lower()}»"
    if NEW_SENDER.search(answer):
        return "в ответе перепутаны отправитель и получатель"
    return ""


def compared(answer: str) -> str:
    """Что в принятом ответе совпало с файлом: операции, счета и числа от трёх цифр."""
    found = set(CODE.findall(answer))
    parts = [(sum(code.startswith("[О") for code in found), "операция", "операции", "операций"), (sum(code.startswith("[С") for code in found), "счёт", "счёта", "счетов"),
             (sum(len(n) >= 3 for n in _numbers(answer)), "число", "числа", "чисел")]
    return ", ".join(plural(*part) for part in parts if part[0])


def ask_model(text: str, rules: str = RULES, as_json: bool = False, until: float | None = None) -> str:
    """Запрос к Gemini. Если первая модель занята, молчит или бесплатный лимит кончился, пробуем вторую, потом ещё раз обе.

    Без второго круга сайт сдавался, когда справки просили сразу несколько человек: одна модель зависала, другая отказывала.
    until - когда перестать ждать. Если ответ просим исправить, время у обеих попыток общее.
    """
    body = json.dumps({"system_instruction": {"parts": [{"text": rules}]},
                       "contents": [{"role": "user", "parts": [{"text": text}]}],
                       "generationConfig": {"maxOutputTokens": MAX_TOKENS, **({"responseMimeType": "application/json"} if as_json else {}),
                                            "thinkingConfig": {"thinkingLevel": "low"}}}).encode()
    key, answers = os.environ[KEY].strip(), queue.Queue()

    def call(model: str):
        request = Request(URL.format(model), body, {"Content-Type": "application/json", "x-goog-api-key": key})
        try:
            with urlopen(request, timeout=TIMEOUT) as response:
                answers.put((model, _answer(json.load(response)), None))
        except Exception as error:  # ошибку разбираем ниже, в основном потоке
            answers.put((model, None, error))

    now = time.monotonic()
    until, start_at, waiting, left, tried = until or now + PATIENCE, now, 0, list(MODELS) * 2, set()
    failed = TimeoutError("модели молчат")
    while now < until and (waiting or left):
        if left and now >= start_at:
            tried.add(left[0])
            threading.Thread(target=call, args=(left.pop(0),), daemon=True).start()
            waiting, start_at = waiting + 1, now + SECOND_AFTER
        try:
            model, answer, error = answers.get(timeout=max(0.001, (min(start_at, until) if left else until) - now))
        except queue.Empty:
            now = time.monotonic()
            continue
        if error is None:
            return answer
        now, waiting, failed = time.monotonic(), waiting - 1, error
        code = getattr(error, "code", None)
        logging.warning("Gemini %s: %s %s", model, type(error).__name__, code or "")
        # OSError это и ответ с ошибкой, и слишком долгое ожидание. При них есть смысл спросить ещё
        if not isinstance(error, OSError) or isinstance(error, HTTPError) and code not in TRY_NEXT:
            left = []
        elif code in (404, 429):   # модели нет или лимит кончился: ту же самую повторять незачем
            left = [one for one in left if one != model]
        start_at = now if left and left[0] not in tried else now + PAUSE
    raise failed


def _answer(data: dict) -> str:
    """Текст из ответа Gemini. Оборванный или закрытый фильтром ответ не показываем."""
    found = (data.get("candidates") or [{}])[0]
    if found.get("finishReason") != "STOP":
        raise ValueError(f"модель остановилась: {found.get('finishReason') or data.get('promptFeedback')}")
    parts = found["content"]["parts"]
    return "".join(part.get("text", "") for part in parts if not part.get("thought")).strip()


def has_key() -> bool:
    return bool(os.environ.get(KEY, "").strip())


def explain(facts: dict, ask=ask_model, lang: str = "ru") -> Draft:
    draft = by_rules(facts)
    if not has_key():
        return Draft(draft, False, "Ключ ИИ не подключён, поэтому справку собрали правила сайта.")
    started = time.monotonic()
    if ask is ask_model:
        def ask(text):
            return ask_model(text, RULES.replace(" на русском языке", "") + KAZAKH if lang == "kk" else RULES, until=started + PATIENCE)
    codes = Codes()
    text = _facts(facts, codes)

    def check(answer: str) -> str:
        if lang == "kk" and len(ONLY_KAZAKH.findall(answer)) < len(answer) / 20:
            return "ответ не на казахском"
        return problem(answer, text, codes) or mixed_up(answer, facts, codes)
    first, refused = "", ""
    try:
        answer = _codes(ask(text))
        wrong = check(answer)
        if wrong and time.monotonic() - started < RETRY_BEFORE:
            first, refused = wrong, codes.show(CODE.sub(lambda code: code.group() if code.group() in codes.real else "?", answer))
            answer = _codes(ask(f"{text}\n\nПрошлый ответ отклонён: {wrong}.{_right(wrong, facts, codes)} Напиши справку заново без этой ошибки."))
            wrong = check(answer)
    except Exception as error:  # аналитик всё равно получает справку
        logging.exception("ИИ-ассистент не ответил")
        reason = REFUSALS.get(getattr(error, "code", None), "ИИ сейчас не отвечает")
        return Draft(draft, False, f"{reason}, поэтому справку собрали правила сайта.")
    if wrong:
        return Draft(draft, False, f"Ответ ИИ не прошёл проверку ({codes.show(wrong)}), поэтому справку собрали правила сайта.", refused=refused)
    return Draft(codes.show(answer), True, "", compared(answer), codes.show(first), refused)
