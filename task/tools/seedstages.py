#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合成 11622 的阶段耗时，并产出页面直接加载的环形模块。

产出两个文件（UTF-8 无 BOM、LF 换行，重复运行逐字节相同）：

    02-inputs/load_stages.csv       4 个阶段 × 3 次采样，字段 stage,label,attempt,ms
    03-reference/src/ringloader.js  阶段耗时表 + 环形（轨道圆、进度描边、游标）绘制模块

耗时不是任何真实接口的耗时：每个采样值都由种子 20261225 与阶段名、采样序号
经 SHA-256 派生，再落到该阶段的闭区间里，步长 20 ms。页面按每阶段三次采样的
中位数驱动。

用法：

    python tools/seedstages.py             写入仓库
    python tools/seedstages.py --dest DIR  写入 DIR（DIR 下要有 02-inputs/ 与 03-reference/src/）
    python tools/seedstages.py --audit     只在内存里重新合成并与磁盘逐字节比对，不写盘

--audit 全部一致时退出码 0，有任何一处不一致时退出码 1。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

SEED = 20261225
STEP = 20
ATTEMPTS = (1, 2, 3)

# (stage, label, 采样下限, 采样上限)，毫秒，闭区间，步长 STEP
SPANS = (
    ("locate", "定位", 300, 460),
    ("pull", "拉取", 2800, 3600),
    ("merge", "合并", 1000, 1400),
    ("write", "落盘", 1600, 2200),
)

CSV_RELATIVE = "02-inputs/load_stages.csv"
JS_RELATIVE = "03-reference/src/ringloader.js"

# 环形模块的源码片段：不含任何占位符，直接拼在耗时表之后
RING_MODULE = """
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
"""


def draw_ms(stage: str, attempt: int, low: int, high: int) -> int:
    """由种子、阶段名与采样序号派生一个采样值（毫秒）。"""
    slots = (high - low) // STEP + 1
    digest = hashlib.sha256("{}/{}/{}".format(SEED, stage, attempt).encode("utf-8")).digest()
    return low + (int.from_bytes(digest[:8], "big") % slots) * STEP


def build_table() -> dict:
    """返回 {seed, total, stages:[{key,name,median,samples,from,to}]}。"""
    stages = []
    cursor = 0
    for stage, label, low, high in SPANS:
        samples = [draw_ms(stage, attempt, low, high) for attempt in ATTEMPTS]
        median = sorted(samples)[len(samples) // 2]
        stages.append({
            "key": stage,
            "name": label,
            "median": median,
            "samples": samples,
            "from": cursor,
            "to": cursor + median,
        })
        cursor += median
    return {"seed": SEED, "total": cursor, "stages": stages}


def render_csv(table: dict) -> str:
    lines = ["stage,label,attempt,ms"]
    for item in table["stages"]:
        for index, attempt in enumerate(ATTEMPTS):
            lines.append("{},{},{},{}".format(
                item["key"], item["name"], attempt, item["samples"][index]))
    return "\n".join(lines) + "\n"


def render_js(table: dict) -> str:
    rows = []
    for item in table["stages"]:
        rows.append(
            "      {{ key: {key}, name: {name}, median: {median}, samples: {samples},"
            " from: {start}, to: {end} }}".format(
                key=json.dumps(item["key"]),
                name=json.dumps(item["name"], ensure_ascii=False),
                median=item["median"],
                samples=json.dumps(item["samples"]),
                start=item["from"],
                end=item["to"],
            )
        )
    head = [
        "/*",
        " * 11622 · 离线数据集装载进度 —— 阶段耗时表与环形绘制模块。",
        " * 本文件由 tools/seedstages.py 合成（种子 {}），请不要手改。".format(SEED),
        " * 耗时为合成示意值，不是任何真实接口的耗时。",
        " */",
        "(function (root) {",
        "  'use strict';",
        "",
        "  var TABLE = {",
        "    seed: {},".format(table["seed"]),
        "    total: {},".format(table["total"]),
        "    stages: [",
        ",\n".join(rows),
        "    ]",
        "  };",
    ]
    return "\n".join(head) + "\n" + RING_MODULE + "})(window);\n"


def write_outputs(root: Path, csv_text: str, js_text: str) -> None:
    for relative, text in ((CSV_RELATIVE, csv_text), (JS_RELATIVE, js_text)):
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)


def audit_outputs(root: Path, csv_text: str, js_text: str) -> bool:
    same = True
    for relative, text in ((CSV_RELATIVE, csv_text), (JS_RELATIVE, js_text)):
        target = root / relative
        try:
            on_disk = target.read_bytes()
        except OSError:
            on_disk = b""
        if on_disk != text.encode("utf-8"):
            same = False
            print("不一致：{}".format(relative))
    return same


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    parser = argparse.ArgumentParser(description="合成 11622 的阶段耗时与环形模块")
    parser.add_argument("--dest", metavar="DIR", help="写到 DIR 而不是仓库")
    parser.add_argument("--audit", action="store_true", help="只比对，不写盘")
    args = parser.parse_args(argv)

    root = Path(args.dest).resolve() if args.dest else Path(__file__).resolve().parent.parent
    table = build_table()
    csv_text = render_csv(table)
    js_text = render_js(table)
    medians = "/".join(str(item["median"]) for item in table["stages"])

    if args.audit:
        same = audit_outputs(root, csv_text, js_text)
        if same:
            print("逐字节一致：{}、{}（种子 {}；中位耗时 {} ms，合计 {} ms）".format(
                CSV_RELATIVE, JS_RELATIVE, SEED, medians, table["total"]))
        return 0 if same else 1

    write_outputs(root, csv_text, js_text)
    print("已写入：{}、{}（种子 {}；中位耗时 {} ms，合计 {} ms）".format(
        CSV_RELATIVE, JS_RELATIVE, SEED, medians, table["total"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
