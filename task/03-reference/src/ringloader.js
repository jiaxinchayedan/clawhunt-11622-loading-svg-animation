/*
 * 11622 · 离线数据集装载进度 —— 阶段耗时表与环形绘制模块。
 * 本文件由 tools/seedstages.py 合成（种子 20261225），请不要手改。
 * 耗时为合成示意值，不是任何真实接口的耗时。
 */
(function (root) {
  'use strict';

  var TABLE = {
    seed: 20261225,
    total: 6600,
    stages: [
      { key: "locate", name: "定位", median: 380, samples: [300, 380, 460], from: 0, to: 380 },
      { key: "pull", name: "拉取", median: 3280, samples: [3460, 3280, 3120], from: 380, to: 3660 },
      { key: "merge", name: "合并", median: 1040, samples: [1040, 1300, 1040], from: 3660, to: 4700 },
      { key: "write", name: "落盘", median: 1900, samples: [1900, 1900, 1820], from: 4700, to: 6600 }
    ]
  };

  var NS = 'http://www.w3.org/2000/svg';

  function node(name, attrs) {
    var made = document.createElementNS(NS, name);
    Object.keys(attrs).forEach(function (key) {
      made.setAttribute(key, attrs[key]);
    });
    return made;
  }

  /**
   * 在 host 里画出轨道圆、进度描边与游标，并返回驱动它们的 Web Animations 动画。
   * 描边从 12 点方向起笔：长度 = 进度 × 周长，整条描边同时顺时针转过 360° × 进度，
   * 因此游标落在 12 点方向顺时针 720° × 进度处；进度为 0 时游标不显示。
   */
  function build(host, spec) {
    var cx = spec.cx;
    var cy = spec.cy;
    var r = spec.r;
    var ring = 2 * Math.PI * r;

    var rail = node('circle', {
      id: 'dial-rail',
      class: 'dial-rail',
      cx: cx,
      cy: cy,
      r: r,
      'stroke-width': spec.width
    });
    var sweep = node('path', {
      id: 'dial-sweep',
      class: 'dial-sweep',
      'stroke-width': spec.width,
      d: 'M ' + cx + ' ' + (cy - r) +
        ' A ' + r + ' ' + r + ' 0 0 1 ' + cx + ' ' + (cy + r) +
        ' A ' + r + ' ' + r + ' 0 0 1 ' + cx + ' ' + (cy - r)
    });
    var head = node('g', { id: 'dial-head', class: 'dial-head' });
    var dot = node('circle', { id: 'dial-dot', class: 'dial-dot', cx: cx, cy: cy - r, r: spec.dot });
    head.appendChild(dot);
    host.appendChild(rail);
    host.appendChild(sweep);
    host.appendChild(head);

    var origin = cx + 'px ' + cy + 'px';
    sweep.style.transformOrigin = origin;
    head.style.transformOrigin = origin;

    var timing = { duration: TABLE.total, fill: 'both', easing: 'linear' };

    var sweepMotion = sweep.animate([
      { strokeDasharray: '0px ' + ring + 'px', transform: 'rotate(0deg)' },
      { strokeDasharray: ring + 'px ' + ring + 'px', transform: 'rotate(360deg)' }
    ], timing);

    var headMotion = head.animate([
      { transform: 'rotate(0deg)' },
      { transform: 'rotate(720deg)' }
    ], timing);

    var headReveal = head.animate([
      { opacity: 0, offset: 0 },
      { opacity: 1, offset: 0.0001 },
      { opacity: 1, offset: 1 }
    ], timing);

    return {
      animations: [sweepMotion, headMotion, headReveal],
      rail: rail,
      sweep: sweep,
      head: head,
      dot: dot
    };
  }

  root.LOAD_TABLE = TABLE;
  root.DialPainter = { build: build };
})(window);
