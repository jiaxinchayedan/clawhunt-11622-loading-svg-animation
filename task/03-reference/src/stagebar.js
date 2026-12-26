/*
 * 11622 · 离线数据集装载进度 —— 阶段条。
 *
 * 四段条宽按各阶段中位耗时占总时长的比例分配，段间留缝；每段只在自己的时间窗里
 * 从 0 长到满宽，由 Web Animations API 驱动 rect 的宽度。条下方标出各段起点的累计
 * 毫秒与总时长；每段上叠一个与阶段段同大的按钮，作为悬停与键盘聚焦的热区。
 */
(function (root) {
  'use strict';

  var NS = 'http://www.w3.org/2000/svg';

  function node(name, attrs, parent) {
    var made = document.createElementNS(NS, name);
    Object.keys(attrs).forEach(function (key) {
      made.setAttribute(key, attrs[key]);
    });
    if (parent) {
      parent.appendChild(made);
    }
    return made;
  }

  /** 一段填充的关键帧：时间窗之前宽度为 0，窗内线性长到满宽，之后保持满宽。 */
  function frames(stage, width, total) {
    var full = width + 'px';
    var out = [{ width: '0px', offset: 0 }];
    if (stage.from > 0) {
      out.push({ width: '0px', offset: stage.from / total });
    }
    out.push({ width: full, offset: stage.to / total });
    if (stage.to < total) {
      out.push({ width: full, offset: 1 });
    }
    return out;
  }

  /**
   * 在 barGroup 里画四段轨道与填充，在 scaleGroup 里画刻度线与刻度文字，
   * 在 plate 里叠四个热区按钮。返回驱动填充的动画与各组元素。
   *
   * spec: { x, y, width, height, gap, radius, viewBox: { w, h } }
   */
  function build(barGroup, scaleGroup, plate, table, spec) {
    var total = table.total;
    var timing = { duration: total, fill: 'both', easing: 'linear' };
    var cursor = spec.x;
    var tickTop = spec.y + spec.height + 6;
    var tickBottom = spec.y + spec.height + 12;
    var labelY = spec.y + spec.height + 26;

    var rails = [];
    var fills = [];
    var probes = [];
    var tickLines = [];
    var tickLabels = [];
    var animations = [];

    table.stages.forEach(function (stage) {
      var width = stage.median / total * spec.width;

      rails.push(node('rect', {
        id: 'span-rail-' + stage.key,
        class: 'span-rail',
        x: cursor,
        y: spec.y,
        width: width,
        height: spec.height,
        rx: spec.radius
      }, barGroup));

      var fill = node('rect', {
        id: 'span-fill-' + stage.key,
        class: 'span-fill',
        x: cursor,
        y: spec.y,
        width: width,
        height: spec.height,
        rx: spec.radius
      }, barGroup);
      fills.push(fill);
      animations.push(fill.animate(frames(stage, width, total), timing));

      tickLines.push(node('line', {
        class: 'span-tick',
        x1: cursor,
        y1: tickTop,
        x2: cursor,
        y2: tickBottom
      }, scaleGroup));

      var label = node('text', {
        class: 'span-tick-label',
        x: cursor,
        y: labelY
      }, scaleGroup);
      label.textContent = stage.from + ' ms';
      tickLabels.push(label);

      var probe = document.createElement('button');
      probe.type = 'button';
      probe.className = 'span-probe';
      probe.id = 'probe-' + stage.key;
      probe.setAttribute('aria-label', stage.name + '阶段段');
      probe.style.left = (cursor / spec.viewBox.w * 100) + '%';
      probe.style.top = (spec.y / spec.viewBox.h * 100) + '%';
      probe.style.width = (width / spec.viewBox.w * 100) + '%';
      probe.style.height = (spec.height / spec.viewBox.h * 100) + '%';
      plate.appendChild(probe);
      probes.push(probe);

      cursor += width + spec.gap;
    });

    var right = cursor - spec.gap;
    tickLines.push(node('line', {
      class: 'span-tick',
      x1: right,
      y1: tickTop,
      x2: right,
      y2: tickBottom
    }, scaleGroup));
    var endLabel = node('text', {
      class: 'span-tick-label',
      x: right,
      y: labelY,
      'text-anchor': 'end'
    }, scaleGroup);
    endLabel.textContent = total + ' ms';
    tickLabels.push(endLabel);

    return {
      animations: animations,
      rails: rails,
      fills: fills,
      probes: probes,
      tickLines: tickLines,
      tickLabels: tickLabels,
      left: spec.x,
      right: right
    };
  }

  root.SpanPainter = { build: build };
})(window);
