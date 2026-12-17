"""Локальный сервер ввода доски: «написать агенту» и ответ на вопрос реестра (H-124).

Задача H-124 (веха M-Harness2, решение владельца 3.12.2026 — Р5;
`docs/harness2/architecture.md`, «Сообщения агентам»). Эпизод 3.12.2026:
владелец не смог передать ответы на вопросы плана работающему
субагенту-планировщику — правки внесли после его завершения отдельным проходом
и пересборкой коммита. Страница доски, открытая файлом (`file://`), писать на
диск не может: ввод — только через этот сервер.

    python tools/board_server.py [--port N]

* **Адрес** — только `127.0.0.1`, не настраивается. Порт — `[board] serve_port`
  настроек H-104, флаг `--port` перекрывает. Порт занят — ошибка с номером, а не
  другой порт молча. Работает до Ctrl+C; фоном сам не уходит, хуками не
  запускается.
* **Отдаёт** ту же страницу `board.html` и тот же снимок `board-data.js` из
  каталога доски — без своей сборки: собирает их `tools/board_page.py` (хуки
  доски). В страницу при отдаче вписывается токен запуска (`<meta
  name="board-token">`); файл на диске не меняется, и режим `file://` от сервера
  не зависит. Кроме них — только файлы, на которые ссылаются `url()` файлов
  темы (`[board] theme_files`: шрифты дизайн-системы), — перечень строится при
  запуске из настроек, запросом путь не задаётся.
* **Принимает** пять форм (POST, JSON): `/api/message` — сообщение агенту
  (`session_id`, `agent_id` или пусто, `text`) функцией
  `agent_mailbox.send` (H-123); `/api/answer` — ответ на открытый вопрос
  реестра (`number`, `words`) функцией `decisions.answer_and_deliver` (H-108;
  она же кладёт ответ в ящик спросившего, H-123); `/api/decide` — ответ
  одним действием (H-141: `number`, `action`, `option`, `words`) функцией
  `decisions.decide` — вариант, свой ответ, умолчание, подтвердить или
  оспорить допущение; закрытую запись она отклоняет с причиной, не трогая
  файл; `/api/unblock` — ответ на
  текущее ожидание сессии (`session_id`, `agent_id`, `wait_id`, `text` или
  `decision` allow/deny) функцией `board_unblock.answer` (H-143): ожидания с
  таким `wait_id` нет — отказ 409, ящик не тронут. Сообщение закрытой
  `claude -p` продолжает её `--resume` фоном (H-143). `/api/proposal` — ответ
  на карточку харнесса в статусе
  «предложение» (H-144: `card`, `action` — `accept`/`reject`/`own`, `words`)
  функцией `decisions.answer_proposal` — запись реестра «решение» и статус
  карточки; карточку не в статусе «предложение» она отклоняет, не трогая
  файлов. Это единственный путь, которым сервер правит карточку.
  `/api/prd-answer` — ответ владельца в блоке PRD раздела «Harness runtime»
  (H-172: `prd`, `kind` — `question`/`blocker`, `question`, `option`, `words`)
  функцией `prd_answer`: вопрос — ячейки «Ответ» и «Дата» строки в `prd.md` и
  сообщение в ящик продакта, блокер — только ящик. Других путей записи,
  кроме беклогов PRD (ниже), нет.
* **Беклоги PRD** (H-173, раздел доски `backlog`): `/api/prd-order` —
  перестановка номера (`number` и одно из `before`, `after`, `top`) функцией
  `prd.order`, пишет только `ORDER`; `/api/prd-delete` — удаление PRD
  (`number` и `confirm` — тот же номер: подтверждение страницы) функцией
  `prd.delete` — каталог `PRD-NNN-<slug>/` и строка `ORDER`. GET `/prd/PRD-NNN`
  отдаёт `prd.md` текстом — «открыть в новой вкладке» в режиме сервера; путь
  строится из номера, не из запроса.
  Для отметки «отправлено / доставлено» на карточке агента — чтение
  `/api/mailbox` (последнее сообщение каждому адресату и время доставки) и
  `/api/ping` для плашки «сервер ввода недоступен».
* **Защита.** Токен (`X-Board-Token`) обязателен в каждом запросе `/api/`;
  `Host` — только `127.0.0.1:<порт>` или `localhost:<порт>` (подмена DNS не
  проходит); у POST `Origin` — тот же адрес (чужая страница браузера не
  пишет), тело — `application/json` не длиннее `MAX_BODY_BYTES`. Ответы —
  JSON с `nosniff`; текст — данные, страница выводит его только через
  `textContent`. Отказ POST отвечает только после дочитанного тела, тело сверх
  предела — 413 с `Connection: close` (H-139, F-230).

* **Диспетчер в процессе (H-171).** `--dispatcher` — поток диспетчера
  харнесса 3.0 (`harness_dispatcher.start_thread`) рядом с сервером: так
  запускают задание Планировщика и хук `SessionStart`. Диспетчер уже жив (его
  блокировка занята) — сервер без него; порт занят — диспетчер без сервера;
  то и другое — выход с кодом 3. Без консоли (`pythonw`, фоновый запуск хука)
  вывод — в `server.log` каталога диспетчера.

Только stdlib; путей проекта в коде нет — всё из настроек H-104.
"""

from __future__ import annotations

import argparse
import hmac
import json
import posixpath
import re
import secrets
import socket
import sys
import threading
import time
from collections.abc import Callable, Sequence
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import agent_mailbox  # noqa: E402
import board  # noqa: E402
import board_data  # noqa: E402
import board_page  # noqa: E402
import board_unblock  # noqa: E402
import decisions  # noqa: E402
import harness_config  # noqa: E402
import prd  # noqa: E402
import prd_answer  # noqa: E402
import prd_model  # noqa: E402
import quiet_children  # noqa: E402

HOST = "127.0.0.1"
"""Только петля: доступ с другой машины — вне задачи (карточка, «Вне scope»)."""

TOKEN_HEADER = "X-Board-Token"

MAX_TEXT_CHARS = agent_mailbox.CONTEXT_LIMIT
"""Предел текста сообщения и ответа — предел `additionalContext` хука доставки
(10 000 символов, `agent_mailbox.CONTEXT_LIMIT`): длиннее агент получил бы не
текст, а превью."""

MAX_BODY_BYTES = 6 * MAX_TEXT_CHARS + 4096
"""Предел тела POST в байтах: самый длинный знак в JSON браузера — экранирование
управляющего `\\u00XX` (6 байт; знак вне BMP — 4 байта UTF-8), плюс 4 КиБ на
имена полей, id сессии и агента."""

LINGER_BYTES = 16 * MAX_BODY_BYTES
LINGER_SECONDS = 2.0
"""Тело сверх предела после ответа 413 отбрасывается кусками, не больше
`LINGER_BYTES` и с паузой чтения не дольше `LINGER_SECONDS` (H-139, F-230):
закрытие сокета с непрочитанными байтами на Windows — сброс (RST), и клиент
теряет уже отправленный ответ. Пределы — чтобы чужой `Content-Length` не держал
поток сервера бесконечно."""

PAGE_PATHS = ("/", "/" + board_page.PAGE_FILE)
PRD_PREFIX = "/prd/"
"""`prd.md` по номеру: `/prd/PRD-NNN` (H-173, раздел «Беклоги PRD»)."""
DATA_PATH = "/" + board_data.DATA_FILE

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}

HEAD_RE = re.compile(r"<head>", re.IGNORECASE)
URL_RE = re.compile(r"""url\(\s*(['"]?)([^'")]+)\1\s*\)""")


class PortBusyError(Exception):
    """Порт занят: сервер не поднимается на другом молча."""


def configured_port(root: Path) -> int:
    return harness_config.load(root).board.serve_port


def theme_assets(root: Path, config: harness_config.HarnessConfig) -> dict[str, Path]:
    """Файлы, на которые ссылаются `url()` файлов темы, по адресу, под которым их
    запросит страница с сервера.

    Страница вставляет файлы темы с путями `url()` от каталога доски
    (`board_page._rebase_urls`); отданная с `/board.html`, она разрешит их от
    корня сервера. Перечень строится здесь, из настроек: запрос путь не задаёт."""
    board_dir = config.resolve(config.board.dir)
    page_url = "http://board" + PAGE_PATHS[1]
    assets: dict[str, Path] = {}
    for rel in config.board.theme_files:
        source = root / rel
        try:
            css = source.read_text(encoding="utf-8")
        except OSError:
            continue
        rebased = board_page._rebase_urls(css, source, board_dir)
        for match in URL_RE.finditer(rebased):
            target = match.group(2).strip()
            if re.match(r"^([a-z][a-z0-9+.-]*:|#|/)", target, re.IGNORECASE):
                continue
            original = (board_dir / target).resolve()
            if original.is_file():
                assets[posixpath.normpath(urlsplit(urljoin(page_url, target)).path)] = original
    return assets


def last_messages(root: Path) -> list[dict[str, Any]]:
    """Последнее сообщение каждому адресату всех ящиков и время его доставки."""
    directory = agent_mailbox.mailbox_dir(root)
    if not directory.is_dir():
        return []
    last: dict[tuple[str, str | None], dict[str, Any]] = {}
    for path in sorted(directory.glob("*.jsonl")):
        if path.name.endswith(".delivered.jsonl"):
            continue
        messages, _bad = agent_mailbox.read_messages(directory, path.stem)
        delivered = agent_mailbox.read_delivered(directory, path.stem)
        for message in messages:
            mark = delivered.get(message.id)
            last[(message.to_session, message.to_agent)] = {
                "session": message.to_session,
                "agent": message.to_agent,
                "id": message.id,
                "at": message.at,
                "from": message.sender,
                "delivered_at": mark.get("at") if isinstance(mark, dict) else None,
            }
    return list(last.values())


class RefusedError(Exception):
    """Запрос отклонён: код ответа и причина для страницы."""

    def __init__(self, code: int, text: str) -> None:
        super().__init__(text)
        self.code = code
        self.text = text


class BoardServer(ThreadingHTTPServer):
    """Сервер ввода одного дерева: токен запуска, каталог доски, замок записи."""

    # SO_REUSEADDR на Windows позволяет второму сокету занять тот же порт —
    # занятый порт должен быть ошибкой, а не тихим соседством.
    allow_reuse_address = False
    daemon_threads = True

    def __init__(
        self,
        root: Path,
        port: int,
        *,
        token: str | None = None,
        projects_dir: Path | None = None,
        today: date | None = None,
    ) -> None:
        self.root = root
        self.config = harness_config.load(root)
        self.board_dir = self.config.resolve(self.config.board.dir)
        self.token = token or secrets.token_urlsafe(24)
        self.projects_dir = projects_dir
        self.today = today
        self.assets = theme_assets(root, self.config)
        self.write_lock = threading.Lock()
        self.resume_launcher: agent_mailbox.Launcher = agent_mailbox.launch_detached
        """Запуск продолжения закрытой `claude -p` фоном (H-143); тесты подменяют."""
        self.resume_cli: agent_mailbox.CliFinder | None = None
        """Поиск CLI продолжения; `None` — `succession.find_cli` (F-233)."""
        try:
            super().__init__((HOST, port), Handler)
        except OSError as exc:
            raise PortBusyError(
                f"порт {port} на {HOST} занят или недоступен ({exc}): освободите его "
                f"или назовите другой — --port N либо [board] serve_port"
            ) from exc

    def server_bind(self) -> None:
        exclusive = getattr(socket, "SO_EXCLUSIVEADDRUSE", None)
        if exclusive is not None:
            self.socket.setsockopt(socket.SOL_SOCKET, exclusive, 1)
        super().server_bind()

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    @property
    def url(self) -> str:
        return f"http://{HOST}:{self.port}/"

    def allowed_hosts(self) -> set[str]:
        return {f"{HOST}:{self.port}", f"localhost:{self.port}"}


class Handler(BaseHTTPRequestHandler):
    server: BoardServer
    server_version = "BoardInput/1"
    _body_read = False
    """Тело POST уже прочитано из сокета: отказ после разбора не читает его снова."""
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 — сигнатура базы
        sys.stderr.write(f"{self.address_string()} {format % args}\n")

    # --- ответы ---------------------------------------------------------------------

    def _send(self, code: int, body: bytes, content_type: str, *, close: bool = False) -> None:
        self.send_response(code)
        if close:
            self.send_header("Connection", "close")
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, data: dict[str, Any], *, close: bool = False) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send(code, body, "application/json; charset=utf-8", close=close)

    def _refuse(self, refused: RefusedError, *, close: bool = False) -> None:
        self._json(refused.code, {"ok": False, "error": refused.text}, close=close)

    def _refuse_post(self, refused: RefusedError) -> None:
        """Отказ POST — только после дочитанного тела (H-139, F-230).

        Тело в пределах `MAX_BODY_BYTES` дочитывается до ответа; длиннее или без
        длины — ответ с `Connection: close`, затем остаток отбрасывается
        (`_linger`), а не читается в память."""
        length = self._content_length()
        if not self._body_read and length is not None and length <= MAX_BODY_BYTES:
            self.rfile.read(length)
            self._body_read = True
        if self._body_read:
            self._refuse(refused)
            return
        self._refuse(refused, close=True)
        self._linger(length)

    def _linger(self, length: int | None) -> None:
        left = LINGER_BYTES if length is None else min(length, LINGER_BYTES)
        try:
            self.connection.shutdown(socket.SHUT_WR)
            self.connection.settimeout(LINGER_SECONDS)
            while left > 0:
                chunk = self.rfile.read1(min(left, 65536))
                if not chunk:
                    break
                left -= len(chunk)
        except OSError:
            # Клиент уже закрыл соединение или замолчал дольше паузы: ответ ушёл,
            # отбрасывать больше нечего — соединение закрывает socketserver.
            return

    # --- проверки -------------------------------------------------------------------

    def _check_host(self) -> None:
        host = (self.headers.get("Host") or "").strip().lower()
        if host not in self.server.allowed_hosts():
            raise RefusedError(403, f"Host «{host}» не адрес этого сервера")

    def _check_token(self) -> None:
        given = self.headers.get(TOKEN_HEADER) or ""
        if not hmac.compare_digest(given.encode("utf-8"), self.server.token.encode("utf-8")):
            raise RefusedError(
                403,
                "токен не совпал: страница открыта до перезапуска сервера — перезагрузите её",
            )

    def _check_origin(self) -> None:
        origin = (self.headers.get("Origin") or "").strip().lower()
        allowed = {f"http://{host}" for host in self.server.allowed_hosts()}
        if origin not in allowed:
            raise RefusedError(403, f"Origin «{origin or 'нет'}» не адрес этого сервера")

    def _content_length(self) -> int | None:
        raw_length = (self.headers.get("Content-Length") or "").strip()
        return int(raw_length) if raw_length.isdigit() else None

    def _body(self) -> dict[str, Any]:
        kind = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if kind != "application/json":
            raise RefusedError(415, "тело — только application/json")
        length = self._content_length()
        if length is None:
            raise RefusedError(411, "нет длины тела")
        if length > MAX_BODY_BYTES:
            raise RefusedError(413, f"тело длиннее {MAX_BODY_BYTES} байт")
        raw = self.rfile.read(length)
        self._body_read = True
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise RefusedError(400, f"тело не JSON: {exc}") from exc
        if not isinstance(data, dict):
            raise RefusedError(400, "тело — не объект JSON")
        return data

    @staticmethod
    def _text(data: dict[str, Any], key: str, *, required: bool = True) -> str:
        value = data.get(key)
        if value is None and not required:
            return ""
        if not isinstance(value, str):
            raise RefusedError(400, f"поле {key} — не строка")
        if len(value) > MAX_TEXT_CHARS:
            raise RefusedError(413, f"поле {key} длиннее {MAX_TEXT_CHARS} символов")
        if required and not value.strip():
            raise RefusedError(400, f"поле {key} пусто")
        return value

    # --- GET ------------------------------------------------------------------------

    def do_GET(self) -> None:
        try:
            self._route_get()
        except RefusedError as refused:
            self._refuse(refused)

    def _route_get(self) -> None:
        self._check_host()
        path = urlsplit(self.path).path
        if path in PAGE_PATHS:
            self._page()
        elif path == DATA_PATH:
            self._file(self.server.board_dir / board_data.DATA_FILE)
        elif path in self.server.assets:
            self._file(self.server.assets[path])
        elif path.startswith(PRD_PREFIX):
            _prd_file(self, path[len(PRD_PREFIX) :])
        elif path == "/api/ping":
            self._check_token()
            self._json(200, {"ok": True})
        elif path == "/api/mailbox":
            self._check_token()
            self._json(200, {"ok": True, "last": last_messages(self.server.root)})
        else:
            raise RefusedError(
                404,
                "сервер ввода отдаёт только страницу доски, её данные и шрифты темы",
            )

    def _page(self) -> None:
        path = self.server.board_dir / board_page.PAGE_FILE
        try:
            page = path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RefusedError(
                404, f"страницы {path} нет — соберите её: python tools/board_page.py ({exc})"
            ) from exc
        meta = (
            f'<meta name="board-token" content="{self.server.token}" '
            f'data-max-text="{MAX_TEXT_CHARS}">'
        )
        page = HEAD_RE.sub(lambda match: match.group(0) + "\n" + meta, page, count=1)
        self._send(200, page.encode("utf-8"), CONTENT_TYPES[".html"])

    def _file(self, path: Path) -> None:
        try:
            body = path.read_bytes()
        except OSError as exc:
            raise RefusedError(404, f"файла {path.name} нет ({exc})") from exc
        self._send(200, body, CONTENT_TYPES.get(path.suffix.lower(), "application/octet-stream"))

    # --- POST -----------------------------------------------------------------------

    def do_POST(self) -> None:
        self._body_read = False
        try:
            self._route_post()
        except RefusedError as refused:
            self._refuse_post(refused)

    def _route_post(self) -> None:
        self._check_host()
        self._check_origin()
        self._check_token()
        path = urlsplit(self.path).path
        if path == "/api/message":
            self._message(self._body())
        elif path == "/api/answer":
            self._answer(self._body())
        elif path == "/api/decide":
            _decide(self, self._body())
        elif path == "/api/unblock":
            self._unblock(self._body())
        elif path == "/api/proposal":
            _proposal(self, self._body())
        elif path == "/api/prd-order":
            _prd_order(self, self._body())
        elif path == "/api/prd-delete":
            _prd_delete(self, self._body())
        elif path == "/api/prd-answer":
            _prd_answer(self, self._body())
        else:
            raise RefusedError(
                404,
                "формы: /api/message, /api/answer, /api/decide, /api/unblock, /api/proposal, "
                "/api/prd-order, /api/prd-delete, /api/prd-answer",
            )

    def _message(self, data: dict[str, Any]) -> None:
        session = self._text(data, "session_id")
        agent = self._text(data, "agent_id", required=False).strip() or None
        text = self._text(data, "text")
        try:
            with self.server.write_lock:
                result = agent_mailbox.send(
                    self.server.root,
                    session,
                    text,
                    agent=agent,
                    auto_resume=True,
                    projects_dir=self.server.projects_dir,
                    cli_finder=self.server.resume_cli,
                    launcher=self.server.resume_launcher,
                )
        except agent_mailbox.MailboxError as exc:
            raise RefusedError(400, f"сообщение не положено: {exc}") from exc
        # Сообщение положено при любом исходе продолжения; не состоялось оно —
        # `resumed: false` и причина в `incomplete` и строках (F-233, Н12).
        self._json(
            200,
            {
                "ok": True,
                "id": result.message.id,
                "at": result.message.at,
                "lines": result.lines,
                "resumed": result.resumed,
                "incomplete": result.incomplete,
            },
        )

    def _unblock(self, data: dict[str, Any]) -> None:
        """Ответ на текущее ожидание сессии (H-143); не то ожидание — 409."""
        session = self._text(data, "session_id").strip()
        agent = self._text(data, "agent_id", required=False).strip() or None
        wait_id = self._text(data, "wait_id").strip()
        text = self._text(data, "text", required=False)
        decision = self._text(data, "decision", required=False).strip()
        desk = board.Board(base=self.server.board_dir, root=self.server.root)
        try:
            with self.server.write_lock:
                lines = board_unblock.answer(
                    desk,
                    self.server.root,
                    self.server.board_dir,
                    session,
                    agent,
                    wait_id,
                    text=text,
                    decision=decision,
                    projects_dir=self.server.projects_dir,
                )
        except board_unblock.UnblockError as exc:
            raise RefusedError(409, f"ответ не принят: {exc}") from exc
        except agent_mailbox.MailboxError as exc:
            raise RefusedError(400, f"сообщение не положено: {exc}") from exc
        self._json(200, {"ok": True, "wait_id": wait_id, "lines": lines})

    def _answer(self, data: dict[str, Any]) -> None:
        number = self._text(data, "number").strip().upper()
        if decisions.NUMBER_RE.fullmatch(number) is None:
            raise RefusedError(400, f"номер «{number}» не вида Q-NNN")
        words = self._text(data, "words")
        warning = None
        try:
            with self.server.write_lock:
                record, lines = decisions.answer_and_deliver(
                    self.server.root,
                    number,
                    words,
                    self.server.today,
                    projects_dir=self.server.projects_dir,
                )
        except decisions.RegistryError as exc:
            raise RefusedError(400, f"ответ не записан: {exc}") from exc
        except agent_mailbox.MailboxError as exc:
            # Запись реестра уже сделана (answer_and_deliver пишет её первой):
            # ответ не потерян, в ящик спросившего не легло — так и сказать.
            record = decisions.Registry.open(self.server.root).find(number)
            lines, warning = [], f"ответ записан, но в ящик спросившего не лёг: {exc}"
        self._json(
            200,
            {
                "ok": True,
                "number": record.number,
                "status": record.status,
                "lines": lines,
                "warning": warning,
            },
        )


def _decide(handler: Handler, data: dict[str, Any]) -> None:
    """Ответ одним действием с доски (H-141): `decisions.decide` под замком записи.
    Отдельной функцией, а не методом: соседние карточки добавляют свои пути в
    тот же класс (H-143), правки не пересекаются.

    Ответ страницы — статус и «Ответ владельца» записи после записи: по ним
    страница закрывает запись сразу, не дожидаясь снимка."""
    number = handler._text(data, "number").strip().upper()
    if decisions.NUMBER_RE.fullmatch(number) is None:
        raise RefusedError(400, f"номер «{number}» не вида Q-NNN")
    action = handler._text(data, "action").strip()
    option = handler._text(data, "option", required=False).strip() or None
    words = handler._text(data, "words", required=False)
    server = handler.server
    warning = None
    try:
        with server.write_lock:
            record, lines = decisions.decide(
                server.root,
                number,
                action,
                option=option,
                words=words,
                today=server.today,
                projects_dir=server.projects_dir,
            )
    except decisions.RegistryError as exc:
        raise RefusedError(400, f"ответ не записан: {exc}") from exc
    except agent_mailbox.MailboxError as exc:
        # Запись реестра уже сделана (decide пишет её первой) — так и сказать.
        record = decisions.Registry.open(server.root).find(number)
        lines, warning = [], f"ответ записан, но в ящик спросившего не лёг: {exc}"
    answer = record.fields.get(decisions.F_ANSWER, decisions.NONE_YET)
    handler._json(
        200,
        {
            "ok": True,
            "number": record.number,
            "action": action,
            "status": record.status,
            "answer": None if answer == decisions.NONE_YET else answer,
            "lines": lines,
            "warning": warning,
        },
    )


def _proposal(handler: Handler, data: dict[str, Any]) -> None:
    """Ответ на карточку-предложение харнесса (H-144) под замком записи.

    Принимает только три действия `decisions.PROPOSAL_ACTIONS` и только для
    карточки в статусе «предложение» — проверяет `answer_proposal` до записи.
    Ответ страницы — номер записи реестра, её «Ответ владельца» и новый статус
    карточки: по ним страница закрывает предложение сразу, не дожидаясь снимка."""
    card = handler._text(data, "card").strip().upper()
    action = handler._text(data, "action").strip()
    words = handler._text(data, "words", required=False)
    server = handler.server
    try:
        with server.write_lock:
            done = decisions.answer_proposal(server.root, card, action, words, server.today)
    except decisions.RegistryError as exc:
        raise RefusedError(400, f"ответ не записан: {exc}") from exc
    answer = done.record.fields.get(decisions.F_ANSWER, decisions.NONE_YET)
    handler._json(
        200,
        {
            "ok": True,
            "card": done.card,
            "action": action,
            "card_status": done.card_status,
            "number": done.record.number,
            "status": done.record.status,
            "answer": None if answer == decisions.NONE_YET else answer,
        },
    )


# --- беклоги PRD (H-173) --------------------------------------------------------------


def _prd_number(handler: Handler, data: dict[str, Any], key: str = "number") -> str:
    number = handler._text(data, key).strip().upper()
    if prd_model.NUMBER_RE.match(number) is None:
        raise RefusedError(400, f"номер «{number}» не вида PRD-NNN")
    return number


def _prd_order(handler: Handler, data: dict[str, Any]) -> None:
    """Перестановка в `ORDER` (перетаскивание строки беклога) под замком записи.
    Ответ — новый порядок: страница ставит его сразу, не дожидаясь снимка."""
    number = _prd_number(handler, data)
    before = handler._text(data, "before", required=False).strip().upper() or None
    after = handler._text(data, "after", required=False).strip().upper() or None
    top = data.get("top") is True
    server = handler.server
    try:
        with server.write_lock:
            order = prd.order(server.root, number, before=before, after=after, top=top)
    except prd.PrdError as exc:
        raise RefusedError(400, f"порядок не записан: {exc}") from exc
    handler._json(200, {"ok": True, "number": number, "order": order})


def _prd_delete(handler: Handler, data: dict[str, Any]) -> None:
    """Удаление PRD после подтверждения страницы: `confirm` — тот же номер.
    Запрос без него — отказ до записи (страница без диалога не удаляет)."""
    number = _prd_number(handler, data)
    confirm = handler._text(data, "confirm", required=False).strip().upper()
    if confirm != number:
        raise RefusedError(400, f"удаление {number} не подтверждено: confirm — тот же номер")
    server = handler.server
    try:
        with server.write_lock:
            order = prd.delete(server.root, number)
    except prd.PrdError as exc:
        raise RefusedError(400, f"PRD не удалён: {exc}") from exc
    handler._json(200, {"ok": True, "number": number, "order": order})


def _prd_file(handler: Handler, number: str) -> None:
    """`prd.md` номера текстом; путь — из каталога PRD по номеру, не из запроса."""
    if prd_model.NUMBER_RE.match(number) is None:
        raise RefusedError(404, f"«{number}» не номер PRD-NNN")
    try:
        base, _shown = prd.prd_dir(handler.server.root)
    except prd.PrdError as exc:
        raise RefusedError(404, str(exc)) from exc
    found = next(
        (
            entry
            for entry in sorted(base.glob(f"{number}-*"))
            if entry.is_dir() and prd_model.DIR_RE.match(entry.name)
        ),
        None,
    )
    if found is None:
        raise RefusedError(404, f"{number}: каталога PRD нет")
    path = found / prd_model.PRD_FILE
    try:
        body = path.read_bytes()
    except OSError as exc:
        raise RefusedError(404, f"{number}: нет {prd_model.PRD_FILE} ({exc})") from exc
    handler._send(200, body, "text/plain; charset=utf-8")


def _prd_answer(handler: Handler, data: dict[str, Any]) -> None:
    """Ответ владельца в блоке PRD раздела «Harness runtime» (H-172).

    `kind` — `question` (`question` — текст вопроса из снимка, `option` —
    вариант, `words` — своё слово) или `blocker` (`question` — текст блокера,
    `words`). Пишет `prd_answer`: вопрос — в `prd.md` и в ящик продакта,
    блокер — только в ящик. Отказ — 409, файл не тронут."""
    number = handler._text(data, "prd").strip().upper()
    kind = handler._text(data, "kind").strip()
    question = handler._text(data, "question")
    option = handler._text(data, "option", required=False).strip() or None
    words = handler._text(data, "words", required=False)
    server = handler.server
    try:
        with server.write_lock:
            if kind == "question":
                answer, lines = prd_answer.answer_question(
                    server.root,
                    number,
                    question,
                    option=option,
                    words=words,
                    today=server.today or date.today(),
                )
            elif kind == "blocker":
                answer = " ".join(words.split())
                lines = prd_answer.answer_blocker(server.root, number, question, words)
            else:
                raise RefusedError(400, f"kind «{kind}» — только question или blocker")
    except prd_answer.AnswerError as exc:
        raise RefusedError(409, f"ответ не записан: {exc}") from exc
    except agent_mailbox.MailboxError as exc:
        written = "ответ записан в prd.md, но" if kind == "question" else "ответ"
        raise RefusedError(400, f"{written} в ящик продакта не лёг: {exc}") from exc
    handler._json(200, {"ok": True, "prd": number, "kind": kind, "answer": answer, "lines": lines})


# --- снимок без хуков (H-187) ---------------------------------------------------------


class SnapshotKeeper:
    """Снимок `board-data.js` не старше периода `[board] refresh_seconds`, пока есть
    живая аренда диспетчера (H-187, F-271).

    Снимок собирают хуки интерактивных сессий (`tools/hooks/board_refresh.py`);
    роли 3.0 в worktree хуков доски не дают, и при молчащей интерактивной сессии
    снимок стоял — владелец видел «метка 15 мин назад» при живом диспетчере.
    Хранитель раз в полпериода проверяет возраст снимка и пересобирает тот, что к
    следующей проверке стал бы старше периода; свежий снимок хука не трогает.
    Провал сборки — след в снимке (`board_page.refresh`) и строка в вывод, поток
    живёт дальше (Н3). Часы, сон и сборку подменяют тесты."""

    def __init__(
        self,
        root: Path,
        config: harness_config.HarnessConfig,
        *,
        busy: Callable[[], bool],
        refresh: Callable[[float], None] | None = None,
        clock: Callable[[], float] = time.time,
        out: Callable[[str], None] = print,
    ) -> None:
        self.root = root
        self.config = config
        self.period = float(config.board.refresh_seconds)
        self.interval = self.period / 2
        self.busy = busy
        self.refresh = refresh or (lambda now: board_page.refresh(root, config, now=now))
        self.clock = clock
        self.out = out

    def age(self, now: float) -> float | None:
        """Возраст снимка по его `generated`; снимка нет или он без момента — `None`."""
        snapshot = board_data.read(board_data.data_path(self.root, self.config))
        generated = snapshot.get("generated") if snapshot else None
        if not isinstance(generated, (int, float)) or isinstance(generated, bool):
            return None
        return now - generated / 1000

    def tick(self) -> bool:
        """Пересобрать, если есть живая аренда и снимок к следующей проверке устареет."""
        if not self.busy():
            return False
        now = self.clock()
        age = self.age(now)
        if age is not None and 0 <= age + self.interval < self.period:
            return False
        try:
            self.refresh(now)
        except Exception as exc:  # noqa: BLE001 — след в снимке оставил board_page.refresh
            self.out(f"снимок доски не собран — {type(exc).__name__}: {exc}")
        return True

    def run(self, stop: threading.Event, sleep: Callable[[float], None] = time.sleep) -> None:
        while not stop.is_set():
            self.tick()
            sleep(self.interval)

    def start(self) -> threading.Thread:
        thread = threading.Thread(
            target=self.run, args=(threading.Event(),), name="board-snapshot", daemon=True
        )
        thread.start()
        return thread


def snapshot_keeper(
    root: Path, config: harness_config.HarnessConfig, *, out: Callable[[str], None] = print
) -> SnapshotKeeper | None:
    """Хранитель снимка по арендам диспетчера; проект без харнесса 3.0 — `None`."""
    import harness_dispatcher

    try:
        paths = harness_dispatcher.Paths.of(root, config.harness3_settings())
    except harness_config.ConfigError:
        return None
    return SnapshotKeeper(
        root, config, busy=lambda: harness_dispatcher.any_live_lease(paths.leases), out=out
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Локальный сервер ввода доски (H-124): только 127.0.0.1, до Ctrl+C."
    )
    parser.add_argument("--port", type=int, help="порт; по умолчанию [board] serve_port")
    parser.add_argument(
        "--dispatcher", action="store_true", help="диспетчер харнесса 3.0 в процессе (H-171)"
    )
    return parser


EXIT_NOTHING = 3
"""`--dispatcher`: и диспетчер, и порт уже заняты — делать процессу нечего."""


def _with_dispatcher(root: Path, port: int) -> int:
    """Сервер и поток диспетчера (H-171); занятое одно не мешает другому."""
    import harness_dispatcher

    if sys.stdout is None:  # pythonw задания Планировщика: вывода нет — в файл
        log = harness_dispatcher.server_log(root)
        log.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = log.open("a", encoding="utf-8", newline="\n", buffering=1)

    def say(line: str) -> None:
        print(line, flush=True)

    thread = harness_dispatcher.start_thread(root, out=say)
    if thread is None:
        say("диспетчер уже запущен другим процессом — сервер без него")
    keeper = snapshot_keeper(root, harness_config.load(root), out=say)
    if keeper is not None:
        keeper.start()
    try:
        server = BoardServer(root, port)
    except PortBusyError as exc:
        if thread is None:
            say(f"board_server: {exc}; диспетчер жив — делать нечего")
            return EXIT_NOTHING
        say(f"board_server: {exc}; доска — у другого процесса, диспетчер работает без сервера")
        thread.join()
        return 0
    say(f"Доска с вводом: {server.url}  (Ctrl+C — остановить)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main(argv: Sequence[str] | None = None, *, root: Path = ROOT) -> int:
    # Задание Планировщика — `pythonw` без консоли: без правки каждый `git`
    # диспетчера открывал своё окно, мигавшее раз в несколько секунд (F-266).
    quiet_children.install()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        port = args.port if args.port is not None else configured_port(root)
        if args.dispatcher:
            return _with_dispatcher(root, port)
        server = BoardServer(root, port)
    except (PortBusyError, harness_config.ConfigError) as exc:
        print(f"board_server: {exc}", file=sys.stderr)
        return 2
    page = server.board_dir / board_page.PAGE_FILE
    print(f"Доска с вводом: {server.url}  (Ctrl+C — остановить)", flush=True)
    keeper = snapshot_keeper(root, server.config)
    if keeper is not None:
        keeper.start()
    if not page.is_file():
        print(f"страницы {page} ещё нет — соберите её: python tools/board_page.py", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
