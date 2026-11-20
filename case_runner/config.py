# -*- coding: utf-8 -*-
"""Настройки запуска тест-кейсов: .env в корне репозитория + переменные окружения."""
import os
from dataclasses import dataclass

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _read_env_file(path):
    values = {}
    if not os.path.exists(path):
        return values
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def save_env_value(key, value):
    """Записывает KEY=value в .env (создаёт из .env.example, если файла нет); права 600."""
    path = os.path.join(REPO, ".env")
    src = path if os.path.exists(path) else os.path.join(REPO, ".env.example")
    lines = []
    if os.path.exists(src):
        with open(src, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith(f"{key}="):
            lines[i] = f"{key}={value}"
            break
    else:
        lines.append(f"{key}={value}")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(path, 0o600)


@dataclass
class Settings:
    token: str            # OAuth-токен Яндекс Диска (YADISK_TOKEN)
    disk_root: str        # Папка с кейсами на Диске (YADISK_ROOT)
    reports_dir: str      # Папка отчётов внутри каждого кейса (YADISK_REPORTS_DIR)
    summaries_dir: str    # Папка общих сводок в корне disk_root (YADISK_SUMMARIES_DIR)
    local_disk: str       # Вместо Диска — локальная папка (CASES_LOCAL_DISK), для отладки
    cache_dir: str        # Локальная копия корпуса
    runs_dir: str         # Локальные результаты запусков
    timeout: int          # Таймаут оценки одного кейса, сек
    workers: int          # Сколько кейсов оценивать одновременно


def load_settings():
    env = _read_env_file(os.path.join(REPO, ".env"))
    get = lambda k, d="": os.environ.get(k) or env.get(k) or d  # noqa: E731
    return Settings(
        token=get("YADISK_TOKEN"),
        disk_root=get("YADISK_ROOT", "disk:/Бенчмарк").rstrip("/"),
        reports_dir=get("YADISK_REPORTS_DIR", "Отчёты/Запуски скрипта").strip("/"),
        summaries_dir=get("YADISK_SUMMARIES_DIR", "_Сводки"),
        local_disk=get("CASES_LOCAL_DISK"),
        cache_dir=os.path.join(REPO, ".cache", "cases"),
        runs_dir=os.path.join(REPO, "case_runs"),
        timeout=int(get("CASES_TIMEOUT", "900")),
        workers=int(get("CASES_WORKERS", "4")),
    )
