/* Раздел «Сессии» (H-114): живые сессии доски и журнал; у сессии — поручение
   владельца, карточка с названием и переход к узлу на вкладке «Агенты» (H-140). Образец фрагмента
   раздела: всё из данных — через ctx.el (textContent), карточки с data-item
   участвуют в поиске, <details data-key> помнит раскрытость. */
Board.register('sessions', {
  render: function (root, data, ctx) {
    var el = ctx.el;
    function orderBlock(order, missing, key) { return Board.orderBlock(ctx, order, missing, key); }
    var onlyTask = ctx.filter('task', false);

    var filters = el('div', 'filters');
    [['все', false], ['с задачей', true]].forEach(function (pair) {
      var chip = el('button', 'filter', pair[0]);
      chip.type = 'button';
      chip.setAttribute('aria-pressed', onlyTask === pair[1] ? 'true' : 'false');
      chip.addEventListener('click', function () { ctx.setFilter('task', pair[1]); });
      filters.appendChild(chip);
    });

    var grid = el('div', 'sessions-grid');
    var live = el('div', 'panel sessions-live');
    var head = el('div', 'sessions-head');
    head.appendChild(el('h2', 'panel-title', 'Живые сессии'));
    head.appendChild(filters);
    live.appendChild(head);

    var shown = data.sessions.filter(function (s) { return !onlyTask || s.task; });
    if (!shown.length) {
      live.appendChild(el('p', 'empty', data.sessions.length ? 'Сессий с объявленной задачей нет.' : 'Живых сессий нет.'));
    }
    shown.forEach(function (session) {
      var card = el('article', 'session');
      card.setAttribute('data-item', '');
      var top = el('div', 'session-top');
      var age = (ctx.now - session.heartbeat) / 1000;
      var freshness = age < data.fresh_seconds ? 'fresh' : (age < data.warm_seconds ? 'warm' : 'cold');
      var dot = el('span', 'dot dot-' + freshness);
      dot.title = {fresh: 'активна', warm: 'давно не отзывалась', cold: 'молчит дольше получаса'}[freshness];
      top.appendChild(dot);
      top.appendChild(el('code', 'sid', session.id));
      if (session.card) {
        var chip = el('span', 'task session-card', session.card.number + (session.card.title ? ' · ' + session.card.title : ''));
        if (session.card.missing) chip.title = session.card.missing;
        top.appendChild(chip);
      } else {
        top.appendChild(el('span', 'task muted', 'карточка не объявлена'));
      }
      top.appendChild(el('span', 'ago', ctx.ago(session.heartbeat)));
      var jump = el('button', 'session-jump', 'к агенту');
      jump.type = 'button';
      jump.title = 'Открыть эту сессию на вкладке «Агенты»';
      jump.addEventListener('click', function () { ctx.go('agents', session.key); });
      top.appendChild(jump);
      card.appendChild(top);
      card.appendChild(orderBlock(session.order, session.order_missing, 'order:' + session.id));
      if (session.reply) {
        var reply = el('p', 'session-reply');
        reply.appendChild(el('span', 'muted', 'последний ответ владельца: '));
        reply.appendChild(el('span', null, '«' + session.reply.text + '»'));
        if (session.reply.since) reply.appendChild(el('span', 'ago', ' · ' + ctx.ago(session.reply.since)));
        card.appendChild(reply);
      }

      if (!session.files.length) {
        card.appendChild(el('p', 'empty', 'файлов пока нет'));
      } else {
        var details = el('details', 'files');
        details.setAttribute('data-key', session.id);
        details.open = true;
        details.appendChild(el('summary', 'files-summary', 'Файлы: ' + session.files.length));
        var list = el('ul', 'files-list');
        session.files.forEach(function (file) {
          var row = el('li', 'file');
          var path = el('code', file.outside ? 'path path-outside' : 'path', file.tail);
          if (file.outside) path.title = file.path;
          row.appendChild(path);
          if (file.outside) row.appendChild(el('span', 'chip chip-warn badge', 'вне дерева'));
          row.appendChild(el('span', 'ago', ctx.ago(file.ts)));
          list.appendChild(row);
        });
        details.appendChild(list);
        card.appendChild(details);
      }
      live.appendChild(card);
    });

    var journal = el('div', 'panel sessions-journal');
    journal.appendChild(el('h2', 'panel-title', 'Журнал'));
    if (!data.journal.length) {
      journal.appendChild(el('p', 'empty', 'журнал пуст'));
    } else {
      var entries = el('ul', 'journal');
      data.journal.forEach(function (entry) {
        var row = el('li', 'journal-entry');
        row.setAttribute('data-item', '');
        row.appendChild(el('code', 'sid', entry.id));
        row.appendChild(el('span', null, entry.text));
        entries.appendChild(row);
      });
      journal.appendChild(entries);
    }
    grid.appendChild(live);
    grid.appendChild(journal);
    root.appendChild(grid);
  }
});
