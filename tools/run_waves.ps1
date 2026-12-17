# Волны без присутствия — оболочка владельца (H-033).
#
# Запуск из любого каталога: корень дерева берётся от расположения скрипта.
#   powershell -ExecutionPolicy Bypass -File tools\run_waves.ps1
#   ... -Backlog docs/ui/backlog.md -MaxAttempts 2     # по умолчанию так
#   ... -From 2 -To 4                                  # окно волн
#   ... -Milestone M-UI                                # если веха не читается из бэклога
#   ... -SessionTimeoutHours 6                         # предел на сессию (H-037), по умолчанию 6 ч
#
# Оболочка только ставит окружение — PATH на .venv\Scripts (иначе ruff и pytest
# не находятся), INTERIOR_DATA_DIR (иначе шлюзы plan-01 пропускаются молча,
# F-063), UTF-8 — и передаёт управление python tools\run_waves.py. Логика цикла,
# предел попыток, флаг STOP и журнал — там; код возврата обёртки доходит сюда.
#
# Остановить цикл: создать файл var\waves\STOP — проверяется перед каждой
# сессией. Запускать из консоли владельца, не из сессии агента.

param(
    [string]$Backlog = "docs/ui/backlog.md",
    [int]$MaxAttempts = 2,
    [int]$From = 0,
    [int]$To = 0,
    [string]$Milestone = "",
    [double]$SessionTimeoutHours = 0
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
$env:PATH = "$Root\.venv\Scripts;" + $env:PATH
if (-not $env:INTERIOR_DATA_DIR) { $env:INTERIOR_DATA_DIR = "C:\Users\<user>\InteriorDesign-data" }
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"
[Console]::OutputEncoding = [Text.Encoding]::UTF8

$loopArgs = @("tools\run_waves.py", "--backlog", $Backlog, "--max-attempts", $MaxAttempts)
if ($From -gt 0) { $loopArgs += @("--from", $From) }
if ($To -gt 0) { $loopArgs += @("--to", $To) }
if ($Milestone) { $loopArgs += @("--milestone", $Milestone) }
if ($SessionTimeoutHours -gt 0) { $loopArgs += @("--session-timeout", $SessionTimeoutHours) }

& python @loopArgs
exit $LASTEXITCODE
