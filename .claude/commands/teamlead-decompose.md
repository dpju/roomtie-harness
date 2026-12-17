---
description: Тимлид, декомпозиция (2.2) — карточки PRD, шаги, программисты в worktree, сборка p/PRD-NNN
---

PRD: $ARGUMENTS (иначе `HARNESS_PRD`). Роль — `HARNESS_ROLE=teamlead`.
Инструкция роли — `.claude/agents/teamlead.md`; бриф программиста — из `/wave`
шаг 3 (worktree, бриф, бюджет), без таблицы «Волны», интеграционной ветки вехи и
координатора.

1. **Пересечения и контракт.** `python tools/prd_branches.py overlaps PRD-NNN`
   — общие файлы в журналы обоих PRD; `python tools/prd_branches.py lock
   PRD-NNN` — код 3: ждать, запись журнала, конец сессии.
2. **Карточки.** По строке раздела «Карточки» `design.md` — карточка
   `tasks/T-NNN-*.md` (продукт, `tasks/TEMPLATE.md`) или `tasks/H-NNN-*.md`
   (харнесс, `tasks/H-TEMPLATE.md`) с полем `**PRD:** PRD-NNN`, «Зависит от» и
   файлами из таблицы. Критерий приёмки карточки — тесты, которые назовёт
   проверка карточки (`python tasks.py check-card`).
3. **Шаги.** `python tools/prd_branches.py plan PRD-NNN`: в шаге — карточки без
   общих файлов и взаимных зависимостей, идут параллельно.
4. **Программисты шага.** На карточку — worktree от вершины ветки PRD:
   `git worktree add ../<дерево>-wt-<карточка> -b <t|h>/NNN-slug p/PRD-NNN`
   (до первого влива ветки PRD нет — её создаёт `prd_branches.py merge`;
   карточки первого шага — от `main`). Субагент: исполнитель по `/task` для `T`, агент
   `harness` для `H`. Отличия брифа от `/wave`:
   * готовность — проверка карточки `python tasks.py check-card <карточка>`, не
     `verify` (Р13); строка её итога — в отчёт;
   * номера `F` — из брифа, `reserve` субагенту запрещён;
   * в `main` не сливать, ветку PRD не трогать.
5. **Приём и влив.** Каждая сданная карточка — `/teamlead-review`; принятые
   шага — `python tools/prd_branches.py merge PRD-NNN <карточки>`. Конфликт —
   код 1 и файл: правка в ветке карточки (её программистом) и повторный влив;
   влитое до отказа остаётся.
6. **Короткий verify шага** — один, в worktree `p/PRD-NNN`: `python tasks.py
   verify` (в фоне, без `timeout N`). Зелёный — следующий шаг (пункт 4).
7. **Конец.** `python tools/prd_branches.py status PRD-NNN` — код 0; тесты DoD;
   короткий `verify`; запись журнала с итоговой строкой и вершиной
   `p/PRD-NNN`; `python tools/prd.py move PRD-NNN QA`.
