# 参考成品 · 离线数据集装载进度

离线数据集装载进度的 SVG 加载动画页：环形描边随进度伸缩并带旋转，定位、拉取、合并、落盘四个阶段在阶段条里逐段填满，百分比跟着累计时长走。零构建、零外链、零第三方运行时库，图形全部是 SVG 节点，页面里没有 canvas 与位图。

## 启动

两种方式任选，都不需要联网，也不需要装任何依赖：

1. 在 `task/` 下双击 `03-reference/index.html`，浏览器直接以 file:// 打开。
2. 在 `task/` 下起一个静态服务：

   ```
   python -m http.server 4173 --directory 03-reference
   ```

   然后访问 `http://127.0.0.1:4173/`。4173 被别的程序占着时换一个端口，例如 `python -m http.server 4180 --directory 03-reference`。

## 判定

在 `task/` 下执行：

```
python 04-rubric/check.py
```

脚本先跑 6 条交付完整性断言，再用 file:// 与本地服务两种打开方式各跑一遍 10 条判据，一共 26 条断言，逐条打印 `PASS|FAIL  编号  判据名  实测值`，末尾给汇总行。全 PASS 退出码 0，有一条不过退出码 1，缺 Playwright 或起不了浏览器退出码 2。脚本自己起本地服务并挑空闲端口，不会占死 4173。

判定脚本需要 Python 3 与 Playwright：

```
pip install playwright
playwright install chromium
```

## 目录

| 路径 | 内容 |
| --- | --- |
| `index.html` | 页面骨架：SVG 画布、读数区、提示框、控件 |
| `assets/style.css` | 样式表（系统字体栈，没有 `@font-face`、没有 `url()`） |
| `src/ringloader.js` | 阶段耗时表 + 环形绘制模块（由 `tools/seedstages.py` 生成，不要手改） |
| `src/stagebar.js` | 阶段条：四段轨道、填充、刻度、悬停热区 |
| `src/pauseframe.js` | 时间轴控制、逐帧绘制、提示框；对外暴露 `window.LoadFlow` |

## 操作

- 「播放」「暂停」「重置」：暂停停在当前这一帧，再播放从这一帧接着走；播完停在最后一帧，不循环；播完后再点播放，或者任何时候点重置，都回到第 0 帧。
- 鼠标停在某个阶段段上，或按 Tab 聚焦到它，上方弹出提示框：阶段名、占全程比例、中位耗时、三次采样；移开或失焦收起。

## 已知限制

- 只做桌面版式，以 1280×800 视口为准；1024 宽时图形整体按比例缩小，没有横向滚动条。没有移动端适配，也没有视频导出。
- 耗时数值由 `tools/seedstages.py` 以固定种子 20261225 合成，不代表任何真实接口的耗时。
- `src/ringloader.js` 是生成物：改阶段数据要改 `tools/seedstages.py` 再重新生成。
