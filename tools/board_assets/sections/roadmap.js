/* Раздел «Роадмап продукта» (H-119): диаграмма Ганта со связями.
   Раскладку (доли шкалы, подписи, связи) считает tools/board_sections/roadmap.py;
   здесь — только перевод долей в проценты ширины, стрелки по измеренным
   полосам и подсказка общим компонентом карточки Board.card (core.js).
   Строка задачи — data-item (поиск ядра), группа вехи — <details data-key>
   (ядро помнит раскрытость), фильтры — ctx.filter (переживают перечитывание);
   статус и веха — множества, Ctrl+щелчок добавляет значение (H-144). */
(function () {
  'use strict';
  // Пространство имён SVG — у элемента, разобранного HTML-парсером: адрес-строка
  // пространства имён выглядела бы ссылкой на сеть, а страница автономна.
  // Разбор пустой строки разметки — не текст из данных.
  var SVG = new DOMParser().parseFromString('<svg></svg>', 'text/html').body.firstChild.namespaceURI;
  var TONE = {done: 'ok', active: 'progress', queued: '', owner: 'warn', closed: ''};
  var FLIP_AT = 0.7;
  var TIP_MIN_WIDTH = 360;
  // Острие наконечника — у кромки кольца подсветки связанной полосы (4 px).
  var GAP = 4;
  var view = null;

  function svg(tag, attrs) {
    var node = document.createElementNS(SVG, tag);
    Object.keys(attrs || {}).forEach(function (key) { node.setAttribute(key, attrs[key]); });
    return node;
  }

  function fullDate(iso) {
    if (!iso) return '';
    return new Date(iso + 'T12:00:00').toLocaleDateString('ru-RU', {day: 'numeric', month: 'long', year: 'numeric'});
  }

  function list(items) { return items && items.length ? items.join(', ') : ''; }

  function dependsText(row) {
    if (!row.card) return 'не видно — карточки нет';
    if (!row.depends_known) return 'не разобрано (нет строки или номеров)';
    var all = row.depends.concat(row.depends_outside.map(function (id) { return id + ' (вне карты)'; }));
    return all.length ? all.join(', ') : 'ничего';
  }

  function datesText(row) {
    if (row.state === 'done' && row.finished) {
      var begin = row.started ? 'карточка ' + fullDate(row.started) + '; ' : 'коммита карточки нет; ';
      return begin + 'сдана ' + fullDate(row.finished) + (row.commit ? ' (' + row.commit + ')' : '');
    }
    if (row.state === 'active' && row.started) return 'карточка ' + fullDate(row.started) + '; в работе';
    if (row.state === 'queued' || row.state === 'owner') {
      return (row.started ? 'карточка ' + fullDate(row.started) + '; ' : 'дат нет; ') + 'срок не задан';
    }
    return row.caption;
  }

  function cardSpec(row, data) {
    var state = data.states.filter(function (s) { return s.key === row.state; })[0];
    return {
      id: row.id,
      title: row.title || row.phrase,
      tone: TONE[row.state],
      state: state ? state.label : row.state,
      text: row.description || 'Строки в таблице этапа нет — описания в карте нет.',
      meta: [
        ['Веха', row.milestone],
        ['Даты из git', datesText(row)],
        ['Статус карточки', row.status],
        ['Зависит от', dependsText(row)],
        ['Блокирует', list(row.blocks)],
        ['Волна', list(row.waves)],
        ['Артефакт', row.artifact],
        ['Карточка', row.card || 'нет']
      ],
      dod: row.dod,
      dodMissing: !row.has_dod
    };
  }

  // --- подсказка ---------------------------------------------------------------
  function tip() {
    var node = document.getElementById('board-rm-tip');
    if (!node) {
      node = document.createElement('div');
      node.id = 'board-rm-tip';
      node.setAttribute('role', 'tooltip');
      node.hidden = true;
      node.addEventListener('mouseleave', function (event) {
        if (!view || !view.current || !view.current.contains(event.relatedTarget)) hideTip();
      });
      document.body.appendChild(node);
    }
    return node;
  }

  function showTip(row) {
    if (!view) return;
    var node = tip();
    var keep = !node.hidden && node.__row === row ? node.scrollTop : null;
    node.__row = row;
    node.className = view.ctx.cls('rm-tip');
    node.textContent = '';
    node.appendChild(window.Board.card(view.ctx, cardSpec(view.rows[row.getAttribute('data-id')], view.data)));
    node.hidden = false;
    node.style.maxHeight = '';
    node.style.width = '';
    var bar = row.querySelector('.board-rm-bar') || row;
    var anchor = bar.getBoundingClientRect();
    var line = row.getBoundingClientRect();
    var box = node.getBoundingClientRect();
    var gap = 12;
    var left;
    var top;
    var room = window.innerWidth - anchor.right - 2 * gap;
    if (room >= TIP_MIN_WIDTH) {
      // Справа от полосы (сужаясь до места): строка, её подпись и входящие
      // стрелки слева открыты.
      if (room < box.width) {
        node.style.width = room + 'px';
        box = node.getBoundingClientRect();
      }
      left = anchor.right + gap;
      top = Math.max(gap, Math.min(line.top - 12, window.innerHeight - box.height - gap));
    } else {
      // Справа места нет — под строкой (над ней, если внизу тесно), правым
      // краем к полосе: сама строка и стрелки к ней сверху не закрываются.
      left = Math.max(gap, Math.min(anchor.right - box.width, window.innerWidth - box.width - gap));
      // Высота не больше места с выбранной стороны — остальное прокруткой.
      var below = window.innerHeight - line.bottom - 6 - gap;
      var above = line.top - 6 - gap;
      if (below >= box.height || below >= above) {
        top = line.bottom + 6;
        node.style.maxHeight = Math.max(below, 120) + 'px';
      } else {
        node.style.maxHeight = above + 'px';
        top = line.top - 6 - Math.min(box.height, above);
      }
    }
    node.style.left = Math.round(left) + 'px';
    node.style.top = Math.round(top) + 'px';
    // Фокус с клавиатуры: мыши, чтобы прокрутить подсказку, нет — DoD сразу на
    // виду. Перерисовка той же подсказки (прокрутка страницы) место хранит.
    var dod = node.querySelector('.board-card-dod');
    if (keep !== null) node.scrollTop = keep;
    else if (dod && node.scrollHeight > node.clientHeight && row.matches(':focus-visible')) {
      node.scrollTop = dod.offsetTop - 8;
    }
    row.setAttribute('aria-describedby', 'board-rm-tip');
  }

  function hideTip() {
    var node = document.getElementById('board-rm-tip');
    if (node) node.hidden = true;
    if (view) unfocus();
  }

  // --- связи -------------------------------------------------------------------
  function visible(node) {
    return node && !node.hidden && node.offsetParent !== null;
  }

  function clear(layer) {
    while (layer.lastChild && layer.lastChild.nodeName !== 'defs') layer.removeChild(layer.lastChild);
  }

  function captionLeft(bar) {
    var caption = bar.nextSibling;
    return !!caption && caption.classList.contains('board-rm-caption-left');
  }

  // Концы стрелки — мимо подписей полос: подпись справа от источника — выход
  // вертикально у правого края полосы (вниз или вверх, к цели), иначе
  // горизонтально из правого торца; подпись слева от цели — вход вертикально у
  // левого края полосы, иначе горизонтально в левый торец. Острие наконечника —
  // в GAP от кромки полосы.
  function ends(a, b, origin, fromCaptionLeft, toCaptionLeft) {
    var down = b.top + b.height / 2 >= a.top + a.height / 2;
    var dir = down ? 1 : -1;
    var start = fromCaptionLeft
      ? {x: a.right, y: a.top + a.height / 2, dx: 1, dy: 0}
      : {x: a.right - Math.min(6, a.width / 2), y: down ? a.bottom : a.top, dx: 0, dy: dir};
    var end = toCaptionLeft
      ? {x: b.left + Math.min(6, b.width / 2), y: down ? b.top - GAP : b.bottom + GAP, dx: 0, dy: dir}
      : {x: b.left - GAP, y: b.top + b.height / 2, dx: 1, dy: 0};
    [start, end].forEach(function (p) { p.x -= origin.left; p.y -= origin.top; });
    return [start, end];
  }

  function curve(start, end) {
    function reach(p) {
      return p.dx ? Math.max(14, Math.abs(end.x - start.x) / 2) : Math.max(10, Math.abs(end.y - start.y) / 2);
    }
    var k1 = reach(start);
    var k2 = reach(end);
    return 'M' + start.x + ',' + start.y +
      ' C' + (start.x + start.dx * k1) + ',' + (start.y + start.dy * k1) +
      ' ' + (end.x - end.dx * k2) + ',' + (end.y - end.dy * k2) +
      ' ' + end.x + ',' + end.y;
  }

  function drawLinks() {
    if (!view || !view.chart.isConnected) return;
    var chart = view.chart;
    var layer = view.layer;
    clear(layer);
    clear(view.hot);
    var origin = chart.getBoundingClientRect();
    [layer, view.hot].forEach(function (sheet) {
      sheet.setAttribute('width', chart.scrollWidth);
      sheet.setAttribute('height', chart.scrollHeight);
    });
    var drawn = 0;
    view.data.links.forEach(function (link) {
      var from = view.bars[link[0]];
      var to = view.bars[link[1]];
      if (!from || !to || !visible(from.parentNode.parentNode) || !visible(to.parentNode.parentNode)) return;
      var points = ends(from.getBoundingClientRect(), to.getBoundingClientRect(), origin, captionLeft(from), captionLeft(to));
      var path = svg('path', {
        d: curve(points[0], points[1]),
        'class': 'board-rm-link',
        'marker-end': 'url(#board-rm-arrow)',
        'data-from': link[0],
        'data-to': link[1]
      });
      layer.appendChild(path);
      drawn++;
    });
    chart.setAttribute('data-links', String(drawn));
    if (view.current) focusRow(view.current);
  }

  // Подсвеченные стрелки — в верхнем слое (над группами строк, под осью):
  // фон связанной строки непрозрачен и в нижнем слое закрывал бы начало
  // стрелки у источника и наконечник у цели. Под стрелкой — подложка цветом
  // поверхности: подсвеченная читается и поверх чужих подписей.
  function release() {
    Array.prototype.slice.call(view.hot.querySelectorAll('.board-rm-link')).forEach(function (path) {
      path.classList.remove('is-hot');
      path.setAttribute('marker-end', 'url(#board-rm-arrow)');
      view.layer.appendChild(path);
    });
    clear(view.hot);
  }

  function lift(path) {
    view.hot.appendChild(svg('path', {d: path.getAttribute('d'), 'class': 'board-rm-link-halo'}));
    path.classList.add('is-hot');
    path.setAttribute('marker-end', 'url(#board-rm-arrow-hot)');
    view.hot.appendChild(path);
  }

  function focusRow(row) {
    var id = row.getAttribute('data-id');
    var related = {};
    related[id] = true;
    release();
    Array.prototype.slice.call(view.layer.querySelectorAll('.board-rm-link')).forEach(function (path) {
      if (path.getAttribute('data-from') !== id && path.getAttribute('data-to') !== id) return;
      lift(path);
      related[path.getAttribute('data-from')] = true;
      related[path.getAttribute('data-to')] = true;
    });
    view.chart.classList.add('is-focus');
    Object.keys(view.rowNodes).forEach(function (key) {
      view.rowNodes[key].classList.toggle('is-related', !!related[key]);
      view.rowNodes[key].classList.toggle('is-current', key === id);
    });
    view.current = row;
  }

  function unfocus() {
    if (!view.current) return;
    view.chart.classList.remove('is-focus');
    release();
    Object.keys(view.rowNodes).forEach(function (key) {
      view.rowNodes[key].classList.remove('is-related', 'is-current');
    });
    view.current.removeAttribute('aria-describedby');
    view.current = null;
  }

  function enter(row) { focusRow(row); showTip(row); }

  // Один набор глобальных слушателей на страницу: раздел перерисовывается на
  // каждое перечитывание данных, а слушатели работают с текущим видом.
  var listening = false;
  function listen() {
    if (listening) return;
    listening = true;
    window.addEventListener('resize', function () { drawLinks(); });
    var search = document.getElementById('board-search');
    if (search) search.addEventListener('input', function () { hideTip(); drawLinks(); });
    document.addEventListener('keydown', function (event) { if (event.key === 'Escape') hideTip(); });
    window.addEventListener('scroll', function () {
      var node = document.getElementById('board-rm-tip');
      if (node && !node.hidden && view && view.current) showTip(view.current);
    }, {passive: true});
  }

  // --- отрисовка ---------------------------------------------------------------
  // Масштаб прошлого под показанные строки: фильтр по вехе или статусу
  // растягивает отрезок от самой ранней показанной даты до «сегодня» на всю
  // левую часть шкалы (иначе сданные одной поздней вехи слипаются у линии).
  // Будущее (правее split) не меняется: его ячейки — порядок, а не время.
  function makeScale(data, rows) {
    var split = data.split;
    var dated = rows.filter(function (row) { return row.dated; });
    var x0 = 0;
    if (dated.length) x0 = Math.max(0, Math.min.apply(null, dated.map(function (row) { return row.x; })) - 0.01);
    x0 = Math.min(x0, Math.max(0, split - 0.02));
    var f = split / (split - x0);
    function sx(x) { return x >= split ? x : Math.max(0, (x - x0) * f); }
    function sw(x, w) { return x >= split ? w : Math.min(w * f, split - sx(x)); }
    var origin = Date.parse(data.origin + 'T12:00:00Z');
    var span = Math.round((Date.parse(data.today + 'T12:00:00Z') - origin) / 86400000) + 1;
    var ticks;
    if (x0 > 0 && span * (split - x0) / split <= 75) {
      // Узкий отрезок — метки по неделям (понедельники), а не по месяцам.
      ticks = [];
      var day = Math.ceil(x0 * span / split);
      for (; day < span; day++) {
        var moment = new Date(origin + day * 86400000);
        if (moment.getUTCDay() !== 1) continue;
        var label = moment.getUTCDate() + ' ' + data.months[moment.getUTCMonth()];
        ticks.push({x: sx(split * day / span), label: label});
      }
    } else {
      ticks = data.ticks.filter(function (tick) { return tick.x >= x0; }).map(function (tick) {
        return {x: sx(tick.x), label: tick.label};
      });
    }
    ticks = ticks.filter(function (tick) { return split - tick.x >= data.tick_clearance; });
    return {sx: sx, sw: sw, ticks: ticks, zoomed: x0 > 0};
  }

  function place(node, x, w) {
    node.style.setProperty('--board-rm-x', String(x));
    node.style.setProperty('--board-rm-w', String(w));
  }

  // Фильтры — множества (H-144): щелчок выбирает одно значение, Ctrl+щелчок
  // (⌘ на macOS) добавляет к выбору или убирает. Внутри ряда — «или», между
  // рядами — «и». Пустой выбор хранится как 'all' — так же, как прежде;
  // сохранённое прежнее одиночное значение читается как выбор из одного.
  var ALL = 'all';
  var MAC = /Mac|iPhone|iPad/.test(navigator.platform || '');
  var ADD_KEY = MAC ? '⌘' : 'Ctrl';

  function pickedSet(ctx, key) {
    var value = ctx.filter(key, ALL);
    if (Array.isArray(value)) return value.filter(function (item) { return typeof item === 'string'; });
    return typeof value === 'string' && value !== ALL ? [value] : [];
  }

  function choose(ctx, key, current, value, event) {
    var next;
    if (event && (event.ctrlKey || event.metaKey)) {
      next = current.indexOf(value) === -1
        ? current.concat([value])
        : current.filter(function (item) { return item !== value; });
    } else {
      next = current.length === 1 && current[0] === value ? [] : [value];
    }
    ctx.setFilter(key, next.length ? next : ALL);
  }

  function describe(labels) {
    return labels.length > 1 ? '(' + labels.join(' или ') + ')' : labels[0];
  }

  // Выбор словами: «(в работе или не начата) и (M1 или M2)»; пусто — фильтра нет.
  function selection(data, states, milestones) {
    var labelOf = {};
    data.states.forEach(function (item) { labelOf[item.key] = item.label; });
    var parts = [];
    if (states.length) parts.push(describe(states.map(function (key) { return labelOf[key] || key; })));
    if (milestones.length) parts.push(describe(milestones));
    return parts.join(' и ');
  }

  function filters(ctx, data, states, milestones) {
    var el = ctx.el;
    var box = el('div', 'panel rm-toolbar');
    var hint = ADD_KEY + '+щелчок — добавить к выбору или убрать';
    var stateRow = el('div', 'filters rm-filter-row');
    stateRow.setAttribute('aria-label', 'Статус');
    stateRow.setAttribute('data-filter-row', 'state');
    var all = el('button', 'filter', 'все статусы');
    all.type = 'button';
    all.setAttribute('aria-pressed', states.length ? 'false' : 'true');
    all.addEventListener('click', function () { ctx.setFilter('state', ALL); });
    stateRow.appendChild(all);
    data.states.forEach(function (item) {
      var chip = el('button', 'filter rm-state-filter');
      chip.type = 'button';
      chip.title = hint;
      chip.setAttribute('data-value', item.key);
      chip.setAttribute('aria-pressed', states.indexOf(item.key) !== -1 ? 'true' : 'false');
      chip.appendChild(el('span', 'rm-swatch rm-swatch-' + item.key));
      chip.appendChild(document.createTextNode(item.label + ' · ' + item.count));
      chip.addEventListener('click', function (event) { choose(ctx, 'state', states, item.key, event); });
      stateRow.appendChild(chip);
    });
    box.appendChild(stateRow);

    var milestoneRow = el('div', 'filters rm-filter-row');
    milestoneRow.setAttribute('aria-label', 'Веха');
    milestoneRow.setAttribute('data-filter-row', 'milestone');
    var any = el('button', 'filter', 'все вехи');
    any.type = 'button';
    any.setAttribute('aria-pressed', milestones.length ? 'false' : 'true');
    any.addEventListener('click', function () { ctx.setFilter('milestone', ALL); });
    milestoneRow.appendChild(any);
    data.groups.forEach(function (group) {
      var chip = el('button', 'filter', group.name);
      chip.type = 'button';
      chip.title = group.title + ' · ' + hint;
      chip.setAttribute('data-value', group.name);
      chip.setAttribute('aria-pressed', milestones.indexOf(group.name) !== -1 ? 'true' : 'false');
      chip.addEventListener('click', function (event) { choose(ctx, 'milestone', milestones, group.name, event); });
      milestoneRow.appendChild(chip);
    });
    box.appendChild(milestoneRow);

    // Подсказка у рядов и итог выбора словами: «(А или Б) и (В или Г)».
    var note = el('p', 'rm-filter-hint muted');
    note.setAttribute('data-filter-hint', '');
    var chosen = selection(data, states, milestones);
    note.appendChild(el('span', 'rm-filter-summary', chosen ? 'Показано: ' + chosen + '.' : 'Показано всё.'));
    note.appendChild(document.createTextNode(' Щелчок — одно значение; ' + hint + '. Внутри ряда — «или», между рядами — «и».'));
    box.appendChild(note);

    var counts = el('div', 'rm-counts');
    counts.appendChild(el('span', 'chip', data.count + ' задач в карте'));
    counts.appendChild(el('span', data.summary.without_card ? 'chip chip-warn' : 'chip', 'без карточки: ' + data.summary.without_card));
    counts.appendChild(el('span', data.summary.undated ? 'chip chip-warn' : 'chip', 'без дат: ' + data.summary.undated));
    counts.appendChild(el('span', 'chip', 'связей: ' + data.links.length));
    box.appendChild(counts);
    return box;
  }

  function axis(ctx, data, scale) {
    var el = ctx.el;
    var head = el('div', 'rm-axis');
    head.appendChild(el('span', 'rm-axis-label overline', 'Задача'));
    var track = el('div', 'rm-axis-track');
    scale.ticks.forEach(function (tick) {
      var mark = el('span', 'rm-tick', tick.label);
      place(mark, tick.x, 0);
      track.appendChild(mark);
    });
    var today = el('span', 'rm-today-label', 'сегодня, ' + data.today_label);
    place(today, data.split, 0);
    track.appendChild(today);
    if (data.slots) {
      var future = el('span', 'rm-future-label', 'срок не задан — по порядку вех и волн');
      place(future, data.split, 1 - data.split);
      track.appendChild(future);
    }
    head.appendChild(track);
    return head;
  }

  function backdrop(ctx, data, scale) {
    var el = ctx.el;
    var layer = el('div', 'rm-backdrop');
    layer.setAttribute('aria-hidden', 'true');
    scale.ticks.forEach(function (tick) {
      var line = el('span', 'rm-gridline');
      place(line, tick.x, 0);
      layer.appendChild(line);
    });
    if (data.slots) {
      var zone = el('span', 'rm-future-zone');
      place(zone, data.split, 1 - data.split);
      layer.appendChild(zone);
    }
    var today = el('span', 'rm-today');
    place(today, data.split, 0);
    layer.appendChild(today);
    return layer;
  }

  function rowNode(ctx, row, scale) {
    var el = ctx.el;
    var node = el('div', 'rm-row rm-row-' + row.state);
    node.setAttribute('data-item', '');
    node.setAttribute('data-id', row.id);
    node.setAttribute('tabindex', '0');
    node.setAttribute('role', 'button');
    node.setAttribute('aria-label', row.id + ' — ' + row.phrase + ' (' + row.caption + ')');
    var label = el('span', 'rm-label');
    label.appendChild(el('code', 'rm-id', row.id));
    label.appendChild(el('span', 'rm-phrase', row.phrase));
    // Текст для поиска ядра (textContent строки): описание и название целиком.
    label.appendChild(el('span', 'visually-hidden', [row.title, row.description, row.status].filter(Boolean).join(' ')));
    node.appendChild(label);
    var track = el('span', 'rm-track');
    var bar = el('span', 'rm-bar rm-bar-' + row.state + (row.dated ? '' : ' rm-bar-undated') + (row.w ? '' : ' rm-bar-point'));
    var x = scale.sx(row.x);
    var w = scale.sw(row.x, row.w);
    place(bar, x, w);
    track.appendChild(bar);
    var caption = el('span', 'rm-caption' + (x + w > FLIP_AT ? ' rm-caption-left' : ''), row.caption);
    place(caption, x, w);
    track.appendChild(caption);
    node.appendChild(track);
    node.addEventListener('mouseenter', function () { enter(node); });
    node.addEventListener('mouseleave', function (event) {
      var target = event.relatedTarget;
      if (target && target.closest && target.closest('#board-rm-tip')) return;
      hideTip();
    });
    node.addEventListener('focus', function () { enter(node); });
    node.addEventListener('blur', hideTip);
    return {node: node, bar: bar};
  }

  Board.register('roadmap', {
    render: function (root, data, ctx) {
      var began = performance.now();
      var el = ctx.el;
      hideTip();
      listen();
      var states = pickedSet(ctx, 'state');
      var milestones = pickedSet(ctx, 'milestone');
      root.appendChild(filters(ctx, data, states, milestones));

      var visibleGroups = data.groups.filter(function (group) { return !milestones.length || milestones.indexOf(group.name) !== -1; });
      var picked = {};
      visibleGroups.forEach(function (group) {
        picked[group.name] = data.rows.filter(function (row) {
          return row.milestone === group.name && (!states.length || states.indexOf(row.state) !== -1);
        });
      });
      var chosenRows = [].concat.apply([], visibleGroups.map(function (group) { return picked[group.name]; }));
      if (!chosenRows.length) {
        // Пустой выбор — словами, а не пустой диаграммой (оси без полос читались
        // как «данных нет»): что выбрано и как вернуть всё.
        view = null;
        var chosen = selection(data, states, milestones);
        var empty = el('div', 'panel rm-panel');
        empty.appendChild(el('p', 'empty rm-empty', !data.count
          ? 'В дорожной карте задач нет.'
          : chosen
          ? 'Ничего не подходит под выбор: ' + chosen + '. Снимите значение щелчком с Ctrl или нажмите «все статусы» / «все вехи».'
          : 'Задач для показа нет.'));
        window.__boardRoadmapRenderMs = Math.round(performance.now() - began);
        empty.setAttribute('data-render-ms', String(window.__boardRoadmapRenderMs));
        root.appendChild(empty);
        return;
      }
      var scale = makeScale(data, chosenRows);

      var panel = el('div', 'panel rm-panel');
      var gantt = el('div', 'rm-gantt');
      gantt.appendChild(axis(ctx, data, scale));
      var chart = el('div', 'rm-chart');
      if (scale.zoomed) chart.setAttribute('data-zoomed', '');
      chart.appendChild(backdrop(ctx, data, scale));
      var layer = svg('svg', {'class': 'board-rm-links', 'aria-hidden': 'true'});
      var defs = svg('defs');
      var marker = svg('marker', {id: 'board-rm-arrow', viewBox: '0 0 8 8', refX: '7', refY: '4', markerWidth: '7', markerHeight: '7', orient: 'auto-start-reverse'});
      marker.appendChild(svg('path', {d: 'M0,0 L8,4 L0,8 z', 'class': 'board-rm-arrowhead'}));
      defs.appendChild(marker);
      layer.appendChild(defs);
      chart.appendChild(layer);
      var hot = svg('svg', {'class': 'board-rm-links-hot', 'aria-hidden': 'true'});
      var hotDefs = svg('defs');
      var hotMarker = svg('marker', {id: 'board-rm-arrow-hot', viewBox: '0 0 8 8', refX: '7', refY: '4', markerWidth: '9', markerHeight: '9', markerUnits: 'userSpaceOnUse', orient: 'auto-start-reverse'});
      hotMarker.appendChild(svg('path', {d: 'M0,0 L8,4 L0,8 z', 'class': 'board-rm-arrowhead-hot'}));
      hotDefs.appendChild(hotMarker);
      hot.appendChild(hotDefs);
      chart.appendChild(hot);

      view = {ctx: ctx, data: data, chart: chart, layer: layer, hot: hot, rows: {}, rowNodes: {}, bars: {}, current: null};
      data.rows.forEach(function (row) { view.rows[row.id] = row; });

      visibleGroups.forEach(function (group) {
        var rows = picked[group.name];
        if (!rows.length) return;
        var details = el('details', 'rm-group');
        details.setAttribute('data-key', group.name);
        details.open = true;
        var summary = el('summary', 'rm-group-head');
        summary.appendChild(el('span', 'rm-group-name', group.name));
        summary.appendChild(el('span', 'rm-group-title', group.title));
        summary.appendChild(el('span', group.done === group.total ? 'chip chip-ok' : 'chip', 'сдано ' + group.done + ' из ' + group.total));
        details.appendChild(summary);
        rows.forEach(function (row) {
          var made = rowNode(ctx, row, scale);
          view.rowNodes[row.id] = made.node;
          view.bars[row.id] = made.bar;
          details.appendChild(made.node);
        });
        chart.appendChild(details);
      });
      chart.addEventListener('toggle', function () { hideTip(); drawLinks(); }, true);
      gantt.appendChild(chart);
      panel.appendChild(gantt);
      root.appendChild(panel);

      // Стрелки — по измеренным полосам: контейнер вставляется в страницу после
      // render, поэтому — в следующем кадре.
      requestAnimationFrame(function () {
        drawLinks();
        window.__boardRoadmapRenderMs = Math.round(performance.now() - began);
        chart.setAttribute('data-render-ms', String(window.__boardRoadmapRenderMs));
      });
    }
  });
})();
