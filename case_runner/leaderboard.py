"""Подготовка и отправка результата оценщика в лидерборд."""
import http.cookiejar
import json
import math
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from . import gaz001


class SubmissionError(ValueError):
    pass


META_KEYS = ("title", "industry", "domain", "public_code", "company")  # описание кейса едет в самом отчёте


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _date(value, field):
    try:
        if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
            raise ValueError()
    except ValueError:
        raise SubmissionError(f"{field}: ожидается дата ГГГГ-ММ-ДД") from None


def _text(value, field, limit):
    if not isinstance(value, str) or not 1 <= len(value) <= limit or not value.strip():
        raise SubmissionError(f"{field}: ожидается непустая строка длиной до {limit}")


def prepare(runs_dir, run_id, case, tested_on, tested_on_by_platform=None):
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", run_id):
        raise SubmissionError("некорректный ID запуска")
    if not isinstance(case, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", case):
        raise SubmissionError("некорректный код кейса")
    _date(tested_on, "tested_on")
    if tested_on_by_platform is not None:
        if not isinstance(tested_on_by_platform, dict):
            raise SubmissionError("tested_on_by_platform должен быть объектом")
        for platform, day in tested_on_by_platform.items():
            if not isinstance(platform, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", platform):
                raise SubmissionError("некорректный идентификатор платформы в датах")
            _date(day, f"tested_on_by_platform.{platform}")
    base = Path(runs_dir).resolve()
    out = (base / run_id / case).resolve()
    if not out.is_relative_to(base):
        raise SubmissionError("неверный путь к результатам")
    try:
        source = "metrics.json" if case == "GAZ-001" else "leaderboard.json"
        files = [(out / name).resolve() for name in ("_runner_result.json", source, "report.md")]
        if any(not path.is_relative_to(out) for path in files):
            raise SubmissionError("файлы результата находятся вне папки запуска")
        if not files[1].is_file():
            composite = out / "composite.json"
            if composite.is_file():
                data = json.loads(composite.read_text(encoding="utf-8"))
                missing = ", ".join(
                    f"{platform} {track}"
                    for platform, tracks in data.get("results", {}).items()
                    for track, result in tracks.items()
                    if result.get("composite") is None
                )
                raise SubmissionError(
                    f"leaderboard.json не создан: композит неполный"
                    + (f" ({missing})" if missing else "")
                    + f". Не отправляйте {case} как завершённый замер."
                )
            raise SubmissionError(f"leaderboard.json не создан для запуска {run_id}")
        marker = json.loads(files[0].read_text(encoding="utf-8"))
        result = json.loads(files[1].read_text(encoding="utf-8"),
                            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
        report = files[2].read_text(encoding="utf-8") if files[2].is_file() else ""
    except (OSError, ValueError) as error:
        raise SubmissionError(f"не удалось прочитать результат оценщика: {error}") from None
    if (not isinstance(marker, dict) or marker.get("case") != case or marker.get("run_id") != run_id
            or type(marker.get("exit_code")) is not int or marker["exit_code"] not in (0, 1)):
        raise SubmissionError("нет подтверждения успешного выполнения оценщика для этого запуска")
    if case == "GAZ-001":
        try:
            result, note = gaz001.adapt(result, marker.get("evaluator_hashes"), marker.get("evaluator_unchanged"))
            report += note
        except ValueError as error:
            raise SubmissionError(str(error)) from None
    if not isinstance(result, dict):
        raise SubmissionError("leaderboard.json должен содержать объект")
    for key, limit in (("title", 256), ("industry", 128), ("domain", 128)):
        _text(result.get(key), key, limit)
    for key, limit in (("public_code", 64), ("company", 256)):
        if result.get(key) is not None:
            _text(result[key], key, limit)
    meta = {key: result[key] for key in META_KEYS if result.get(key) is not None}
    if result.get("format") == "v2":
        allowed = {"format", "case", "run_id", "tested_on", "tested_on_by_platform", "computed_at", "platforms", *META_KEYS}
        extra = set(result) - allowed
        if extra:
            raise SubmissionError(f"неизвестные поля leaderboard v2: {sorted(extra)}")
        platforms = result.get("platforms")
        if not isinstance(platforms, dict) or not platforms:
            raise SubmissionError("platforms должен быть непустым объектом")
        for platform, score in platforms.items():
            if not isinstance(platform, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", platform):
                raise SubmissionError("некорректный идентификатор платформы")
            if not _number(score) or not 0 <= score <= 100:
                raise SubmissionError("балл платформы должен быть числом от 0 до 100")
        payload = {
            **meta,
            "format": "v2",
            "case": case,
            "run_id": run_id,
            "tested_on": tested_on,
            "platforms": platforms,
        }
        if tested_on_by_platform is not None:
            payload["tested_on_by_platform"] = tested_on_by_platform
        if marker.get("computed_at"):
            payload["computed_at"] = marker["computed_at"]
        return payload
    extra = set(result) - {"format", "directions", "results", "coverage", "script_version", "etalon_revision", *META_KEYS}
    if extra or result.get("format") != "v1":
        raise SubmissionError(f"неизвестная версия или поля leaderboard.json: {sorted(extra)}")
    directions, values = result.get("directions"), result.get("results")
    if not isinstance(directions, list) or not directions or not isinstance(values, list):
        raise SubmissionError("обязательны непустой список directions и список results")
    codes, weight = set(), 0.0
    for item in directions:
        if not isinstance(item, dict) or set(item) - {"code", "name", "metric", "weight", "manual"}:
            raise SubmissionError("некорректное направление")
        for key, limit in (("code", 64), ("name", 256), ("metric", 256)):
            _text(item.get(key), key, limit)
        if item["code"] in codes:
            raise SubmissionError("повторный код направления")
        codes.add(item["code"])
        if not _number(item.get("weight")) or not 0 <= item["weight"] <= 1:
            raise SubmissionError("вес направления должен быть числом от 0 до 1")
        if "manual" in item and not isinstance(item["manual"], bool):
            raise SubmissionError("manual должен быть true или false")
        weight += item["weight"]
    if abs(weight - 1) > 1e-9:
        raise SubmissionError("сумма весов направлений должна равняться 1")
    seen = set()
    for item in values:
        if not isinstance(item, dict) or set(item) - {"platform", "direction", "raw", "norm", "n", "status"}:
            raise SubmissionError("некорректный результат")
        platform, direction = item.get("platform"), item.get("direction")
        if not isinstance(platform, str) or not re.fullmatch(r"[a-z][a-z0-9_-]*", platform):
            raise SubmissionError("некорректный идентификатор платформы")
        if not isinstance(direction, str) or direction not in codes or (platform, direction) in seen:
            raise SubmissionError("неизвестное или повторное направление платформы")
        seen.add((platform, direction))
        if not _number(item.get("raw")) or not _number(item.get("norm")) or not 0 <= item["norm"] <= 1:
            raise SubmissionError("raw и norm должны быть конечными числами, norm — от 0 до 1")
        if item.get("status") not in ("pass", "partial", "fail", "na"):
            raise SubmissionError("неизвестный статус результата")
        if item.get("n") is not None and (type(item["n"]) is not int or item["n"] < 0):
            raise SubmissionError("n должен быть неотрицательным целым числом")
    if "script_version" in result and result["script_version"] is not None:
        _text(result["script_version"], "script_version", 256)
    if "etalon_revision" in result and result["etalon_revision"] is not None:
        if type(result["etalon_revision"]) not in (int, str):
            raise SubmissionError("etalon_revision должен быть строкой или целым числом")
    if "coverage" in result and result["coverage"] is not None:
        coverage = result["coverage"]
        if not isinstance(coverage, dict) or any(
            not isinstance(p, str) or not isinstance(tracks, dict) or not tracks
            or any(not isinstance(t, str) or type(n) is not int or n < 0 for t, n in tracks.items())
            for p, tracks in coverage.items()
        ):
            raise SubmissionError("coverage должен содержать числа прогонов по платформам и трекам")
    if not report.strip():
        raise SubmissionError("report.md пуст")
    payload = {**result, "case": case, "run_id": run_id, "tested_on": tested_on, "report_md": report}
    if tested_on_by_platform is not None:
        payload["tested_on_by_platform"] = tested_on_by_platform
    if marker.get("computed_at"):
        payload["computed_at"] = marker["computed_at"]
    return payload


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def submit(url, username, password, payload):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
        raise SubmissionError("адрес лидерборда должен быть базовым URL без пути и учётных данных")
    if parsed.scheme == "http" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise SubmissionError("HTTP разрешён только для локального тестирования; используйте HTTPS")
    if payload.get("case") == "GAZ-001" and parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise SubmissionError("GAZ-001: предварительная формула RMSE допускается только для локального теста")
    if not username or not password:
        raise SubmissionError("нужны логин и пароль администратора")
    base = url.rstrip("/")
    opener = urllib.request.build_opener(_NoRedirect(), urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def post(path, data):
        body = json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")
        request = urllib.request.Request(base + path, data=body, headers={"Content-Type": "application/json"})
        with opener.open(request, timeout=30) as response:
            return response.read()

    logged_in = False
    try:
        post("/api/auth/login", {"username": username, "password": password})
        logged_in = True
        response = json.loads(post("/api/uploads", payload))
        ids = response.get("upload_ids")
        if not isinstance(ids, list) or len(ids) != 1 or type(ids[0]) is not int:
            raise SubmissionError("лидерборд вернул неожиданный ответ на загрузку")
        return ids[0]
    except urllib.error.HTTPError as error:
        detail = error.read(4096).decode("utf-8", errors="replace")
        raise SubmissionError(f"лидерборд ответил HTTP {error.code}: {detail}") from None
    except (urllib.error.URLError, OSError, ValueError) as error:
        if isinstance(error, SubmissionError):
            raise
        raise SubmissionError(f"ошибка связи с лидербордом: {error}") from None
    finally:
        if logged_in:
            try:
                post("/api/auth/logout", {})
            except (urllib.error.URLError, OSError):
                pass
