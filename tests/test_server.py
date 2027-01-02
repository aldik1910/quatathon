"""Ошибки сервера, которые нашли при проверке сайта: каждая раньше повторялась."""
import io
import os
from collections import deque

import pytest

import app as site

RAW = (site.ROOT / "data" / "transactions.csv").read_bytes()


@pytest.fixture
def client():
    site._asked_ai.clear()
    yield site.app.test_client()
    site._asked_ai.clear()


def attached(content: bytes):
    return {"csv": (io.BytesIO(content), "x.csv")}


def test_new_version_of_a_file_is_not_hidden_by_browser_cache(client, tmp_path, monkeypatch):
    """На Vercel у всех файлов одна дата. Если и размер прежний, браузер получал 304 и оставался со старым файлом."""
    monkeypatch.setattr(site.app, "static_folder", str(tmp_path))
    page, tags = tmp_path / "a.js", []
    for text in ("var limit = 70;", "var limit = 80;"):
        page.write_text(text)
        os.utime(page, (1540000000, 1540000000))
        answer = client.get("/a.js", headers={"If-None-Match": tags[-1]} if tags else {})
        assert answer.status_code == 200 and answer.get_data(as_text=True) == text and "Last-Modified" not in answer.headers
        tags.append(answer.headers["ETag"])
    assert client.get("/a.js", headers={"If-None-Match": tags[-1]}).status_code == 304
    assert client.get("/нет.js").status_code == 404


def test_attached_file_counts_as_upload(client, monkeypatch):
    monkeypatch.setattr(site, "HEAVY_PER_VISITOR", (2, 60))
    codes = []
    for i in range(4):
        content = RAW.replace(b"ACC0001", b"ZZ%05d" % i)
        codes.append(client.post(f"/api/live?file={site.file_id(content)}", data=attached(content), headers={"X-Real-IP": "9.9.9.9"}).status_code)
    assert codes == [200, 200, 429, 429]


def test_crypto_has_a_limit(client, monkeypatch):
    monkeypatch.setattr(site, "HEAVY_PER_VISITOR", (1, 60))
    assert [client.post("/api/crypto", headers={"X-Real-IP": "9.9.9.9"}).status_code for _ in range(2)] == [200, 429]


def test_many_visitors_do_not_break_the_limit(client):
    site._asked_ai.update({f"10.0.{i}": deque() for i in range(5001)})
    assert client.post("/api/file", data=RAW, headers={"X-Real-IP": "9.9.9.9"}).status_code == 200
    assert len(site._asked_ai) < 10


@pytest.mark.parametrize("name", ["$\\frac$", "$a_b$x"])
def test_report_for_account_with_formula_in_name(client, name):
    key = client.post("/api/file", data=RAW.replace(b"ACC0188", name.encode())).get_json()["file"]
    answer = client.post("/api/report", json={"file": key, "account": name})
    assert answer.status_code == 200 and answer.data.startswith(b"%PDF")


def test_broken_attached_file_is_explained(client):
    bad = b"a,b\n1,2\n"
    answer = client.post(f"/api/live?file={site.file_id(bad)}", data=attached(bad))
    assert answer.status_code == 400 and answer.get_json()["error"]


def test_page_files_have_versions_and_long_cache():
    """Пока файл не изменился, браузер берёт его у себя. Старая версия в адресе надолго не запоминается."""
    import re
    client = site.app.test_client()
    page = client.get("/").get_data(as_text=True)
    links = re.findall(r'(?:src|href)="([\w-]+\.(?:js|css)[^"]*)"', page)
    assert len(links) > 15 and all("?v=" in link for link in links)
    for link in links:
        answer = client.get("/" + link)
        assert answer.status_code == 200 and "immutable" in answer.headers["Cache-Control"], link
    assert client.get("/app.js?v=old").headers["Cache-Control"] == "no-cache" == client.get("/").headers["Cache-Control"]
    assert client.get("/og.png").data.startswith(b"\x89PNG") and "/og.png" in page


def test_big_file_from_form_stays_in_memory(monkeypatch):
    """На сайте сказано, что файл не сохраняется на диск: форма больше 500 КБ тоже не уходит во временную папку."""
    import io
    import tempfile
    monkeypatch.setattr(tempfile, "SpooledTemporaryFile", None)
    monkeypatch.setattr(tempfile, "TemporaryFile", None)
    source = (site.ROOT / "data" / "transactions.csv").read_bytes()
    answer = site.app.test_client().post("/api/file", data={"csv": (io.BytesIO(source + b"\n" * 700_000), "own.csv")})
    assert answer.status_code == 200 and len(answer.get_json()["transactions"]) == 1000
