"""Хендофф следующей сессии актуален.

Появилась по решению владельца 16 сентября 2026 (карточка H-010): передача
состояния между сессиями жила в личной памяти агента вне репозитория — человек,
принимающий проект, её не видел, параллельная сессия тоже, а проверки, что она
вообще обновлена, не было. После реализации каждой карточки — продуктовой
`T-XXX` или харнесса `H-NNN` (решение владельца 16 сентября 2026) — сессия
пишет запись по шаблону `docs/HANDOFF-TEMPLATE.md`, и запись входит в коммит
задачи.

С H-021 (23 сентября 2026) хендофф — не один перезаписываемый файл, а каталог
`docs/handoff/`: одна запись на задачу `<ГГГГ-ММ-ДД>-<номер>.md`, созданная
один раз. Единый файл давал конфликт при каждом слиянии двух веток (разбор
очереди H-016…H-020: пять веток — пять конфликтов, четыре разрешены выбросом
содержимого), а его раздел «Состояние дерева» устаревал к слиянию. Состояние
дерева теперь не пишется, а печатается: `python tasks.py state`
(`tools/tree_state.py`).

Проверяется **последняя запись** (`latest_record`): добавленная в индекс, если
такая есть (задача коммитится вместе с записью, проверка идёт до коммита); иначе
запись задачи последнего коммита реализации; иначе последняя по имени. Выбор по
задаче, а не по дате: после слияния двух веток запись с поздней датой может
принадлежать не последнему коммиту, и сортировка по имени краснила бы слияние.

Что проверяется в последней записи:

* все четыре раздела шаблона присутствуют; пустой раздел — слово «нет», а не
  отсутствие; снятого раздела «Состояние дерева» нет;
* раздел «Сделано в этой сессии» называет задачу (первый номер `T-XXX`/`H-NNN`
  в разделе), и она совпадает с задачей последнего коммита реализации —
  `feat(T-XXX)`, `fix(T-XXX)`, `harness(H-NNN)`, `harness/feat(H-NNN)`,
  `feat(H-NNN)`; коммиты
  `docs(...)`, `chore(...)`, слияния и прочие пропускаются. Не считаются и
  (H-026) коммит, откаченный выше по истории (`Revert "<заголовок>"` —
  пара откат+оригинал; откат отката возвращает коммит), и `fix` поверх
  сданной задачи: если ниже есть её коммит сдачи и запись этой задачи
  датирована не раньше него, правка — не новая сдача и записи не требует.
  Либо запись добавлена в индекс: тогда её номер на шаг впереди истории;
* имя записи называет ту же задачу и ту же дату, что её текст;
* «Следующая задача по карте»: `T-XXX` разрешается **и** в строку дорожной
  карты, **и** в карточку `tasks/T-XXX-*.md` (строгость — решение владельца
  16 сентября 2026); `H-NNN` — в карточку `tasks/H-NNN-*.md`; «нет» допустимо;
* дата записи не раньше даты последнего коммита задачи. Оба красных
  сообщения называют выход явно: новая запись либо — для правки слияния или
  переноса уже сданной задачи — коммит `chore(T-XXX): слияние с …`, который
  сдачей не считается. До H-026 выход искали сами: ветки обрастали парами
  `feat → Revert → feat` и повторными записями одной задачи (эпизоды T-079,
  T-074 и интегратора M2, 19–20 октября 2026);
* «Технические заметки» не длиннее `MAX_TECH_NOTES` пунктов — хендофф не дневник,
  заметка, пережившая две задачи, переезжает в RUNBOOK;
* ни в одном разделе нет маркера-заготовки из `MARKERS` (H-017), сообщение
  называет раздел и номер строки (H-026): запись пишется
  до конца `verify` — файл обязан быть в индексе раньше, чем известен итог, — и
  дописывается после; заготовка `VERIFY_PLACEHOLDER` на месте итога проверки уже
  доезжала до приёмки (T-017). Шаблон `docs/HANDOFF-TEMPLATE.md` состоит из таких
  заготовок по назначению и не проверяется: читается только запись.

Что проверяется в каталоге целиком:

* запись неизменяема: коммит или индекс, **изменяющие** существующий файл
  `docs/handoff/*` (а не добавляющие), — одна проблема на файл. Исключение —
  коммиты `SANCTIONED_EDITS`, правка по решению владельца;
* запись, **добавленная или изменённая веткой** (от `merge-base` с `main`), не
  больше `MAX_RECORD_BYTES` (H-107). Записи базовой ветки не проверяются: они
  неизменяемы, и потолок задним числом красил бы `verify` на `main`;
* в такой записи номера `Q-NNN` раздела «Открытые решения владельца» есть в
  реестре решений — файл `Q-NNN-*.md` в каталоге `[registry] dir` настроек
  (`tools/decisions.py`, H-108). Старые записи не трогаются тем же правилом
  ветки; настройки читаются, только если номер назван;
* в каталоге только записи с именем по `RECORD_NAME_RE` — никаких `.svg`,
  табличных книг и заметок (соседство с H-016);
* прежнего единого файла `LEGACY` нет: вернувшийся слиянием старой ветки, он
  переезжает записью.

Прочтение номеров «Сделано»/«Следующая» вынесено в `handoff_tasks()`: им же
пользуется `tools/check_references.py`, выводя из последней записи открытые
вехи (H-014, F-031) — толкование «какая задача сделана и какая следующая» одно
на обе проверки; выбор записи тоже один — `latest_record()`.

Преемник в харнессе 3.0 — журнал PRD (H-170, раздел проекта «Журнал PRD
вместо хендоффа»): форму записи журнала сверяет `prd_model.check_journal`, смену
статуса без записи — `prd_model.check_transitions`; обе — в шаге `verify`
`python tools/prd.py check`, а не здесь: журнал — часть каталога PRD, и его
проверка живёт с моделью каталога. Эта проверка хендоффа действует до
переключения на 3.0 (H-174).

Только stdlib. При отказе `git` (нет в PATH, не репозиторий) сверка с историей
пропускается с сообщением, проверяется только форма, а последней считается
запись с последним именем: предохранитель открывается, а не блокирует.

Запуск: `python tools/check_handoff.py` (входит в `python tasks.py verify`,
шаг «хендофф актуален»).
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORDS = "docs/handoff"
"""Каталог записей хендоффа: по неизменяемому файлу на задачу (H-021)."""
LEGACY = "docs/HANDOFF.md"
"""Прежний единый файл. Его появление — след слияния ветки, писавшей по-старому."""
TEMPLATE = "docs/HANDOFF-TEMPLATE.md"
"""Шаблон заготовок. Никогда не проверяется: `T-XXX`, `sha`, `ГГГГ-ММ-ДД` в нём —
не забытая дыра, а образец. Проверяется только последняя запись `RECORDS`."""
STATE_COMMAND = "python tasks.py state"
ROADMAP = "product/roadmap.md"
TASKS = "tasks"
GIT = "git"

SECTIONS: tuple[str, ...] = (
    "Сделано в этой сессии",
    "Открытые решения владельца",
    "Следующая задача по карте",
    "Технические заметки",
)
DONE, NEXT, NOTES = SECTIONS[0], SECTIONS[2], SECTIONS[3]
REMOVED_SECTION = "Состояние дерева"
"""Раздел снят H-021: снимок дерева устаревал к слиянию и писался руками, хотя
git и доска знают его точно. Его место — вывод `STATE_COMMAND`."""

RECORD_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-([TH]-\d{3})\.md$")
"""Имя записи: дата и номер задачи. Сортировка по имени — порядок записей."""

SANCTIONED_EDITS: frozenset[str] = frozenset()
"""Полные sha коммитов, которым владелец разрешил изменить существующую запись.

Запись неизменяема, но историю не переписывают (`rebase` и `reset --hard`
запрещены): без этого перечня однажды закоммиченная правка — например,
вычистка данных заказчика по Н15 — делала бы `verify` красным навсегда.
Пополняется только человеком, с причиной в сообщении коммита."""

MAX_TECH_NOTES = 10
"""Предел раздела «Технические заметки». Не порог качества, а защита от
превращения хендоффа в дневник: то, что нужно дольше одной задачи, живёт в
docs/RUNBOOK.md, а не переписывается из хендоффа в хендофф."""

MAX_RECORD_BYTES = 15360
"""Потолок размера записи хендоффа — 15 360 байт UTF-8 (15 КиБ).

Решение владельца Р9 от 3 декабря 2026 (`docs/harness2/architecture.md`,
карточка H-107). Основание: следующая сессия читает последнюю запись при старте
(`CLAUDE.md`, «Что читать и когда»), и длинная запись съедает контекст до начала
работы — запись T-119 (`docs/handoff/2026-11-05-T-119.md`) весит 20 КБ. Замер
185 записей на 3.12.2026: медиана 5,1 КБ, 95-й процентиль 13,5 КБ, максимум
20,0 КБ, больше 15 КБ — четыре (T-119, T-113, T-102, T-103). Потолок режет
хвост, не трогая девяносто пять записей из ста.

Байты, а не символы: запись русская, в UTF-8 кириллическая буква — два байта,
и потолок в символах был бы вдвое мягче заявленного."""

RECORD_TOO_BIG = (
    "запись {size} байт при потолке {ceiling} — лишних {over}. Хендофф — не "
    "отчёт: подробности идут в отчёт `.claude/outbox/<номер>.md`, в записи "
    "остаются итог, открытые решения владельца и с чего начать (решение "
    "владельца 3.12.2026). Потолок в байтах UTF-8, а не в символах: кириллица — "
    "два байта на букву"
)

ID_RE = re.compile(r"\b([TH])-(\d{3})\b")
# Коммит реализации карточки. `docs(T-009)` — постановка, не реализация, и в
# перечень намеренно не входит: после неё хендофф переписывать не требуется.
COMMIT_TASK_RE = re.compile(r"^(?:feat|fix|harness(?:/(?:feat|fix))?)\(([TH])-(\d{3})\)")
"""Коммит реализации: `feat(T-XXX)`, `fix(T-XXX)`, `harness(H-NNN)` и форма,
которую называют шаблон хендоффа и протокол, — `harness/feat(H-NNN)`,
`harness/fix(H-NNN)`. До F-078 последняя не распознавалась: коммит в
документированной форме проверка пропускала и молча брала запись предыдущей
задачи — зелёный без проверки новой записи."""
REVERT_RE = re.compile(r'^Revert "(.+)"$')
"""Заголовок `git revert` по умолчанию: откаченный коммит и его откат — пара,
которая в истории реализации не считается (H-026). Проверка смотрит историю,
а не содержимое дерева, и без этого откат `fix` не возвращал зелёный."""
REAPPLY_RE = re.compile(r'^Reapply "(.+)"$')
"""Откат отката в git ≥ 2.43: `Reapply "<заголовок>"` вместо вложенного
`Revert "Revert "…""`. Содержимое исходного коммита снова в дереве — считается
за него."""
DATE_RE = re.compile(r"^\*\*Дата:\*\*\s*(\d{4}-\d{2}-\d{2})\s*$", re.MULTILINE)
HEADING_RE = re.compile(r"^##\s+(.+?)\s*$")
ROADMAP_ROW_RE = re.compile(r"^\|\s*T-(\d{3})\s*\|")
CARD_RE = re.compile(r"^([TH])-(\d{3})-")
BULLET_RE = re.compile(r"^\s*[*-]\s+")
NO_WORDS = ("нет", "нет.")


@dataclass(frozen=True)
class Marker:
    """Заготовка, которую полагалось заменить перед коммитом."""

    label: str
    pattern: re.Pattern[str]

    def found(self, text: str) -> list[str]:
        """Найденные вхождения в порядке появления, без повторов."""
        seen: list[str] = []
        for match in self.pattern.finditer(text):
            hit = match.group(0)
            if hit not in seen:
                seen.append(hit)
        return seen


MARKERS: tuple[Marker, ...] = (
    Marker("PLACEHOLDER", re.compile(r"PLACEHOLDER")),
    Marker("TODO", re.compile(r"(?<![A-Za-z])TODO(?![A-Za-z])")),
    Marker("TBD", re.compile(r"(?<![A-Za-z])TBD(?![A-Za-z])")),
    # `XXX` отдельно от `T-XXX`: иначе один пропуск номера дал бы две проблемы.
    Marker("XXX", re.compile(r"(?<![A-Za-z])(?<![TH]-)XXX(?![A-Za-z])")),
    Marker("ГГГГ-ММ-ДД", re.compile(r"ГГГГ-ММ-ДД")),
    # Настоящий sha пишется цифрами (`63d1c53`); слово `sha` без них — из шаблона.
    Marker("`sha`", re.compile(r"`sha[A-Za-z_-]*`")),
    Marker("T-XXX/H-NNN", re.compile(r"(?<![A-Za-z])[TH]-(?:XXX|NNN)(?![A-Za-z])")),
    # Номер записи реестра из шаблона раздела «Открытые решения владельца» (H-108).
    Marker("Q-NNN", re.compile(r"(?<![A-Za-z])Q-NNN(?![A-Za-z])")),
)
"""Закрытый список заготовок шаблона и черновика. Замысел не в грамматике, а в
одном: строки, ради которых хендофф пишется (итог `verify`, вердикт критика,
номера, sha, дата), не должны уехать в коммит незаполненными."""


@dataclass(frozen=True)
class Problem:
    where: str
    message: str

    def render(self) -> str:
        return f"{self.where}: {self.message}"


@dataclass(frozen=True)
class TaskCommit:
    task: str
    """Номер карточки целиком: `T-031` или `H-010`."""
    sha: str
    day: date
    subject: str


def _git(root: Path, *args: str) -> str | None:
    """Вывод git или None при любом отказе — вызывающий открывает проверку."""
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


def _git_lines(root: Path, *args: str) -> list[str] | None:
    """Вывод git строками (при `-z` — по нулевому байту); None — отказ git."""
    out = _git(root, *args)
    if out is None:
        return None
    separator = "\0" if "-z" in args else "\n"
    return [line for line in out.split(separator) if line.strip()]


BASE_BRANCH = "main"
"""База изменений ветки: `merge-base` с ней (как `tasks.LEVEL_BASE_BRANCH`)."""
ON_BASE = "дерево на базовой ветке"
NO_GIT = "git недоступен или это не репозиторий"
NO_MERGE_BASE = "общего предка с базовой веткой нет"


@dataclass(frozen=True)
class BranchDiff:
    """Что ветка написала сама: пути её изменений от `merge-base` с базовой.

    `paths` — относительные пути (`docs/handoff/2026-12-03-H-107.md`); `base` —
    короткий sha `merge-base`. `paths is None` — перечня нет, причина в
    `reason`: дерево на базовой ветке, git недоступен, общего предка нет. При
    `None` проверки ветки молчат — предохранитель открывается, а не блокирует.
    """

    paths: frozenset[str] | None
    base: str
    reason: str


def branch_diff(root: Path, base_branch: str = BASE_BRANCH) -> BranchDiff:
    """Пути, изменённые веткой: коммиты от `merge-base` с `base_branch`, индекс,
    рабочее дерево и неотслеживаемые — тот же перечень, что у выбора уровня
    `verify` (`tasks.changed_paths`, H-054).

    Одно место на все проверки ветки: карточки (`check_card_quotes.branch_cards`)
    и записи хендоффа (`oversized_records`) считают его этой функцией. Копия
    разошлась бы с оригиналом молча — перечень определяет, что вообще
    проверяется."""
    branch = _git_lines(root, "rev-parse", "--abbrev-ref", "HEAD")
    if branch is None:
        return BranchDiff(None, "", NO_GIT)
    if branch == [base_branch]:
        return BranchDiff(None, "", ON_BASE)
    base = _git_lines(root, "merge-base", "HEAD", base_branch)
    if not base:
        return BranchDiff(None, "", NO_MERGE_BASE)
    diff = _git_lines(root, "diff", "--name-only", "--no-renames", "-z", base[0])
    untracked = _git_lines(root, "ls-files", "--others", "--exclude-standard", "-z")
    if diff is None or untracked is None:
        return BranchDiff(None, "", NO_GIT)
    return BranchDiff(frozenset({*diff, *untracked}), base[0][:7], "")


def is_fix(subject: str) -> bool:
    """Коммит — правка задачи (`fix(T-XXX)`, `harness/fix(H-NNN)`), а не сдача.
    Форма выводится из `COMMIT_TASK_RE`: префикс до скобки кончается на `fix`."""
    match = COMMIT_TASK_RE.match(subject)
    return match is not None and match.group(0).split("(", 1)[0].endswith("fix")


def _task_of(subject: str) -> str | None:
    match = COMMIT_TASK_RE.match(subject)
    return None if match is None else f"{match.group(1)}-{match.group(2)}"


def _alive_commits(root: Path) -> list[tuple[str, str, str]] | None:
    """История сверху вниз без пар откат+оригинал: `(sha, дата, заголовок)`.

    `Revert "<заголовок>"` выше по истории гасит ближайший коммит с этим
    заголовком ниже — и сам в перечень не входит. Откат отката гасит откат,
    и исходный коммит снова считается. None — история недоступна.
    """
    log = _git(root, "log", "--format=%h%x09%cs%x09%s")
    if log is None:
        return None
    alive: list[tuple[str, str, str]] = []
    reverted: dict[str, int] = {}
    for line in log.splitlines():
        sha, _, rest = line.partition("\t")
        day_text, _, subject = rest.partition("\t")
        if reverted.get(subject, 0) > 0:
            reverted[subject] -= 1
            continue
        revert = REVERT_RE.match(subject)
        if revert is not None:
            reverted[revert.group(1)] = reverted.get(revert.group(1), 0) + 1
            continue
        reapply = REAPPLY_RE.match(subject)
        if reapply is not None:
            # Откат отката: содержимое исходного коммита вернулось — считается им.
            subject = reapply.group(1)
        alive.append((sha, day_text, subject))
    return alive


def _delivery_confirmed(
    task: str, older: list[tuple[str, str, str]], records: list[Record]
) -> bool:
    """Правка `fix` идёт поверх уже сданной задачи: ниже по истории есть её
    коммит сдачи (ближайший не-`fix`; если все — `fix`, то самый старый), и
    запись этой задачи датирована не раньше его. Тогда правка — не новая
    сдача, записи она не требует (H-026). Записи нет или она старше сдачи —
    `fix` и есть сдача, проверяется как сегодня."""
    own = [(day_text, subject) for _, day_text, subject in older if _task_of(subject) == task]
    if not own:
        return False
    deliveries = [entry for entry in own if not is_fix(entry[1])]
    delivery = deliveries[0] if deliveries else own[-1]
    try:
        delivered = date.fromisoformat(delivery[0])
    except ValueError:
        return False
    latest = [record for record in records if record.task == task]
    if not latest:
        return False
    try:
        recorded = date.fromisoformat(latest[-1].day_text)
    except ValueError:
        return False
    return recorded >= delivered


def last_task_commit(root: Path) -> TaskCommit | None:
    """Последний коммит реализации карточки по `COMMIT_TASK_RE`; остальные
    (слияния, `docs(...)`, `chore(...)`) пропускаются. Не считаются также
    (H-026) коммит, откаченный выше по истории (`_alive_commits`), и `fix`
    поверх сданной задачи с записью (`_delivery_confirmed`). None — история
    недоступна или таких коммитов нет."""
    alive = _alive_commits(root)
    if alive is None:
        return None
    records: list[Record] | None = None
    for index, (sha, day_text, subject) in enumerate(alive):
        task = _task_of(subject)
        if task is None:
            continue
        try:
            day = date.fromisoformat(day_text)
        except ValueError:
            return None
        if is_fix(subject):
            if records is None:
                records = scan_records(root)[0]
            if _delivery_confirmed(task, alive[index + 1 :], records):
                continue
        return TaskCommit(task=task, sha=sha, day=day, subject=subject.split(":", 1)[0])
    return None


@dataclass(frozen=True)
class Record:
    """Запись хендоффа: файл каталога `RECORDS` с именем по `RECORD_NAME_RE`."""

    path: Path
    day_text: str
    """Дата из имени, как написана."""
    task: str

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def relative(self) -> str:
        return f"{RECORDS}/{self.path.name}"


def scan_records(root: Path) -> tuple[list[Record], list[Problem]]:
    """Записи каталога по порядку имён и проблемы с посторонними файлами."""
    directory = root / RECORDS
    if not directory.is_dir():
        return [], []
    found: list[Record] = []
    problems: list[Problem] = []
    for path in sorted(directory.iterdir()):
        match = RECORD_NAME_RE.match(path.name) if path.is_file() else None
        if match is None:
            problems.append(
                Problem(
                    f"{RECORDS}/{path.name}",
                    "в каталоге записей хендоффа только файлы <ГГГГ-ММ-ДД>-<номер>.md "
                    "(«2026-09-22-H-020.md»): ни чертежей, ни табличных книг, ни "
                    "заметок — перенести или удалить",
                )
            )
            continue
        found.append(Record(path=path, day_text=match.group(1), task=match.group(2)))
    return found, problems


def is_record_path(path: str) -> bool:
    """`docs/handoff/<ГГГГ-ММ-ДД>-<номер>.md` прямо в каталоге записей."""
    folder, _, name = path.rpartition("/")
    return folder == RECORDS and RECORD_NAME_RE.match(name) is not None


def record_size(path: Path) -> int:
    """Размер записи в байтах UTF-8 — то, во что она обходится следующей сессии.

    Переводы строк приведены к `\\n`: редактор Windows пишет `\\r\\n`, и размер
    файла на диске отличался бы от размера той же записи в репозитории — потолок
    стал бы зависеть от машины, а не от текста."""
    return len(path.read_text(encoding="utf-8").encode("utf-8"))


def oversized_records(root: Path) -> list[Problem]:
    """Записи ветки крупнее `MAX_RECORD_BYTES` — по проблеме на запись (H-107).

    Проверяются только записи, добавленные или изменённые веткой
    (`branch_diff`): записи базовой ветки неизменяемы (H-021), и потолок,
    применённый к ним задним числом, красил бы `verify` на `main` навсегда.
    Размер — байты текста в UTF-8 (`record_size`).
    """
    found = branch_diff(root)
    if found.paths is None:
        return []
    problems: list[Problem] = []
    for relative in sorted(path for path in found.paths if is_record_path(path)):
        file = root / relative
        if not file.is_file():
            # Запись, удалённая веткой: мерить нечего. Удаление ловит другая
            # проверка — неизменяемость записи.
            continue
        size = record_size(file)
        if size > MAX_RECORD_BYTES:
            problems.append(
                Problem(
                    relative,
                    RECORD_TOO_BIG.format(
                        size=size, ceiling=MAX_RECORD_BYTES, over=size - MAX_RECORD_BYTES
                    ),
                )
            )
    return problems


DECISION_RE = re.compile(r"\bQ-\d{3}\b")
"""Номер записи реестра решений (H-108)."""
DECISIONS = SECTIONS[1]
"""Раздел, номера `Q-NNN` которого сверяются с реестром."""


def unknown_decisions(root: Path) -> list[Problem]:
    """Номера `Q-NNN` в «Открытых решениях владельца» записей ветки, которых нет
    в реестре, — по проблеме на запись (H-108).

    Записи ветки — те же, что у потолка размера (`branch_diff`): записи базовой
    ветки неизменяемы и написаны до реестра. Каталог реестра — из настроек
    проекта (`tools/harness_config.py`); их читают, только когда номер назван, —
    дерево без настроек и без номеров проверка не трогает."""
    found = branch_diff(root)
    if found.paths is None:
        return []
    named: dict[str, list[str]] = {}
    for relative in sorted(path for path in found.paths if is_record_path(path)):
        file = root / relative
        if not file.is_file():
            continue
        body = sections(file.read_text(encoding="utf-8")).get(DECISIONS, "")
        numbers = list(dict.fromkeys(DECISION_RE.findall(body)))
        if numbers:
            named[relative] = numbers
    if not named:
        return []
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import harness_config  # только когда номер назван, см. docstring

    try:
        config = harness_config.load(root)
    except harness_config.ConfigError as error:
        return [
            Problem(
                relative, f"«{DECISIONS}» называет номера реестра, а настройки не читаются: {error}"
            )
            for relative in named
        ]
    directory = config.resolve(config.registry.dir)
    known = (
        {path.name[:5] for path in directory.glob("Q-[0-9][0-9][0-9]-*.md")}
        if directory.is_dir()
        else set()
    )
    problems: list[Problem] = []
    for relative, numbers in named.items():
        missing = [number for number in numbers if number not in known]
        if missing:
            problems.append(
                Problem(
                    relative,
                    f"«{DECISIONS}» называет {', '.join(missing)}, а записи "
                    f"{config.registry.dir}/<номер>-*.md нет: номер выдаёт "
                    f"`python tools/decisions.py add` (H-108), выдуманный номер не "
                    f"ищется и не стареет",
                )
            )
    return problems


def _staged(root: Path, diff_filter: str) -> set[str]:
    """Пути `RECORDS` в индексе с заданным видом изменения (`A`, `M`)."""
    out = _git(
        root, "diff", "--cached", "--name-only", f"--diff-filter={diff_filter}", "--", RECORDS
    )
    return {line.strip() for line in (out or "").splitlines() if line.strip()}


def latest_record(root: Path, found: list[Record] | None = None) -> Record | None:
    """Последняя запись хендоффа — та, что проверяется и читается при старте.

    Порядок выбора: добавленная в индекс (задача коммитится вместе с ней);
    запись задачи последнего коммита реализации; последняя по имени. Среди
    равных — последняя по имени. None — записей нет.
    """
    records = scan_records(root)[0] if found is None else found
    if not records:
        return None
    staged = _staged(root, "A")
    fresh = [record for record in records if record.relative in staged]
    if fresh:
        return fresh[-1]
    commit = last_task_commit(root)
    if commit is not None:
        own = [record for record in records if record.task == commit.task]
        if own:
            return own[-1]
    return records[-1]


def modified_records(root: Path) -> dict[str, list[str]]:
    """Существующие записи, которые изменялись: путь -> коммиты (или «индекс»).

    `git log -- docs/handoff/` видит перенос из-за пределов каталога как
    добавление (источник вне пути), поэтому миграция правкой не считается.
    Коммиты слияния без собственных правок диффа не дают и тоже не считаются.
    """
    changed: dict[str, list[str]] = {}
    log = _git(root, "log", "--diff-filter=M", "--name-only", "--format=@%H", "--", RECORDS)
    sha = ""
    for raw in (log or "").splitlines():
        line = raw.strip()
        if line.startswith("@"):
            sha = line[1:]
            continue
        if not line or sha in SANCTIONED_EDITS:
            continue
        changed.setdefault(line, []).append(sha[:7])
    for path in sorted(_staged(root, "M")):
        changed.setdefault(path, []).append("индекс")
    return changed


def section_lines(text: str) -> dict[str, list[tuple[int, str]]]:
    """Строки каждого раздела `## …` с номерами в файле (с единицы), до
    следующего заголовка того же уровня. Номер нужен сообщению о маркере:
    без него место буквального «T-XXX» в записи искали руками (T-079)."""
    found: dict[str, list[tuple[int, str]]] = {}
    current: str | None = None
    for number, line in enumerate(text.splitlines(), start=1):
        match = HEADING_RE.match(line)
        if match:
            current = match.group(1)
            found.setdefault(current, [])
            continue
        if current is not None:
            found[current].append((number, line))
    return found


def sections(text: str) -> dict[str, str]:
    """Тело каждого раздела `## …` до следующего заголовка того же уровня."""
    return {
        name: "\n".join(line for _, line in lines).strip()
        for name, lines in section_lines(text).items()
    }


def roadmap_tasks(root: Path) -> set[str]:
    """Номера `T-XXX` строк дорожной карты."""
    roadmap = root / ROADMAP
    if not roadmap.exists():
        return set()
    return {
        f"T-{match.group(1)}"
        for line in roadmap.read_text(encoding="utf-8").splitlines()
        if (match := ROADMAP_ROW_RE.match(line.strip()))
    }


def cards(root: Path) -> set[str]:
    """Номера карточек в `tasks/` — и продуктовых `T-XXX`, и харнесса `H-NNN`."""
    tasks = root / TASKS
    if not tasks.is_dir():
        return set()
    return {
        f"{match.group(1)}-{match.group(2)}"
        for p in tasks.glob("*.md")
        if (match := CARD_RE.match(p.name))
    }


def _is_no(body: str) -> bool:
    return body.strip().lower() in NO_WORDS


def _first_id(body: str) -> str | None:
    match = ID_RE.search(body)
    return None if match is None else f"{match.group(1)}-{match.group(2)}"


def handoff_tasks(text: str) -> tuple[str | None, str | None]:
    """Сделанная и следующая задачи хендоффа: первый номер `T-XXX`/`H-NNN` в
    разделах «Сделано в этой сессии» и «Следующая задача по карте». Нет раздела,
    номера или в разделе слово «нет» — None на этом месте."""
    found = sections(text)
    done_body = found.get(DONE, "")
    next_body = found.get(NEXT, "")
    done = _first_id(done_body) if done_body else None
    next_task = None if not next_body or _is_no(next_body) else _first_id(next_body)
    return done, next_task


def _next_task_problem(root: Path, next_id: str, where: str) -> Problem | None:
    known_cards = cards(root)
    if next_id.startswith("T-"):
        missing: list[str] = []
        if next_id not in roadmap_tasks(root):
            missing.append(f"строки в {ROADMAP}")
        if next_id not in known_cards:
            missing.append(f"карточки {TASKS}/{next_id}-*.md")
        if not missing:
            return None
        return Problem(
            where,
            f"«{NEXT}» указывает на {next_id}: нет {' и '.join(missing)} — "
            f"продуктовая задача разрешается и в карту, и в карточку",
        )
    if next_id not in known_cards:
        return Problem(
            where,
            f"«{NEXT}» указывает на {next_id}: нет карточки {TASKS}/{next_id}-*.md",
        )
    return None


def _record_problems(root: Path, record: Record, staged: bool) -> list[Problem]:
    """Содержательные проверки одной — последней — записи."""
    where = record.relative
    problems: list[Problem] = []
    text = record.path.read_text(encoding="utf-8")
    found = sections(text)

    for name in SECTIONS:
        body = found.get(name)
        if body is None:
            problems.append(Problem(where, f"нет раздела «{name}» — заголовок из шаблона"))
        elif not body:
            problems.append(
                Problem(where, f"раздел «{name}» пуст: пустой ответ пишется словом «нет»")
            )
    if REMOVED_SECTION in found:
        problems.append(
            Problem(
                where,
                f"раздел «{REMOVED_SECTION}» снят (H-021): снимок дерева устаревает к "
                f"слиянию — его печатает `{STATE_COMMAND}`, в запись он не пишется",
            )
        )

    date_match = DATE_RE.search(text)
    handoff_day: date | None = None
    if date_match is None:
        problems.append(Problem(where, "нет строки «**Дата:** ГГГГ-ММ-ДД» в шапке"))
    else:
        try:
            handoff_day = date.fromisoformat(date_match.group(1))
        except ValueError:
            problems.append(Problem(where, f"Дата {date_match.group(1)!r} не в формате ГГГГ-ММ-ДД"))
        else:
            if date_match.group(1) != record.day_text:
                problems.append(
                    Problem(
                        where,
                        f"имя записи датировано {record.day_text}, а шапка — "
                        f"{date_match.group(1)}: имя задаёт порядок записей и обязано "
                        f"совпадать с датой",
                    )
                )

    done_task, next_id = handoff_tasks(text)
    done_body = found.get(DONE)
    if done_body and done_task is None:
        problems.append(Problem(where, f"раздел «{DONE}» не называет задачу T-XXX или H-NNN"))
    if done_task is not None and done_task != record.task:
        problems.append(
            Problem(
                where,
                f"имя записи называет {record.task}, а «{DONE}» — {done_task}: "
                f"запись именуется по своей задаче",
            )
        )

    next_body = found.get(NEXT)
    if next_body and not _is_no(next_body):
        if next_id is None:
            problems.append(
                Problem(
                    where,
                    f"раздел «{NEXT}» не называет номер T-XXX или H-NNN (или слово «нет»)",
                )
            )
        else:
            problem = _next_task_problem(root, next_id, where)
            if problem is not None:
                problems.append(problem)

    for name, lines in section_lines(text).items():
        for marker in MARKERS:
            hits: list[str] = []
            numbers: list[int] = []
            for number, line in lines:
                found_here = marker.found(line)
                if not found_here:
                    continue
                numbers.append(number)
                hits.extend(hit for hit in found_here if hit not in hits)
            if not hits:
                continue
            place = (
                f"строка {numbers[0]}"
                if len(numbers) == 1
                else "строки " + ", ".join(map(str, numbers))
            )
            problems.append(
                Problem(
                    where,
                    f"раздел «{name}», {place}: маркер-заглушка «{marker.label}» "
                    f"({', '.join(hits)}) — заготовку полагалось заменить итогом "
                    f"до коммита; образцы живут в {TEMPLATE}, не в записи",
                )
            )

    notes_body = found.get(NOTES)
    if notes_body:
        bullets = sum(1 for line in notes_body.splitlines() if BULLET_RE.match(line))
        if bullets > MAX_TECH_NOTES:
            problems.append(
                Problem(
                    where,
                    f"раздел «{NOTES}»: {bullets} пунктов при пределе {MAX_TECH_NOTES} — "
                    f"проверенное дольше одной задачи переезжает в docs/RUNBOOK.md",
                )
            )

    commit = last_task_commit(root)
    if commit is None:
        # История недоступна либо в ней нет коммитов задач — сверять нечего,
        # проверка открывается: форма проверена выше.
        return problems

    if done_task is not None and done_task != commit.task and not staged:
        problems.append(
            Problem(
                where,
                f"«{DONE}» называет {done_task}, а последний коммит задачи — "
                f"{commit.sha} {commit.subject}; записи этой задачи нет; {_exits(commit)}",
            )
        )
    if handoff_day is not None and handoff_day < commit.day:
        problems.append(
            Problem(
                where,
                f"дата записи {handoff_day.isoformat()} раньше даты последнего коммита "
                f"задачи {commit.sha} ({commit.day.isoformat()}) — хендофф устарел; "
                f"{_exits(commit)}",
            )
        )
    return problems


def _exits(commit: TaskCommit) -> str:
    """Разрешённые выходы из красного — названы явно (H-026): до этого сессии
    искали выход сами и находили пары revert и повторные сдачи."""
    return (
        f"выход — новая запись {RECORDS}/<дата>-{commit.task}.md по шаблону в "
        f"индексе вместе с задачей; если это правка слияния или переноса уже "
        f"сданной задачи — коммит `chore({commit.task}): слияние с …`, а не "
        f"`fix`: служебный коммит сдачей не считается"
    )


def check(root: Path = ROOT) -> list[Problem]:
    problems: list[Problem] = []
    if (root / LEGACY).exists():
        problems.append(
            Problem(
                LEGACY,
                f"единый файл хендоффа снят (H-021): его запись переезжает в "
                f"{RECORDS}/<дата>-<номер>.md через `git mv`, состояние дерева — "
                f"в `{STATE_COMMAND}`",
            )
        )
    found, name_problems = scan_records(root)
    problems.extend(name_problems)
    problems.extend(oversized_records(root))
    problems.extend(unknown_decisions(root))
    for path, commits in sorted(modified_records(root).items()):
        problems.append(
            Problem(
                path,
                f"запись хендоффа неизменяема, а её правили ({', '.join(commits)}): "
                f"новое пишется новой записью; правка по решению владельца — sha в "
                f"SANCTIONED_EDITS",
            )
        )
    record = latest_record(root, found)
    if record is None:
        problems.append(
            Problem(
                RECORDS,
                f"записей хендоффа нет в {RECORDS}/: запись <дата>-<номер>.md "
                f"пишется после каждой карточки по {TEMPLATE} и входит в коммит задачи",
            )
        )
        return problems
    staged = record.relative in _staged(root, "A")
    problems.extend(_record_problems(root, record, staged))
    return problems


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    problems = check()
    if not problems:
        note = (
            ""
            if last_task_commit(ROOT)
            else " (git недоступен или коммитов задач нет: сверка с историей пропущена)"
        )
        record = latest_record(ROOT)
        shown = record.relative if record is not None else RECORDS
        print(f"хендофф актуален: {shown} соответствует шаблону и последней задаче{note}")
        return 0
    print(f"хендофф отстал: проблем {len(problems)}\n")
    for problem in problems:
        print(problem.render())
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
