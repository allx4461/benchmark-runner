# -*- coding: utf-8 -*-
"""Ввод токена Яндекс Диска: проверка у Яндекса и сохранение в .env."""
import getpass
import sys

from .config import load_settings, save_env_value
from .storage import AuthError, YandexDisk

TOKEN_HELP = ("Токен выдаёт Яндекс: https://oauth.yandex.ru/authorize?response_type=token&client_id=<ClientID>. "
              "Если программа настроена на другом вашем компьютере, токен тот же — он в файле .env.")


def verify_and_save(token):
    """Проверяет токен запросом к Диску и сохраняет его в .env; -> имя владельца Диска."""
    token = (token or "").strip().strip('"').strip("'")
    if token.startswith("YADISK_TOKEN="):
        token = token.split("=", 1)[1]
    if not token or any(c.isspace() for c in token):
        raise AuthError("Пустой или некорректный токен")
    user = YandexDisk(token, load_settings().disk_root).whoami()
    save_env_value("YADISK_TOKEN", token)
    return user


def prompt_token(reason):
    """Консольный запрос токена (ввод не отображается). False, если ввод невозможен."""
    if not sys.stdin.isatty():
        return False
    print(f"{reason}. {TOKEN_HELP}")
    for _ in range(3):
        token = getpass.getpass("Вставьте токен Яндекс Диска (ввод скрыт) и нажмите Enter: ")
        if not token.strip():
            return False
        try:
            user = verify_and_save(token)
            print(f"Токен сохранён в .env" + (f", Диск: {user}" if user else ""))
            return True
        except AuthError as e:
            print(f"Не подошёл: {e}")
    return False
