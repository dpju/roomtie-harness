/* Раздел «Беклоги PRD» (H-173): беклог продукта и беклог харнесса строками
   «номер — название — статус — дата» в порядке prd/ORDER. Фильтр статуса —
   кнопки над беклогами (ctx.filter, переживает перечитывание); поиск — ядра
   (data-item на строке). Раскрытие строки — карточки T-/H- этого PRD.

   Ввод — только с сервером (ctx.canInput): перетаскивание строки внутри
   беклога — /api/prd-order (before/after соседа, на которого отпустили);
   при фильтре статуса или поиске перетаскивания нет — место среди скрытых
   строк не видно, и «перед соседом» ставило бы строку не туда, куда смотрит
   человек;
   «Удалить» — диалог подтверждения, затем /api/prd-delete с confirm — тем же
   номером. Ответ сервера (новый порядок) ставится сразу и держится, пока
   снимок, собранный позже записи, его не догонит. Без сервера — строка с
   командами prd.py. Текст из данных — только через ctx.el (textContent). */
(function () {
  var SECTION = 'backlog';
  var STATUS_TONE = {
    'IDEA': '',
    'R4D': 'accent',
    'IN PROGRESS': 'progress',
    'QA': 'progress',
    'READY': 'ok',
    'DEPLOY': 'ok',
    'PROD': 'ok',
    'REJECTED': 'error'
  };
  // Наложение ответа сервера на снимок: новый порядок и удалённые номера —
  // с моментом ответа; снимок с generated позже момента их уже содержит.
  var override = null;
  var deleted = {};
  var notice = null;
  var dragging = null;
  var busy = false;
  var dialog = null;

  function generated() {
    return (window.__BOARD__ && window.__BOARD__.generated) || 0;
  }

  function settle() {
    var g = generated();
    if (override && g > override.at) override = null;
    Object.keys(deleted).forEach(function (number) { if (g > deleted[number]) delete deleted[number]; });
  }

  function ordered(rows) {
    var live = rows.filter(function (row) { return !(row.number in deleted); });
    if (!override) return live;
    var place = {};
    override.order.forEach(function (number, i) { place[number] = i; });
    return live.map(function (row, i) { return [row, i]; }).sort(function (a, b) {
      var pa = a[0].number in place ? place[a[0].number] : override.order.length + a[1];
      var pb = b[0].number in place ? place[b[0].number] : override.order.length + b[1];
      return pa - pb;
    }).map(function (pair) { return pair[0]; });
  }

  function say(ctx, tone, text) {
    notice = {tone: tone, text: text};
    ctx.refresh();
  }

  function applyResult(ctx, result, okText) {
    if (!result.ok) {
      say(ctx, 'error', result.error || 'сервер отказал без причины');
      return false;
    }
    override = {order: result.order || [], at: Date.now()};
    say(ctx, 'ok', okText);
    return true;
  }

  // --- перетаскивание -------------------------------------------------------------

  function clearMarks(list) {
    list.querySelectorAll('.board-backlog-drop-before, .board-backlog-drop-after').forEach(function (node) {
      node.classList.remove('board-backlog-drop-before', 'board-backlog-drop-after');
    });
  }

  function above(row, event) {
    var rect = row.getBoundingClientRect();
    return event.clientY < rect.top + rect.height / 2;
  }

  function draggable(ctx, row, item, list) {
    row.draggable = true;
    row.addEventListener('dragstart', function (event) {
      if (busy) { event.preventDefault(); return; }
      // Поиск ядра прячет строки атрибутом hidden уже после отрисовки.
      if (list.querySelector('.board-backlog-row[hidden]')) {
        event.preventDefault();
        say(ctx, 'warn', 'Поиск скрывает строки беклога: порядок меняется без поиска — очистите строку поиска.');
        return;
      }
      dragging = {number: item.number, list: list};
      event.dataTransfer.effectAllowed = 'move';
      event.dataTransfer.setData('text/plain', item.number);
      row.classList.add('board-backlog-dragging');
    });
    row.addEventListener('dragend', function () {
      dragging = null;
      row.classList.remove('board-backlog-dragging');
      clearMarks(list);
    });
    row.addEventListener('dragover', function (event) {
      // Только внутри своего беклога: порядок — один файл, но строка харнесса
      // между строками продукта читалась бы как перенос в чужой беклог.
      if (!dragging || dragging.list !== list || dragging.number === item.number) return;
      event.preventDefault();
      event.dataTransfer.dropEffect = 'move';
      clearMarks(list);
      row.classList.add(above(row, event) ? 'board-backlog-drop-before' : 'board-backlog-drop-after');
    });
    row.addEventListener('drop', function (event) {
      if (!dragging || dragging.list !== list || dragging.number === item.number) return;
      event.preventDefault();
      var number = dragging.number;
      var before = above(row, event);
      clearMarks(list);
      dragging = null;
      var payload = {number: number};
      payload[before ? 'before' : 'after'] = item.number;
      busy = true;
      Board.submit('/api/prd-order', payload).then(function (result) {
        busy = false;
        applyResult(ctx, result, 'Порядок записан в ORDER: ' + number + (before ? ' перед ' : ' после ') + item.number + '.');
      });
    });
  }

  // --- удаление -------------------------------------------------------------------

  function ensureDialog() {
    if (dialog && document.body.contains(dialog)) return dialog;
    dialog = document.createElement('dialog');
    dialog.className = 'board-backlog-dialog';
    dialog.setAttribute('aria-labelledby', 'board-backlog-dialog-title');
    document.body.appendChild(dialog);
    return dialog;
  }

  function askDelete(ctx, item) {
    var el = ctx.el;
    var box = ensureDialog();
    box.textContent = '';
    box.setAttribute('data-number', item.number);
    var title = el('h2', 'backlog-dialog-title', 'Удалить ' + item.number + '?');
    title.id = 'board-backlog-dialog-title';
    box.appendChild(title);
    box.appendChild(el('p', 'backlog-dialog-name', item.title || '(без названия)'));
    box.appendChild(el('p', 'backlog-dialog-text',
      'Каталог ' + item.dir + '/ (prd.md, design.md, journal.md) удаляется с диска, номер уходит из ORDER. ' +
      'Вернуть — только из git.'));
    if (item.cards.length) {
      box.appendChild(el('p', 'backlog-dialog-warn',
        'На этот PRD ссылаются карточки: ' + item.cards.map(function (c) { return c.id; }).join(', ') +
        '. Их строки «PRD:» останутся и укажут на удалённый номер.'));
    }
    var status = el('p', 'backlog-dialog-status');
    status.setAttribute('role', 'status');
    box.appendChild(status);
    var row = el('div', 'backlog-dialog-actions');
    var cancel = el('button', 'decide-secondary backlog-dialog-cancel', 'Отмена');
    cancel.type = 'button';
    var confirm = el('button', 'backlog-delete-confirm', 'Удалить ' + item.number);
    confirm.type = 'button';
    cancel.addEventListener('click', function () { box.close(); });
    confirm.addEventListener('click', function () {
      confirm.disabled = cancel.disabled = true;
      status.className = 'board-backlog-dialog-status board-input-progress';
      status.textContent = 'Удаляю…';
      Board.submit('/api/prd-delete', {number: item.number, confirm: item.number}).then(function (result) {
        confirm.disabled = cancel.disabled = false;
        if (!result.ok) {
          status.className = 'board-backlog-dialog-status board-input-error';
          status.textContent = result.error || 'сервер отказал без причины';
          return;
        }
        deleted[item.number] = Date.now();
        box.close();
        applyResult(ctx, result, item.number + ' удалён: каталог ' + item.dir + '/ и строка ORDER.');
      });
    });
    row.appendChild(cancel);
    row.appendChild(confirm);
    box.appendChild(row);
    box.showModal();
    cancel.focus();
  }

  // --- строка ---------------------------------------------------------------------

  function cardsBlock(ctx, item) {
    var el = ctx.el;
    var box = el('div', 'backlog-cards');
    if (!item.cards.length) {
      box.appendChild(el('p', 'backlog-cards-empty muted', 'Карточек с этим PRD нет (строка «PRD:» в tasks/).'));
      return box;
    }
    var list = el('ul', 'backlog-card-list');
    item.cards.forEach(function (card) {
      var line = el('li', 'backlog-card');
      var id;
      if (ctx.mode === 'read') {
        id = el('a', 'backlog-card-id', card.id);
        id.href = card.file;
      } else {
        id = el('code', 'backlog-card-id', card.id);
        id.title = card.file;
      }
      line.appendChild(id);
      line.appendChild(el('span', 'backlog-card-title', card.title || '(без названия)'));
      if (card.status) {
        var chip = el('span', 'chip backlog-card-status', card.status);
        chip.title = card.status;
        line.appendChild(chip);
      }
      list.appendChild(line);
    });
    box.appendChild(list);
    return box;
  }

  function rowNode(ctx, item, position, list, movable) {
    var el = ctx.el;
    var row = el('li', 'backlog-row');
    row.setAttribute('data-item', '');
    row.setAttribute('data-number', item.number);
    var line = el('div', 'backlog-line');
    var handle = el('span', 'backlog-handle', movable ? '⋮⋮' : '');
    handle.setAttribute('aria-hidden', 'true');
    if (movable) handle.title = 'Перетащите строку, чтобы поменять порядок';
    line.appendChild(handle);
    line.appendChild(el('span', 'backlog-pos', position));

    var details = el('details', 'backlog-expand');
    details.setAttribute('data-key', 'row:' + item.number);
    var summary = el('summary', 'backlog-summary');
    summary.appendChild(el('code', 'backlog-number', item.number));
    summary.appendChild(el('span', 'backlog-title', item.title || '(без названия)'));
    var tone = STATUS_TONE[item.status];
    summary.appendChild(el('span', 'chip backlog-status' + (tone ? ' chip-' + tone : ''), item.shown_status || '?'));
    summary.appendChild(el('span', 'backlog-date', item.date || '—'));
    if (!item.in_order) summary.appendChild(el('span', 'chip chip-warn backlog-out', 'нет в ORDER'));
    details.appendChild(summary);
    details.appendChild(cardsBlock(ctx, item));
    line.appendChild(details);

    var actions = el('span', 'backlog-actions');
    var open = el('a', 'backlog-open', 'Открыть');
    open.href = ctx.mode === 'serve' ? item.serve : item.file;
    open.target = '_blank';
    open.rel = 'noopener';
    open.title = item.dir + '/prd.md — в новой вкладке';
    actions.appendChild(open);
    if (ctx.canInput) {
      var remove = el('button', 'backlog-delete', 'Удалить');
      remove.type = 'button';
      remove.addEventListener('click', function () { askDelete(ctx, item); });
      actions.appendChild(remove);
    }
    line.appendChild(actions);
    row.appendChild(line);
    if (movable) draggable(ctx, row, item, list);
    return row;
  }

  Board.register(SECTION, {
    render: function (root, data, ctx) {
      var el = ctx.el;
      settle();
      var status = ctx.filter('status', '');

      var bar = el('div', 'backlog-bar');
      var filters = el('div', 'filters');
      filters.setAttribute('aria-label', 'Фильтр по статусу');
      var total = data.backlogs.reduce(function (sum, b) { return sum + ordered(b.rows).length; }, 0);
      [{status: '', count: total, label: 'все'}].concat(data.statuses).forEach(function (option) {
        var button = el('button', 'filter', (option.label || option.status) + ' · ' + option.count);
        button.type = 'button';
        button.setAttribute('data-filter', option.status || 'all');
        button.setAttribute('aria-pressed', status === option.status ? 'true' : 'false');
        button.addEventListener('click', function () { ctx.setFilter('status', option.status); });
        filters.appendChild(button);
      });
      bar.appendChild(filters);
      var hint;
      if (!ctx.canInput) {
        hint = 'Перетаскивание и удаление — на доске с сервером: python tools/board_server.py. Без него — python tools/prd.py order PRD-NNN --before PRD-MMM.';
      } else if (status) {
        hint = 'Фильтр статуса скрывает строки, место среди них не видно — перетаскивание выключено. Порядок меняется на кнопке «все».';
      } else {
        hint = 'Порядок — перетаскиванием строки внутри беклога: пишется в prd/ORDER. При фильтре и поиске перетаскивания нет.';
      }
      bar.appendChild(el('p', 'backlog-hint muted', hint));
      root.appendChild(bar);
      if (notice) {
        var said = el('p', 'backlog-notice input-' + notice.tone, notice.text);
        said.setAttribute('role', 'status');
        root.appendChild(said);
      }

      data.backlogs.forEach(function (backlog) {
        var all = ordered(backlog.rows);
        var rows = status ? all.filter(function (row) { return row.status === status; }) : all;
        var panel = el('section', 'panel backlog');
        panel.setAttribute('data-backlog', backlog.key);
        var head = el('div', 'backlog-head');
        head.appendChild(el('h2', 'panel-title', backlog.title));
        head.appendChild(el('span', 'chip', status ? rows.length + ' из ' + all.length : all.length));
        panel.appendChild(head);
        if (!rows.length) {
          panel.appendChild(el('p', 'empty', status ? 'Нет PRD со статусом ' + status + '.' : 'PRD нет.'));
        } else {
          var list = el('ol', 'backlog-list');
          // Номер места — по всему беклогу, а не по отфильтрованному: место в
          // ORDER не меняется от фильтра.
          rows.forEach(function (item) { list.appendChild(rowNode(ctx, item, all.indexOf(item) + 1, list, ctx.canInput && !status)); });
          panel.appendChild(list);
        }
        root.appendChild(panel);
      });
    }
  });
})();
