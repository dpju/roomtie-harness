/* Раздел «Агенты» (H-117): сессии → координатор → субагенты. Флагнутое
   («нужен владелец») — первым: отдельная панель сверху и подсветка узла в
   дереве. Модель — обязательная строка карточки (Р4): данные всегда несут
   текст, пустой строки страница не рисует. Всё из данных — через ctx.el.
   Режим сервера (H-124): на карточке — поле «написать агенту» (ящик H-123) и
   отметка «отправлено / доставлено <время>» по ящику; mail — последнее
   прочитанное с сервера, чтобы перерисовка не мигала пустой отметкой. */
/* H-140: у узла — задача (карточка с названием или описание вызова) и
   поручение (у координатора — владельца, у субагента — начало текста
   вызова); последнего действия нет. data-focus — цель перехода «сессия →
   агент» (core.js, go). */
/* H-142: два состояния флага — «заблокирован — ждёт тебя» (state blocked:
   чип цвета ошибки в начале строки, панель «Нужен владелец» с формой ответа,
   счётчик вкладки) и «спросил, работает дальше» (state asked: спокойный чип в
   конце строки, умолчание рядом, свёрнутый список под панелью, форма — на
   карточке). Отнесение и вид ответа (flag.answer) решает agents.py; страница
   только верстает. Форма ответа на запись реестра — общий компонент H-141
   (Board.decisionAnswer); на ожидание без записи — /api/unblock (H-143).
   sent — когда отсюда ушёл ответ: «ответ отправлен», затем «доставлен» по
   /api/mailbox. Пометка блока остаётся до снимка без флага. */
Board.register('agents', {
  mail: null,
  sent: {},
  render: function (root, data, ctx) {
    var el = ctx.el;
    var self = this;

    function clock(iso) {
      var moment = new Date(iso);
      if (isNaN(moment.getTime())) return String(iso);
      var time = moment.toLocaleTimeString('ru-RU', {hour: '2-digit', minute: '2-digit'});
      if (moment.toDateString() === new Date(ctx.now).toDateString()) return time;
      return moment.toLocaleDateString('ru-RU', {day: '2-digit', month: '2-digit'}) + ' ' + time;
    }

    function fillMail(line) {
      var entry = self.mail ? self.mail[line.getAttribute('data-mail')] : null;
      line.hidden = !entry;
      if (!entry) return;
      line.textContent = 'отправлено ' + clock(entry.at) +
        (entry.delivered_at ? ' · доставлено ' + clock(entry.delivered_at) : ' · ждёт доставки') +
        (entry.from && entry.from !== 'владелец' ? ' · от ' + entry.from : '');
      line.title = 'последнее сообщение ' + entry.id + ': отправлено ' + entry.at +
        (entry.delivered_at ? ', доставлено ' + entry.delivered_at : ', не доставлено');
      line.className = ctx.cls('input-trail ' + (entry.delivered_at ? 'input-trail-done' : 'input-trail-pending'));
    }

    function readMail() {
      Board.submit('/api/mailbox').then(function (result) {
        if (!result.ok) return;
        var index = {};
        (result.last || []).forEach(function (entry) { index[entry.session + '/' + (entry.agent || '')] = entry; });
        self.mail = index;
        root.querySelectorAll('[data-mail]').forEach(fillMail);
        root.querySelectorAll('[data-sent]').forEach(fillTrail);
      });
    }

    function writeBox(node) {
      var parts = node.key.split('/');
      var session = parts[0];
      var agent = parts.slice(1).join('/');
      var wrap = el('div', 'agent-write');
      wrap.appendChild(Board.inputForm(ctx, {
        key: 'agent:' + node.key,
        label: 'Написать агенту',
        placeholder: (agent ? 'Субагенту ' + node.id : 'Сессии ' + node.id) + ': дойдёт его следующим вызовом инструмента',
        button: 'Отправить',
        rows: 2,
        path: '/api/message',
        payload: function (text) { return {session_id: session, agent_id: agent, text: text}; },
        describe: function (result) {
          var rest = (result.lines || []).slice(1).join(' ');
          return 'Положено в ящик ' + clock(result.at) + '. ' + rest.charAt(0).toUpperCase() + rest.slice(1);
        },
        onDone: readMail
      }));
      var line = el('p', 'input-trail');
      line.setAttribute('data-mail', session + '/' + agent);
      fillMail(line);
      wrap.appendChild(line);
      return wrap;
    }

    function duration(ms) {
      var minutes = Math.max(0, Math.floor(ms / 60000));
      if (minutes < 1) return 'меньше минуты';
      if (minutes < 60) return minutes + ' мин';
      var hours = Math.floor(minutes / 60);
      if (hours < 48) return hours + ' ч ' + (minutes % 60) + ' мин';
      return Math.floor(hours / 24) + ' дн ' + (hours % 24) + ' ч';
    }

    function flagChip(flag) {
      var blocked = flag.state === 'blocked';
      var chip = el('span', 'chip ' + (blocked ? 'chip-error agent-flag-blocked' : 'chip-accent agent-flag-asked') + ' agent-flag',
        blocked ? flag.state_label + ' · ' + flag.label : flag.label + ' · работает дальше');
      chip.setAttribute('data-state', flag.state);
      chip.title = flag.state_label + (flag.detail ? ' — ' + flag.detail : '');
      return chip;
    }

    function jumpTo(selector) {
      var target = root.querySelector(selector);
      if (!target) return;
      var parent = target.parentElement;
      while (parent) { if (parent.tagName === 'DETAILS') parent.open = true; parent = parent.parentElement; }
      target.scrollIntoView({block: 'center'});
    }

    function jumpButton(label, selector) {
      var jump = el('button', 'agents-jump', label);
      jump.type = 'button';
      jump.addEventListener('click', function () { jumpTo(selector); });
      return jump;
    }

    function ownerKey(node, index) { return node.key + '#' + index; }

    function sentKey(node, flag) {
      return flag.record ? 'decide:' + flag.record.number : 'unblock:' + node.key + ':' + (flag.wait_id || '');
    }

    function mailAddress(node, flag) {
      if (flag.record) return flag.reply_mail;
      var parts = node.key.split('/');
      return parts[0] + '/' + parts.slice(1).join('/');
    }

    // «ответ отправлен <время>», затем «доставлен <время>» по ящику адресата;
    // письмо старше ответа — не наше, доставкой не считается.
    function fillTrail(line) {
      var at = self.sent[line.getAttribute('data-sent')];
      if (!at) { line.hidden = true; return; }
      line.hidden = false;
      var address = line.getAttribute('data-address');
      var text = 'ответ отправлен ' + clock(at.at);
      var done = false;
      if (!address) {
        text += ' · в ящик не ушёл: в «Задан» записи нет адреса спросившего';
      } else {
        var entry = self.mail ? self.mail[address] : null;
        var ours = entry && new Date(entry.at).getTime() >= at.at - 60000;
        done = !!(ours && entry.delivered_at);
        text += done ? ' · доставлен ' + clock(entry.delivered_at) : ' · ждёт доставки';
      }
      line.textContent = text;
      line.className = ctx.cls('input-trail agent-answer-trail ' + (done ? 'input-trail-done' : 'input-trail-pending'));
    }

    function trailLine(node, flag) {
      var line = el('p', 'input-trail agent-answer-trail');
      line.setAttribute('data-sent', sentKey(node, flag));
      line.setAttribute('data-address', mailAddress(node, flag) || '');
      fillTrail(line);
      return line;
    }

    function markSent(node, flag) { self.sent[sentKey(node, flag)] = {at: Date.now()}; }

    // Вопрос реестра целиком: суть, умолчание, форма H-141; ответ записан — итог.
    function questionBlock(node, flag) {
      var record = Board.applyDecided(flag.record);
      var box = el('div', 'agent-question');
      var head = el('p', 'agent-question-title');
      head.appendChild(el('code', 'sid', record.number));
      head.appendChild(document.createTextNode(' ' + (record.phrase || record.title || '')));
      box.appendChild(head);
      box.appendChild(el('div', 'agent-question-essence', record.essence || '— раздела «Суть» нет —'));
      box.appendChild(el('p', 'agent-question-default', 'Умолчание: ' + (record.default || 'не записано')));
      if (record.decided_here) {
        // Статус «отвечен (дата)», ответ ««слова» (дата)» — дата в итоге один раз:
        // из статуса она уходит, только если та же дата есть в ответе.
        var dated = /\s*\((\d{4}-\d{2}-\d{2})\)$/.exec(record.status || '');
        var status = dated && record.answer && record.answer.indexOf(dated[1]) !== -1 ? record.status.slice(0, dated.index) : record.status;
        var done = el('p', 'agent-question-done', 'Записано: ' + status + (record.answer ? ' — ' + record.answer : ''));
        done.setAttribute('data-done', record.number);
        box.appendChild(done);
      } else {
        box.appendChild(Board.decisionAnswer(ctx, record, {onDone: function () { markSent(node, flag); readMail(); }}));
      }
      return box;
    }

    // Ответ на ожидание без записи реестра — то, что даёт H-143.
    function permissionButtons(node, flag) {
      var parts = node.key.split('/');
      var row = el('div', 'input-row agent-permit');
      var status = el('p', 'input-status agent-permit-status');
      status.setAttribute('role', 'status');
      var key = sentKey(node, flag);
      var state = self.sent[key];
      function send(decision, word) {
        status.textContent = 'Отправляю…';
        Board.submit('/api/unblock', {session_id: parts[0], agent_id: parts.slice(1).join('/'), wait_id: flag.wait_id, decision: decision}).then(function (result) {
          if (result.ok) { self.sent[key] = {at: Date.now(), word: word}; ctx.refresh(); return; }
          status.textContent = 'Не отправлено: ' + result.error;
          status.className = ctx.cls('input-status agent-permit-status input-error');
        });
      }
      if (state) {
        status.textContent = 'Решение «' + state.word + '» отправлено ' + clock(state.at) + ' — пометка снимется, когда хук его получит.';
        status.className = ctx.cls('input-status agent-permit-status input-ok');
        row.appendChild(status);
        return row;
      }
      [['allow', 'Разрешить один раз', 'input-send'], ['deny', 'Отклонить', 'decide-secondary']].forEach(function (item) {
        var b = el('button', item[2] + ' agent-permit-' + item[0], item[1]);
        b.type = 'button';
        b.addEventListener('click', function () { send(item[0], item[1].toLowerCase()); });
        row.appendChild(b);
      });
      row.appendChild(status);
      return row;
    }

    function textAnswer(node, flag) {
      var parts = node.key.split('/');
      var form = Board.inputForm(ctx, {
        key: 'unblock:' + node.key + ':' + flag.wait_id,
        label: 'Ответить агенту',
        placeholder: 'Ответ продолжит ход сессии ' + node.id + ' — без перехода в её окно',
        button: 'Ответить',
        rows: 2,
        once: true,
        path: '/api/unblock',
        payload: function (text) { return {session_id: parts[0], agent_id: parts.slice(1).join('/'), wait_id: flag.wait_id, text: text}; },
        describe: function () { return 'Ответ принят сервером.'; },
        onDone: function (result) { if (result.ok) { markSent(node, flag); readMail(); } }
      });
      form.open = true;
      return form;
    }

    // Что ждут и чем ответить — тело строки «Нужен владелец» и карточки спроса.
    function answerBlock(node, flag) {
      var box = el('div', 'agent-answer');
      box.setAttribute('data-answer', flag.answer);
      if (flag.awaits) {
        var said = el('div', 'agent-awaits');
        said.appendChild(el('p', 'agent-label', flag.awaits.source === 'permission' ? 'Просит разрешения' : 'Последняя реплика агента'));
        said.appendChild(el(flag.awaits.source === 'permission' ? 'code' : 'p', 'agent-awaits-text', flag.awaits.text));
        box.appendChild(said);
      } else if (flag.awaits_missing) {
        box.appendChild(el('p', 'agent-awaits-missing muted', 'Чего ждут, не прочитано: ' + flag.awaits_missing));
      }
      if (flag.record) box.appendChild(questionBlock(node, flag));
      if (flag.answer === 'none') {
        var none = el('div', 'agent-unremovable');
        none.appendChild(el('p', null, flag.unblock_note));
        none.appendChild(el('p', 'agent-window', 'Где ответить: ' + flag.window));
        box.appendChild(none);
      } else if (flag.unblock_note && flag.state === 'blocked') {
        box.appendChild(el('p', 'agent-unblock-note muted', flag.unblock_note));
      }
      if (flag.answer === 'text' || flag.answer === 'permission') {
        if (ctx.canInput) box.appendChild(flag.answer === 'text' ? textAnswer(node, flag) : permissionButtons(node, flag));
        else box.appendChild(el('p', 'agent-offline muted', 'Ответ с доски — только через сервер ввода: python tools/board_server.py'));
      }
      if (ctx.canInput && flag.answer !== 'none') box.appendChild(trailLine(node, flag));
      return box;
    }

    var LEVEL_TONE = {ok: 'chip-ok', warn: 'chip-warn', block: 'chip-error', unknown: 'chip'};
    var LEVEL_WORD = {
      ok: 'ниже ' + data.warn_percent + ' %',
      warn: 'от ' + data.warn_percent + ' % — предупреждение',
      block: 'от ' + data.block_percent + ' % — запрет новых поручений',
      unknown: 'доля окна неизвестна'
    };

    function field(label, value) {
      var cell = el('div', 'agent-field');
      cell.appendChild(el('span', 'agent-label', label));
      if (typeof value === 'string') cell.appendChild(el('span', 'agent-value', value));
      else cell.appendChild(value);
      return cell;
    }

    function nodeCard(node, depth) {
      var card = el('article', node.state === 'blocked' ? 'agent agent-flagged' : (node.state === 'asked' ? 'agent agent-asked' : 'agent'));
      card.setAttribute('data-item', '');
      card.setAttribute('data-agent', node.key);
      card.setAttribute('data-focus', node.key);
      card.setAttribute('data-depth', depth);

      var top = el('div', 'agent-top');
      node.flags.forEach(function (flag) { if (flag.state === 'blocked') top.appendChild(flagChip(flag)); });
      top.appendChild(el('span', 'chip agent-role', node.role));
      top.appendChild(el('code', 'sid', node.id));
      top.appendChild(el('span', node.task ? 'task' : 'task muted', node.task || (node.kind === 'session' ? 'задача не объявлена' : 'описание не записано')));
      if (node.finished) top.appendChild(el('span', 'chip chip-ok agent-done', 'завершён'));
      var when = el('span', 'ago');
      if (node.started) {
        var end = node.finished && node.last_activity ? node.last_activity : ctx.now;
        when.textContent = (node.finished ? 'работал ' : 'работает ') + duration(end - node.started);
        if (node.last_activity) when.textContent += ' · ' + ctx.ago(node.last_activity);
      } else {
        when.textContent = 'время не читается';
      }
      top.appendChild(when);
      node.flags.forEach(function (flag) { if (flag.state === 'asked') top.appendChild(flagChip(flag)); });
      card.appendChild(top);

      var grid = el('div', 'agent-grid');
      var model = el('span', node.model.known ? 'agent-value agent-model' : 'agent-value agent-model agent-unknown', node.model.text);
      var hints = node.model.notes.slice();
      if (node.model.inherited === true) hints.unshift('модель при вызове не названа — унаследована от родителя');
      if (hints.length) model.title = hints.join('; ');
      grid.appendChild(field('Модель', model));

      var context = el('span', 'agent-context');
      var level = el('span', 'chip ' + (LEVEL_TONE[node.context.level] || 'chip') + ' agent-level', node.context.percent !== null ? node.context.percent + ' %' : '?');
      level.title = LEVEL_WORD[node.context.level] || '';
      context.appendChild(level);
      context.appendChild(el('span', 'agent-value', node.context.text));
      grid.appendChild(field('Контекст', context));

      if (node.mailbox) grid.appendChild(field('Ящик', el('span', 'chip chip-progress', 'недоставлено: ' + node.mailbox)));
      card.appendChild(grid);
      card.appendChild(Board.orderBlock(ctx, node.order, node.order_missing, 'order:' + node.key));

      node.flags.forEach(function (flag, index) {
        var wait = el('div', 'agent-wait agent-wait-' + flag.state);
        if (flag.state === 'blocked') {
          // Форма ответа — одна, в панели «Нужен владелец»: здесь суть и переход.
          var what = flag.record ? flag.record.number + ' — ' + (flag.record.phrase || flag.record.title || '')
            : (flag.awaits ? flag.awaits.text : (flag.detail || flag.label));
          var line = el('p', 'agent-wait-line', flag.label + ': ' + what);
          if (flag.since) line.appendChild(el('span', 'ago', ' · ждёт ' + duration(ctx.now - flag.since)));
          wait.appendChild(line);
          wait.appendChild(jumpButton(flag.answer === 'none' ? 'почему не с доски' : 'ответить', '[data-owner="' + CSS.escape(ownerKey(node, index)) + '"]'));
        } else {
          wait.appendChild(el('p', 'agent-wait-line', flag.label + ' — работает дальше на умолчании: ' + ((flag.record && flag.record.default) || 'не записано')));
          var more = el('details', 'agent-wait-more');
          more.setAttribute('data-key', 'ask:' + node.key + ':' + (flag.question || index));
          more.appendChild(el('summary', 'agent-wait-summary', 'Вопрос и ответ'));
          more.appendChild(answerBlock(node, flag));
          wait.appendChild(more);
        }
        card.appendChild(wait);
      });
      if (node.notes.length) {
        var notes = el('ul', 'agent-notes');
        node.notes.forEach(function (line) { notes.appendChild(el('li', null, line)); });
        card.appendChild(notes);
      }
      if (ctx.canInput) card.appendChild(writeBox(node));

      if (node.children.length || node.finished_children.length) {
        var kids = el('div', 'agent-children');
        node.children.forEach(function (child) { kids.appendChild(nodeCard(child, depth + 1)); });
        if (node.finished_children.length) {
          var done = el('details', 'agent-finished');
          done.setAttribute('data-key', 'done:' + node.key);
          done.open = node.finished_children.some(function (child) { return child.state === 'blocked'; });
          done.appendChild(el('summary', 'agent-finished-summary', 'Завершено субагентов: ' + node.finished_children.length));
          node.finished_children.forEach(function (child) { done.appendChild(nodeCard(child, depth + 1)); });
          kids.appendChild(done);
        }
        card.appendChild(kids);
      }
      return card;
    }

    function flaggedRows(nodes, path, state, out) {
      nodes.forEach(function (node) {
        var here = path.concat([node]);
        node.flags.forEach(function (flag, index) {
          if (flag.state === state) out.push({flag: flag, node: node, path: here, index: index});
        });
        flaggedRows(node.children.concat(node.finished_children), here, state, out);
      });
      return out;
    }

    function rowHead(item, row) {
      var head = el('div', 'agents-owner-head');
      head.appendChild(flagChip(row.flag));
      head.appendChild(el('code', 'sid', row.path.map(function (n) { return n.id; }).join(' › ')));
      head.appendChild(el('span', 'task', row.node.role + (row.node.task ? ' — ' + row.node.task : '')));
      if (row.flag.since) head.appendChild(el('span', 'ago', 'ждёт ' + duration(ctx.now - row.flag.since)));
      head.appendChild(jumpButton('к агенту', '[data-agent="' + CSS.escape(row.node.key) + '"]'));
      item.appendChild(head);
    }

    var all = data.sessions.concat(data.loop);
    var rows = flaggedRows(all, [], 'blocked', []);
    if (rows.length) {
      var owner = el('div', 'panel agents-owner');
      owner.appendChild(el('h2', 'panel-title', 'Нужен владелец: ' + rows.length));
      var list = el('ul', 'agents-owner-list');
      rows.forEach(function (row) {
        var item = el('li', 'agents-owner-row');
        item.setAttribute('data-item', '');
        item.setAttribute('data-owner', ownerKey(row.node, row.index));
        rowHead(item, row);
        item.appendChild(answerBlock(row.node, row.flag));
        list.appendChild(item);
      });
      owner.appendChild(list);
      root.appendChild(owner);
    }

    // Спросили и работают дальше — свёрнутым списком: в счётчик не входят.
    var asked = flaggedRows(all, [], 'asked', []);
    if (asked.length) {
      var calm = el('details', 'panel agents-asked');
      calm.setAttribute('data-key', 'agents-asked');
      calm.appendChild(el('summary', 'agents-asked-summary', 'Спросили, работают дальше: ' + asked.length));
      var quiet = el('ul', 'agents-owner-list');
      asked.forEach(function (row) {
        var item = el('li', 'agents-asked-row');
        item.setAttribute('data-item', '');
        rowHead(item, row);
        var record = row.flag.record || {};
        item.appendChild(el('p', 'agents-asked-text', (record.phrase || record.title || '') + ' · умолчание: ' + (record.default || 'не записано')));
        quiet.appendChild(item);
      });
      calm.appendChild(quiet);
      root.appendChild(calm);
    }

    function treePanel(title, nodes, empty, note) {
      var panel = el('div', 'panel agents-tree');
      panel.appendChild(el('h2', 'panel-title', title));
      if (note) panel.appendChild(el('p', 'agents-note muted', note));
      if (!nodes.length) panel.appendChild(el('p', 'empty', empty));
      nodes.forEach(function (node) { panel.appendChild(nodeCard(node, 0)); });
      return panel;
    }

    root.appendChild(treePanel('Сессии', data.sessions, 'Живых сессий нет.', null));
    if (data.loop.length) {
      root.appendChild(treePanel('Цикл волн · claude -p', data.loop, '', 'Сессии цикла показаны верхним уровнем: цикл волн не пишет id запущенной сессии в журнал, к попытке цикла их не привязать.'));
    }
    if (ctx.canInput) readMail();
  }
});
