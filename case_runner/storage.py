# -*- coding: utf-8 -*-
"""Хранилище корпуса: Яндекс Диск (REST API) или локальная папка с той же раскладкой.

Раскладка:
    <root>/<КЕЙС>/...                                — кейс по «Структуре кейса» v1.2: Входные данные/, Эталон/,
                                                      Результаты тестирования/, Скиллы и промпты/, Архив/, evaluation/
    <root>/<КЕЙС>/<reports_dir>/<запуск>/report.md   — отчёт и metrics.json запуска (по умолчанию
                                                      «Отчёты/Запуски скрипта»); папка «Отчёты/» не синхронизируется
    <root>/<summaries_dir>/<запуск>.md               — общие сводки запусков
"""
import hashlib
import http.client
import json
import os
import shutil
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
import urllib.error
import urllib.parse
import urllib.request

API = "https://cloud-api.yandex.net/v1/disk"


def _ssl_context():
    # Python с python.org на macOS не видит системные сертификаты, пока не запущен
    # «Install Certificates.command»; берём certifi или системный набор macOS.
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        pass
    ctx = ssl.create_default_context()
    if not ctx.get_ca_certs() and os.path.exists("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


_HTTPS = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl_context()))
RETRIES = 5              # попыток на один запрос при сетевых сбоях
RETRY_STATUS = {423, 429, 500, 502, 503, 504}   # 423 — ресурс занят параллельной операцией
DOWNLOAD_THREADS = 4     # файлов одного кейса качается одновременно


def _transient(e):
    """Сбой сети или временная ошибка сервера — запрос стоит повторить."""
    if isinstance(e, urllib.error.HTTPError):
        return e.code in RETRY_STATUS
    return isinstance(e, (urllib.error.URLError, ssl.SSLError, ConnectionError, TimeoutError,
                          socket.timeout, http.client.HTTPException))


def _reason(e):
    r = getattr(e, "reason", e)
    text = str(r)
    if "SSL" in text or "EOF" in text:
        return "соединение оборвалось"
    if isinstance(r, (TimeoutError, socket.timeout)) or "timed out" in text:
        return "сервер не ответил вовремя"
    return text


def with_retries(fn, what):
    """Выполняет fn(), повторяя при сетевых сбоях с паузой 1, 2, 4, 8 с."""
    for attempt in range(RETRIES):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            if not _transient(e):
                raise
            if attempt == RETRIES - 1:
                raise StorageError(f"Яндекс Диск: {what} — {_reason(e)} "
                                   f"(после {RETRIES} попыток; проверьте интернет и запустите ещё раз)")
            time.sleep(2 ** attempt)
SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}
# Папки в корне кейса, которые не скачиваются и не попадают в оценку: «Отчёты/» (HTML-отчёты людей и
# отчёты раннера), старая «_Отчёты/» и верхний уровень reports_dir (задаётся make_storage).
CASE_REPORTS_DIRS = {"Отчёты", "_Отчёты"}


class StorageError(Exception):
    pass


class NotFound(StorageError):
    pass


class AuthError(StorageError):
    """Нет токена или он недействителен — нужно ввести новый."""


def md5_of(path):
    h = hashlib.md5()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def skip_file(name):
    return name in SKIP_NAMES or name.startswith("~$") or name.startswith("._") or name.endswith(".pyc")


def skip_dir(rel):
    """Служебные папки (путь от корня кейса): кэш Python, evaluation/out и отчёты кейса —
    отчёты не скачиваются при синхронизации и не попадают в оценку."""
    parts = [p for p in rel.replace(os.sep, "/").split("/") if p not in ("", ".")]
    if not parts:
        return False
    return (parts[-1] == "__pycache__" or parts[-1].startswith(".")
            or parts[-2:] == ["evaluation", "out"]
            or (len(parts) == 1 and parts[0] in CASE_REPORTS_DIRS))


def local_files(local_dir):
    """{относительный путь: абсолютный} для файлов, которые синхронизируются."""
    out = {}
    for root, dirs, files in os.walk(local_dir):
        rel_root = os.path.relpath(root, local_dir)
        dirs[:] = sorted(d for d in dirs if not skip_dir(os.path.join(rel_root, d)))
        for f in files:
            if not skip_file(f):
                rel = os.path.normpath(os.path.join(rel_root, f)).replace(os.sep, "/")
                out[rel] = os.path.join(root, f)
    return out


class Storage:
    """Общая логика синхронизации; наследники реализуют list_dir/download/upload/mkdir/delete."""

    label = ""

    def list_dir(self, rel):  # -> [{"name", "type": "dir"|"file", "md5", "size"}]
        raise NotImplementedError

    def download(self, rel, dest):
        raise NotImplementedError

    def upload(self, local, rel):
        raise NotImplementedError

    def mkdir(self, rel):
        raise NotImplementedError

    def delete(self, rel):
        raise NotImplementedError

    def link(self, rel):
        return rel

    def dirs(self, rel=""):
        return [i["name"] for i in self.list_dir(rel) if i["type"] == "dir"]

    def exists(self, rel):
        parent, _, name = rel.rpartition("/")
        try:
            return any(i["name"] == name for i in self.list_dir(parent))
        except NotFound:
            return False

    def walk(self, rel, base=None):
        base = rel if base is None else base
        for item in self.list_dir(rel):
            path = f"{rel}/{item['name']}" if rel else item["name"]
            if item["type"] == "dir":
                if not skip_dir(path[len(base):].lstrip("/") or item["name"]):
                    yield from self.walk(path, base)
            elif not skip_file(item["name"]):
                yield path, item

    def remote_files(self, rel):
        try:
            return {p[len(rel):].lstrip("/"): i for p, i in self.walk(rel)}
        except NotFound:
            return {}

    def sync_case(self, case, dest, log=print):
        """Приводит dest к содержимому <root>/<case>: качает новое/изменённое, удаляет лишнее."""
        remote = self.remote_files(case)
        if not remote:
            raise StorageError(f"Папка «{case}» на хранилище пуста или не найдена")
        os.makedirs(dest, exist_ok=True)
        stats = {"files": len(remote), "downloaded": 0, "removed": 0}
        todo = []
        for rel, item in sorted(remote.items()):
            target = os.path.join(dest, *rel.split("/"))
            if os.path.exists(target) and os.path.getsize(target) == item["size"] \
                    and md5_of(target) == item["md5"]:
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            todo.append((rel, target))

        def fetch(job):
            rel, target = job
            log(f"скачиваю {rel}")
            self.download(f"{case}/{rel}", target + ".part")
            os.replace(target + ".part", target)

        with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
            list(pool.map(fetch, todo))   # первая ошибка прерывает синхронизацию кейса
        stats["downloaded"] = len(todo)
        for rel, path in local_files(dest).items():
            if rel not in remote:
                os.remove(path)
                stats["removed"] += 1
        return stats

    def push_case(self, local_dir, case, log=print):
        """Загружает на хранилище новое и изменённое; ничего не удаляет."""
        remote = self.remote_files(case)
        stats = {"files": 0, "uploaded": 0}
        made = set()
        for rel, path in sorted(local_files(local_dir).items()):
            stats["files"] += 1
            item = remote.get(rel)
            if item and item.get("size") == os.path.getsize(path) and item.get("md5") == md5_of(path):
                continue
            parent = f"{case}/{rel}".rpartition("/")[0]
            if parent not in made:
                self.mkdir(parent)
                made.add(parent)
            log(f"загружаю {case}/{rel}")
            self.upload(path, f"{case}/{rel}")
            stats["uploaded"] += 1
        return stats


class LocalStorage(Storage):
    """Локальная папка вместо Диска — для отладки и работы без сети."""

    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.label = f"локальная папка {self.root}"

    def _p(self, rel):
        return os.path.join(self.root, *rel.split("/")) if rel else self.root

    def list_dir(self, rel):
        p = self._p(rel)
        if not os.path.isdir(p):
            raise NotFound(f"Нет папки {p}")
        items = []
        for name in sorted(os.listdir(p)):
            full = os.path.join(p, name)
            if os.path.isdir(full):
                items.append({"name": name, "type": "dir"})
            else:
                items.append({"name": name, "type": "file", "size": os.path.getsize(full),
                              "md5": md5_of(full)})
        return items

    def download(self, rel, dest):
        shutil.copyfile(self._p(rel), dest)

    def upload(self, local, rel):
        os.makedirs(os.path.dirname(self._p(rel)), exist_ok=True)
        shutil.copyfile(local, self._p(rel))

    def mkdir(self, rel):
        os.makedirs(self._p(rel), exist_ok=True)

    def delete(self, rel):
        p = self._p(rel)
        if os.path.isdir(p):
            shutil.rmtree(p)
        elif os.path.exists(p):
            os.remove(p)

    def link(self, rel):
        return "file://" + urllib.parse.quote(self._p(rel))


class YandexDisk(Storage):
    def __init__(self, token, root):
        if not token:
            raise AuthError("Не задан токен Яндекс Диска")
        self.token = token
        self.root = root if ":" in root else "disk:" + root
        self.label = f"Яндекс Диск {self.root}"

    def _abs(self, rel):
        return f"{self.root}/{rel}" if rel else self.root

    def _api(self, method, endpoint, ok=(200,), **params):
        url = f"{API}{endpoint}?{urllib.parse.urlencode(params)}"
        req = urllib.request.Request(url, method=method)
        # unredirected — токен не уходит дальше cloud-api при редиректах
        req.add_unredirected_header("Authorization", f"OAuth {self.token}")
        req.add_unredirected_header("Accept", "application/json")

        def call():
            with _HTTPS.open(req, timeout=60) as resp:
                body = resp.read()
                return json.loads(body) if body else {}

        try:
            return with_retries(call, "запрос к API")
        except urllib.error.HTTPError as e:
            if e.code in ok:
                return {}
            try:
                detail = json.loads(e.read()).get("message", "")
            except Exception:
                detail = ""
            if e.code == 401:
                raise AuthError("Токен Яндекс Диска недействителен или отозван")
            if e.code == 404:
                raise NotFound(f"Яндекс Диск: не найдено {params.get('path', '')}")
            raise StorageError(f"Яндекс Диск: HTTP {e.code} {detail}")
        except urllib.error.URLError as e:
            raise StorageError(f"Яндекс Диск недоступен: {_reason(e)}")

    def whoami(self):
        """Проверка токена: логин владельца Диска."""
        data = self._api("GET", "", fields="user.login,user.display_name")
        user = data.get("user", {})
        return user.get("display_name") or user.get("login") or ""

    def list_dir(self, rel):
        items, offset = [], 0
        while True:
            data = self._api("GET", "/resources", path=self._abs(rel), limit=1000, offset=offset,
                             fields="_embedded.items.name,_embedded.items.type,_embedded.items.md5,"
                                    "_embedded.items.size,_embedded.total")
            emb = data.get("_embedded", {})
            batch = emb.get("items", [])
            items += [{"name": i["name"], "type": i["type"], "md5": i.get("md5"),
                       "size": i.get("size")} for i in batch]
            offset += len(batch)
            if not batch or offset >= emb.get("total", 0):
                return items

    def download(self, rel, dest):
        def fetch():
            href = self._api("GET", "/resources/download", path=self._abs(rel))["href"]
            with _HTTPS.open(href, timeout=120) as resp, open(dest, "wb") as out:
                shutil.copyfileobj(resp, out)
        with_retries(fetch, f"скачивание «{rel}»")

    def upload(self, local, rel):
        with open(local, "rb") as fh:
            data = fh.read()

        def put():
            href = self._api("GET", "/resources/upload", path=self._abs(rel), overwrite="true")["href"]
            _HTTPS.open(urllib.request.Request(href, data=data, method="PUT"), timeout=300).close()
        try:
            with_retries(put, f"загрузка «{rel}»")
        except urllib.error.HTTPError as e:
            raise StorageError(f"Яндекс Диск: загрузка {rel} — HTTP {e.code}")

    def mkdir(self, rel):
        # 409 — и «уже есть», и «нет родителя», поэтому создаём всю цепочку от корня Диска
        scheme, path = self._abs(rel).split(":", 1)
        parts = [p for p in path.split("/") if p]
        for i in range(1, len(parts) + 1):
            path = f"{scheme}:/" + "/".join(parts[:i])
            try:  # PUT на существующую папку Диск отвечает 423 (Resource is locked), поэтому сначала проверяем
                self._api("GET", "/resources", path=path, limit=0, fields="name")
            except NotFound:
                self._api("PUT", "/resources", ok=(201, 409), path=path)

    def delete(self, rel):
        # без permanently — в Корзину Диска, можно восстановить
        self._api("DELETE", "/resources", ok=(404,), path=self._abs(rel))

    def link(self, rel):
        path = self._abs(rel).split(":", 1)[1].lstrip("/")
        return "https://disk.yandex.ru/client/disk/" + urllib.parse.quote(path)


def make_storage(settings):
    CASE_REPORTS_DIRS.clear()
    CASE_REPORTS_DIRS.update({"Отчёты", "_Отчёты", settings.reports_dir.split("/")[0]})
    if settings.local_disk:
        return LocalStorage(settings.local_disk)
    return YandexDisk(settings.token, settings.disk_root)
