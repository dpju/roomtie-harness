"""Состояние дерева — вычисленное, а не записанное.

Задача H-021. Раздел «Состояние дерева» хендоффа писался руками и устаревал к
моменту слияния: снимок ветки `h/020` утверждал про `main` то, чего тот уже не
знал (писался от `fbee9b3`, а `main` ушёл в `ec2bc0a`). Всё, что в нём
перечислялось, точно знают git, доска сессий и сами карточки, — отсюда оно и
печатается, в файл не пишется и в репозиторий не попадает.

Источники:

* ветка и `HEAD`, коммиты впереди `origin/main`, последние коммиты — `git log`;
* несли́тые в `HEAD` ветки — `git branch --no-merged`, с числом своих коммитов;
* worktree — `git worktree list`; строка «к уборке: N», когда есть worktree,
  чьё содержимое уже в `main` (`tools/clean_worktrees.py`, H-065);
  незакоммиченное — `git status --short`;
* живые сессии — доска `.claude/board/` (`tools/board.py`);
* точка старта харнесса 3.0 (H-170, раздел проекта «Журнал PRD вместо
  хендоффа») — каталог `[prd] dir` (`tools/prd_model.py`): PRD в работе —
  статус с датой, роль последней записи журнала и аренды диспетчера
  (`[harness3] leases_dir`); действия владельца из последних записей журналов,
  одинаковые — одной строкой; открытые вопросы раздела «Вопросы» `prd.md` —
  итог, счёт по PRD и адресатам, тексты — у PRD в работе;
* несделанные карточки — `tasks/`: `H-NNN` со статусом не «готово»; `T-XXX`
  без коммита реализации (`feat/fix(T-XXX)`, как у `check_handoff`);
* открытые находки — весь журнал (файлы записей `docs/findings/F-NNN.md`, H-190;
  архив `docs/FINDINGS-<n>.md`, H-153): статус не начинается словом закрытия;
* открытые вопросы владельцу — реестр решений `Q-NNN` (`tools/decisions.py`,
  H-108): строка итога (открыто, блокирующих карточку, свежих, перенесённых),
  не больше `[registry] state_limit` записей — номер, вид, возраст в днях, что
  блокирует, первая фраза — и «ещё K» со ссылкой на `decisions.py list --open`
  (H-131); старше `[registry] stale_days` (7 дней, решение владельца 3.12.2026,
  Р6) — пометка «СТАРШЕ N дн.»;
* уроки к действию — `tools/lessons.py` (H-115): уроки «к продвижению» и «к
  снятию»; раздел печатается, только когда такие есть;
* последние записи хендоффа — `docs/handoff/`, последняя выбрана так же, как её
  выбирает проверка (`check_handoff.latest_record`). Раздел остаётся до
  переключения на 3.0 (H-174).

Это отчёт, а не проверка: код возврата всегда 0, отказ источника (нет git,
нет доски) печатается строкой на месте раздела.

Запуск: `python tasks.py state` или `python tools/tree_state.py [--root PATH]`.
Только stdlib.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(TOOLS))

import board  # noqa: E402
import check_handoff  # noqa: E402
import clean_worktrees  # noqa: E402
import decisions  # noqa: E402
import findings  # noqa: E402
import harness_config  # noqa: E402
import lessons  # noqa: E402
import prd  # noqa: E402
import prd_model  # noqa: E402

GIT = "git"
UPSTREAM = "origin/main"
RECENT_COMMITS = 10
AHEAD_LIMIT = 30
STATUS_LIMIT = 40
RECENT_RECORDS = 3
"""Сколько записей хендоффа показать: правило чтения H-021 — последняя плюс
две-три предыдущих при поводе, глубже без повода не лезть."""

STATUS_RE = re.compile(r"^\*\*Статус:\*\*\s*(.+?)\s*$")
CARD_RE = re.compile(r"^([TH])-(\d{3})-")
FINDING_HEADING_RE = re.compile(r"^##\s+(F-\d{3})\.\s*(.*?)\s*$")
DONE_STATUS = "готово"
CLOSED_FINDING_WORDS = ("исправлено", "закрыто", "решено", "принято")
"""Первое слово статуса закрытой находки. Остальное («открыто», «частично»)
считается открытым: лишняя строка в отчёте дешевле пропущенной находки."""
NO_GIT = "git недоступен"
STATUS_WIDTH = 110


def _git(root: Path, *args: str) -> str | None:
    """Вывод git или None при отказе."""
    try:
        result = subprocess.run(
            [GIT, *args],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout


def _lines(text: str | None) -> list[str]:
    return [line.rstrip() for line in (text or "").splitlines() if line.strip()]


def _limited(lines: list[str], limit: int) -> list[str]:
    if len(lines) <= limit:
        return lines
    return [*lines[:limit], f"… и ещё {len(lines) - limit}"]


def _short(text: str) -> str:
    return text if len(text) <= STATUS_WIDTH else text[: STATUS_WIDTH - 1] + "…"


def section_head(root: Path) -> list[str]:
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    head = _git(root, "log", "-1", "--format=%h %s")
    if branch is None or head is None:
        return [NO_GIT]
    lines = [f"ветка {branch.strip()}, HEAD = {head.strip()}"]
    if _git(root, "rev-parse", "--verify", "--quiet", UPSTREAM) is None:
        lines.append(f"{UPSTREAM} нет — удалённый репозиторий не настроен")
        return lines
    ahead = _lines(_git(root, "log", "--oneline", f"{UPSTREAM}..HEAD"))
    behind = _lines(_git(root, "log", "--oneline", f"HEAD..{UPSTREAM}"))
    lines.append(
        f"впереди {UPSTREAM}: {len(ahead)}, позади: {len(behind)} (отправку делает человек)"
    )
    lines.extend(f"  {line}" for line in _limited(ahead, AHEAD_LIMIT))
    return lines


def section_recent(root: Path) -> list[str]:
    log = _git(root, "log", "--oneline", f"-n{RECENT_COMMITS}")
    return [NO_GIT] if log is None else _lines(log) or ["коммитов нет"]


def section_unmerged(root: Path) -> list[str]:
    out = _git(root, "branch", "--no-merged", "HEAD", "--format=%(refname:short)")
    if out is None:
        return [NO_GIT]
    lines: list[str] = []
    for name in _lines(out):
        count = _git(root, "rev-list", "--count", f"HEAD..{name}")
        subject = _git(root, "log", "-1", "--format=%h %s", name)
        lines.append(
            f"{name} — своих коммитов {(count or '?').strip()}, "
            f"последний {(subject or '?').strip()}"
        )
    return lines or ["нет"]


def section_worktrees(root: Path) -> list[str]:
    out = _git(root, "worktree", "list")
    if out is None:
        return [NO_GIT]
    lines = _lines(out)
    # Слитые копии копились незаметно (34 штуки, 19 ГБ к 29.11.2026, H-065):
    # строку видит каждая новая сессия на старте.
    # Отчёт, а не проверка: отказ источника (git, нечитаемый журнал переноса)
    # печатается строкой на месте числа, раздел остаётся.
    try:
        count = clean_worktrees.removable(root)
    except (clean_worktrees.CleanError, OSError, ValueError) as exc:
        return [*lines, f"к уборке: не вычислено — {exc}"]
    if count:
        lines.append(f"к уборке: {count} — `{clean_worktrees.APPLY_HINT}`")
    return lines


def section_dirty(root: Path) -> list[str]:
    out = _git(root, "status", "--short")
    if out is None:
        return [NO_GIT]
    return _limited(_lines(out), STATUS_LIMIT) or ["нет"]


def section_sessions(root: Path) -> list[str]:
    try:
        text = board.Board(base=root / ".claude" / "board", root=root).digest("__state__")
    except OSError as exc:
        return [f"доска недоступна: {exc}"]
    return text.splitlines() if text else ["живых сессий на доске нет"]


def _implemented(root: Path) -> set[str] | None:
    log = _git(root, "log", "--format=%s")
    if log is None:
        return None
    done: set[str] = set()
    for subject in log.splitlines():
        match = check_handoff.COMMIT_TASK_RE.match(subject)
        if match:
            done.add(f"{match.group(1)}-{match.group(2)}")
    return done


def _status(path: Path) -> str | None:
    for line in path.read_text(encoding="utf-8").splitlines():
        match = STATUS_RE.match(line.strip())
        if match:
            return match.group(1)
    return None


def section_cards(root: Path) -> list[str]:
    tasks = root / "tasks"
    if not tasks.is_dir():
        return ["каталога tasks/ нет"]
    implemented = _implemented(root)
    lines: list[str] = []
    for path in sorted(tasks.glob("*.md")):
        match = CARD_RE.match(path.name)
        if match is None:
            continue
        number = f"{match.group(1)}-{match.group(2)}"
        status = _status(path)
        if number.startswith("H-"):
            if status is not None and status.startswith(DONE_STATUS):
                continue
            lines.append(f"{number} — {_short(status or 'статус не указан')} ({path.name})")
            continue
        if implemented is None:
            lines.append(f"{number} — {NO_GIT}, сделана ли — неизвестно ({path.name})")
        elif number not in implemented:
            note = f"; статус: {_short(status)}" if status else ""
            lines.append(f"{number} — коммита реализации нет{note} ({path.name})")
    return lines or ["нет"]


def section_findings(root: Path) -> list[str]:
    """Открытые записи всего журнала находок — файлов записей и архива (H-153,
    H-190), а не одного файла: открытая запись архива иначе пропала бы из отчёта."""
    if not findings.journal_files(root):
        return [f"{findings.ACTIVE} нет"]
    lines: list[str] = []
    current: tuple[str, str] | None = None
    for raw in findings.journal_text(root).splitlines():
        line = raw.strip()
        heading = FINDING_HEADING_RE.match(line)
        if heading:
            current = (heading.group(1), heading.group(2))
            continue
        status = STATUS_RE.match(line)
        if status and current is not None:
            text = status.group(1)
            first = text.split(maxsplit=1)[0].strip(".,;—").lower() if text else ""
            if first not in CLOSED_FINDING_WORDS:
                lines.append(f"{current[0]}. {_short(current[1])} — {_short(text)}")
            current = None
    return lines or ["нет"]


def section_decisions(root: Path) -> list[str]:
    """Итог и не больше `state_limit` открытых записей реестра (H-108, H-131).

    Вопрос жил абзацем хендоффа и не старел на глазах — решения по шлюзу G-2
    ждали 14 дней. Отказ источника (нет настроек, сломанная запись) — строкой
    на месте раздела: это отчёт, а не проверка."""
    try:
        lines = decisions.open_lines(root)
    except (harness_config.ConfigError, decisions.RegistryError, OSError) as exc:
        return [f"реестр недоступен: {exc}"]
    return lines or ["нет"]


def section_lessons(root: Path) -> list[str]:
    """Уроки «к продвижению» и «к снятию» (H-115); нет таких — раздела нет.

    Урок, набравший две записи с «помогло» или одно «навредило», ждёт действия
    агента: предложения строки правила владельцу или статуса «снят». Отказ
    источника — строкой на месте раздела: это отчёт, а не проверка."""
    try:
        return lessons.action_lines(root)
    except (harness_config.ConfigError, OSError) as exc:
        return [f"уроки не прочитаны: {exc}"]


PRD_QUESTION_LIMIT = 15
"""Сколько текстов открытых вопросов PRD печатать: столько же, сколько записей
реестра (`[registry] state_limit` = 15, F-207) — 102 открытых вопроса
перенесённых PRD (H-161) растянули бы сводку старта. Полный перечень — `prd.md`."""
PRD_ERRORS = (prd.PrdError, harness_config.ConfigError, OSError, UnicodeDecodeError)
"""Отказ источника PRD — строкой на месте раздела: это отчёт, а не проверка."""
OWNER_ACTIONS = "Действия владельца"
ADDRESSEE = "Кому"
NO_VALUE = ("нет", "нет.")


def _prds(root: Path) -> list[tuple[str, Path, prd_model.Document]]:
    """PRD каталога в порядке `ORDER`, затем вне его по номеру (как `prd.py list`)."""
    base, _ = prd.prd_dir(root)
    found: dict[str, Path] = {}
    if base.is_dir():
        for entry in sorted(base.iterdir(), key=lambda path: path.name):
            match = prd_model.DIR_RE.match(entry.name)
            if match and entry.is_dir() and (entry / prd_model.PRD_FILE).is_file():
                found.setdefault(match.group(1), entry)
    order_path = base / prd_model.ORDER_FILE
    order = (
        prd_model.read_order(order_path.read_text(encoding="utf-8"))[0]
        if order_path.is_file()
        else []
    )
    numbers = [n for n in dict.fromkeys(order) if n in found]
    numbers += sorted(n for n in found if n not in numbers)
    return [
        (
            number,
            found[number],
            prd_model.parse_prd((found[number] / prd_model.PRD_FILE).read_text(encoding="utf-8")),
        )
        for number in numbers
    ]


def _closed(doc: prd_model.Document) -> bool:
    return doc.status in (prd_model.PROD, prd_model.REJECTED)


def _in_work(doc: prd_model.Document) -> bool:
    """PRD в работе: не закрыт и не черновик IDEA — черновик ждёт продакта, а не роль."""
    draft = doc.status == prd_model.IDEA and doc.lines.get(prd_model.F_STAGE) == prd_model.STAGES[0]
    return not _closed(doc) and not draft


def _entries(path: Path) -> list[prd_model.JournalEntry]:
    journal = path / prd_model.JOURNAL_FILE
    if not journal.is_file():
        return []
    return prd_model.parse_journal(journal.read_text(encoding="utf-8"))[0]


def _leases(root: Path) -> tuple[dict[str, list[str]], str | None]:
    """Аренды диспетчера по номеру PRD и отказ чтения.

    Формат файла аренды задаёт диспетчер (H-169); здесь — терпимое чтение:
    номер и роль из JSON (`prd`, `role`, `pid`) или из имени файла, процесс —
    первое число текста. Живость процесса не сверяется: это делает диспетчер."""
    try:
        settings = harness_config.load(root).harness3_settings()
    except harness_config.ConfigError as exc:
        return {}, f"аренды не прочитаны: {exc}"
    base = root.joinpath(*settings.leases_dir.split("/"))
    found: dict[str, list[str]] = {}
    if not base.is_dir():
        return found, None
    for path in sorted(base.iterdir()):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        record = data if isinstance(data, dict) else {}
        number = str(record.get("prd") or "")
        if not prd_model.NUMBER_RE.match(number):
            match = re.search(r"PRD-\d{3}", path.name)
            number = match.group(0) if match else ""
        role = str(record.get("role") or "")
        if not role:
            role = next((r for r in harness_config.ROLE_NAMES if r in path.stem), "роль?")
        pid = record.get("pid")
        if pid is None:
            digits = re.search(r"\d+", text)
            pid = digits.group(0) if digits else "?"
        found.setdefault(number or "?", []).append(f"аренда: {role}, процесс {pid} ({path.name})")
    return found, None


def section_prd_work(root: Path) -> list[str]:
    """PRD в работе: статус, роль последней записи журнала, аренды (H-170)."""
    try:
        items = _prds(root)
        leases, failure = _leases(root)
    except PRD_ERRORS as exc:
        return [f"PRD не прочитаны: {exc}"]
    lines: list[str] = []
    for number, path, doc in items:
        own = leases.pop(number, [])
        if not _in_work(doc) and not own:
            continue
        shown = prd_model.state_of(doc).render() or "статус не указан"
        title = doc.lines.get(prd_model.F_TITLE, "") or "?"
        lines.append(f"{number} — {_short(title)} — {shown} с {doc.status_date or '?'}")
        entries = _entries(path)
        if entries:
            last = entries[-1]
            lines.append(f"  последняя запись: {last.role}, {last.date}")
        lines.extend(f"  {lease}" for lease in own)
    for number, rest in leases.items():
        lines.extend(f"{lease} — PRD {number} в каталоге нет" for lease in rest)
    if lines and failure:
        lines.append(failure)
    return lines or ["нет"]


def section_prd_owner(root: Path) -> list[str]:
    """Действия владельца из последней записи журнала каждого незакрытого PRD.

    Последней, а не всех: запись пишется на каждом переходе и при завершении
    сессии, несделанное роль переносит в свою запись — как раздел «Открытые
    решения владельца» в последней записи хендоффа. Одинаковое действие многих
    PRD (перенос H-161: «одобрить списком») — одной строкой."""
    try:
        items = _prds(root)
    except PRD_ERRORS as exc:
        return [f"PRD не прочитаны: {exc}"]
    grouped: dict[str, list[str]] = {}
    for number, path, doc in items:
        entries = [] if _closed(doc) else _entries(path)
        action = entries[-1].fields.get(OWNER_ACTIONS, "").strip() if entries else ""
        if action and action.lower() not in NO_VALUE:
            grouped.setdefault(action, []).append(number)
    return [f"{_short(action)} — {', '.join(numbers)}" for action, numbers in grouped.items()] or [
        "нет"
    ]


def _open_rows(doc: prd_model.Document) -> list[tuple[str, str]]:
    """Открытые вопросы `prd.md`: (текст, адресат) — без ответа или без даты."""
    spec = prd_model.spec_of(prd_model.F_QUESTIONS)
    columns = spec.columns if spec is not None else ()
    answer, day = columns.index(prd_model.Q_ANSWER), columns.index(prd_model.Q_DATE)
    whom = columns.index(ADDRESSEE)
    rows: list[tuple[str, str]] = []
    for row in prd_model.table_rows(doc.value(prd_model.F_QUESTIONS)):
        cells = [*row, *([""] * len(columns))]
        if any(row) and (not cells[answer] or not cells[day]):
            rows.append((cells[0] or "(без текста)", cells[whom] or "адресат?"))
    return rows


def section_prd_questions(root: Path) -> list[str]:
    """Открытые вопросы PRD: итог, счёт по PRD и адресатам, тексты — у PRD в работе."""
    try:
        items = _prds(root)
    except PRD_ERRORS as exc:
        return [f"PRD не прочитаны: {exc}"]
    counts: list[str] = []
    texts: list[str] = []
    total = with_questions = 0
    for number, _, doc in items:
        rows = [] if _closed(doc) else _open_rows(doc)
        if not rows:
            continue
        total += len(rows)
        with_questions += 1
        by_whom: dict[str, int] = {}
        for _, whom in rows:
            by_whom[whom] = by_whom.get(whom, 0) + 1
        listed = ", ".join(f"{whom} {count}" for whom, count in by_whom.items())
        counts.append(f"{number} ({doc.status}): {len(rows)} — {listed}")
        if _in_work(doc):
            texts.extend(f"  {number} → {whom}: {_short(text)}" for text, whom in rows)
    if not total:
        return ["нет"]
    lines = [f"открытых вопросов {total} в {with_questions} PRD", *counts]
    lines.extend(texts[:PRD_QUESTION_LIMIT])
    if len(texts) > PRD_QUESTION_LIMIT:
        lines.append(f"  … ещё {len(texts) - PRD_QUESTION_LIMIT} — раздел «Вопросы» prd.md")
    return lines


def section_records(root: Path) -> list[str]:
    records, _ = check_handoff.scan_records(root)
    if not records:
        return [f"записей в {check_handoff.RECORDS}/ нет"]
    latest = check_handoff.latest_record(root, records)
    lines: list[str] = []
    for record in records[-RECENT_RECORDS:][::-1]:
        mark = " — последняя, читать первой" if record == latest else ""
        lines.append(f"{record.relative}{mark}")
    if latest is not None and latest not in records[-RECENT_RECORDS:]:
        lines.insert(0, f"{latest.relative} — последняя, читать первой")
    return lines


SECTIONS = (
    ("Ветка и HEAD", section_head),
    ("Последние коммиты", section_recent),
    ("Несли́тые ветки (git branch --no-merged HEAD)", section_unmerged),
    ("Worktree", section_worktrees),
    ("Незакоммиченное (git status --short)", section_dirty),
    ("Живые сессии (доска)", section_sessions),
    ("PRD в работе (prd/, аренды диспетчера)", section_prd_work),
    ("Действия владельца из журналов PRD", section_prd_owner),
    ("Открытые вопросы PRD", section_prd_questions),
    ("Несделанные карточки tasks/", section_cards),
    ("Открытые находки docs/findings/, docs/FINDINGS-*.md", section_findings),
    ("Открытые вопросы владельцу (реестр решений)", section_decisions),
    ("Уроки к действию (tools/lessons.py)", section_lessons),
    ("Записи хендоффа docs/handoff/", section_records),
)
OPTIONAL_SECTIONS = frozenset({section_lessons})
"""Разделы, которые печатаются, только когда им есть что сказать: «строка, если
есть уроки к действию» (H-115), а не «нет» в каждом выводе."""


def render(root: Path = ROOT) -> str:
    """Состояние дерева `root` текстом; источник каждого раздела — в заголовке."""
    out = [
        f"# Состояние дерева {root}",
        "",
        "Вычислено из git, доски и tasks/ (H-021); не хранится нигде — "
        "перезапустить, а не переписывать.",
    ]
    for title, section in SECTIONS:
        lines = section(root)
        if not lines and section in OPTIONAL_SECTIONS:
            continue
        out.extend(["", f"## {title}", ""])
        out.extend(f"* {line}" if not line.startswith("  ") else line for line in lines)
    return "\n".join(out) + "\n"


def main(argv: list[str]) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    root = ROOT
    if len(argv) >= 2 and argv[0] == "--root":
        root = Path(argv[1]).resolve()
    sys.stdout.write(render(root))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
