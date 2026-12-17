"""Резервная копия на Яндекс.Диск: репозиторий, каталог данных, outbox и память агента.

Задача T-143, решения владельца 26 и 29 ноября 2026. Основной удалённый
репозиторий — GitHub; эта копия — на случай, когда пропали и машина, и GitHub
(или доступ к нему), а также для того, чего в git нет вовсе: каталога данных
(`INTERIOR_DATA_DIR`, правило Н15 держит его вне репозитория), отчётов и
скриптов `.claude/outbox/` и памяти агента.

Почему `git bundle`, а не bare-репозиторий в папке синхронизации (так было до
T-143): bare-репозиторий — тысячи мелких файлов, которые git переписывает на
месте, а клиент синхронизации переносит их не атомарно — объекты отдельно от
ссылок, с конфликтными копиями. Bundle — один файл; он собирается во временном
каталоге вне папки Диска, проверяется восстановлением (`_verify_bundle`) и
только потом переносится целиком. Обоснование — ADR-0046.

Три части, каждая — свой подкаталог назначения и свой файл с датой в имени:

* `repo/` — `git bundle create --branches --tags` (всегда);
* `data/` — zip `INTERIOR_DATA_DIR`, **только если каталог изменился** с
  прошлой копии (решение владельца 29.11: копия на каждую отправку не должна
  каждый раз упаковывать сотни мегабайт); базы SQLite снимаются через backup
  API, а не копией файла — копия файла живой базы с WAL бывает несогласованной;
* `agent/` — zip `.claude/outbox/` основного дерева и каталога памяти агента.

Когда делается копия — при каждой отправке (git-хук `pre-push`, ставится
`--install-hook`) и при слиянии без отправки (`merge-branch.ps1`). Ежедневной
копии нет — решение владельца 26.11.

Хранение: последние `--keep-last` копий каждой части и по одной — последней в
месяце — за `--keep-months` последних месяцев, где копии есть.

Любой сбой — ненулевой код выхода и строка с частью и причиной; частичный файл
в назначении не остаётся (правило Н3: молча пропущенная часть копии хуже
отказа — её отсутствие обнаружат в день, когда она понадобится).

Настройки (`SETTING_VARIABLES`) читает одна функция `setting` — параметр,
окружение процесса, на Windows окружение пользователя (H-073, F-172).
Последнее нужно хуку `pre-push`: терминал VS Code наследует окружение самого
VS Code, запущенного до того, как скрипт установки прописал переменные
пользователю, и новое окно терминала этого не меняет. Скрипт слияния
переменные копии не читает — он вызывает этот скрипт и доверяет ему.

Запуск:
    python tools/backup.py [--reason manual|pre-push|merge]
    python tools/backup.py --install-hook      # хук pre-push в каталоге git
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

ENV_BACKUP_DIR = "INTERIOR_BACKUP_DIR"
ENV_DATA_DIR = "INTERIOR_DATA_DIR"
ENV_MEMORY_DIR = "INTERIOR_AGENT_MEMORY_DIR"

SETTING_VARIABLES = (ENV_BACKUP_DIR, ENV_DATA_DIR, ENV_MEMORY_DIR)
"""Переменные, которые задаёт скрипт установки (`migrate-to-github-2026-11-29.ps1`)
и читает этот скрипт — только через `setting`. Тест сверяет перечень со
скриптом установки: новая переменная там без строки здесь — красный тест, а не
ещё один хук, который в старом терминале её не увидит (F-172)."""

FLAGS = {ENV_BACKUP_DIR: "--backup-dir", ENV_DATA_DIR: "--data-dir", ENV_MEMORY_DIR: "--memory-dir"}
"""Параметр командной строки каждой настройки — первое место поиска."""

USER_ENV_KEY = "Environment"
"""Раздел реестра `HKCU\\Environment`: туда пишет
`[Environment]::SetEnvironmentVariable(…, "User")`."""

FROM_PARAMETER = "параметр"
FROM_PROCESS = "окружение процесса"
FROM_USER = "окружение пользователя"

PREFIX = "interiordesign"
PARTS = ("repo", "data", "agent")
EXTENSION = {"repo": "bundle", "data": "zip", "agent": "zip"}

KEEP_LAST = 14
"""Последние копии каждой части: две недели при копии в день, меньше в дни волн."""

KEEP_MONTHS = 12
"""Месяцев, за которые хранится последняя копия месяца: год истории."""

LOG_NAME = "backup.log"
FINGERPRINT_NAME = "fingerprint.txt"
"""Отпечаток каталога данных на момент последней копии части `data/`."""

SQLITE_SUFFIXES = (".sqlite3", ".sqlite", ".db")
SQLITE_COMPANIONS = ("-wal", "-shm", "-journal")
"""Спутники базы: их страницы уже внутри снимка backup API, отдельно не нужны."""

HOOK_MARKER = "# backup.py --install-hook (T-143)"
"""Метка хука, поставленного этим скриптом: чужой хук не перезаписывается."""

NAME_RE = re.compile(
    rf"^{PREFIX}-(?P<part>[a-z]+)-(?P<stamp>\d{{8}}-\d{{6}})(?:-(?P<seq>\d+))?\.(?:bundle|zip)$"
)


class BackupError(Exception):
    """Сбой части копии: текст — что не так и что сделать."""


@dataclass(frozen=True)
class Settings:
    backup_dir: Path
    data_dir: Path
    memory_dir: Path
    repo: Path
    reason: str
    keep_last: int = KEEP_LAST
    keep_months: int = KEEP_MONTHS


@dataclass(frozen=True)
class PartResult:
    part: str
    line: str


# --- git -----------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode != 0:
        raise BackupError(f"git {' '.join(args)}: код {result.returncode}: {result.stderr.strip()}")
    return result.stdout


def main_tree(repo: Path) -> Path:
    """Корень основного дерева — того, где лежит `.git`, а не worktree.

    `.claude/outbox/` в git не входит и есть только в основном дереве; хук
    отправки из worktree должен копировать тот же outbox.
    """
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    if common.name != ".git":
        raise BackupError(
            f"каталог git {common} — не `.git` рабочего дерева; bare-репозиторий не копируется"
        )
    return common.parent


# --- части ----------------------------------------------------------------


def _stamp_name(part: str, directory: Path, now: datetime) -> str:
    base = f"{PREFIX}-{part}-{now:%Y%m%d-%H%M%S}"
    ext = EXTENSION[part]
    name = f"{base}.{ext}"
    seq = 1
    while (directory / name).exists():
        name = f"{base}-{seq}.{ext}"
        seq += 1
    return name


def _place(built: Path, directory: Path, name: str) -> Path:
    """Перенос готового и проверенного файла в назначение целиком.

    Копия идёт под скрытым временным именем, затем замена имени: клиент
    синхронизации не увидит под окончательным именем недописанный файл.
    """
    directory.mkdir(parents=True, exist_ok=True)
    final = directory / name
    partial = directory / f".{name}.partial"
    try:
        shutil.copyfile(built, partial)
        partial.replace(final)
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise BackupError(f"перенос в {directory}: {error}") from error
    return final


def build_repo(settings: Settings, work: Path, now: datetime) -> PartResult:
    target = settings.backup_dir / "repo"
    name = _stamp_name("repo", target, now)
    built = work / name
    _git(settings.repo, "bundle", "create", "-q", str(built), "--branches", "--tags")
    heads = _verify_bundle(settings.repo, built, work)
    final = _place(built, target, name)
    return PartResult("repo", f"repo: {final} ({_size(final)}, ссылок {heads})")


def _verify_bundle(repo: Path, built: Path, work: Path) -> int:
    """Проверка восстановлением: fetch во временный bare-репозиторий.

    `git bundle verify` здесь не годится: он сверяет заголовок и
    предпосылки, но не разбирает пакет — bundle, обрезанный вдвое, он
    признаёт годным (проверено 29.11.2026 на git 2.55, находка F-168).
    `fetch` гонит пакет через `index-pack` с контрольными суммами; затем
    число восстановленных ссылок сверяется с заголовком bundle.
    """
    heads = [
        line for line in _git(repo, "bundle", "list-heads", str(built)).splitlines() if line.strip()
    ]
    if not heads:
        raise BackupError("bundle без ссылок — в репозитории нет ни ветки, ни тега")
    probe = work / "verify.git"
    shutil.rmtree(probe, ignore_errors=True)
    _git(work, "init", "-q", "--bare", str(probe))
    _git(probe, "fetch", "-q", str(built), "refs/*:refs/*")
    restored = [
        line
        for line in _git(probe, "for-each-ref", "--format=%(refname)").splitlines()
        if line.strip()
    ]
    shutil.rmtree(probe, ignore_errors=True)
    if len(restored) != len(heads):
        raise BackupError(f"из bundle восстановлено ссылок {len(restored)} из {len(heads)}")
    return len(heads)


def _files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


def _is_sqlite(path: Path) -> bool:
    return path.suffix.lower() in SQLITE_SUFFIXES


def _is_companion(path: Path) -> bool:
    for suffix in SQLITE_COMPANIONS:
        if path.name.endswith(suffix):
            return path.name[: -len(suffix)].lower().endswith(SQLITE_SUFFIXES)
    return False


def fingerprint(root: Path) -> str:
    """Отпечаток каталога: путь, размер и время изменения каждого файла.

    Не хеш содержимого: чтение сотен мегабайт на каждую отправку и есть то,
    от чего избавляет проверка «изменился ли каталог».

    Спутники баз: непустой `-wal` входит — запись в базу попадает в него
    раньше, чем в файл базы. `-shm` и пустой `-wal` — нет: их создаёт и трогает
    любое чтение, в том числе снимок самой копии (`mode=ro` заводит оба), и
    каталог иначе считался бы изменённым после каждой копии.
    """
    digest = hashlib.sha256()
    for path in _files(root):
        stat = path.stat()
        if path.name.endswith("-shm") or (path.name.endswith("-wal") and stat.st_size == 0):
            continue
        rel = path.relative_to(root).as_posix()
        digest.update(f"{rel}\t{stat.st_size}\t{stat.st_mtime_ns}\n".encode())
    return digest.hexdigest()


def _snapshot_sqlite(source: Path, destination: Path) -> None:
    try:
        src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(destination)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
    except sqlite3.Error as error:
        raise BackupError(f"снимок базы {source}: {error}") from error


def _zip_tree(archive: zipfile.ZipFile, root: Path, prefix: str, work: Path) -> int:
    count = 0
    for path in _files(root):
        rel = path.relative_to(root).as_posix()
        arcname = f"{prefix}/{rel}" if prefix else rel
        if _is_companion(path):
            continue
        if _is_sqlite(path):
            snapshot = work / "sqlite-snapshot"
            snapshot.unlink(missing_ok=True)
            _snapshot_sqlite(path, snapshot)
            archive.write(snapshot, arcname)
            snapshot.unlink()
        else:
            archive.write(path, arcname)
        count += 1
    return count


def _build_zip(roots: Sequence[tuple[Path, str]], built: Path, work: Path) -> int:
    count = 0
    with zipfile.ZipFile(built, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for root, prefix in roots:
            count += _zip_tree(archive, root, prefix, work)
    with zipfile.ZipFile(built) as archive:
        broken = archive.testzip()
    if broken is not None:
        raise BackupError(f"архив {built.name}: повреждён файл {broken}")
    return count


def _require_dir(path: Path, what: str, env: str) -> None:
    if not path.is_dir():
        raise BackupError(f"{what}: каталога {path} нет (переменная {env} или параметр)")


def build_data(settings: Settings, work: Path, now: datetime) -> PartResult:
    _require_dir(settings.data_dir, "data", ENV_DATA_DIR)
    target = settings.backup_dir / "data"
    state = target / FINGERPRINT_NAME
    current = fingerprint(settings.data_dir)
    if state.is_file():
        recorded, _, last_name = state.read_text(encoding="utf-8").strip().partition("\t")
        if recorded == current and (target / last_name).is_file():
            return PartResult("data", f"data: без изменений с {target / last_name}")
    name = _stamp_name("data", target, now)
    built = work / name
    count = _build_zip([(settings.data_dir, "")], built, work)
    final = _place(built, target, name)
    state.write_text(f"{current}\t{name}\n", encoding="utf-8", newline="\n")
    return PartResult("data", f"data: {final} ({_size(final)}, файлов {count})")


def build_agent(settings: Settings, work: Path, now: datetime) -> PartResult:
    outbox = main_tree(settings.repo) / ".claude" / "outbox"
    _require_dir(outbox, "agent: outbox", "основное дерево")
    _require_dir(settings.memory_dir, "agent: память агента", ENV_MEMORY_DIR)
    target = settings.backup_dir / "agent"
    name = _stamp_name("agent", target, now)
    built = work / name
    count = _build_zip([(outbox, "outbox"), (settings.memory_dir, "memory")], built, work)
    final = _place(built, target, name)
    return PartResult("agent", f"agent: {final} ({_size(final)}, файлов {count})")


def _size(path: Path) -> str:
    size = path.stat().st_size
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} МБ"
    return f"{max(1, size // 1024)} КБ"


# --- хранение -------------------------------------------------------------


def to_delete(
    names: Iterable[str], keep_last: int = KEEP_LAST, keep_months: int = KEEP_MONTHS
) -> list[str]:
    """Имена копий одной части, которые хранение отпускает.

    Остаются `keep_last` последних и последняя копия каждого из `keep_months`
    последних месяцев, где копии есть. Чужие имена не трогаются никогда.
    """
    parsed = []
    for name in names:
        match = NAME_RE.match(name)
        if match:
            parsed.append((match["stamp"], int(match["seq"] or 0), name))
    parsed.sort(reverse=True)
    keep = {name for _, _, name in parsed[:keep_last]}
    months: dict[str, str] = {}
    for stamp, _, name in parsed:
        months.setdefault(stamp[:6], name)
    for month in sorted(months, reverse=True)[:keep_months]:
        keep.add(months[month])
    return [name for _, _, name in parsed if name not in keep]


def prune(directory: Path, keep_last: int, keep_months: int) -> int:
    if not directory.is_dir():
        return 0
    names = [p.name for p in directory.iterdir() if p.is_file()]
    doomed = to_delete(names, keep_last, keep_months)
    for name in doomed:
        (directory / name).unlink()
    return len(doomed)


# --- прогон ---------------------------------------------------------------


BUILDERS = {"repo": build_repo, "data": build_data, "agent": build_agent}


def run(settings: Settings, now: datetime) -> list[PartResult]:
    settings.backup_dir.mkdir(parents=True, exist_ok=True)
    results: list[PartResult] = []
    with tempfile.TemporaryDirectory(prefix="interior-backup-") as temp:
        work = Path(temp)
        for part in PARTS:
            try:
                results.append(BUILDERS[part](settings, work, now))
            except BackupError as error:
                raise BackupError(f"{part}: {error}") from error
    for part in PARTS:
        removed = prune(settings.backup_dir / part, settings.keep_last, settings.keep_months)
        if removed:
            results.append(PartResult(part, f"{part}: по хранению удалено {removed}"))
    return results


def _log(backup_dir: Path, now: datetime, reason: str, text: str) -> None:
    try:
        backup_dir.mkdir(parents=True, exist_ok=True)
        with (backup_dir / LOG_NAME).open("a", encoding="utf-8", newline="\n") as log:
            log.write(f"{now:%Y-%m-%dT%H:%M:%S} reason={reason} {text}\n")
    except OSError as error:
        # Журнал вторичен, но сбой записи не прячется: строка в stderr.
        print(f"журнал {backup_dir / LOG_NAME} не записан: {error}", file=sys.stderr)


# --- хук ------------------------------------------------------------------


def hook_text(python: Path, script: Path) -> str:
    """Текст хука `pre-push`: только вызов этого скрипта, логика — здесь.

    Пути — абсолютные, к интерпретатору и скрипту основного дерева: хук лежит
    в общем каталоге git и срабатывает в любом worktree, в том числе на ветке,
    где `tools/backup.py` ещё нет.
    """
    return (
        "#!/bin/sh\n"
        f"{HOOK_MARKER}\n"
        "# Резервная копия на Яндекс.Диск перед каждой отправкой; сбой копии\n"
        "# останавливает отправку. Обход — git push --no-verify (явно, человеком).\n"
        f'exec "{python.as_posix()}" "{script.as_posix()}" --reason pre-push '
        '--repo "$(git rev-parse --show-toplevel)"\n'
    )


def install_hook(repo: Path, python: Path, script: Path) -> Path:
    hooks_path = _hooks_path(repo)
    if hooks_path:
        raise BackupError(
            f"задан core.hooksPath={hooks_path}: хук в каталоге git не сработает; "
            "решите, где жить хукам, и поставьте его туда"
        )
    common = Path(_git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())
    hook = common / "hooks" / "pre-push"
    if hook.exists() and HOOK_MARKER not in hook.read_text(encoding="utf-8", errors="replace"):
        raise BackupError(f"{hook} уже есть и поставлен не этим скриптом — не перезаписываю")
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(hook_text(python, script), encoding="utf-8", newline="\n")
    hook.chmod(0o755)
    return hook


def _hooks_path(repo: Path) -> str:
    """Значение `core.hooksPath` или пустая строка; код 1 у `git config` — «не задано»."""
    result = subprocess.run(
        ["git", "config", "--get", "core.hooksPath"], cwd=repo, capture_output=True, text=True
    )
    if result.returncode not in (0, 1):
        raise BackupError(
            f"git config core.hooksPath: код {result.returncode}: {result.stderr.strip()}"
        )
    return result.stdout.strip()


# --- вход -----------------------------------------------------------------


# Окружение пользователя — своё у платформы: определение выбирается при импорте,
# mypy проверяет ветку своей платформы и не считает чужую недостижимым кодом.
if sys.platform == "win32":
    import winreg

    USER_PLACE = f"{FROM_USER} Windows (HKCU\\{USER_ENV_KEY})"

    def user_environment(name: str) -> str | None:
        """Значение переменной из окружения пользователя Windows или None, если её там нет.

        Читается реестр (`HKCU\\Environment`, stdlib `winreg`), а не окружение
        процесса: процесс мог унаследовать окружение, снятое до установки
        переменной (F-172). `REG_EXPAND_SZ` раскрывается, как это делает
        Windows при входе пользователя.

        Нет переменной — None; любой другой сбой чтения — `BackupError` (Н3:
        недоступный реестр не выдаётся за «не задано»).
        """
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, USER_ENV_KEY) as key:
                value, kind = winreg.QueryValueEx(key, name)
        except FileNotFoundError:
            return None
        except OSError as error:
            raise BackupError(f"{FROM_USER} (HKCU\\{USER_ENV_KEY}\\{name}): {error}") from error
        if not isinstance(value, str):
            raise BackupError(
                f"{FROM_USER} (HKCU\\{USER_ENV_KEY}\\{name}): не строка, тип реестра {kind}"
            )
        if kind == winreg.REG_EXPAND_SZ:
            value = winreg.ExpandEnvironmentStrings(value)
        return value

else:
    USER_PLACE = f"{FROM_USER} Windows (не читается: платформа {sys.platform})"

    def user_environment(name: str) -> str | None:
        """Вне Windows окружения пользователя нет: место поиска пусто, отказ это называет."""
        del name  # подпись общая с веткой Windows; искать негде
        return None


def setting(value: str | None, env: str, what: str) -> tuple[Path, str]:
    """Значение настройки и где оно найдено — единственное место чтения `SETTING_VARIABLES`.

    Порядок: параметр командной строки, окружение процесса, окружение
    пользователя Windows. Пустая строка — «не задано» на любом месте. Нет
    нигде — отказ, который называет все три места поиска: «не задано» без
    перечня мест и есть то, что в F-172 выдало заданную переменную за
    отсутствующую.
    """
    if value:
        return Path(value), FROM_PARAMETER
    raw = os.environ.get(env, "")
    if raw:
        return Path(raw), FROM_PROCESS
    raw = user_environment(env) or ""
    if raw:
        return Path(raw), FROM_USER
    raise BackupError(
        f"{what} не задан: {env} нет ни в одном месте поиска — "
        f"{FROM_PARAMETER} {FLAGS[env]}, {FROM_PROCESS}, {USER_PLACE}"
    )


def _note_user_settings(sources: dict[str, str]) -> None:
    """Строка о настройках, взятых из окружения пользователя: процесс их не унаследовал.

    Не ошибка — копия делается; но так видно, что терминал открыт до
    установки переменных, и прочие инструменты в нём их тоже не увидят.
    """
    names = [env for env, source in sources.items() if source == FROM_USER]
    if names:
        print(
            f"настройки взяты из места «{FROM_USER} Windows» — в процессе их нет, "
            "терминал открыт до установки переменных: " + ", ".join(names)
        )


def parse(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Резервная копия на Яндекс.Диск (T-143).")
    parser.add_argument("--reason", default="manual", choices=("manual", "pre-push", "merge"))
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument("--backup-dir")
    parser.add_argument("--data-dir")
    parser.add_argument("--memory-dir")
    parser.add_argument("--keep-last", type=int, default=KEEP_LAST)
    parser.add_argument("--keep-months", type=int, default=KEEP_MONTHS)
    parser.add_argument("--install-hook", action="store_true")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    if args.install_hook:
        try:
            hook = install_hook(args.repo, Path(sys.executable), Path(__file__).resolve())
        except BackupError as error:
            print(f"хук не поставлен: {error}", file=sys.stderr)
            return 1
        print(f"хук pre-push поставлен: {hook}")
        return 0

    now = datetime.now()
    try:
        backup_dir, backup_from = setting(args.backup_dir, ENV_BACKUP_DIR, "каталог копий")
    except BackupError as error:
        print(f"резервная копия не сделана: {error}", file=sys.stderr)
        return 1
    try:
        data_dir, data_from = setting(args.data_dir, ENV_DATA_DIR, "каталог данных")
        memory_dir, memory_from = setting(args.memory_dir, ENV_MEMORY_DIR, "каталог памяти агента")
        _note_user_settings(
            {ENV_BACKUP_DIR: backup_from, ENV_DATA_DIR: data_from, ENV_MEMORY_DIR: memory_from}
        )
        settings = Settings(
            backup_dir=backup_dir,
            data_dir=data_dir,
            memory_dir=memory_dir,
            repo=args.repo.resolve(),
            reason=args.reason,
            keep_last=args.keep_last,
            keep_months=args.keep_months,
        )
        results = run(settings, now)
    except BackupError as error:
        print(f"резервная копия не сделана: {error}", file=sys.stderr)
        _log(backup_dir, now, args.reason, f"СБОЙ {error}")
        return 1
    for result in results:
        print(result.line)
    _log(backup_dir, now, args.reason, " | ".join(r.line for r in results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
