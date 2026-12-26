# 11622 · 离线数据集装载进度

一道 Visual Coding 题：场景「加载动画」，题型「Visual Coding SVG 与动画」，难度「中等」。给一套离线数据集的装载过程做一页 SVG 加载动画——环形描边随进度伸缩并带旋转，定位、拉取、合并、落盘四个阶段在阶段条里逐段填满，百分比跟着累计时长走。

题目四部分齐全：原始需求、输入素材、参考成品、验收 rubric。

## 目录

| 路径 | 内容 |
| --- | --- |
| `task/01-brief/需求原文.md` | 原始需求：自拟委托、三次补充、视觉规范表、R1–R6 |
| `task/02-inputs/load_stages.csv` | 输入数据：4 个阶段 × 3 次采样，字段 `stage,label,attempt,ms` |
| `task/02-inputs/参考图-终态.svg` | 自绘的终态参考图（环形 + 四段阶段条） |
| `task/03-reference/` | 参考成品：可运行完整代码 + 构建说明 |
| `task/04-rubric/rubric.md` | 验收 rubric：视觉 3 条、功能 4 条、定量 3 条，外加 6 条交付完整性断言 |
| `task/04-rubric/check.py` | 逐条判据的自动判定 |
| `task/05-licenses/来源与授权.md` | 素材逐文件来源与授权 |
| `task/tools/seedstages.py` | 按固定种子合成耗时数据与 `03-reference/src/ringloader.js` |

## 运行

成品零构建、零外链，不需要联网。在 `task/` 下二选一：

1. 双击 `03-reference/index.html`。
2. `python -m http.server 4173 --directory 03-reference`，然后访问 `http://127.0.0.1:4173/`（4173 被占时换端口）。

## 判定

在 `task/` 下执行 `python 04-rubric/check.py`：26 条断言逐条打印 `PASS|FAIL  编号  判据名  实测值`，末尾给汇总行；全 PASS 退出码 0，有一条不过退出码 1，缺 Playwright 或起不了浏览器退出码 2。脚本需要 Python 3 与 Playwright（`pip install playwright`、`playwright install chromium`）。

## 声明

需求原文是自拟委托，不是真实委托脱敏；耗时数据由 `tools/seedstages.py` 以固定种子 20261225 合成，文案与数值均为虚构，不代表任何真实接口的耗时。素材、参考图与代码全部自造，详见 `task/05-licenses/来源与授权.md`。
