"""Предохранители работают и открываются при отказе.

Хук — код, который выполняется на каждом действии и молчит, когда всё хорошо.
Именно такой код незаметно перестаёт работать (находка F-002), поэтому проверен
на трёх вещах: запрещённое блокируется, разрешённое проходит, мусор на входе не
роняет работу.

Логика проверяется вызовом функций напрямую, и только точка входа — запуском
процесса: двадцать запусков python на Windows превращали прогон в полминуты, а
медленный `verify` начинают пропускать.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from tools_import import tool as load_tool

# Модуль целиком идёт одним воркером `pytest-xdist` (`--dist loadgroup`).
# Предохранители запускаются подпроцессом из корня дерева: они читают и дерево,
# и живую доску `.claude/board/` параллельных сессий (H-020).
pytestmark = pytest.mark.xdist_group("repo_tree")

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
HOOKS = TOOLS / "hooks"


def _load(name: str) -> Any:
    return load_tool(f"tools/hooks/{name}.py")


guard = _load("guard")
router = _load("prompt_router")
board = guard.board
"""Доска, которую импортировал сам guard: подложная доска в тестах строится тем же
классом, что читает хук."""


def run_hook(name: str, payload: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(HOOKS / f"{name}.py")],
        input=payload if isinstance(payload, str) else json.dumps(payload),
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize(
    "command",
    ["git push origin main", "git reset --hard HEAD~1"],
)
def test_forbidden_git_blocked(command: str) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2


@pytest.mark.parametrize(
    "command",
    ["git status", "git add src/interior/domain/scene.py"],
)
def test_allowed_commands_pass(command: str) -> None:
    guard.check_bash(command)


def test_client_data_into_fixtures_blocked() -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_write("fixtures/plans/kv-142.pdf")
    assert raised.value.code == 2


@pytest.mark.parametrize(
    "path",
    ["fixtures/plans/manifest.json", "fixtures/plans/expected/plan-01.json"],
)
def test_allowed_writes_pass(path: str) -> None:
    guard.check_write(path)


@pytest.mark.parametrize(
    "path",
    ["product/vision.md", "product/vision-2026-11-29.md"],
)
def test_product_zone_asks_for_confirmation(path: str, capsys: pytest.CaptureFixture[str]) -> None:
    # Не запрет: замысел и определения меняет человек, агент предлагает.
    # Дорожная карта из перечня вышла (H-083) — см. блок H-083 ниже.
    with pytest.raises(SystemExit) as raised:
        guard.check_write(path)
    assert raised.value.code == 0
    decision = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "ask"
    assert "владельца продукта" in decision["permissionDecisionReason"]


def test_router_hints_on_task_and_defect() -> None:
    hints = router.hints("реализуй T-002, там падает на дуге")
    assert any("T-002" in hint for hint in hints)
    assert any("F-NNN" in hint for hint in hints)


# --- H-013: форматер по всему дереву при живых соседях -----------------------
#
# Находка F-029: `ruff format src tests` одной сессии прошёл по недописанному
# файлу другой. Правило того же рода, что запрет `git add -A`: команда,
# переписывающая каталог целиком, блокируется, пока на доске есть другая живая
# сессия; тот же вызов с перечисленными файлами проходит. Доска эфемерна —
# подложная в tmp_path, как в tests/harness/test_board.py.

ME = "bbbb2222"
NEIGHBOUR = "aaaa1111"


@pytest.fixture
def desk(tmp_path: Path) -> Any:
    return board.Board(base=tmp_path / "board", root=tmp_path)


@pytest.fixture
def busy_desk(desk: Any) -> Any:
    """Доска, на которой кроме этой сессии живёт сосед с задачей T-010."""
    desk.register(ME)
    desk.register(NEIGHBOUR)
    desk.note_task(NEIGHBOUR, "T-010")
    return desk


def _denied(command: str, desk: Any, capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command, session_id=ME, desk=desk)
    assert raised.value.code == 2
    return capsys.readouterr().err


@pytest.mark.parametrize(
    "command",
    ["ruff check --fix .", "black ."],
)
def test_tree_wide_formatters_denied_with_live_neighbour(
    command: str, busy_desk: Any, capsys: pytest.CaptureFixture[str]
) -> None:
    reason = _denied(command, busy_desk, capsys)
    assert NEIGHBOUR in reason


@pytest.mark.parametrize(
    "command",
    [
        "ruff format src/interior/domain/scene.py",
        "ruff format src/interior/domain/scene.py tests/domain/test_scene.py",
    ],
)
def test_explicit_files_and_read_only_pass_with_live_neighbour(
    command: str, busy_desk: Any
) -> None:
    guard.check_bash(command, session_id=ME, desk=busy_desk)


# --- H-018: форматер ищется в позиции команды --------------------------------
#
# Находка F-039: `python - <<'EOF' … # fill black … EOF` заблокирован как
# «`black` без списка файлов»: хук перебирал все токены сегмента, а тело
# heredoc от текста команды не отделял. Слово в комментарии, в кавычках или
# аргументом чужой команды — не вызов форматера. Норма H-013 та же, меняется
# место, где ищется форматер.


def test_tree_wide_format_allowed_without_neighbours(desk: Any) -> None:
    # Правило про гонку, а не про форматер: одна живая сессия — форматируй.
    desk.register(ME)
    guard.check_bash("ruff format src", session_id=ME, desk=desk)


def test_guard_entry_point_fails_open_on_garbage() -> None:
    # Сломанный предохранитель не должен останавливать работу.
    assert run_hook("guard", "не json вовсе").returncode == 0
    assert run_hook("guard", {"tool_name": "Bash"}).returncode == 0


def test_guard_entry_point_blocks_and_explains() -> None:
    result = run_hook("guard", {"tool_name": "Bash", "tool_input": {"command": "git push"}})
    assert result.returncode == 2
    assert result.stderr.strip(), "отказ обязан объяснять причину"


# --- H-015: все инструменты оболочки и запрет слияния ------------------------
#
# Находка F-032: правило на `git push` было, но `main()` разбирал команду только
# при `tool_name == "Bash"`, и команда прошла через инструмент `PowerShell`.
# Правила на `git merge` не было вовсе. Тот же класс, что F-029: обход формой
# вызова, а не другой командой. Точка входа — на копии хука в tmp_path, как в
# H-013: настоящая доска в дереве зависит от того, кто сейчас жив.

SETTINGS = ROOT / ".claude" / "settings.json"
board_hook = _load("board_hook")


def _guard_matchers(settings: dict[str, Any]) -> list[str]:
    """Все `matcher` PreToolUse, за которыми стоит guard.py."""
    return [
        entry.get("matcher", "")
        for entry in settings.get("hooks", {}).get("PreToolUse", [])
        if any("guard.py" in hook.get("command", "") for hook in entry.get("hooks", []))
    ]


def _uncovered_tools(settings: dict[str, Any]) -> set[str]:
    """Инструменты, которые хук умеет разбирать, но в matcher не стоят."""
    covered: set[str] = set()
    for matcher in _guard_matchers(settings):
        covered.update(part.strip() for part in matcher.split("|"))
    return (set(guard.SHELL_TOOLS) | set(guard.WRITE_TOOLS)) - covered


def test_guard_matcher_covers_shell_and_write_tools() -> None:
    settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
    assert _guard_matchers(settings), "guard.py не подключён к PreToolUse"
    assert _uncovered_tools(settings) == set()


# H-110: бюджет контекста координатора. Хук, не подключённый к событию, молчит —
# ровно так «работающая» проверка перестаёт работать (F-002).
budget_hook = _load("context_budget_hook")


def test_powershell_form_of_push_denied() -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash("if ($?) { git push origin main }")
    assert raised.value.code == 2


@pytest.mark.parametrize(
    "command",
    ["git merge h/012-norm-without-rule", "git merge --no-ff h/013-no-tree-wide-format"],
)
def test_merge_and_global_options_denied(command: str) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2


@pytest.mark.parametrize(
    "command",
    ["git merge --abort", "git -C ../wt merge --abort"],
)
def test_reads_and_abort_pass(command: str) -> None:
    # Правило про `merge`, не про `merge-base`; `--abort` — откат, не слияние.
    guard.check_bash(command)


PRD_TEST_STEP_3 = (
    "git merge-base --is-ancestor main HEAD",
    "git merge --no-ff main",
    "git diff --name-only --diff-filter=U",
    "git merge --abort",
)
"""Команды шага 3 «Влив main» скилла `/prd-test` — в дереве ветки `p/PRD-NNN`.
Находка F-253 (H-164): предохранитель отказывал любому `git merge`, и PRD с
ушедшим вперёд `main` вставал в QA до человека. H-178: `git merge main` в дереве,
где выписана не `main`, проходит; слияние в `main` — по-прежнему только скриптом."""


def _git_head(tree: Path, branch: str | None) -> None:
    (tree / ".git").mkdir(parents=True, exist_ok=True)
    head = f"ref: refs/heads/{branch}\n" if branch else "3f9c2ab7d41e0c88b5a6e2f1d09a7c3b4e5f6a71\n"
    (tree / ".git" / "HEAD").write_text(head, encoding="utf-8")


def _merge_denied(command: str, cwd: Path) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command, cwd=cwd)
    assert raised.value.code == 2, command


def test_merge_of_main_into_prd_branch_passes_and_merge_in_main_tree_is_refused(
    tmp_path: Path,
) -> None:
    qa_tree, main_tree, detached = tmp_path / "qa", tmp_path / "main", tmp_path / "detached"
    _git_head(qa_tree, "p/PRD-022")
    _git_head(main_tree, "main")
    _git_head(detached, None)
    for command in PRD_TEST_STEP_3:
        guard.check_bash(command, cwd=qa_tree)
    # Из дерева main — в дерево ветки через -C: решает дерево, куда вливают.
    guard.check_bash("git -C ../qa merge main", cwd=main_tree)
    # В main вливать нельзя ничего, и `main` в main — тоже (F-032, H-136).
    for command in ("git merge --no-ff main", "git merge p/PRD-022", "git -C ../main merge main"):
        _merge_denied(command, main_tree if not command.startswith("git -C") else qa_tree)
    # В ветку вливается только main: другая ветка, отсоединённая голова, не репозиторий.
    _merge_denied("git merge p/PRD-023", qa_tree)
    _merge_denied("git merge main", detached)
    _merge_denied("git merge main", tmp_path / "nowhere")
    # Незнакомая опция (`--squash`, `-s ours`) — отказ: форма слияния не та, что в скилле.
    _merge_denied("git merge --squash main", qa_tree)


# --- запреты git по позиции команды (F-190, H-084) -----------------------------

EPISODE_FINDING_HEREDOC = (
    "cat >> docs/FINDINGS.md <<'EOF'\n"
    "**Симптом:** скрипт нёс строку `git merge t/1` аргументом `printf` — отказ.\n"
    "git push origin main\n"
    "git checkout -- .\n"
    "EOF"
)
"""Третий эпизод F-190: текст находки дописывается в файл, слова — данные."""


@pytest.mark.parametrize(
    "command",
    [
        # F-190 (1): `.claude/…` после `checkout --` — список своих файлов.
        "git checkout -- .claude/agents/harness.md docs/x.md",
        "git checkout -- .github/workflows/verify.yml",
    ],
)
def test_git_words_outside_command_position_pass(command: str) -> None:
    guard.check_bash(command)


@pytest.mark.parametrize(
    "command",
    [
        # Откат целиком — путь ровно `.`, `./`, `*` или `:/`.
        "git checkout -- .",
        "git checkout -- ./",
    ],
)
def test_git_in_command_position_is_denied(command: str) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2


@pytest.mark.parametrize(
    ("command", "word"),
    [('bash -c "git push"', "push"), ("git checkout -- .", "откат целиком")],
)
def test_denial_reason_is_the_rule_text(
    command: str, word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # Состав и тексты запретов не меняются (H-084): разбор только точнее узнаёт.
    with pytest.raises(SystemExit):
        guard.check_bash(command)
    assert word in capsys.readouterr().err


@pytest.mark.parametrize(
    "command",
    [
        # Незакрытая кавычка — разбора нет, правило по сырому тексту (F-190:
        # лучше ложный отказ, чем пропуск `push`).
        'git push "origin',
        "echo 'git merge t/1",
    ],
)
def test_unparsable_command_falls_back_to_raw_rule(command: str) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2


def test_finish_guard_passes_on_clean_repository() -> None:
    result = run_hook("finish_guard", {})
    assert result.returncode == 0, result.stdout + result.stderr


# --- H-024: запись в product/ из оболочки -------------------------------------
#
# Сессия T-007 перенесла строку в `product/roadmap.md` командой
# `python - <<'EOF' … Path("product/roadmap.md").write_text(…) EOF` — хук спросил
# бы подтверждение у Write/Edit, а Bash прошёл молча: правило на зону было
# привязано к инструменту, а не к действию (тот же класс, что F-029 и F-032).
# Полного разбора оболочки нет: признак записи рядом с путём — вопрос, чтение —
# нет; ложный вопрос дешевле молчаливого пропуска.


def _asked(command: str, capsys: pytest.CaptureFixture[str]) -> str:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 0
    decision = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert decision["permissionDecision"] == "ask"
    return str(decision["permissionDecisionReason"])


@pytest.mark.parametrize(
    "command",
    [
        # heredoc: путь и запись в теле, которое `_strip_heredocs` прячет от разбора.
        "python - <<'EOF'\nfrom pathlib import Path\n"
        'Path("product/vision.md").write_text(s, encoding="utf-8")\nEOF',
        "python - <<EOF\nwith open('product/vision.md', 'w') as f:\n    f.write(x)\nEOF",
    ],
)
def test_shell_write_into_product_zone_asks(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    reason = _asked(command, capsys)
    assert "владельца продукта" in reason
    assert "product/" in reason


@pytest.mark.parametrize(
    "command",
    [
        # Чтение — не вопрос.
        "cat product/roadmap.md",
        "grep -n T-007 product/roadmap.md",
    ],
)
def test_shell_reads_and_outside_product_zone_pass(command: str) -> None:
    guard.check_bash(command)


# --- H-035: возврат файла зоны к индексу/HEAD — не правка ---------------------
#
# Эпизод волны 0 M-UI (F-083): `git checkout -- STATUS.md product/ergonomics.md
# product/norms.yaml schemas/… src/…` получил `ask` за `product/norms.yaml` —
# `checkout` входил в перечень пишущих подкоманд, а файл не входил в перечень
# генерируемых. В автономной сессии (`claude -p`, H-033) вопрос равен отказу.
# Возврат к тому, что владелец уже закоммитил, его решения не требует; правка
# зоны через git (`checkout <ветка> -- …`, `restore --source=…`, `mv`, `rm`) —
# по-прежнему вопрос.

EPISODE_RESTORE = (
    "git checkout -- STATUS.md product/ergonomics.md product/norms.yaml "
    "schemas/agent_tools.schema.json schemas/scene.schema.json "
    "src/interior/domain/item_support.json schemas/plan_answers.schema.json "
    "schemas/plan_question.schema.json"
)


@pytest.mark.parametrize(
    "command",
    ["git checkout -- product/norms.yaml", "git restore product/roadmap.md"],
)
def test_git_restore_to_index_passes(command: str) -> None:
    assert guard.shell_product_write(command) is None
    guard.check_bash(command)


@pytest.mark.parametrize(
    "command",
    ["git checkout main -- product/vision.md", "git checkout HEAD -- product/vision.md"],
)
def test_git_edit_of_product_zone_still_asks(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert "владельца продукта" in _asked(command, capsys)


# --- H-040: путь в теле кода — цель только в инструкции с записью ---------------
#
# Эпизод 31 октября 2026 (координатор волны 1 M-UI): heredoc писал `write_text`
# только в `docs/adr/…`, `docs/ui/backlog.md`, `docs/FINDINGS.md`, а фраза
# «со строкой в `product/roadmap.md`» стояла внутри тройной строки дополнения к
# ADR — хук ответил `ask` (в сессии `claude -p` это отказ команды). Правило
# H-024 искало путь и признак записи по телу целиком, без связи между ними.
# Теперь путь — цель, когда стоит в одной инструкции с признаком записи либо
# присвоен имени, у которого далее вызвана запись; литерал, лишь упоминающий
# путь среди текста, — не путь. Исходный случай H-024 обязан остаться `ask`.

EPISODE_HEREDOC = (
    "python - <<'EOF'\n"
    "from pathlib import Path\n"
    "\n"
    'ADDITION = """\n'
    "\n"
    "## Дополнение 31 октября 2026\n"
    "\n"
    "Переходы сверх диаграммы §3 — со строкой в `product/roadmap.md` и\n"
    "карточкой T-102 в бэклоге.\n"
    '"""\n'
    'for name in ("docs/adr/0032-plan-question.md", "docs/ui/backlog.md"):\n'
    "    path = Path(name)\n"
    '    path.write_text(path.read_text(encoding="utf-8") + ADDITION, encoding="utf-8")\n'
    "EOF"
)


@pytest.mark.parametrize(
    "command",
    [
        EPISODE_HEREDOC,
        # Литерал с текстом, где путь упомянут среди слов, — не путь, даже в
        # одной инструкции с записью.
        "python - <<'EOF'\nPath('docs/x.md').write_text('см. строку в product/roadmap.md')\nEOF",
    ],
)
def test_path_mentioned_in_text_near_write_outside_zone_passes(command: str) -> None:
    assert guard.shell_product_write(command) is None
    guard.check_bash(command)


@pytest.mark.parametrize(
    ("command", "statement"),
    [
        # Исходный случай H-024 — одна инструкция.
        (
            "python - <<'EOF'\nfrom pathlib import Path\n"
            'Path("product/vision.md").write_text(s, encoding="utf-8")\nEOF',
            'Path("product/vision.md").write_text(',
        ),
        # Двухшаговый: путь присвоен имени, запись у имени.
        (
            "python - <<'EOF'\np = Path('product/vision.md')\ns = p.read_text()\n"
            "s = s.replace('M3', 'M2')\np.write_text(s)\nEOF",
            "p.write_text(s)",
        ),
    ],
)
def test_path_in_writing_statement_still_asks(
    command: str, statement: str, capsys: pytest.CaptureFixture[str]
) -> None:
    found = guard.shell_product_write(command)
    assert found is not None
    assert found.path.startswith("product/") or "/product/" in found.path
    assert statement in found.statement
    reason = _asked(command, capsys)
    assert "владельца продукта" in reason
    assert statement in reason


# --- H-067: `verify` в фоне и без внешнего `timeout` ---------------------------
#
# Ожидание в очереди pytest машины (H-050) засчитывалось во всё, что оборачивает
# `verify` снаружи: `timeout N` агента и предел инструмента переднего плана
# (10 мин). Внешний предел снимал `verify` посреди очереди, агент перезапускал
# его и вставал в конец. Внутренние пределы `tasks.py` уже стоят: 30 мин на
# прогон, 60 мин на очередь.

VERIFY_UNDER_TIMEOUT = [
    ("Bash", "timeout 900 python tasks.py verify"),
    ("Bash", "timeout -k 10 15m python tasks.py verify --full"),
]


@pytest.mark.parametrize(("tool", "command"), VERIFY_UNDER_TIMEOUT)
def test_verify_under_external_timeout_is_denied_even_in_background(
    tool: str, command: str
) -> None:
    payload = {
        "tool_name": tool,
        "tool_input": {"command": command, "run_in_background": True},
    }
    result = run_hook("guard", payload)
    assert result.returncode == 2, result.stderr
    assert "H-050" in result.stderr and "timeout" in result.stderr, result.stderr
    assert "60 мин" in result.stderr, "причина называет внутренние пределы"


@pytest.mark.parametrize(
    "command",
    ["python tasks.py verify", "python tasks.py verify --full"],
)
def test_foreground_verify_is_denied_with_a_background_hint(command: str) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_foreground_verify(command, background=False)
    assert raised.value.code == 2
    guard.check_foreground_verify(command, background=True)


# --- H-083, H-136: дорожная карта — агенту, слияние — агенту после verify --full --
#
# Решение владельца 2 декабря 2026 (H-083): дорожную карту агент ведёт сам. До
# него каждая правка `product/roadmap.md` останавливалась вопросом (в автономной
# волне — отказом). Остальной `product/` спрашивает как прежде.
#
# Слияние — только скриптом `merge-branch.ps1 -Branch <ветка> -NoPush`. До H-136
# запуск выносился на вопрос (ответ человека — согласие владельца), и каждое
# слияние ждало человека у консоли, а сданные волны лежали несли́тыми сутками.
# Решение владельца 6.12.2026 (Q-492, «вариант 3»): запуск с `-Branch` и
# `-NoPush` проходит без вопроса, агент и волны сливают сами после зелёного
# `verify --full`. Без `-NoPush` (отправку делает человек) и без `-Branch` —
# отказ, голый `git merge` — отказ, как прежде.


@pytest.mark.parametrize(
    "path",
    ["product/roadmap.md", "./product/roadmap.md"],
)
def test_roadmap_write_does_not_ask(path: str, capsys: pytest.CaptureFixture[str]) -> None:
    guard.check_write(path)
    assert not capsys.readouterr().out


MERGE_SCRIPT = ".claude\\outbox\\merge-branch.ps1"
MERGE_CALL = (
    f"powershell -ExecutionPolicy Bypass -File {MERGE_SCRIPT} -Branch t/1 -VerifiedTip abc -NoPush"
)

MERGE_SCRIPT_FORMS = [MERGE_CALL, f"pwsh -File {MERGE_SCRIPT} -Branch t/1 -VerifiedTip abc -NoPush"]


@pytest.mark.parametrize("command", MERGE_SCRIPT_FORMS)
def test_merge_script_with_branch_and_no_push_passes_without_question(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # H-136 (Q-492): ни вопроса, ни отказа — агент сливает сам после verify --full.
    assert guard.merge_script_calls(command), "запуск узнан — проходит не по недосмотру"
    guard.check_bash(command)
    captured = capsys.readouterr()
    assert not captured.out.strip(), "вопроса нет"
    assert not captured.err.strip(), "отказа нет"


@pytest.mark.parametrize(
    "command",
    [
        f"powershell -File {MERGE_SCRIPT} -NoPush",
        f"powershell -File {MERGE_SCRIPT} -VerifiedTip abc -NoPush",
    ],
)
def test_merge_script_without_branch_is_denied(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # Без -Branch скрипт сам выбирает вершину цепочки t/*, а слияние называет
    # проверенную ветку — решение владельца 3.12.2026: отказ остаётся и после H-136.
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2
    reason = capsys.readouterr().err
    assert "без -Branch" in reason
    assert "Добавьте -Branch <ветка>" in reason


@pytest.mark.parametrize(
    "command",
    [
        form.replace(" -NoPush:$true", "").replace(" -NoPush", "").replace(" -nopush", "")
        for form in MERGE_SCRIPT_FORMS
    ]
    + [
        f"powershell -File {MERGE_SCRIPT} -Branch t/1 -NoPush:$false",
        # Сокращение параметра не узнаётся — отказ, а не догадка.
        f"powershell -File {MERGE_SCRIPT} -Branch t/1 -NoP",
    ],
)
def test_merge_script_without_no_push_is_denied(
    command: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2
    reason = capsys.readouterr().err
    assert "-NoPush" in reason
    assert "отправку делает человек" in reason


@pytest.mark.parametrize(
    "command",
    [
        # Голый merge, отправка, запуск без -NoPush в той же команде — отказ,
        # законный запуск скрипта рядом его не отменяет (H-136).
        f"git merge t/1; {MERGE_CALL}",
        f"{MERGE_CALL} && git merge t/2",
    ],
)
def test_deny_wins_in_the_same_command_as_merge_script(command: str) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2


MERGE_ALLOW_RULES = {
    "Bash(powershell -ExecutionPolicy Bypass -File .claude\\outbox\\merge-branch.ps1 *)",
    "Bash(powershell -ExecutionPolicy Bypass -File .claude/outbox/merge-branch.ps1 *)",
    "PowerShell(powershell -ExecutionPolicy Bypass -File .claude\\outbox\\merge-branch.ps1 *)",
    "PowerShell(powershell -ExecutionPolicy Bypass -File .claude/outbox/merge-branch.ps1 *)",
}
"""Правила `allow` на запуск скрипта слияния (H-136): без них режим `auto` и
`claude -p` цикла волн останавливались бы на запросе разрешения, хотя
предохранитель вопроса больше не задаёт. В Git Bash обратная косая без кавычек
съедается оболочкой, поэтому у `Bash` есть и форма с прямой косой."""


# --- H-106: убийство процессов по имени ---------------------------------------
#
# В одном рабочем дереве живут параллельные сессии (доска на 3 декабря 2026 —
# пять живых), и `Stop-Process -Name python` из одной гасит хуки, `verify` и
# исполнителей соседних. У delamain по той же причине свой `kill_guard.py`:
# 14 октября `pkill` с образцом убил четыре фоновых агента. Своё убивается по
# номеру, и номер берётся из вывода своей же команды.


@pytest.mark.parametrize(
    "command",
    [
        # PowerShell: имя параметром, в том числе сокращением и через `:`.
        "Stop-Process -Name python",
        "Stop-Process -ProcessName python -Force",
    ],
)
def test_kill_by_name_is_denied(command: str) -> None:
    with pytest.raises(SystemExit) as raised:
        guard.check_bash(command)
    assert raised.value.code == 2


@pytest.mark.parametrize(
    "command",
    [
        # Свой процесс по номеру — путь, который правило оставляет открытым.
        "Stop-Process -Id 1234",
        "Stop-Process -Id:1234 -Force",
    ],
)
def test_kill_by_pid_and_mentions_pass(command: str) -> None:
    assert guard.kill_violations(command) == []
    guard.check_bash(command)


def test_kill_denial_names_the_reason_and_the_replacement(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        guard.check_bash("pkill -f pytest")
    reason = capsys.readouterr().err
    assert "параллельные сессии" in reason, "причина названа"
    assert "-Id" in reason and "/PID" in reason, "замена названа"
    assert "H-106" in reason
