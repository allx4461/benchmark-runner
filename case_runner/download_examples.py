"""Скачать оценщики и последние отчёты кейсов, не изменяя хранилище."""
import argparse
import os
import re
import tempfile
from datetime import datetime
from pathlib import Path

from .config import load_settings
from .storage import LocalStorage, NotFound, StorageError, YandexDisk, md5_of

RUN_ID = re.compile(r"^(\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2})(?:_[0-9a-f]{32})?$")


def _name(name):
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError(f"небезопасное имя на Диске: {name!r}")
    return name


def _download(storage, remote, destination, info):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"файл уже существует: {destination}")
    fd, temporary = tempfile.mkstemp(prefix=".download-", dir=destination.parent)
    os.close(fd)
    try:
        storage.download(remote, temporary)
        if info.get("size") is not None and os.path.getsize(temporary) != info["size"]:
            raise ValueError(f"не совпал размер скачанного файла: {remote}")
        if info.get("md5") and md5_of(temporary).lower() != info["md5"].lower():
            raise ValueError(f"не совпала контрольная сумма скачанного файла: {remote}")
        os.link(temporary, destination)
    finally:
        os.unlink(temporary)


def _latest(storage, reports_path):
    try:
        entries = [item for item in storage.list_dir(reports_path) if item["type"] == "dir"]
    except NotFound:
        return None, "нет папки отчётов"
    if not entries:
        return None, "нет запусков"
    candidates = []
    for item in entries:
        name = _name(item["name"])
        match = RUN_ID.fullmatch(name)
        if not match:
            return None, f"неизвестное имя запуска {name!r}; последний отчёт нужно выбрать вручную"
        try:
            when = datetime.strptime(match.group(1), "%Y-%m-%d_%H-%M-%S")
        except ValueError:
            return None, f"некорректная дата запуска {name!r}"
        candidates.append((when, name))
    newest = max(when for when, _ in candidates)
    matches = [name for when, name in candidates if when == newest]
    if len(matches) != 1:
        return None, "несколько запусков в одну секунду; последний отчёт нужно выбрать вручную"
    run_id = matches[0]
    items = {item["name"]: item for item in storage.list_dir(f"{reports_path}/{run_id}")}
    if any(name not in items or items[name]["type"] != "file" for name in ("metrics.json", "report.md")):
        return None, f"последний запуск {run_id} неполный: нужны metrics.json и report.md"
    return (run_id, items), None


def _walk(storage, relative):
    for item in storage.list_dir(relative):
        name = _name(item["name"])
        if name.startswith(".") or name.startswith("~$") or name.endswith((".pyc", ".pyo")):
            continue
        path = f"{relative}/{name}"
        if isinstance(storage, LocalStorage) and (Path(storage.root) / Path(*path.split("/"))).is_symlink():
            raise ValueError(f"символьная ссылка не скачивается: {path}")
        if item["type"] == "dir":
            yield from _walk(storage, path)
        elif item["type"] == "file":
            yield path, item


def download_examples(storage, reports_dir, output, reports_only=False):
    output = Path(output)
    output.mkdir(parents=False, exist_ok=False)
    warnings = []
    cases = sorted(_name(item["name"]) for item in storage.list_dir("")
                   if item["type"] == "dir" and not item["name"].startswith(("_", ".")))
    count = 0
    report_count = 0
    for case in cases:
        if not reports_only:
            evaluation = f"{case}/evaluation"
            try:
                files = list(_walk(storage, evaluation))
            except NotFound:
                continue
            except (StorageError, ValueError, OSError) as error:
                warnings.append(f"{case}: ошибка чтения evaluation: {error}")
                continue
            if not files:
                warnings.append(f"{case}: папка evaluation пуста")
                continue
        try:
            if not reports_only:
                for remote, info in files:
                    relative = remote[len(evaluation) + 1:]
                    parts = relative.split("/")
                    if any(_name(part).startswith(".") for part in parts):
                        continue
                    _download(storage, remote, output / case / "evaluation" / Path(*parts), info)
                count += 1
                print(f"{case}: оценщик скачан")
            reports_path = f"{case}/{reports_dir}"
            latest, warning = _latest(storage, reports_path)
            if warning:
                warnings.append(f"{case}: {warning}")
                continue
            run_id, items = latest
            for name in ("metrics.json", "report.md"):
                _download(storage, f"{reports_path}/{run_id}/{name}",
                          output / case / "reports" / run_id / name, items[name])
            report_count += 1
            print(f"{case}: отчёт запуска {run_id}")
        except (StorageError, ValueError, OSError) as error:
            warnings.append(f"{case}: ошибка скачивания: {error}")
    for warning in warnings:
        print(f"⚠ {warning}")
    print(f"Готово: оценщиков {count}; отчётов {report_count}; папка {output.resolve()}.")
    return 1 if warnings else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="новая локальная папка для результатов")
    parser.add_argument("--local", help="локальная папка вместо Яндекс Диска для тестирования")
    parser.add_argument("--reports-only", action="store_true", help="скачать только последние отчёты")
    args = parser.parse_args()
    settings = load_settings()
    try:
        storage = LocalStorage(args.local) if args.local else YandexDisk(settings.token, settings.disk_root)
        return download_examples(storage, settings.reports_dir, args.output, reports_only=args.reports_only)
    except (StorageError, ValueError, OSError) as error:
        parser.exit(1, f"Ошибка: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
