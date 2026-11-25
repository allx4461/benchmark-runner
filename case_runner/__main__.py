# -*- coding: utf-8 -*-
"""Запуск тест-кейсов; корпус и код оценки лежат на Яндекс Диске.

    python3 -m case_runner serve [--open]      веб-страница запуска (http://127.0.0.1:8770)
    python3 -m case_runner run --all           запустить все кейсы с Диска из консоли
    python3 -m case_runner run EN-001 GAZ-002  запустить выбранные
    python3 -m case_runner check               проверить доступ к Диску и список кейсов
    python3 -m case_runner check НОВЫЙ-001     проверить код оценки локального кейса перед публикацией
    python3 -m case_runner new НОВЫЙ-001       создать заготовку кейса
    python3 -m case_runner push НОВЫЙ-001      проверить и загрузить кейс на Диск (только изменённые файлы)
    python3 -m case_runner reset               удалить все отчёты, сводки и результаты запусков (локально и на Диске)

--local <папка> — использовать локальную папку вместо Диска (проверка без сети).
"""
import argparse
import getpass
import glob
import os
import shutil
import sys

from .cases import local_cases, remote_cases
from .config import REPO, load_settings
from .runner import Run
from .auth import prompt_token
from .storage import AuthError, StorageError, make_storage
from .validate import validate
from .leaderboard import SubmissionError, prepare, submit

# «Структура кейса» v1.2 (Яндекс Диск, с 13.11.2026)
CASE_DIRS = ("Входные данные", "Эталон", "Скиллы и промпты", "Отчёты", "Архив") + tuple(
    f"Результаты тестирования/track {t}/{p}/{n} прогон"
    for t in "AB" for p in ("GigaCowork", "Claude Cowork") for n in (1, 2, 3))


def cmd_check_cases(names):
    ok = True
    for name in names:
        case_dir = os.path.join(REPO, name)
        if not os.path.isdir(case_dir):
            print(f"✗ {name}: нет папки {case_dir}")
            ok = False
            continue
        print(f"Проверяю {name}…")
        errors, warnings, info = validate(case_dir)
        for m in info:
            print(f"   {m}")
        for m in warnings:
            print(f"   ⚠ {m}")
        for m in errors:
            print(f"   ✗ {m}")
        print(f"{'✓' if not errors else '✗'} {name}: " + ("готов к публикации" if not errors else "есть ошибки"))
        ok = ok and not errors
    return 0 if ok else 1


def cmd_new(name, title):
    case_dir = os.path.join(REPO, name)
    if os.path.exists(case_dir):
        sys.exit(f"Папка {case_dir} уже есть")
    for d in CASE_DIRS:
        os.makedirs(os.path.join(case_dir, d))
    ev = os.path.join(case_dir, "evaluation")
    os.makedirs(ev)
    with open(os.path.join(os.path.dirname(__file__), "template", "main.py"), encoding="utf-8") as fh:
        code = fh.read().replace("{CASE}", name).replace("{TITLE}", title or "название кейса")
    with open(os.path.join(ev, "main.py"), "w", encoding="utf-8") as fh:
        fh.write(code)
    shutil.copyfile(os.path.join(os.path.dirname(__file__), "template", "layout.py"), os.path.join(ev, "layout.py"))
    with open(os.path.join(ev, "groundtruth.json"), "w", encoding="utf-8") as fh:
        fh.write("{}\n")
    with open(os.path.join(ev, "case.json"), "w", encoding="utf-8") as fh:
        fh.write('{\n  "title": "%s",\n  "args": [],\n  "timeout": 900\n}\n' % (title or ""))
    print(f"Создан {case_dir}")
    print("Дальше: положите корпус во «Входные данные», эталон — в «Эталон» и evaluation/groundtruth.json,")
    print("ответы платформ — в «Результаты тестирования/track A|B/<платформа>/<N> прогон/»,")
    print("впишите метрики в evaluation/main.py (DIRECTIONS и score), затем:")
    print(f"  python3 -m case_runner check {name}")
    print(f"  python3 -m case_runner push {name}")
    return 0


def main():
    for _ in range(2):
        try:
            return _main()
        except AuthError as e:
            if os.environ.get("CASES_LOCAL_DISK") or not prompt_token(str(e)):
                sys.exit(f"{e}. Впишите токен в .env (YADISK_TOKEN=…) — см. «КАК ПОЛЬЗОВАТЬСЯ.md».")
    return _main()


def _main():
    ap = argparse.ArgumentParser(prog="python3 -m case_runner", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--local", help="локальная папка вместо Диска")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve")
    p.add_argument("--port", type=int, default=8770)
    p.add_argument("--open", action="store_true", help="открыть страницу в браузере")
    p = sub.add_parser("run")
    p.add_argument("cases", nargs="*")
    p.add_argument("--all", action="store_true")
    p = sub.add_parser("check")
    p.add_argument("cases", nargs="*")
    p = sub.add_parser("new")
    p.add_argument("case")
    p.add_argument("--title", default="")
    p = sub.add_parser("push")
    p.add_argument("cases", nargs="+")
    p.add_argument("--no-check", action="store_true", help="не проверять код оценки перед загрузкой")
    p = sub.add_parser("send-leaderboard", help="отправить один результат в черновик лидерборда")
    p.add_argument("run_id")
    p.add_argument("case")
    p.add_argument("--url", required=True, help="базовый адрес лидерборда")
    p.add_argument("--tested-on", required=True, help="фактическая дата тестирования ГГГГ-ММ-ДД")
    p.add_argument("--platform-date", action="append", default=[], metavar="ПЛАТФОРМА=ДАТА")
    p.add_argument("--username", required=True, help="логин администратора")
    sub.add_parser("reset")
    args = ap.parse_args()

    if args.local:
        os.environ["CASES_LOCAL_DISK"] = os.path.abspath(args.local)
    settings = load_settings()
    if args.cmd == "send-leaderboard":
        try:
            dates = {}
            for entry in args.platform_date:
                platform, separator, day = entry.partition("=")
                if not separator or platform in dates:
                    raise SubmissionError("--platform-date: ожидается уникальная ПЛАТФОРМА=ГГГГ-ММ-ДД")
                dates[platform] = day
            payload = prepare(settings.runs_dir, args.run_id, args.case, args.tested_on, dates or None)
            if args.case == "GAZ-001":
                print(payload["report_md"].split("## Примечания адаптера лидерборда", 1)[-1].strip())
            password = getpass.getpass("Пароль администратора лидерборда: ")
            upload_id = submit(args.url, args.username, password, payload)
            print(f"Создан или найден черновик #{upload_id}; публикация выполняется отдельно.")
            return 0
        except SubmissionError as error:
            sys.exit(str(error))
    if args.cmd == "serve":
        from .server import serve
        return serve(args.port, args.open)
    if args.cmd == "new":
        return cmd_new(args.case, args.title)
    if args.cmd == "check" and args.cases:
        return cmd_check_cases(args.cases)

    try:
        storage = make_storage(settings)
        if args.cmd == "check":
            remote = remote_cases(storage, settings)
            print(f"Хранилище: {storage.label}")
            for c in remote:
                print(f"  {c['id']:12} {'код оценки есть' if c['has_code'] else 'НЕТ кода оценки (evaluation/main.py)'}")
            for name in sorted(set(local_cases()) - {c["id"] for c in remote}):
                print(f"  {name:12} только локально — опубликуйте: python3 -m case_runner push {name}")
            return 0
        if args.cmd == "reset":
            local = [settings.runs_dir, os.path.dirname(settings.cache_dir)] \
                + glob.glob(os.path.join(REPO, "*", "evaluation", "out")) \
                + glob.glob(os.path.join(REPO, "**", "__pycache__"), recursive=True)
            for path in local:
                if os.path.isdir(path):
                    shutil.rmtree(path)
                    print(f"удалено: {os.path.relpath(path, REPO)}")
            # только отчёты раннера; HTML-отчёты людей в «Отчёты/» не трогаем
            remote = [f"{c['id']}/{d}" for c in remote_cases(storage, settings)
                      for d in (settings.reports_dir, "_Отчёты")]       # «_Отчёты» — до v1.2
            remote += [settings.summaries_dir, "_Отчёты"]
            for path in remote:
                if storage.exists(path):
                    storage.delete(path)
                    print(f"на Диске удалено в Корзину: {path}")
            return 0
        if args.cmd == "push":
            if not args.no_check and cmd_check_cases(args.cases):
                sys.exit("Загрузка отменена: исправьте ошибки или запустите с --no-check")
            for c in args.cases:
                stats = storage.push_case(os.path.join(REPO, c), c)
                print(f"{c}: файлов {stats['files']}, загружено {stats['uploaded']}")
            return 0
        if args.all:
            case_ids = [c["id"] for c in remote_cases(storage, settings) if c["has_code"]]
        else:
            case_ids = args.cases
        if not case_ids:
            sys.exit("Укажите кейсы или --all")
        run = Run(case_ids, settings, storage)
    except AuthError:
        raise
    except (StorageError, ValueError) as e:
        sys.exit(str(e))

    print(f"Запуск {run.id}: {', '.join(case_ids)} ({storage.label})")
    run.execute()
    snap = run.snapshot()
    for c, s in snap["cases"].items():
        print(f"  {c:12} {s['stage_label']:10} {s['duration'] or 0}с  {s['error'] or s['note'] or s['report']}")
    print(f"Сводка: {snap['summary_link'] or os.path.join(run.local_dir, 'СВОДКА.md')}")
    return 0 if all(s["stage"] in ("done", "skipped") for s in snap["cases"].values()) else 1


if __name__ == "__main__":
    sys.exit(main())
