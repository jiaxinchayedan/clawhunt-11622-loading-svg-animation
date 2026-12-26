/*
 * 11622 · 离线数据集装载进度 —— 冻结帧、控件与提示框。
 *
 * 读数区、阶段清单与状态文字都从同一条时间轴的 currentTime 画出来；「播放」「暂停」
 * 「重置」只动这条时间轴上的动画，所以暂停就是停在当前帧，再播放从这一帧接着走。
 * 另向判定脚本暴露 window.LoadFlow：freezeAt(ms) 把时间轴定到某一毫秒并暂停，
 * phase() 返回 playing / paused / finished。
 */
(function (root) {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';
  var table = root.LOAD_TABLE;
  var stages = table.stages;
  var total = table.total;

  var LAYOUT = {
    viewBox: { w: 1120, h: 450 },
    dial: { cx: 176, cy: 168, r: 100, width: 16, dot: 5 },
    bar: { x: 36, y: 392, width: 1024, height: 14, gap: 8, radius: 2 },
    ledger: {
      markX: 640, markW: 3, markH: 34,
      flagX: 658, nameX: 676, medianX: 860, shareX: 1084,
      firstBaseline: 108, step: 44
    },
    glanceGap: 14
  };

  function svg(name, attrs) {
    var made = document.createElementNS(NS, name);
    Object.keys(attrs).forEach(function (key) {
      made.setAttribute(key, attrs[key]);
    });
    return made;
  }

  function shareText(stage) {
    return (stage.median / total * 100).toFixed(1) + '%';
  }

  /* ---------- 装配 ---------- */

  var plate = document.getElementById('plate');
  var dial = root.DialPainter.build(document.getElementById('dial'), LAYOUT.dial);
  var bar = root.SpanPainter.build(
    document.getElementById('span'),
    document.getElementById('scale'),
    plate,
    table,
    {
      x: LAYOUT.bar.x,
      y: LAYOUT.bar.y,
      width: LAYOUT.bar.width,
      height: LAYOUT.bar.height,
      gap: LAYOUT.bar.gap,
      radius: LAYOUT.bar.radius,
      viewBox: LAYOUT.viewBox
    }
  );
  var animations = dial.animations.concat(bar.animations);

  var meters = {
    pct: document.getElementById('meters-pct'),
    now: document.getElementById('meters-now'),
    count: document.getElementById('meters-count'),
    clock: document.getElementById('meters-clock')
  };

  var note = document.getElementById('console-note');
  var runBtn = document.getElementById('console-run');
  var holdBtn = document.getElementById('console-hold');
  var zeroBtn = document.getElementById('console-zero');

  /* ---------- 阶段清单 ---------- */

  var rows = stages.map(function (stage, index) {
    var base = LAYOUT.ledger.firstBaseline + index * LAYOUT.ledger.step;
    var flagY = base - 5;
    var flagX = LAYOUT.ledger.flagX;
    var row = svg('g', {
      id: 'ledger-' + stage.key,
      class: 'ledger-row',
      'data-state': 'todo'
    });

    row.appendChild(svg('rect', {
      class: 'ledger-mark',
      x: LAYOUT.ledger.markX,
      y: base - 23,
      width: LAYOUT.ledger.markW,
      height: LAYOUT.ledger.markH,
      rx: 1.5
    }));
    row.appendChild(svg('circle', { class: 'ledger-flag-todo', cx: flagX, cy: flagY, r: 6 }));
    row.appendChild(svg('circle', { class: 'ledger-flag-live', cx: flagX, cy: flagY, r: 5 }));
    row.appendChild(svg('path', {
      class: 'ledger-flag-done',
      d: 'M ' + (flagX - 4.5) + ' ' + flagY +
        ' L ' + (flagX - 1.5) + ' ' + (flagY + 3) +
        ' L ' + (flagX + 4.5) + ' ' + (flagY - 3.5)
    }));

    var name = svg('text', { class: 'ledger-name', x: LAYOUT.ledger.nameX, y: base });
    name.textContent = stage.name;
    row.appendChild(name);

    var median = svg('text', { class: 'ledger-median', x: LAYOUT.ledger.medianX, y: base });
    median.textContent = stage.median + ' ms';
    row.appendChild(median);

    var share = svg('text', { class: 'ledger-share', x: LAYOUT.ledger.shareX, y: base });
    share.textContent = '占全程 ' + shareText(stage);
    row.appendChild(share);

    document.getElementById('ledger').appendChild(row);
    return row;
  });

  /* ---------- 画一帧 ---------- */

  function stageIndexAt(t) {
    var found = 0;
    for (var i = 0; i < stages.length; i++) {
      if (t >= stages[i].from) {
        found = i;
      }
    }
    return found;
  }

  function paint(t) {
    var index = stageIndexAt(t);
    var stage = stages[index];

    meters.pct.textContent = Math.round(t / total * 100) + '%';
    meters.now.textContent = t >= total ? '装载完成' : stage.name;
    meters.count.textContent = '第 ' + (index + 1) + ' 段 / 共 ' + stages.length + ' 段';
    meters.clock.textContent = '累计 ' + Math.round(t) + ' ms / 总 ' + total + ' ms';

    for (var i = 0; i < rows.length; i++) {
      var item = stages[i];
      rows[i].setAttribute('data-state', t >= item.to ? 'done' : (t >= item.from ? 'live' : 'todo'));
    }
  }

  /* ---------- 时间轴 ---------- */

  var mode = 'paused';
  var painted = -1;

  function frame() {
    var t = animations[0].currentTime;
    if (t === null || t === undefined) {
      return 0;
    }
    return Math.min(total, Math.max(0, Number(t)));
  }

  function syncConsole() {
    note.textContent = mode === 'playing' ? '播放中' : (mode === 'finished' ? '已播完' : '已暂停');
    runBtn.disabled = mode === 'playing';
    holdBtn.disabled = mode !== 'playing';
  }

  /** 把全部动画一起暂停并定到 ms 毫秒，返回实际定到的毫秒数。 */
  function pin(ms) {
    var t = Math.min(total, Math.max(0, Number(ms) || 0));
    animations.forEach(function (item) {
      item.pause();
      item.currentTime = t;
    });
    return t;
  }

  function freezeAt(ms) {
    var t = pin(ms);
    mode = t >= total ? 'finished' : 'paused';
    paint(t);
    painted = t;
    syncConsole();
    return t;
  }

  function run() {
    if (mode === 'finished' || frame() >= total) {
      pin(0);
      paint(0);
      painted = 0;
    }
    animations.forEach(function (item) {
      item.play();
    });
    mode = 'playing';
    syncConsole();
  }

  function hold() {
    // 先读下这一帧的毫秒数，再把全部动画一起暂停并钉在这一帧上：
    // 这样读数区、阶段清单与图形在同一刻停住，不会各自差一帧。
    var t = frame();
    animations.forEach(function (item) {
      item.pause();
      item.currentTime = t;
    });
    mode = 'paused';
    paint(t);
    painted = t;
    syncConsole();
  }

  function zero() {
    pin(0);
    mode = 'paused';
    paint(0);
    painted = 0;
    syncConsole();
  }

  function tick() {
    if (mode === 'playing' && animations.every(function (item) { return item.playState === 'finished'; })) {
      mode = 'finished';
      syncConsole();
    }
    var t = frame();
    if (t !== painted) {
      paint(t);
      painted = t;
    }
    root.requestAnimationFrame(tick);
  }

  runBtn.addEventListener('click', run);
  holdBtn.addEventListener('click', hold);
  zeroBtn.addEventListener('click', zero);

  /* ---------- 提示框 ---------- */

  var glance = document.getElementById('glance');
  var glanceName = document.getElementById('glance-name');
  var glanceShare = document.getElementById('glance-share');
  var glanceMedian = document.getElementById('glance-median');
  var glanceSamples = document.getElementById('glance-samples');

  function showGlance(index) {
    var stage = stages[index];
    glanceName.textContent = stage.name;
    glanceShare.textContent = '占全程 ' + shareText(stage);
    glanceMedian.textContent = '中位耗时 ' + stage.median + ' ms';
    glanceSamples.textContent = '三次采样 ' + stage.samples.join(' · ') + ' ms';
    glance.hidden = false;

    var plateBox = plate.getBoundingClientRect();
    var first = bar.rails[0].getBoundingClientRect();
    var last = bar.rails[bar.rails.length - 1].getBoundingClientRect();
    var own = bar.rails[index].getBoundingClientRect();
    var size = glance.getBoundingClientRect();

    var barLeft = first.left - plateBox.left;
    var barRight = last.right - plateBox.left;
    var centre = own.left - plateBox.left + own.width / 2;
    var left = Math.max(barLeft, Math.min(centre - size.width / 2, barRight - size.width));
    var top = own.top - plateBox.top - LAYOUT.glanceGap - size.height;

    glance.style.left = left + 'px';
    glance.style.top = top + 'px';
  }

  function hideGlance() {
    glance.hidden = true;
  }

  bar.probes.forEach(function (probe, index) {
    probe.addEventListener('mouseenter', function () { showGlance(index); });
    probe.addEventListener('mouseleave', hideGlance);
    probe.addEventListener('focus', function () { showGlance(index); });
    probe.addEventListener('blur', hideGlance);
  });

  /* ---------- 对外接口与启动 ---------- */

  root.LoadFlow = {
    freezeAt: freezeAt,
    phase: function () { return mode; },
    frame: frame,
    total: total
  };

  freezeAt(0);
  root.requestAnimationFrame(tick);
})(window);
