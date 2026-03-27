# DFS Crawler（auto_click）

对 Android 应用界面做深度优先遍历与截图采集的自动化工具；支持多种检测模式（含 RapidOCR、Paddle、通义千问 VL 等）。图形界面入口为 `gui_qt.py`。

## 环境要求（总览）

| 类别 | 说明 |
|------|------|
| **操作系统** | **开发/运行 GUI**：macOS 或 Windows（本仓库脚本与 CI 覆盖这两类）。**打 `.app`** 须在 **macOS**；**打 `.exe`** 须在 **Windows** 或使用下文 **GitHub Actions**。 |
| **Python** | **3.12**（与 `build.sh`、`build_win.bat`、`.github/workflows/build-windows.yml` 一致）。 |
| **Android 设备** | 真机，开启「开发者选项」与 **USB 调试**，数据线连接电脑；电脑侧需能执行 `adb devices` 看到设备。 |
| **adb** | 已安装并最好在 **`PATH`** 中。打包时若检测到 `adb`，可能一并打入 App/exe；否则请自行安装 [Platform Tools](https://developer.android.com/tools/releases/platform-tools)。 |
| **网络** | **通义模式**（`qwen_vl` / `qwen_vl_dfs`）：需能访问阿里云 **DashScope**；API Key 在界面填写或环境变量 **`DASHSCOPE_API_KEY`**。 |
| **可选** | **VLM / Ollama 等模式**：本机安装并运行 [Ollama](https://ollama.com/)（或按界面提示配置端点与模型）。**Paddle 相关模式**：首次运行可能自动下载模型到用户目录（如 `~/.paddlex`），需磁盘空间与网络。 |
| **磁盘** | 虚拟环境 + Paddle 等依赖可达 **数 GB**；打包产物 `dist/` 体积也较大，预留空间即可。 |

## 克隆后安装依赖

`requirements.txt` 仅列出基础依赖；**运行完整 PyQt6 图形界面**需要额外安装 Paddle / PyQt6 等（与本地开发、Windows CI 一致）：

```bash
python3.12 -m venv .venv312
source .venv312/bin/activate   # Windows: .venv312\Scripts\activate

pip install -U pip wheel setuptools
pip install -r requirements.txt
pip install PyQt6 pyinstaller certifi
pip install paddlepaddle==3.3.1 paddleocr==3.4.0 paddlex==3.4.2
```

（若安装 Paddle 较慢，可参考 [Paddle 官方安装文档](https://www.paddlepaddle.org.cn/install/quick) 选择合适源。）

## 运行

```bash
# 图形界面（推荐）
python gui_qt.py
```

```bash
# 命令行示例（较简配置，见 main.py）
python main.py --help
```

## 使用说明

（与图形界面 **「使用说明」** 按钮、`gui_qt.py` 中 `USAGE_GUIDE_TEXT` 一致。）

### 一、准备工作

- 手机开启「开发者选项」与「USB 调试」，用数据线连接电脑。
- 电脑已安装 adb，终端执行 `adb devices` 能看到设备（本 App 打包时可能内置 adb，路径因环境而异）。
- 使用通义千问模式时：需能访问阿里云 DashScope；在界面下方填写 API Key，或预先设置环境变量 `DASHSCOPE_API_KEY`。

### 二、基本操作

1. **设备 Serial**：多设备时填写；留空则用默认设备。
2. **刷新 App 列表**：加载已安装的第三方应用；同时会执行一次 adb「wm size」并显示逻辑屏宽高（用于点击坐标映射），在列表中可多选要遍历的包名。
3. **不选任何 App**：从当前屏幕开始，遍历当前前台应用。
4. **检测模式**：
   - **rapid**：内置 OCR，速度快。
   - **paddle** / **paddle_vl** / **vlm**：本地或 Ollama，按界面提示配置模型目录。
   - **qwen_vl**：通义 VL 在线识别可点击区域。
   - **qwen_vl_dfs**：通义 VL 深度理解（页面摘要、模板签名、与父页关系、可点列表）；适合复杂界面与 DFS 策略。
5. **通义模式专用**（选 `qwen_vl` / `qwen_vl_dfs` 后出现）：
   - 填写 API Key；通义模型可从下拉选择（如 `qwen3.5-plus`、`qwen3-max`、`qwen-vl-max`），也可手动输入其它百炼模型 ID；可改超时（秒）。
   - 「用大模型判断重复页」：勾选后，判断是否「曾到过该逻辑页」优先调用通义（语义）；不勾选则仅用截图 pHash。
   - 「大模型未判重时 pHash 兜底」：在大模型未认定为同页时，再用 pHash 试一次（默认勾选，减少漏判）。
   - 「保存 screen_manifest.json」：在本次任务截图子目录下记录每屏识别结果，便于复盘。
   - 「查看/修改提示词」按钮：打开对话框编辑全局前置；留空并保存则使用内置默认；保存后立即写入配置，下次开始遍历即生效。
   - 「探索策略」（仅 DFS 全理解）：首屏等待秒数、加载检测（转圈/骨架超时则中止）、首屏推断电商/资讯/通用并套用预设、描述黑名单与**控件类型黑名单**（模型 `control_kind`）、权限与二次确认弹窗策略；统计与 `run_summary.json` 见日志。
6. **每页最大滑动**：当前屏点完后自动向下滚动，继续识别新露出的区域。  
   **内容类页滑动 (DFS)**：仅 `qwen_vl_dfs` 且模型判定为详情/WebView 时单独生效；默认 0，避免在单页内无限下滑，优先探索其它路由。  
   弹窗/表单类页的滑动次数由源码 `crawler/config.py` 中 `max_scroll_dialog_page`、`max_scroll_form_page` 控制（默认 0）。
7. **截图目录**：建议使用「浏览」选绝对路径；打包 App 时相对路径可能解析到桌面 `dfs_screenshots`。
8. **慢速调试（可选）**：勾选后在每次模拟点击前，于**用于算坐标的截图**旁另存带红色落点方块的 `*_tapmark.png`（便于对照是否点偏）；并延长操作间隔。勾选「显示点按反馈」会尝试通过 adb 打开系统触摸涟漪，结束遍历后恢复。
9. 点击「开始遍历」；运行中可点「停止」。

### 三、运行时在做什么（简述）

- **深度优先**：进入子界面后尽量点完再返回上一层。
- **点击前**会校验当前画面与元素来源截图是否一致（避免误点旧坐标）。
- **慢速调试**：另存带落点标记的截图；真机无法通过 ADB 在屏幕任意位置画像素，需看系统「显示点按反馈」或对照 `*_tapmark.png`。
- **通义 DFS 模式**：若模型判断与父页逻辑同页且无新入口，可跳过对该屏的子树深挖。
- **结束后可选**：按 pHash 对截图做去重分析（可勾选删除重复文件）。

### 四、常见问题

- **通义报错或超时**：检查网络、Key 余额、适当增大超时。
- **点不准**：部分机型截图分辨率与触控坐标系不一致，程序会尝试按比例映射；仍异常时可调大「操作间隔」等（见源码 `config` 中 `action_delay`）。
- **无法遍历某些 App**：风控、黑屏、禁止调试时任何自动化都可能失效。

### 五、输出位置

每次运行会在「截图目录」下新建子文件夹（包名后缀_时间戳），内含 PNG 截图；若开启 manifest，另有 `screen_manifest.json`。

---

## DFS 与通义大模型：流程、原理与边界

本节描述**当前实现**（以 `crawler/crawler.py`、`crawler/perceive.py` 为准）：先给出 **DFS 的算法抽象**，再说明 **通义大模型在哪些步骤介入**；最后对应到代码里的 `PageState` / `_explore`，并列出**已缓解的问题**与**局限**。

### 完整运作流程图（从 `crawl()` 到任务结束）

下图以 **`detect_mode == qwen_vl_dfs`** 为主干（通义参与处已标注）；若为 `rapid` / `paddle` / `vlm` 等，将图中「全屏 DFS 理解」「已知页通义匹配」「双图同屏」等步骤替换为本地 `detect_elements` / VLM 即可，**DFS 控制结构不变**。

```mermaid
flowchart TB
  subgraph S0["阶段0-启动 crawl"]
    A0([开始]) --> A1[确定包名与截图目录]
    A1 --> A2[可选点按反馈与首屏等待]
    A2 --> A3[bootstrap截屏含加载检测]
    A3 --> A4{"qwen_vl_dfs且已配置Key"}
    A4 -->|是| A5[通义 infer_exploration_profile]
    A4 -->|否| A6[generic等默认预设]
    A5 --> A7[首屏分析 DFS为analyze_screen_qwen_vl_dfs否则detect_elements]
    A6 --> A7
    A7 --> A8[add_page 根PageState]
    A8 --> A9[_explore根页 is_root=true]
  end

  subgraph S1["阶段1-_explore本页循环"]
    B0((本页循环)) --> B1{"还有未点元素或滚动后仍有"}
    B1 -->|否| BX[穷尽滚动与内容类限滑等]
    BX --> BY{"当前是根页"}
    BY -->|是| BZ([本层_explore返回])
    BY -->|否| BJ[Back或手势回父PageState]
    BJ --> B0
    B1 -->|是| C1{"probe与元素来源截图一致"}
    C1 -->|否| B1
    C1 -->|是| C2["tap_allowed判断"]
    C2 -->|否| B1
    C2 -->|是| C3[tap与点击后截屏]
    C3 --> C4{"离开目标App"}
    C4 -->|是| C5[尝试拉回失败则中止]
    C5 --> BZ
  end

  subgraph S2["阶段2-点击后换屏分支"]
    D0{"与父页首屏同屏 pHash或通义"}
    D0 -->|是| D1[无效点击可选同屏复核全理解]
    D1 --> B0
    D0 -->|否| E1{"已知历史页 通义match与pHash兜底"}
    E1 -->|是| E2[不新建子树手势回父探索上下文]
    E2 --> B0
    E1 -->|否| E3[新屏全理解加meta]
    E3 --> E4{"跳过子树 同逻辑骨架无新入口"}
    E4 -->|是| E2
    E4 -->|否| E5[add_page并_explore子页递归]
    E5 --> E6[子树返回后确认回父屏否则navigate_back_to]
    E6 --> B0
  end

  subgraph S3["阶段3-crawl收尾"]
    F0([根_explore返回后]) --> F1[restore_show_touches]
    F1 --> F2[run_summary.json]
    F2 --> F3[可选截图去重]
    F3 --> F4([结束])
  end

  A9 --> B0
  BZ --> F0
  C4 -->|否未离开App| D0
```

**GitHub 上若看不到图**：仓库主页的 `README` 应自动渲染 Mermaid（公开/私有仓库均支持）。若仍只显示代码块，可将 ```mermaid … ``` 内容复制到 [Mermaid Live Editor](https://mermaid.live) 校验。本次已做兼容处理：**去掉子图内对后续子图节点的前向连线**（改为在图末尾 `C4 --> D0`）、**菱形判断统一加双引号**、**去掉中文弯引号与换行**，避免解析失败。

**上图体现的三层结构**（读图时按此对照源码与日志即可）：

| 层次 | 图中区域 | 在代码里的体现 | 你能在日志里看到的字样（示例） |
|------|----------|----------------|--------------------------------|
| **整趟任务** | S0 → S1 → S2 → S3 | `Crawler.crawl()` 拉起环境 → `_explore` 递归 → `finally` 收尾 | `[crawler] Target app`、`Starting DFS`、`=== 遍历结束 ===` |
| **DFS 控制** | S1 的 B0～BZ、BJ | `_explore` 内层循环：未点元素、`probe`、`_tap_allowed`、`tap`、穷尽后根/非根分支 | `Page N`、`skip`、`开始执行模拟点击`、`结束本页探索` |
| **大模型介入** | S0 的 A5/A7，S2 的 D0/E1/E3 | `infer_exploration_profile`、`analyze_screen_qwen_vl_dfs`、`match_known_page_qwen_vl`、`llm_post_tap_same_screen`（按配置） | `分析页面：开始/完成`、`探索预设`、`已知页`、`同屏复核`、`跳过子树` |
| **数据落盘** | 贯穿各节点 | `screen_manifest.json`、`run_summary.json`、截图文件 | `run_summary.json`、`screen_manifest`、 `[dedup]` |

**图例补充**：`match_known_page_qwen_vl` / `llm_post_tap_same_screen` 等均在上述「已知历史页」「同屏」判断节点内按配置调用；`screen_manifest.json` 在每次全屏分析或同屏复核后按需写入。

### 1. DFS 算法（抽象）

**建模**：把「当前手机界面」看成图上的一个**状态**；从某屏点击控件并发生**界面跳转**（或明显换屏），视为沿一条**有向边**走到下一状态。实际 App 往往不是严格树（可能有多条路径到同一屏），本实现仍按「从当前屏**优先继续往下走**，再退回同屏其它入口」的方式探索，等价于在**隐式树**上做一次 **深度优先搜索（DFS）**：先尽可能深，再回溯。

**与 BFS 的区别**：若用广度优先，会先扫完同一层所有可点再进下一层；本工具采用 DFS，与「先点开一个入口 → 把子界面走到底 → 再点同屏下一个入口」一致。

**递归式伪代码**（与 `Crawler._explore` 一致；`qwen_vl_dfs` 时在「分析一屏」「是否已知页」等处插入大模型，见下一节）：

```text
explore(当前页 P, 父页 parent, 是否根 is_root):
  循环（含：本页元素耗尽后的向下滚动，直到滚动/策略允许结束）:
    取 P 上「下一个未点击」元素 e（按固定 id 顺序）
    若点 e 前 probe 截图与 e 的来源截图不一致 → 跳过（避免 stale 坐标）
    若策略禁止点 e（黑名单、权限/弹窗策略等）→ 跳过
    执行 tap(e) → 截取点击后截图 S
    若 S 与「P 的首屏」仍判定为同屏 → 计无效点击；可选「同屏复核」再分析；继续循环
    若已换屏:
      若 S 被判定为「历史出现过的逻辑页」（已知页）→ 不新建子树，尝试回到继续探索 P 所需的状态
      若 S 经全屏分析后满足「与父页同逻辑且无新入口」→ 剪枝，不递归子树，尝试返回
      否则: 新建子页 Q，递归 explore(Q, P, false)
      子树返回后，若当前截图仍不是 P → 用 Back/侧滑等回溯，直到 pHash 等与 P 一致或失败
  若 P 不是根页且本页已处理完 → 按配置手势返回 parent
```

**回溯**：子树探索结束后需回到父屏继续点「下一个兄弟入口」，依赖 **系统 Back** 与 `config.navigation_gesture_sequence` 中的手势（边缘返回、左右滑、下滑关闭等），并用 `pHash` 比对目标父页截图（`_navigate_back_to`、`_return_via_back_then_swipes`）。

---

### 2. 大模型参与的流程（通义 / DashScope）

大模型**只负责「看图 → 结构化结论」**，不直接驱动 adb；**控制流**（点什么、何时返回）仍由上面的 DFS 与 `pHash`/策略完成。通义通过 **HTTPS** 调用（需 Key / 网络）。

**（1）哪些模式会调通义**

| 模式 | 通义用途 |
|------|----------|
| `qwen_vl` | 对**单屏**做 VL 检测，得到可点击区域等；**不**注入「整趟 DFS 访问历史 + 父页关系」做剪枝。 |
| `qwen_vl_dfs` | **全屏 DFS 理解**（可点列表 + 摘要 + 页面类型 + 模板签名 + 与父页关系 + 离开建议等）+ 首屏业务类型推断 + 已知页语义匹配 +（可选）双图同屏判定等。 |

**（2）一次任务中，通义大致在何时被调用（`qwen_vl_dfs`）**

| 顺序 | 时机 | 代码侧（概况） |
|------|------|----------------|
| A | 首屏截屏就绪后、进入主 DFS 前 | `infer_exploration_profile`：推断电商/资讯/WebView 等预设（需 Key，且 GUI 未强制手动预设时）；非 DFS 模式或无 Key 则走 `generic`。 |
| B | 每一屏需要「完整分析」时 | `analyze_screen_qwen_vl_dfs`：输出 `clickables` 与 `meta`（含 `relation` 等）；上下文含 `_visit_context_for` 提供的**父页摘要、近期访问签名、历史页摘要列表**。 |
| C | 点击后已换屏，需判断是否「回到旧页」 | `match_known_page_qwen_vl`：当前截图 vs 各历史 `PageState` 的摘要/签名/类型；失败且开启兜底时可再靠 **pHash**（`StateManager.find_page`）。 |
| D | `post_tap_same_screen_mode` 含 LLM 时 | `llm_post_tap_same_screen`：对比点击前后双图是否仍算同一屏（可与 pHash 组合）。 |
| E | 判定同屏且开启同屏复核 | 再次走 **B** 类全屏理解（`reason="同屏复核"`），便于模型在 `page_summary` 中说明原因。 |

说明：**已知页（C）**在 `qwen_vl` 与 `qwen_vl_dfs` 中只要配置了通义 Key 且开启逻辑判重均可触发；**首屏预设（A）**、**带访问历史的全屏 DFS 理解（B）**、**剪枝用的父页关系**等仍以 **`qwen_vl_dfs`** 为主。

**（3）数据流（简述）**

当前截图（+ 可选父页与访问历史文本）→ **通义多模态 API** → JSON/结构化字段 → 写入 `PageState`、manifest，并影响：**是否递归**、**是否剪枝**、**手势优先顺序**（`exit_navigation_hint`）等。

---

### 3. 实现侧：PageState、`_explore` 与 DFS 的对应

- **页面**用 `PageState` 表示：保存该屏截图路径、感知到的可点击元素列表、`pHash`、以及（在通义 DFS 模式下）`page_summary`、`logical_page_type`、`stable_template_signature`、`exit_navigation_hint` 等。
- **同一页内**：按元素 `id` 顺序，依次处理「尚未点击」的控件；点击前会再截一张 **probe** 图，确认**当前屏与元素检测时的截图一致**，避免滑动/跳转后仍用旧坐标点击（见日志「当前屏与元素来源截图不一致」）。
- **进入子页**：点击后若判定**已换屏**，则把新截图当作新页面，**递归**进入 `_explore(子页)`，在子页继续 DFS。
- **子树结束**：子页内元素尝试完毕后，通过 **Back** 及配置中的手势序列（边缘返回、左右滑、下滑关闭等）尝试回到父页；必要时 `_navigate_back_to` 多轮尝试并用 `pHash` 比对是否回到目标截图。
- **根页**：`is_root=True` 的页不会在末尾再「返回父页」；非根页在探索结束后会回到上一层。

整体上，这就是「**尽量先深入子界面，再退回兄弟节点**」的 DFS，而不是广度优先扫同一层所有 Tab。

### 4. 各检测模式与「大模型」的分工

| 模式 | 元素从哪来 | 是否本节的「DFS 全理解」 |
|------|------------|---------------------------|
| `rapid` / `paddle` / `paddle_vl` | 本地 OCR / Paddle 管线 | 否；无通义页面级摘要 |
| `vlm` | 本地 Ollama 等 | 否（本地大模型走 `perceive` 的 VLM 路径） |
| `qwen_vl` | 通义 VL **在线**识别可点击区域 | 否；不做「与父页关系、是否同逻辑页」等结构化 DFS 推理 |
| `qwen_vl_dfs` | 通义 **多模态 + 结构化输出** | **是**；一次分析输出可点列表、页面摘要、类型、模板签名、与父页关系、离开本屏建议等 |

只有 **`qwen_vl_dfs`** 会在每次「全屏分析」时把**最近访问过的页面摘要/签名**、**父页摘要**等作为上下文发给模型（见 `_visit_context_for`），用于判断重复、是否跳过子树等。

### 5. `qwen_vl_dfs` 下一次点击前后的典型链路（简化）

1. **启动**：可选启动目标包、创建本次任务截图目录、首屏等待、首屏截屏；可做 **首屏业务类型推断**（电商/资讯/通用等）以套用探索预设。
2. **首屏全理解**：`analyze_screen_qwen_vl_dfs` → 得到可点元素与 `meta`（摘要、类型、签名、`exit_navigation_hint` 等），写入 `PageState` 与可选 `screen_manifest.json`。
3. **对当前元素**：probe 校验 → 策略过滤（黑名单、控件类型黑名单、弹窗/权限/二次确认策略等）→ `adb tap` → 再截屏。
4. **点击后是否同屏**：用 `post_tap_same_screen_mode`（`pHash` / 通义双图 / 先 `pHash` 再通义）判断是否与**本页首屏**仍同屏；同屏则计为**无效点击**，可选再跑一次「同屏复核」全理解。
5. **若已换屏**：  
   - **已知页**：优先 **通义**将当前截图与历史页的 `page_summary` / `stable_template_signature` / `logical_page_type` 做逻辑匹配（`match_known_page_qwen_vl`）；未命中且开启兜底时再用 **pHash** 找历史页。若判定为旧页，则**不再展开新 DFS**，直接尝试返回当前父页上下文。  
   - **新页**：再次全理解；若模型认为 **与父页逻辑同页、布局骨架一致、且无新可见入口**，则 **跳过子树**（`_should_skip_dfs_subtree`），直接尝试返回。  
   - 否则 **新建 `PageState` 并递归** `_explore(子页)`。
6. **滚动**：当前页无未点元素时，按配置向下滚动；**仅在 `qwen_vl_dfs` 下**对 `detail` / `webview` 等类型使用单独的 `max_scroll_content_page`，弹窗/表单等使用 `max_scroll_dialog_page` / `max_scroll_form_page`，避免在单页长文或弹窗上无意义空转。
7. **结束**：写 `run_summary.json`（含各类统计计数）、可选整任务截图 **pHash 去重**。

**流程图**：从启动到收尾的**完整运作**见本节开头的 **「完整运作流程图」**；日志关键字「分析页面」「已知页」「NEW page」「跳过子树」等与图中节点一一对应。

### 6. 设计意图：缓解了哪些问题

| 问题 | 做法要点 |
|------|----------|
| 纯几何/OCR **不知道控件语义** | 通义 VL 输出描述、`control_kind`、探索理由等，便于黑名单与策略过滤。 |
| **重复进入同一逻辑页**导致死循环 | **通义**做逻辑「已知页」匹配；可选 **pHash 兜底**；可勾选「大模型判重 / pHash 兜底」组合。 |
| **点击未生效**仍当新页展开 | **同屏判定** + **无效点击计数** + 可选「同屏复核」再推理。 |
| **在父页截图上点子页坐标** | 点击前 **probe** 与 **source_screenshot_path** 一致才点。 |
| 详情/WebView **无限下滑** | 按 `logical_page_type` 单独限制 `max_scroll_content_page` 等。 |
| 弹窗、权限、二次确认 **误点危险操作** | `dialog` / 权限摘要 / `destructive` 等关键词策略（见 `config` 与 `_tap_allowed`）。 |
| 离开目标 App | 检测包名变化并尝试 **拉回目标 App**，失败则 **停止 DFS** 避免乱序。 |
| 复盘与调试 | `screen_manifest.json`、`run_summary.json`、日志中的阶段摘要。 |

### 7. 仍需注意的问题与局限（并非「已完全解决」）

- **网络与 API**：通义依赖外网与时延；超时、限流、欠费会导致分析失败或停顿（可增大 GUI 中超时、检查 Key 与配额）。
- **模型误判**：已知页匹配、是否跳过子树、页面类型等均可能错，导致漏扫或过早剪枝；需结合日志与 manifest 复盘。
- **坐标与设备差异**：分辨率、异形屏、悬浮窗等仍可能造成点偏；程序会做 bbox 与分辨率映射，但无法保证所有机型。
- **应用侧风控**：禁止调试、黑屏、强风控 App 下自动化可能整体不可用。
- **首屏加载 / 转圈**：首屏可配置等待与加载检测；仍可能因过慢被 **中止**（见 `CrawlerAborted` 相关逻辑）。
- **成本**：`qwen_vl_dfs` 调用次数多，请注意 DashScope **计费**。

实现细节与默认参数以 **`crawler/config.py`** 为准；可在 GUI 中调整与通义相关的开关（判重、超时、探索策略等）。

---

## 生成 macOS `.app`

1. **安装依赖**（若尚未完成）：见上文「克隆后安装依赖」，激活 `.venv312`。
2. **进入项目根目录**（含 `build.sh`、`gui_qt.spec`）。
3. **执行打包脚本**：
   ```bash
   chmod +x build.sh   # 仅需一次
   ./build.sh
   ```
4. **产物位置**：`dist/DFS Crawler.app`  
   - 脚本会运行 `tools/preflight_check.py`（SSL、模块、PyQt6 等），通过后调用 `PyInstaller -y gui_qt.spec`。  
   - 在 macOS 上还会执行 `tools/fix_mac_app_ssl.py`，修正 App 内 HTTPS/证书链相关动态库。
5. **运行**：双击 `DFS Crawler.app`，或在终端：`open "dist/DFS Crawler.app"`。

---

## 生成 Windows `.exe`

1. **安装依赖**：同上，在 Windows 上使用 `.venv312\Scripts\activate` 激活虚拟环境并完成 `pip install`。
2. **在项目根目录**双击或在 `cmd` / PowerShell 中执行：
   ```bat
   build_win.bat
   ```
3. **产物位置**：`dist\DFS Crawler\` 整个文件夹（**需整目录一起拷贝**，不要只拷单个 exe）。  
   - 主程序：`dist\DFS Crawler\DFS Crawler.exe`  
   - 打包时若本机 `adb` 已在 PATH 中，可能会把 `adb.exe` 一并打入 `_internal` 或同级目录（以实际 PyInstaller 输出为准）。
4. **可选**：离线环境打包前可设置 `set PREFLIGHT_SKIP_NETWORK=1` 再运行 `build_win.bat`，跳过对 DashScope 的外网自检。

---

## GitHub Actions 仅生成 Windows `.exe`

仓库含 `.github/workflows/build-windows.yml`，无需本机 Windows：

1. 将代码推送到 GitHub。
2. 打开仓库 **Actions** → 工作流 **Build Windows exe** → **Run workflow**（手动）。  
   或推送标签 **`v*`**（例如 `v1.0.0`）自动触发。
3. 在对应运行结果页下载 **Artifacts**：`DFS-Crawler-Windows`（解压后为与本地一致的 `DFS Crawler` 目录）。

---

**说明**：仓库**不包含** `dist/`、`.venv*`，克隆后须先装依赖再打包；`.app` / `.exe` 均在本地或 CI 中生成。

## 配置说明摘要

- 通义相关：`crawler/config.py` 中 `qwen_api_key`，或环境变量 **`DASHSCOPE_API_KEY`**
- 截图目录、设备序列号、检测模式等以 GUI 或 `config` 为准（**完整说明见上文「使用说明」**）

## 许可证

若需开源协议，请在仓库中自行补充 `LICENSE` 文件。
