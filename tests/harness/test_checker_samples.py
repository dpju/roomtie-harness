"""Мутационная самопроверка контроля фиктивных реализаций.

Появилась из-за находки F-001/F-002: проверка Н1 не видела тело из одного
`...` — то есть правило существовало, отчитывалось «нарушений нет» и было
бесполезным. Заметил это случайно написанный тест.

Здесь это закрыто системно: в `bad_samples/` лежат образцы заведомо плохого
кода, каждый помечен правилом, которое обязано сработать. Тест требует, чтобы
**у каждого правила из реестра `RULES` был образец** — добавить проверку и
забыть про образец нельзя.

Соседний тест `test_real_source_is_clean` в test_harness.py следит за обратной
стороной: правила не должны срабатывать на настоящем коде.
"""

from __future__ import annotations

import ast
from pathlib import Path

from tools_import import tool

ROOT = Path(__file__).resolve().parents[2]
SAMPLES = Path(__file__).parent / "bad_samples"


checker = tool("tools/check_no_fakes.py")


def _header(source: str, key: str) -> str:
    for line in source.splitlines():
        if line.startswith(f"# {key}:"):
            return line.split(":", 1)[1].strip()
        if not line.startswith("#"):
            break
    raise AssertionError(f"в образце нет заголовка '# {key}:'")


def _rules_fired(source: str, layer: str) -> set[str]:
    """Прогнать все проверки по образцу и собрать сработавшие правила."""
    fake_path = ROOT / "src" / "interior" / layer / "sample.py"
    tree = ast.parse(source)
    findings = [
        *checker.check_imports(fake_path, tree, layer=layer),
        *checker.check_bodies(fake_path, tree),
        *checker.check_handlers(fake_path, tree),
        *checker.check_mutations(fake_path, tree, layer=layer),
        *checker.check_nondeterminism(fake_path, tree, layer=layer),
        *checker.check_markers(fake_path, source),
    ]
    return {finding.rule for finding in findings}


SAMPLE_FILES = sorted(SAMPLES.glob("*.pysrc"))


def test_samples_exist() -> None:
    assert SAMPLE_FILES, "образцы плохого кода обязательны: без них проверки не проверены"


def test_sample_is_caught() -> None:
    for sample in SAMPLE_FILES:
        source = sample.read_text(encoding="utf-8")
        expected = _header(source, "rule")
        layer = _header(source, "layer")
        fired = _rules_fired(source, layer)
        assert expected in fired, (
            f"образец {sample.name} должен нарушать {expected}, "
            f"но проверки нашли только {sorted(fired) or 'ничего'}"
        )


def test_every_rule_has_a_sample() -> None:
    """Каждое правило реестра проверено хотя бы одним образцом."""
    covered = {_header(path.read_text(encoding="utf-8"), "rule") for path in SAMPLE_FILES}
    missing = sorted(set(checker.RULES) - covered)
    assert missing == [], (
        f"правила без образца плохого кода: {missing}. "
        f"Непроверенное правило — это правило, которое однажды замолчит"
    )


def test_no_sample_for_unknown_rule() -> None:
    """Образец не может ссылаться на правило, которого нет в реестре."""
    declared = {_header(path.read_text(encoding="utf-8"), "rule") for path in SAMPLE_FILES}
    unknown = sorted(declared - set(checker.RULES))
    assert unknown == [], f"образцы ссылаются на неизвестные правила: {unknown}"
