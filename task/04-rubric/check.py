#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""11622 判定脚本：逐条判定 rubric.md 的 10 条判据与 6 条交付完整性断言。

用法（任意工作目录下都可以）：python 04-rubric/check.py

先跑 D1–D6（只看文件），再用 file:// 与本地服务两种打开方式各跑一遍
V1–V3、F1–F4、Q1–Q3（用 Playwright 驱动 Chromium，真点、真悬停、真播，再读页面上的实际值）。

期望值取自 01-brief/需求原文.md 的视觉规范表与 02-inputs/load_stages.csv；
实测值一律从浏览器里读：描边长度、朝向角、游标方位角、四段填充的渲染宽度、
刻度文本、提示框文本、百分比与累计时长文本、动画的 playState 与 currentTime。
时间轴用页面暴露的 window.LoadFlow.freezeAt(ms) 定位，定位的是 Web Animations API 的
currentTime，不读系统时间、不访问外网、不依赖本机绝对路径。

输出里不打印随时间变化的量（实播读到的毫秒数、随机端口、绝对路径、浏览器版本），
所以同一台机器、同一 Chromium 版本下重复运行，输出逐字节相同；换字体或换浏览器版本时，
打印的渲染宽度、方位角、间距等数值的末位可能变，判定结论不变。
"""
from __future__ import annotations

import csv
import math
import re
import subprocess
import sys
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # 缺 Playwright 时给出安装命令并以退出码 2 结束
    print("缺少 Playwright。请先执行：pip install playwright　然后：playwright install chromium")
    sys.exit(2)

HERE = Path(__file__).resolve().parent
TASK = HERE.parent
BRIEF = TASK / "01-brief" / "需求原文.md"
INPUTS = TASK / "02-inputs"
REF = TASK / "03-reference"
RUBRIC = HERE / "rubric.md"
LICENSE = TASK / "05-licenses" / "来源与授权.md"
SEEDER = TASK / "tools" / "seedstages.py"

VIEW_WIDE = {"width": 1280, "height": 800}
VIEW_NARROW = {"width": 1024, "height": 768}

# 合同写死的条目名、文件与口径
R_NAMES = {
    "R1": "环形描边随进度",
    "R2": "阶段条逐段填满",
    "R3": "播放与暂停冻结帧",
    "R4": "悬停提示",
    "R5": "百分比与阶段中位时长对得上",
    "R6": "构建与启动说明",
}
REQUIRED = [
    "01-brief/需求原文.md",
    "02-inputs/load_stages.csv",
    "02-inputs/参考图-终态.svg",
    "03-reference/index.html",
    "03-reference/src/ringloader.js",
    "03-reference/src/stagebar.js",
    "03-reference/src/pauseframe.js",
    "03-reference/assets/style.css",
    "03-reference/README.md",
    "04-rubric/rubric.md",
    "04-rubric/check.py",
    "05-licenses/来源与授权.md",
    "tools/seedstages.py",
]
CSV_FIELDS = ["stage", "label", "attempt", "ms"]
LICENSE_NAME = "本单样本许可"
LICENSE_SENTENCE = "授权委托方用于 AI 模型训练与评测，允许改写加工；样本仅供委托方评测与训练，不转售，不向第三方再分发。"
TOPIC_KEYS = ["加载动画", "Visual Coding SVG 与动画", "中等"]
START_COMMANDS = [
    "03-reference/index.html",
    "python -m http.server 4173 --directory 03-reference",
    "python 04-rubric/check.py",
]
INSTALL_COMMANDS = ["pip install playwright", "playwright install chromium"]
SEEDER_AUDIT_FLAG = "--audit"

# 需求原文 R1 写明的运动参数：起笔在 12 点方向，全程顺时针转一整圈；游标在描边前沿
RING_START_DEG = 0.0
RING_SWEEP_DEG = 360.0
HEAD_SWEEP_DEG = 720.0
DASH_TOLERANCE = 0.25
ANGLE_TOLERANCE = 0.02
HEAD_TOLERANCE = 0.05
FILL_TOLERANCE = 0.25
TIME_SPREAD_TOLERANCE = 0.5
TICK_TOLERANCE = 2.0
MIN_TEXT_CONTRAST = 4.5
MIN_ACCENT_CONTRAST = 3.0
MIN_TRACK_CONTRAST = 1.3
MIN_SIDE_MARGIN = 16.0

REGION_KEYS = ("ring", "meters", "ledger", "span", "scale", "console")


# ---------------------------------------------------------------------------
# 文本与数值小工具
# ---------------------------------------------------------------------------

def md_tables(text: str) -> list:
    """把 Markdown 里的表格切成 [{"head": [...], "rows": [[...], ...]}]。"""
    tables, block = [], []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("|") and stripped.endswith("|"):
            block.append([cell.strip() for cell in stripped[1:-1].split("|")])
            continue
        if len(block) >= 2:
            tables.append(block)
        block = []
    if len(block) >= 2:
        tables.append(block)
    out = []
    for item in tables:
        head = item[0]
        rows = [r for r in item[1:] if not all(re.fullmatch(r":?-{2,}:?", c) for c in r)]
        out.append({"head": head, "rows": rows})
    return out


def md_section(text: str, heading: str) -> str:
    """取标题为 heading 的小节正文，到下一个同级或更高级标题为止。"""
    level = len(heading) - len(heading.lstrip("#"))
    out, inside = [], False
    for line in text.splitlines():
        if line.strip() == heading:
            inside = True
            continue
        if inside:
            marks = len(line) - len(line.lstrip("#"))
            if line.startswith("#") and marks <= level:
                break
            out.append(line)
    return "\n".join(out)


def half_up(value: float) -> int:
    """与 JavaScript 的 Math.round 一致：四舍五入，.5 进位。"""
    return int(math.floor(value + 0.5))


def hex_to_rgb(value: str) -> str:
    v = value.lstrip("#")
    return "rgb({}, {}, {})".format(int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))


def parse_rgb(value: str) -> tuple:
    return tuple(float(x) for x in re.findall(r"[\d.]+", value)[:3])


def relative_luminance(rgb: tuple) -> float:
    def channel(c: float) -> float:
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(front: tuple, back: tuple) -> float:
    a, b = relative_luminance(front), relative_luminance(back)
    if a < b:
        a, b = b, a
    return (a + 0.05) / (b + 0.05)


def angle_gap(measured: float, expected: float) -> float:
    diff = abs((measured - expected) % 360)
    return min(diff, 360 - diff)


def boxes_overlap(a: dict, b: dict) -> bool:
    width = min(a["r"], b["r"]) - max(a["l"], b["l"])
    height = min(a["b"], b["b"]) - max(a["t"], b["t"])
    return width > 0.5 and height > 0.5


def box_gap(a: dict, b: dict) -> float:
    dx = max(0.0, max(a["l"], b["l"]) - min(a["r"], b["r"]))
    dy = max(0.0, max(a["t"], b["t"]) - min(a["b"], b["b"]))
    return math.hypot(dx, dy)


def px_number(value: str) -> float:
    """把 "16px" / "2" 这类取值读成数字。"""
    found = re.findall(r"-?[\d.]+", value or "")
    return float(found[0]) if found else float("nan")


class Report:
    def __init__(self) -> None:
        self.total = 0
        self.failed = 0

    def add(self, ok: bool, code: str, name: str, measured: str) -> None:
        self.total += 1
        if not ok:
            self.failed += 1
        print(f"{'PASS' if ok else 'FAIL'}  {code}  {name}  {measured}", flush=True)


# ---------------------------------------------------------------------------
# 载入期望值
# ---------------------------------------------------------------------------

def load_env() -> dict:
    env = {
        "brief": BRIEF.read_text(encoding="utf-8") if BRIEF.is_file() else "",
        "rubric": RUBRIC.read_text(encoding="utf-8") if RUBRIC.is_file() else "",
        "license": LICENSE.read_text(encoding="utf-8") if LICENSE.is_file() else "",
        "spec": {},
        "stages": [],
        "total": 0,
        "csv_fields": [],
        "csv_rows": 0,
        "criteria": [],
        "structure": [],
        "mapping": [],
    }
    for table in md_tables(env["brief"]):
        if table["head"] == ["项", "取值"]:
            for row in table["rows"]:
                if len(row) >= 2:
                    env["spec"][row[0]] = row[1]
    csv_path = INPUTS / "load_stages.csv"
    if csv_path.is_file():
        with open(csv_path, encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            env["csv_fields"] = list(reader.fieldnames or [])
            order = []
            buckets = {}
            for row in reader:
                env["csv_rows"] += 1
                key = row["stage"]
                if key not in buckets:
                    buckets[key] = {"stage": key, "label": row["label"], "samples": []}
                    order.append(key)
                buckets[key]["samples"].append((int(row["attempt"]), int(row["ms"])))
            start = 0
            for key in order:
                item = buckets[key]
                values = [ms for _attempt, ms in item["samples"]]
                median = sorted(values)[len(values) // 2]
                item["values"] = values
                item["attempts"] = [attempt for attempt, _ms in item["samples"]]
                item["median"] = median
                item["start"] = start
                item["end"] = start + median
                start += median
                env["stages"].append(item)
            env["total"] = start
    for table in md_tables(env["rubric"]):
        head = table["head"]
        if head[:2] == ["编号", "判据"]:
            env["criteria"] = table["rows"]
        elif head[:2] == ["编号", "断言"]:
            env["structure"] = table["rows"]
        elif head[:2] == ["需求", "条目名"]:
            env["mapping"] = table["rows"]
    return env


def prepare(env: dict) -> dict:
    """把规范表里的长度换算成数值，供各断言使用。"""
    spec = env["spec"]
    env["spec_total_width"] = float(spec.get("阶段条总宽", "0"))
    env["spec_radius"] = float(spec.get("环形半径", "0"))
    env["spec_stroke"] = float(spec.get("环形线宽", "0"))
    env["spec_bar_height"] = float(spec.get("阶段条高", "0"))
    env["spec_gap"] = float(spec.get("段间留缝", "0"))
    return env


# ---------------------------------------------------------------------------
# D1–D6：交付完整性
# ---------------------------------------------------------------------------

def reference_shape() -> tuple:
    """解析参考图，返回 (是否含环形与描边, 阶段条段数)。"""
    import xml.etree.ElementTree as ET

    path = INPUTS / "参考图-终态.svg"
    if not path.is_file():
        return False, 0
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return False, 0
    ring = False
    arc = False
    segments = 0
    for el in root.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "circle" and el.get("r") == "100" and el.get("fill") == "none":
            ring = True
        if tag == "path" and "A 100 100" in (el.get("d") or ""):
            arc = True
        if tag == "rect" and el.get("height") == "14":
            segments += 1
    return ring and arc, segments


def d1(env: dict):
    missing = [rel for rel in REQUIRED if not (TASK / rel).is_file()]
    stages = env["stages"]
    shape_ok = (
        env["csv_fields"] == CSV_FIELDS
        and env["csv_rows"] == 12
        and len(stages) == 4
        and all(s["attempts"] == [1, 2, 3] for s in stages)
        and all(len(s["values"]) == 3 for s in stages)
    )
    has_ring, segments = reference_shape()
    ok = not missing and shape_ok and has_ring and segments == 4
    measured = (
        f"合同点名的 {len(REQUIRED) - len(missing)}/{len(REQUIRED)} 个文件齐全；"
        f"CSV {len(env['csv_fields'])} 个字段、{env['csv_rows']} 个数据行、{len(stages)} 个阶段各 3 次采样；"
        f"参考图{'含半径 100 的环形与 ' + str(segments) + ' 段阶段条' if has_ring and segments == 4 else '缺环形或阶段条不是 4 段'}"
    )
    if missing:
        measured += "；缺 " + "、".join(missing)
    return ok, measured


def d2(env: dict):
    found = dict(re.findall(r"^### (R[1-6]) (.+)$", env["brief"], re.M))
    rows = env["criteria"]
    covered, unknown = set(), set()
    for row in rows:
        tokens = re.findall(r"R[1-6]", row[2]) if len(row) > 2 else []
        covered.update(tokens)
        unknown.update(t for t in tokens if t not in found)
    uncovered = sorted(set(R_NAMES) - covered)
    ids = [row[0] for row in rows if row]
    groups = {
        "视觉": sum(1 for i in ids if re.fullmatch(r"V\d", i)),
        "功能": sum(1 for i in ids if re.fullmatch(r"F\d", i)),
        "定量": sum(1 for i in ids if re.fullmatch(r"Q\d", i)),
    }
    complete = sum(1 for row in rows if len(row) >= 6 and all(row[:6]) and row[5] == row[0])

    mapping = env["mapping"]
    map_ids = [row[0] for row in mapping if row]
    map_ok = map_ids == ["R1", "R2", "R3", "R4", "R5", "R6"]
    map_refs = set()
    map_unknown = set()
    for row in mapping:
        if len(row) < 3:
            continue
        for token in re.findall(r"[VFQ]\d", row[2]):
            map_refs.add(token)
            if token not in ids:
                map_unknown.add(token)
    map_ok = map_ok and not map_unknown and map_refs == set(ids)

    ok = (
        found == R_NAMES
        and not uncovered
        and not unknown
        and groups == {"视觉": 3, "功能": 4, "定量": 3}
        and len(rows) == 10
        and complete == 10
        and map_ok
    )
    measured = (
        f"需求条目 {sum(1 for k in R_NAMES if found.get(k) == R_NAMES[k])}/6 名称与合同一致；"
        f"判据 {len(rows)} 条覆盖 {len(covered)}/6 条需求、判据里不存在的需求 {len(unknown)} 条；"
        f"分组 视觉 {groups['视觉']} / 功能 {groups['功能']} / 定量 {groups['定量']}；"
        f"四要素齐全 {complete}/10；对照表 {len(map_ids)}/6 行且引用的判据都存在"
    )
    if uncovered:
        measured += "；未覆盖 " + " ".join(uncovered)
    return ok, measured


def d3(env: dict):
    files = sorted(
        p.relative_to(TASK).as_posix()
        for base in ("02-inputs", "03-reference")
        for p in (TASK / base).rglob("*")
        if p.is_file()
    )
    entries = {}
    for table in md_tables(env["license"]):
        if table["head"][:3] == ["路径", "来源", "许可"]:
            for row in table["rows"]:
                if len(row) >= 3:
                    entries[row[0].strip().strip("`")] = (row[1], row[2])
    listed = [rel for rel in files if rel in entries and entries[rel][1] == LICENSE_NAME and entries[rel][0]]
    has_sentence = LICENSE_SENTENCE in env["license"]
    no_cc = "cc by" not in env["license"].lower()
    ok = len(listed) == len(files) and bool(files) and has_sentence and no_cc
    measured = (
        f"素材文件 {len(listed)}/{len(files)} 个有条目且许可列是「{LICENSE_NAME}」；"
        f"授权声明原句{'在' if has_sentence else '缺'}；CC BY {'没出现' if no_cc else '出现'}"
    )
    return ok, measured


def d4(env: dict):
    topic = md_section(env["brief"], "## 选题")
    topic_ok = all(key in topic for key in TOPIC_KEYS)
    index = REF / "index.html"
    match = re.search(r"<title>(.*?)</title>", index.read_text(encoding="utf-8")) if index.is_file() else None
    title = match.group(1) if match else ""
    title_ok = all(key in title for key in TOPIC_KEYS)
    ok = topic_ok and title_ok
    measured = (
        f"选题段{'含' if topic_ok else '缺'} 加载动画 / Visual Coding SVG 与动画 / 中等；"
        f"页面标题{'含' if title_ok else '缺'}这三处"
    )
    return ok, measured


def d5(env: dict):
    proc = subprocess.run(
        [sys.executable, str(SEEDER), SEEDER_AUDIT_FLAG],
        cwd=str(TASK), capture_output=True, text=True, encoding="utf-8",
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    ok = proc.returncode == 0
    measured = f"seedstages.py {SEEDER_AUDIT_FLAG} 退出码 {proc.returncode}：{lines[-1] if lines else '（无输出）'}"
    return ok, measured


def d6(env: dict):
    readme_path = REF / "README.md"
    readme = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""
    r6 = md_section(env["brief"], "### R6 构建与启动说明")
    in_readme = sum(1 for cmd in START_COMMANDS if cmd in readme)
    in_r6 = sum(1 for cmd in START_COMMANDS if cmd in r6)
    ok = in_readme == 3 and in_r6 == 3 and "双击" in readme and "双击" in r6
    measured = f"README 写明 {in_readme}/3 条命令、R6 写明 {in_r6}/3 条命令，两处都写了双击启动"
    return ok, measured


STRUCTURE_ASSERTIONS = [("D1", d1), ("D2", d2), ("D3", d3), ("D4", d4), ("D5", d5), ("D6", d6)]


# ---------------------------------------------------------------------------
# 浏览器会话
# ---------------------------------------------------------------------------

class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


class QuietServer(ThreadingHTTPServer):
    """本机并行跑多个判定脚本时，把监听队列放大，免得并发连接被丢。"""

    request_queue_size = 128
    daemon_threads = True


def start_server(directory: Path) -> ThreadingHTTPServer:
    handler = partial(QuietHandler, directory=str(directory))
    server = QuietServer(("127.0.0.1", 0), handler)  # 端口 0：让系统挑一个空闲端口
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class BrowserUnavailable(Exception):
    """Chromium 起不来时抛给主流程，用来给该方式的页面断言各打一条 FAIL。"""


class Session:
    """一种打开方式下的浏览器会话；每个断言用独立上下文，互不污染。"""

    def __init__(self, pw, mode: str, base: str) -> None:
        self.mode = mode
        self.base = base
        self.pages = 0
        self.console_errors = []
        self.external = []
        self.failed = []
        self.bitmaps = 0
        try:
            self.browser = pw.chromium.launch(timeout=60000)
        except Exception as exc:  # 起不来就交给主流程按 FAIL 记，不抛 traceback
            raise BrowserUnavailable(f"{type(exc).__name__}: {exc}") from None

    def _on_request(self, request) -> None:
        url = request.url
        if url.startswith(("data:", "blob:")) or url.startswith(self.base):
            return
        self.external.append(unquote(url)[:80])

    def open(self, ctx, path: str = "index.html"):
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.set_default_navigation_timeout(60000)
        self.pages += 1
        page.on("console", lambda msg: self.console_errors.append(f"{msg.type} {msg.text}") if msg.type == "error" else None)
        page.on("pageerror", lambda err: self.console_errors.append(f"pageerror {err}"))
        page.on("request", self._on_request)
        page.on("requestfailed", lambda req: self.failed.append(unquote(req.url)[:80]))
        page.goto(self.base + path, wait_until="load")
        self.bitmaps += page.evaluate(
            "document.querySelectorAll('canvas, img, image, video, picture').length")
        return page


# ---------------------------------------------------------------------------
# 页面里用到的取数脚本
# ---------------------------------------------------------------------------

JS_SNAP = """() => {
  const svg = document.getElementById('plate-svg');
  const vb = svg.getAttribute('viewBox').trim().split(/[ ,]+/).map(Number);
  const scale = svg.getBoundingClientRect().width / vb[2];
  const unit = (v) => v / scale;
  const sweep = document.getElementById('dial-sweep');
  const cs = getComputedStyle(sweep);
  const dash = parseFloat(cs.strokeDasharray);
  const m = cs.transform.match(/matrix\\(([^)]+)\\)/);
  let angle = 0;
  if (m) {
    const p = m[1].split(',').map(Number);
    angle = Math.atan2(p[1], p[0]) * 180 / Math.PI;
  }
  const railBox = document.getElementById('dial-rail').getBoundingClientRect();
  const dotBox = document.getElementById('dial-dot').getBoundingClientRect();
  const dx = dotBox.left + dotBox.width / 2 - (railBox.left + railBox.width / 2);
  const dy = dotBox.top + dotBox.height / 2 - (railBox.top + railBox.height / 2);
  const azimuth = Math.atan2(dx, -dy) * 180 / Math.PI;
  const headOpacity = parseFloat(getComputedStyle(document.getElementById('dial-head')).opacity);
  const width = (el) => unit(el.getBoundingClientRect().width);
  return {
    scale: scale,
    dash: isNaN(dash) ? null : dash,
    angle: angle,
    azimuth: azimuth,
    headOpacity: headOpacity,
    fills: [...document.querySelectorAll('.span-fill')].map(width),
    rails: [...document.querySelectorAll('.span-rail')].map(width),
    pct: document.getElementById('meters-pct').textContent.trim(),
    now: document.getElementById('meters-now').textContent.trim(),
    count: document.getElementById('meters-count').textContent.trim(),
    clock: document.getElementById('meters-clock').textContent.trim(),
    note: document.getElementById('console-note').textContent.trim(),
    runDisabled: document.getElementById('console-run').disabled,
    holdDisabled: document.getElementById('console-hold').disabled,
    anims: document.getAnimations().map((a) => ({ state: a.playState, t: Number(a.currentTime) }))
  };
}"""

JS_REGIONS = """() => {
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return { l: r.left, t: r.top, r: r.right, b: r.bottom };
  };
  const rail = document.getElementById('dial-rail');
  const half = parseFloat(getComputedStyle(rail).strokeWidth) / 2;
  const ring = box(rail);
  return {
    ring: { l: ring.l - half, t: ring.t - half, r: ring.r + half, b: ring.b + half },
    meters: box(document.getElementById('meters')),
    ledger: box(document.getElementById('ledger')),
    span: box(document.getElementById('span')),
    scale: box(document.getElementById('scale')),
    console: box(document.getElementById('console')),
    sheet: box(document.querySelector('.sheet')),
    rails: [...document.querySelectorAll('.span-rail')].map(box),
    tickLabels: [...document.querySelectorAll('.span-tick-label')].map(box),
    tickTexts: [...document.querySelectorAll('.span-tick-label')].map((el) => el.textContent.trim()),
    viewport: { w: window.innerWidth, h: window.innerHeight },
    overflow: document.documentElement.scrollWidth - window.innerWidth
  };
}"""

JS_STYLES = """() => {
  const svg = document.getElementById('plate-svg');
  const vb = svg.getAttribute('viewBox').trim().split(/[ ,]+/).map(Number);
  const scale = svg.getBoundingClientRect().width / vb[2];
  const unit = (v) => v / scale;
  const one = (sel) => document.querySelector(sel);
  const cs = (el) => getComputedStyle(el);
  const rails = [...document.querySelectorAll('.span-rail')].map((el) => {
    const r = el.getBoundingClientRect();
    const style = cs(el);
    return {
      l: unit(r.left),
      w: unit(r.width),
      h: unit(r.height),
      rx: style.rx && style.rx !== 'auto' ? style.rx : el.getAttribute('rx')
    };
  });
  const railBox = one('#dial-rail').getBoundingClientRect();
  const sweepBox = one('#dial-sweep').getBoundingClientRect();
  return {
    scale: scale,
    bodyBg: cs(document.body).backgroundColor,
    slabBg: cs(one('#glance')).backgroundColor,
    btnBg: cs(one('#console-run')).backgroundColor,
    tickStroke: cs(one('.span-tick')).stroke,
    btnBorder: cs(one('#console-run')).borderTopColor,
    railStroke: cs(one('#dial-rail')).stroke,
    barRailPaint: [...new Set([...document.querySelectorAll('.span-rail')].map((el) => cs(el).fill))],
    sweepStroke: cs(one('#dial-sweep')).stroke,
    barFillPaint: [...new Set([...document.querySelectorAll('.span-fill')].map((el) => cs(el).fill))],
    markPaint: cs(one('.ledger-mark')).fill,
    inkFill: cs(one('#meters-pct')).fill,
    ink2Fill: cs(one('#meters-now')).fill,
    ink2Html: cs(one('.masthead-lede')).color,
    ink3Fill: cs(one('.span-tick-label')).fill,
    railWidth: cs(one('#dial-rail')).strokeWidth,
    sweepWidth: cs(one('#dial-sweep')).strokeWidth,
    sweepFill: cs(one('#dial-sweep')).fill,
    sweepCap: cs(one('#dial-sweep')).strokeLinecap,
    railDiameter: unit(railBox.width),
    sweepDiameter: unit(sweepBox.width),
    rails: rails,
    pctFont: cs(one('#meters-pct')).fontSize,
    nowFont: cs(one('#meters-now')).fontSize,
    tickFont: cs(one('.span-tick-label')).fontSize,
    nameFont: cs(one('.ledger-name')).fontSize,
    titleFont: cs(one('.masthead-title')).fontSize,
    btnRadius: cs(one('#console-run')).borderRadius,
    fontFamily: cs(document.body).fontFamily
  };
}"""

JS_TEXT = """() => {
  const out = [];
  const seen = new Set();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let node;
  while ((node = walker.nextNode())) {
    const value = node.nodeValue.trim();
    if (!value) continue;
    const el = node.parentElement;
    if (!el || seen.has(el)) continue;
    seen.add(el);
    if (el.closest('script, style, noscript, [hidden], [aria-hidden="true"]')) continue;
    const style = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    if (style.visibility === 'hidden' || style.display === 'none' || r.width === 0 || r.height === 0) continue;
    const isSvg = el.namespaceURI === 'http://www.w3.org/2000/svg';
    let bg = '';
    let p = el;
    while (p) {
      const c = getComputedStyle(p).backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') { bg = c; break; }
      p = p.parentElement;
    }
    out.push({
      text: value.slice(0, 14),
      color: isSvg ? style.fill : style.color,
      bg: bg || getComputedStyle(document.body).backgroundColor
    });
  }
  return out;
}"""

JS_LEDGER = """() => [...document.querySelectorAll('.ledger-row')].map((row) => ({
  name: row.querySelector('.ledger-name').textContent.trim(),
  median: row.querySelector('.ledger-median').textContent.trim(),
  share: row.querySelector('.ledger-share').textContent.trim(),
  state: row.getAttribute('data-state')
}))"""

JS_TIP = """() => {
  const tip = document.getElementById('glance');
  const r = tip.getBoundingClientRect();
  return {
    hidden: tip.hidden,
    name: document.getElementById('glance-name').textContent.trim(),
    share: document.getElementById('glance-share').textContent.trim(),
    median: document.getElementById('glance-median').textContent.trim(),
    samples: document.getElementById('glance-samples').textContent.trim(),
    text: tip.innerText.replace(/\\s+/g, ' ').trim(),
    box: { l: r.left, t: r.top, r: r.right, b: r.bottom }
  };
}"""

JS_CLICK_READ = """(selector) => {
  document.querySelector(selector).click();
  return {
    t: window.LoadFlow.frame(),
    phase: window.LoadFlow.phase(),
    pct: document.getElementById('meters-pct').textContent.trim(),
    note: document.getElementById('console-note').textContent.trim()
  };
}"""


# ---------------------------------------------------------------------------
# 页面操作小工具
# ---------------------------------------------------------------------------

def freeze(page, ms: float) -> None:
    page.evaluate("(ms) => window.LoadFlow.freezeAt(ms)", ms)


def snap(page) -> dict:
    return page.evaluate(JS_SNAP)


def stage_times(env: dict) -> list:
    """每个阶段的起点、中点、终点，共 12 个时刻。"""
    times = []
    for stage in env["stages"]:
        times.extend([stage["start"], (stage["start"] + stage["end"]) / 2, stage["end"]])
    return times


def expected_fills(env: dict, t: float) -> list:
    """按时间轴时间算出四条填充应有的宽度（viewBox 单位）。"""
    out = []
    for stage in env["stages"]:
        full = stage["median"] / env["total"] * env["spec_total_width"]
        if t >= stage["end"]:
            out.append(full)
        elif t <= stage["start"]:
            out.append(0.0)
        else:
            out.append((t - stage["start"]) / stage["median"] * full)
    return out


def share_text(stage: dict, total: int) -> str:
    return "{:.1f}%".format(stage["median"] / total * 100)


PHASE_NAMES = {"playing": "播放中", "paused": "已暂停", "finished": "已播完"}


def phase_name(value: str) -> str:
    return PHASE_NAMES.get(value, value)


def real_pause(page, floor_ms: float, start=None, attempts: int = 3) -> bool:
    """真点播放、等时间轴走过 floor_ms 后真点暂停；确实停在暂停时返回 True。

    start 是把时间轴摆到起点的动作，缺省是真点「重置」。机器很忙时暂停键可能来不及点
    （动画先播完、按钮已禁用），这时整段重来；三次都点不上才返回 False，由调用方记 FAIL。
    """
    for _ in range(attempts):
        if start is None:
            page.click("#console-zero")
        else:
            start()
        page.click("#console-run")
        try:
            page.wait_for_function(
                "() => window.LoadFlow.frame() >= {}".format(floor_ms), timeout=10000)
            page.click("#console-hold", timeout=8000)
        except Exception:
            continue
        if page.evaluate("() => window.LoadFlow.phase()") == "paused":
            return True
    return False


# ---------------------------------------------------------------------------
# V1–V3：视觉
# ---------------------------------------------------------------------------

def region_report(regions: dict, data: dict, need_margin: bool) -> tuple:
    """返回 (是否合格, 文字片段列表)。"""
    view = regions["viewport"]
    problems = []
    inside = all(
        regions[key] is not None
        and regions[key]["l"] >= -0.5
        and regions[key]["t"] >= -0.5
        and regions[key]["r"] <= view["w"] + 0.5
        and regions[key]["b"] <= view["h"] + 0.5
        for key in REGION_KEYS
    )
    if not inside:
        problems.append("有区域越出视口")
    overlaps = [
        f"{a}×{b}"
        for index, a in enumerate(REGION_KEYS)
        for b in REGION_KEYS[index + 1:]
        if boxes_overlap(regions[a], regions[b])
    ]
    if overlaps:
        problems.append("相交：" + "、".join(overlaps))
    if regions["overflow"] > 0.5:
        problems.append(f"横向溢出 {regions['overflow']:.0f}px")
    dash = data["dash"] or 0.0
    if dash <= 0:
        problems.append("描边长度为 0")
    margin = None
    if need_margin:
        sheet = regions["sheet"]
        margin = min(sheet["l"], view["w"] - sheet["r"])
        if margin < MIN_SIDE_MARGIN:
            problems.append(f"内容贴边（左右留白 {margin:.0f}px）")
    parts = [
        f"横向溢出 {regions['overflow']:.0f}px",
        f"{len(REGION_KEYS)} 个区域{'都' if inside else '未全部'}落在视口内",
        f"{len(REGION_KEYS) * (len(REGION_KEYS) - 1) // 2} 组两两{'不相交' if not overlaps else '相交'}",
        f"描边长 {dash:.2f}px",
    ]
    if margin is not None:
        parts.append(f"左右各留 {margin:.0f}px")
    return not problems, parts


def v1(session: Session, ctx, env: dict):
    page = session.open(ctx)
    freeze(page, env["total"])
    wide = page.evaluate(JS_REGIONS)
    wide_data = snap(page)
    ok_wide, parts_wide = region_report(wide, wide_data, False)

    narrow_ctx = session.browser.new_context(viewport=VIEW_NARROW)
    try:
        page2 = session.open(narrow_ctx)
        freeze(page2, env["total"])
        narrow = page2.evaluate(JS_REGIONS)
        narrow_data = snap(page2)
    finally:
        narrow_ctx.close()
    ok_narrow, parts_narrow = region_report(narrow, narrow_data, True)

    ok = ok_wide and ok_narrow
    measured = (
        f"1280×800：{'、'.join(parts_wide)}；"
        f"1024×768：{'、'.join(parts_narrow)}"
    )
    return ok, measured


def v2(session: Session, ctx, env: dict):
    spec = env["spec"]
    page = session.open(ctx)
    freeze(page, env["total"])
    st = page.evaluate(JS_STYLES)
    problems = []
    checked = 0

    def expect(label: str, actual, expected, tolerance: float = None) -> None:
        nonlocal checked
        checked += 1
        if isinstance(actual, (list, tuple)) or isinstance(expected, (list, tuple)):
            left = list(actual) if isinstance(actual, (list, tuple)) else [actual]
            right = list(expected) if isinstance(expected, (list, tuple)) else [expected]
            bad = len(left) != len(right)
            if not bad:
                for got, want in zip(left, right):
                    if tolerance is None:
                        if got != want:
                            bad = True
                            break
                    elif abs(float(got) - float(want)) > tolerance:
                        bad = True
                        break
            if bad:
                problems.append(f"{label}={actual}（应为 {expected}）")
            return
        if tolerance is None:
            if actual != expected:
                problems.append(f"{label}={actual}（应为 {expected}）")
        elif abs(float(actual) - float(expected)) > tolerance:
            problems.append(f"{label}={actual}（应为 {expected}）")

    def rgb(name: str) -> str:
        return hex_to_rgb(spec[name])

    expect("页面底色", st["bodyBg"], rgb("页面底色"))
    expect("面板底色", [st["slabBg"], st["btnBg"]], [rgb("面板底色"), rgb("面板底色")])
    expect("细线色", [st["tickStroke"], st["btnBorder"]], [rgb("细线色"), rgb("细线色")])
    expect("轨道色", [st["railStroke"], st["barRailPaint"]], [rgb("轨道色"), [rgb("轨道色")]])
    expect("强调色", [st["sweepStroke"], st["barFillPaint"], st["markPaint"]],
           [rgb("强调色"), [rgb("强调色")], rgb("强调色")])
    expect("文字色", st["inkFill"], rgb("文字色"))
    expect("次要文字色", [st["ink2Fill"], st["ink2Html"]], [rgb("次要文字色"), rgb("次要文字色")])
    expect("弱文字色", st["ink3Fill"], rgb("弱文字色"))
    expect("环形半径", st["railDiameter"] / 2, env["spec_radius"], 0.5)
    expect("环形线宽", [st["sweepWidth"], st["railWidth"]], [f"{spec['环形线宽']}px", f"{spec['环形线宽']}px"])
    expect("阶段条总宽", sum(item["w"] for item in st["rails"]), env["spec_total_width"], 0.5)
    expect("阶段条高", [item["h"] for item in st["rails"]], [env["spec_bar_height"]] * len(st["rails"]), 0.5)
    gaps = [
        st["rails"][i + 1]["l"] - (st["rails"][i]["l"] + st["rails"][i]["w"])
        for i in range(len(st["rails"]) - 1)
    ]
    expect("段间留缝", gaps, [env["spec_gap"]] * len(gaps), 0.5)
    expect("阶段条圆角", [px_number(item["rx"]) for item in st["rails"]],
           [float(spec["阶段条圆角"])] * len(st["rails"]))
    expect("百分比字号", st["pctFont"], spec["百分比字号"])
    expect("当前阶段名字号", st["nowFont"], spec["当前阶段名字号"])
    expect("阶段条标注字号", st["tickFont"], spec["阶段条标注字号"])
    expect("阶段清单名称字号", st["nameFont"], spec["阶段清单名称字号"])
    expect("页面标题字号", st["titleFont"], spec["页面标题字号"])
    expect("控件圆角", st["btnRadius"], f"{spec['控件圆角']}px")

    extras = []
    if st["sweepFill"] != "none":
        extras.append("描边有填充")
    if st["sweepCap"] != "butt":
        extras.append("线帽不是平头")
    if abs(st["sweepDiameter"] - 2 * env["spec_radius"]) > 0.5:
        extras.append(f"描边外接框 {st['sweepDiameter']:.2f}")

    css = re.sub(r"/\*.*?\*/", "", (REF / "assets" / "style.css").read_text(encoding="utf-8"), flags=re.S)
    font_ok = st["fontFamily"].strip().startswith("system-ui")
    css_ok = "@font-face" not in css and "url(" not in css
    if not font_ok:
        extras.append("字体族不是 system-ui 开头")
    if not css_ok:
        extras.append("样式表里有 @font-face 或 url()")

    body_rgb = parse_rgb(st["bodyBg"])
    accent_ratio = contrast(parse_rgb(rgb("强调色")), body_rgb)
    track_ratio = contrast(parse_rgb(rgb("轨道色")), body_rgb)
    if accent_ratio < MIN_ACCENT_CONTRAST:
        problems.append(f"强调色对比度 {accent_ratio:.2f}:1")
    if track_ratio < MIN_TRACK_CONTRAST:
        problems.append(f"轨道色对比度 {track_ratio:.2f}:1")

    texts = page.evaluate(JS_TEXT)
    page.hover(f"#probe-{env['stages'][1]['stage']}")
    texts += page.evaluate(JS_TEXT)
    worst = None
    for item in texts:
        ratio = contrast(parse_rgb(item["color"]), parse_rgb(item["bg"]))
        if worst is None or ratio < worst[0]:
            worst = (ratio, item["text"])
        if ratio < MIN_TEXT_CONTRAST:
            problems.append(f"「{item['text']}」对比度 {ratio:.2f}:1")

    ledger = page.evaluate(JS_LEDGER)
    ledger_ok = len(ledger) == len(env["stages"])
    if ledger_ok:
        for row, stage in zip(ledger, env["stages"]):
            if row["name"] != stage["label"] or row["median"] != f"{stage['median']} ms":
                ledger_ok = False
            if row["share"] != "占全程 " + share_text(stage, env["total"]):
                ledger_ok = False
            if row["state"] != "done":
                ledger_ok = False
    if not ledger_ok:
        problems.append("阶段清单的阶段名或中位耗时与 CSV 不一致")

    ok = not problems and not extras
    wrong = len([p for p in problems if "（应为" in p])
    measured = (
        f"规范取值 {checked - wrong}/{checked} 项一致"
        f"（另：描边无填充、平头线帽{'，都对' if not extras else '有偏差'}）；"
        f"清单 {len(ledger)}/{len(env['stages'])} 行的阶段名、中位耗时、占全程比例与 CSV 一致；"
        f"{len(texts)} 段文字最低对比度 {worst[0]:.2f}:1（「{worst[1]}」）；"
        f"强调色 {accent_ratio:.2f}:1、轨道色 {track_ratio:.2f}:1；"
        f"字体族{'以 system-ui 开头' if font_ok else '不是'}，样式表{'无' if css_ok else '有'} @font-face 与 url()"
    )
    if problems:
        measured += "；问题：" + "；".join(problems[:3])
    if extras:
        measured += "；偏差：" + "、".join(extras[:3])
    return ok, measured


def v3(session: Session, ctx, env: dict):
    page = session.open(ctx)
    stage = env["stages"][1]
    freeze(page, (stage["start"] + stage["end"]) / 2)
    regions = page.evaluate(JS_REGIONS)
    view = regions["viewport"]
    bar_left = min(t["l"] for t in regions["rails"])
    bar_right = max(t["r"] for t in regions["rails"])
    targets = [regions[key] for key in REGION_KEYS]
    targets += regions["rails"] + regions["tickLabels"]
    problems = []
    gaps = []
    for item in env["stages"]:
        page.hover(f"#probe-{item['stage']}")
        tip = page.evaluate(JS_TIP)
        box = tip["box"]
        if tip["hidden"]:
            problems.append(f"{item['label']} 提示框没弹出")
            continue
        if box["l"] < -0.5 or box["t"] < -0.5 or box["r"] > view["w"] + 0.5 or box["b"] > view["h"] + 0.5:
            problems.append(f"{item['label']} 提示框越出视口")
        if box["l"] < bar_left - 0.5 or box["r"] > bar_right + 0.5:
            problems.append(f"{item['label']} 提示框超出阶段条左右边界")
        for target in targets:
            if boxes_overlap(box, target):
                problems.append(f"{item['label']} 提示框压住了别的区域")
            gaps.append(box_gap(box, target))
    ok = not problems
    measured = (
        f"4 个提示框{'都在视口内、不超出阶段条左右边界' if not problems else '有问题'}；"
        f"与 {len(targets)} 个区域都不相交，最小间距 {min(gaps):.1f}px"
    )
    if problems:
        measured += "；问题：" + "、".join(sorted(set(problems))[:3])
    return ok, measured


# ---------------------------------------------------------------------------
# F1–F4：功能
# ---------------------------------------------------------------------------

def f1(session: Session, ctx, env: dict):
    page = session.open(ctx)
    circumference = 2 * math.pi * env["spec_radius"]
    rows = []
    problems = []
    for ratio in (0.0, 0.25, 0.5, 0.75, 1.0):
        freeze(page, env["total"] * ratio)
        data = snap(page)
        want_dash = ratio * circumference
        want_angle = (RING_START_DEG + RING_SWEEP_DEG * ratio) % 360
        want_head = (RING_START_DEG + HEAD_SWEEP_DEG * ratio) % 360
        dash = data["dash"] or 0.0
        dash_gap = abs(dash - want_dash)
        ang_gap = angle_gap(data["angle"], want_angle)
        head_gap = angle_gap(data["azimuth"], want_head)
        if dash_gap > DASH_TOLERANCE:
            problems.append(f"进度 {ratio:.0%} 描边长度差 {dash_gap:.3f}px")
        if ang_gap > ANGLE_TOLERANCE:
            problems.append(f"进度 {ratio:.0%} 朝向差 {ang_gap:.3f}°")
        if head_gap > HEAD_TOLERANCE:
            problems.append(f"进度 {ratio:.0%} 游标方位差 {head_gap:.3f}°")
        hidden = data["headOpacity"] <= 0.001
        if ratio == 0.0 and not hidden:
            problems.append("进度 0% 时游标仍显示")
        if ratio > 0.0 and data["headOpacity"] < 0.99:
            problems.append(f"进度 {ratio:.0%} 游标不显示")
        rows.append(
            f"{ratio:.0%}→{dash:.2f}px/{data['angle'] % 360:.2f}°/游标 {data['azimuth'] % 360:.2f}°"
            f"（{'隐藏' if hidden else '显示'}）"
        )
    ok = not problems
    measured = "描边长度/朝向角/游标方位角：" + "、".join(rows)
    if problems:
        measured += "；问题：" + "；".join(problems[:3])
    return ok, measured


def f2(session: Session, ctx, env: dict):
    page = session.open(ctx)
    problems = []
    worst = 0.0
    spread = 0.0
    growing_max = 0
    anim_count = 0
    for t in stage_times(env):
        freeze(page, t)
        data = snap(page)
        want = expected_fills(env, t)
        growing = 0
        for got, full, exp in zip(data["fills"], data["rails"], want):
            worst = max(worst, abs(got - exp))
            if abs(got - exp) > FILL_TOLERANCE:
                problems.append(f"t={t:.0f} 填充宽度 {got:.2f}（应为 {exp:.2f}）")
            if 0.5 < got < full - 0.5:
                growing += 1
        growing_max = max(growing_max, growing)
        times = [a["t"] for a in data["anims"]]
        anim_count = len(times)
        spread = max(spread, max(times) - min(times))
        if max(times) - min(times) > TIME_SPREAD_TOLERANCE:
            problems.append(f"t={t:.0f} 动画时间不一致")

    freeze(page, env["total"])
    regions = page.evaluate(JS_REGIONS)
    want_ticks = [f"{s['start']} ms" for s in env["stages"]] + [f"{env['total']} ms"]
    if regions["tickTexts"] != want_ticks:
        problems.append("刻度文本与各段起点的累计毫秒不一致")
    bar_bottom = regions["span"]["b"]
    for box in regions["tickLabels"]:
        if box["t"] <= bar_bottom:
            problems.append("有刻度文字不在阶段条下方")
    rails = regions["rails"]
    for index, box in enumerate(regions["tickLabels"]):
        if index < len(rails):
            if abs(box["l"] - rails[index]["l"]) > TICK_TOLERANCE:
                problems.append(f"第 {index + 1} 个刻度没有对齐段起点")
        elif abs(box["r"] - rails[-1]["r"]) > TICK_TOLERANCE:
            problems.append("末端刻度没有对齐阶段条右端")

    ok = not problems
    measured = (
        f"12 个时刻：每刻至多 {growing_max} 段在增长；填充宽度与期望最大偏差 {worst:.3f}px；"
        f"{anim_count} 条动画 currentTime 最大相差 {spread:.3f}ms；"
        f"条下刻度 {len(regions['tickTexts'])} 个：{'、'.join(regions['tickTexts'])}"
    )
    if problems:
        measured += "；问题：" + "；".join(problems[:3])
    return ok, measured


def f3(session: Session, ctx, env: dict):
    page = session.open(ctx)
    problems = []
    total = env["total"]
    circumference = 2 * math.pi * env["spec_radius"]

    def frozen_readings() -> dict:
        data = snap(page)
        return {
            "dash": data["dash"],
            "angle": data["angle"],
            "fills": data["fills"],
            "pct": data["pct"],
            "clock": data["clock"],
            "note": data["note"],
            "runDisabled": data["runDisabled"],
            "holdDisabled": data["holdDisabled"],
            "anims": data["anims"],
        }

    # 1) 真点播放，等时间轴走过 120 ms 后真点暂停，隔 250 ms 读两次
    if not real_pause(page, 120):
        problems.append("真点暂停没有点成")
    first = frozen_readings()
    page.wait_for_timeout(250)
    second = frozen_readings()
    if not all(first[key] == second[key] for key in ("dash", "angle", "fills", "pct", "clock")):
        problems.append("暂停后两次读数不同")
    if not all(a["state"] == "paused" for a in first["anims"]):
        problems.append("暂停后有动画不在 paused")

    # 2) 把冻结帧定到 1200 ms 读一组确定的数
    freeze(page, 1200)
    pinned = frozen_readings()
    pinned_time = pinned["anims"][0]["t"]

    # 3) 同一任务内点下播放并读回：应从当前帧接着走
    resumed = page.evaluate(JS_CLICK_READ, "#console-run")
    if abs(resumed["t"] - 1200) > 0.5:
        problems.append(f"续播起点是 {resumed['t']:.1f}ms，不是当前帧")
    if resumed["phase"] != "playing":
        problems.append("续播后状态不是播放中")

    # 4) 再等 400 ms：时间前进，取值仍与该帧一致
    page.wait_for_timeout(400)
    later = frozen_readings()
    t1 = later["anims"][0]["t"]
    if any(a["state"] == "paused" for a in later["anims"]):
        problems.append("续播后有动画仍在 paused")
    if not (t1 > pinned_time + 50):
        problems.append("续播后时间没有前进")
    dash_dev = abs((later["dash"] or 0.0) - t1 / total * circumference)
    fill_dev = abs(sum(later["fills"]) - sum(expected_fills(env, t1)))
    if dash_dev > 1:
        problems.append("续播后描边长度与进度不符")
    if fill_dev > 1:
        problems.append("续播后阶段条宽度与进度不符")

    # 5) 播到末段并播完
    freeze(page, total - 400)
    page.click("#console-run")
    page.wait_for_function("() => window.LoadFlow.phase() === 'finished'", timeout=20000)
    done = frozen_readings()
    if done["note"] != "已播完":
        problems.append(f"播完状态文字是「{done['note']}」")
    if done["runDisabled"] or not done["holdDisabled"]:
        problems.append("播完后按钮可用状态不对")
    if done["pct"] != "100%":
        problems.append(f"播完百分比是 {done['pct']}")
    if not all(a["state"] == "finished" for a in done["anims"]):
        problems.append("播完后有动画不是 finished")

    # 6) 播完后再点播放：同一任务内读回，应回到第 0 帧
    again = page.evaluate(JS_CLICK_READ, "#console-run")
    if abs(again["t"]) > 0.5 or again["phase"] != "playing":
        problems.append("播完后再点播放没有回到第 0 帧")

    # 7) 真播一小段后点重置
    page.wait_for_timeout(300)
    page.click("#console-zero")
    zeroed = frozen_readings()
    if zeroed["anims"][0]["t"] != 0:
        problems.append("重置后时间没有回到 0")
    if zeroed["note"] != "已暂停" or zeroed["pct"] != "0%":
        problems.append("重置后状态或百分比不对")
    if (zeroed["dash"] or 0.0) > 0.001 or any(f > 0.001 for f in zeroed["fills"]):
        problems.append("重置后描边或阶段条没有清零")

    ok = not problems
    measured = (
        f"暂停帧（定到 1200 ms）：朝向 {pinned['angle'] % 360:.2f}°、描边 {pinned['dash']:.2f}px、"
        f"四段宽 {'/'.join(f'{v:.2f}' for v in pinned['fills'])}px、百分比 {pinned['pct']}、"
        f"currentTime {pinned_time:.1f}ms；"
        f"暂停后两次读数逐项相同、{len(first['anims'])} 条动画全部 paused；"
        f"续播同一时刻 currentTime {resumed['t']:.1f}ms、{phase_name(resumed['phase'])}，400 ms 后前进 ≥50ms，"
        f"描边与该帧偏差 {dash_dev:.1f}px、阶段条偏差 {fill_dev:.1f}px；"
        f"播完 currentTime {done['anims'][0]['t']:.1f}ms、{done['pct']}、{done['note']}、全部 finished；"
        f"再播同一时刻 currentTime {again['t']:.1f}ms、{phase_name(again['phase'])}；"
        f"重置后 currentTime {zeroed['anims'][0]['t']:.1f}ms、{zeroed['note']}、{zeroed['pct']}"
    )
    if problems:
        measured += "；问题：" + "；".join(problems[:3])
    return ok, measured


def f4(session: Session, ctx, env: dict):
    page = session.open(ctx)
    stage = env["stages"][1]
    freeze(page, (stage["start"] + stage["end"]) / 2)
    problems = []
    shown = []
    for item in env["stages"]:
        page.hover(f"#probe-{item['stage']}")
        tip = page.evaluate(JS_TIP)
        want_samples = " · ".join(str(v) for v in item["values"]) + " ms"
        want_share = "占全程 " + share_text(item, env["total"])
        if tip["hidden"]:
            problems.append(f"{item['label']} 悬停没弹出")
            continue
        if tip["name"] != item["label"]:
            problems.append(f"{item['label']} 阶段名不对")
        if tip["share"] != want_share:
            problems.append(f"{item['label']} 占全程比例不对")
        if tip["median"] != f"中位耗时 {item['median']} ms":
            problems.append(f"{item['label']} 中位耗时不对")
        if tip["samples"] != f"三次采样 {want_samples}":
            problems.append(f"{item['label']} 采样值不对")
        for token in (item["label"], want_share, f"中位耗时 {item['median']} ms", f"三次采样 {want_samples}"):
            if token not in tip["text"]:
                problems.append(f"{item['label']} 提示框文本不全")
        shown.append(f"{tip['name']}／{tip['share']}／{tip['median']}／{tip['samples']}")
    page.mouse.move(4, 4)
    if not page.evaluate("document.getElementById('glance').hidden"):
        problems.append("移开鼠标后提示框没有收起")

    focused = []
    for index, item in enumerate(env["stages"]):
        page.keyboard.press("Tab")
        active = page.evaluate("document.activeElement ? document.activeElement.id : ''")
        if active != f"probe-{item['stage']}":
            problems.append(f"第 {index + 1} 次 Tab 没有聚焦到 {item['label']}")
            continue
        tip = page.evaluate(JS_TIP)
        if tip["hidden"] or tip["name"] != item["label"] or tip["median"] != f"中位耗时 {item['median']} ms":
            problems.append(f"{item['label']} 键盘聚焦提示不对")
        focused.append(tip["name"])
    for _ in range(4):
        page.keyboard.press("Tab")
        if not page.evaluate("document.activeElement.id.startsWith('probe-')"):
            break
    if not page.evaluate("document.getElementById('glance').hidden"):
        problems.append("失焦后提示框没有收起")

    ok = not problems
    measured = (
        "悬停四段：" + "、".join(shown) +
        f"；移开后收起；Tab 聚焦依次命中 {'、'.join(focused)}，失焦后收起"
    )
    if problems:
        measured += "；问题：" + "；".join(problems[:3])
    return ok, measured


# ---------------------------------------------------------------------------
# Q1–Q3：定量
# ---------------------------------------------------------------------------

def q1(session: Session, ctx, env: dict):
    page = session.open(ctx)
    rows = []
    worst = 0.0
    for k in range(1, len(env["stages"]) + 1):
        freeze(page, env["stages"][k - 1]["end"])
        data = snap(page)
        filled = sum(data["fills"])
        total_width = sum(data["rails"])
        done = sum(s["median"] for s in env["stages"][:k])
        want = done / env["total"] * total_width
        worst = max(worst, abs(filled - want))
        rows.append(f"k={k}：{filled:.2f}/{want:.2f}")
    ok = worst <= 1.0
    measured = f"已填宽度/期望（px）：{'、'.join(rows)}；最大偏差 {worst:.3f}px"
    return ok, measured


def q2(session: Session, ctx, env: dict):
    page = session.open(ctx)
    total = env["total"]
    problems = []
    readings = []
    for t in stage_times(env):
        freeze(page, t)
        data = snap(page)
        want_pct = f"{half_up(t / total * 100)}%"
        want_clock = f"累计 {half_up(t)} ms / 总 {total} ms"
        if data["pct"] != want_pct:
            problems.append(f"t={t:.0f} 百分比 {data['pct']}")
        if data["clock"] != want_clock:
            problems.append(f"t={t:.0f} 累计时长 {data['clock']}")
        readings.append(f"t={t:.0f}→{data['pct']}／累计 {half_up(t)} ms")

    # 末段实播：定到末段起点后真播一小段再真点暂停，并确认确实停在暂停
    last = env["stages"][-1]
    floor_pct = half_up(last["start"] / total * 100)
    paused_ok = real_pause(page, last["start"] + 100, start=lambda: freeze(page, last["start"]))
    mid = snap(page)
    if not paused_ok:
        problems.append("末段实播后没有停在暂停")
    if not all(a["state"] == "paused" for a in mid["anims"]):
        problems.append("末段实播后有动画不在 paused")
    if page.evaluate("() => window.LoadFlow.phase()") != "paused":
        problems.append("末段实播后状态不是已暂停")
    t_mid = mid["anims"][0]["t"]
    if mid["pct"] != f"{half_up(t_mid / total * 100)}%":
        problems.append("末段实播时百分比与累计时长不自洽")
    if not (floor_pct <= int(mid["pct"].rstrip("%")) <= 100):
        problems.append("末段实播时百分比不在末段区间内")

    freeze(page, total - 300)
    page.click("#console-run")
    page.wait_for_function("() => window.LoadFlow.phase() === 'finished'", timeout=20000)
    if snap(page)["pct"] != "100%":
        problems.append("实播到结束后百分比不是 100%")

    ok = not problems
    measured = (
        f"12 个定位时刻：{'、'.join(readings)}；"
        f"末段实播{'已确认停在暂停' if paused_ok else '没有停在暂停'}（末段起点 {floor_pct}%、终点 100%）；"
        f"实播到结束后 100%"
    )
    if problems:
        measured += "；问题：" + "；".join(problems[:3])
    return ok, measured


def q3(session: Session, ctx, env: dict):
    readme_path = REF / "README.md"
    readme = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""
    wanted = START_COMMANDS + INSTALL_COMMANDS + ["双击"]
    found = sum(1 for token in wanted if token in readme)
    index_path = REF / "index.html"
    index_html = index_path.read_text(encoding="utf-8") if index_path.is_file() else ""
    # 无头浏览器不一定去请求 favicon，所以 favicon 用 data URI 这件事直接看源码
    icon_ok = bool(re.search(r'<link[^>]+rel="icon"[^>]+href="data:', index_html))
    page = session.open(ctx)
    title = page.title()
    title_ok = all(key in title for key in TOPIC_KEYS)
    ok = (
        found == len(wanted)
        and title_ok
        and icon_ok
        and not session.external
        and not session.console_errors
        and not session.failed
        and session.bitmaps == 0
    )
    measured = (
        f"README {found}/{len(wanted)} 条命令与说法齐全；页面标题{'含' if title_ok else '缺'}场景、题型、难度；"
        f"favicon {'是' if icon_ok else '不是'} data URI；"
        f"本方式打开 {session.pages} 页：外部请求 {len(session.external)}、"
        f"控制台 error {len(session.console_errors)}、canvas/img/image/video/picture 元素 {session.bitmaps}"
    )
    if not ok:
        detail = (session.external + session.console_errors + session.failed)[:2]
        if detail:
            measured += "；问题：" + "；".join(detail)
    return ok, measured


PAGE_ASSERTIONS = [
    ("V1", v1), ("V2", v2), ("V3", v3),
    ("F1", f1), ("F2", f2), ("F3", f3), ("F4", f4),
    ("Q1", q1), ("Q2", q2), ("Q3", q3),
]


def run_page_assertions(session: Session, report: Report, env: dict) -> None:
    for code, fn in PAGE_ASSERTIONS:
        ctx = session.browser.new_context(viewport=VIEW_WIDE)
        try:
            ok, measured = fn(session, ctx, env)
        except Exception as exc:  # 页面断言中途出错按 FAIL 记，后面的断言照常跑
            ok, measured = False, f"异常：{type(exc).__name__}: {exc}"
        finally:
            ctx.close()
        name = next((row[1] for row in env["criteria"] if row and row[0] == code), code)
        report.add(ok, f"{code}[{session.mode}]", name, measured)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    report = Report()
    env = prepare(load_env())
    for code, fn in STRUCTURE_ASSERTIONS:
        try:
            ok, measured = fn(env)
        except Exception as exc:
            ok, measured = False, f"异常：{type(exc).__name__}: {exc}"
        name = next((row[1] for row in env["structure"] if row and row[0] == code), code)
        report.add(ok, code, name, measured)

    browser_down = False
    server = start_server(REF)
    try:
        with sync_playwright() as pw:
            for mode, base in (("file://", REF.as_uri() + "/"),
                               ("http://", f"http://127.0.0.1:{server.server_address[1]}/")):
                try:
                    session = Session(pw, mode, base)
                except BrowserUnavailable as exc:
                    browser_down = True
                    note = (
                        f"浏览器启动失败（{exc}）。请执行：{INSTALL_COMMANDS[0]}、{INSTALL_COMMANDS[1]}"
                    )
                    for code, _fn in PAGE_ASSERTIONS:
                        name = next((row[1] for row in env["criteria"] if row and row[0] == code), code)
                        report.add(False, f"{code}[{mode}]", name, note)
                    continue
                try:
                    run_page_assertions(session, report, env)
                finally:
                    session.browser.close()
    finally:
        server.shutdown()
        server.server_close()

    print(f"合计 {report.total} 条断言：PASS {report.total - report.failed}，FAIL {report.failed}")
    if browser_down:
        return 2
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
