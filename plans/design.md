# App 页面遍历工具 - 设计方案

## 一、目标

构建一个通用的 Android App 页面遍历工具，能自动发现并访问 App 中尽可能多的页面，兼容所有技术栈（原生、RN、Flutter、WebView）。

## 二、核心决策

| 决策项 | 结论 |
|--------|------|
| 遍历算法 | DFS 深度优先，自然回溯，不设深度限制 |
| 可点击元素识别 | VLM（视觉语言模型），电脑端部署 |
| 页面变化检测 | pHash / SSIM（毫秒级） |
| 页面去重 | pHash 对比所有历史页面首截图 |
| 返回方式 | adb shell input keyevent BACK |
| 滚动处理 | 当前可见元素点完后向下滚动，默认最多 3 次，可配置 |
| 滚动到底判断 | 滚动前后截图 pHash 相似度 > 0.95 视为到底 |
| 技术栈兼容 | 纯截图驱动，不依赖 UI 树 |
| 开发语言 | Python |
| VLM 部署 | 电脑端本地部署（Ollama + Qwen2.5-VL-7B）或云端 API |

## 三、整体架构

```
手机（被测设备）              电脑（控制端）
┌──────────────┐            ┌──────────────────────────┐
│              │  adb USB   │  Python 遍历引擎          │
│   App        │◄──────────►│  ├─ device.py  设备控制   │
│              │  截图/操作  │  ├─ perceive.py 页面感知  │
│              │            │  ├─ state.py   状态管理   │
│              │            │  ├─ crawler.py DFS遍历    │
│              │            │  └─ config.py  配置       │
└──────────────┘            │                          │
                            │  VLM 服务                 │
                            │  └─ Ollama / 云端 API     │
                            └──────────────────────────┘
```

## 四、核心流程

```mermaid
flowchart TD
    A[开始] --> B[初始化: 页面ID N=1]
    B --> C[截屏: N.0]
    C --> D[VLM 识别可点击元素: 共M个]
    D --> E[初始化 i=1]
    E --> F[点击元素 N_i]
    F --> G[记录已点击]
    G --> H[延时截屏 X]
    H --> I{pHash对比X与上一截屏: 页面变了吗?}
    
    I -->|相似度高: 没变| J{i = M?}
    
    I -->|相似度低: 变了| K{pHash对比X与所有历史首截屏}
    K -->|匹配到已访问页面 NN| L[恢复页面NN状态, 从NN最近已点击元素继续]
    K -->|无匹配: 新页面| M[页面ID = N+1, 递归进入新页面]
    M --> C
    
    L --> J
    
    J -->|否| N[i = i+1]
    N --> F
    
    J -->|是: 所有可见元素点完| O{滚动次数 < 3?}
    O -->|是| P[向下滚动一屏]
    P --> Q[截屏]
    Q --> R{pHash对比滚动前后: 到底了吗?}
    R -->|没到底| S[VLM识别新元素, 更新M]
    S --> E
    R -->|到底了| T[BACK 返回上一页]
    O -->|否: 滚动次数用完| T
    
    T --> U[截屏]
    U --> V{pHash对比: 回到了哪个页面?}
    V --> W{当前页面NN=起始页 且 i=M?}
    W -->|是| X[结束]
    W -->|否| L
```

## 五、模块设计

### 5.1 device.py - 设备控制

通过 adb 与手机交互：
- `screenshot()` → 截图并拉取到电脑
- `tap(x, y)` → 点击指定坐标
- `back()` → 按返回键
- `swipe(x1, y1, x2, y2)` → 滑动（用于滚动）
- `get_current_activity()` → 获取当前 Activity 名（辅助信息）

### 5.2 perceive.py - 页面感知

两个核心功能：
- `detect_elements(screenshot)` → 调用 VLM，返回可点击元素列表 `[{id, desc, bbox}]`
- `compare_pages(img_a, img_b)` → pHash/SSIM 对比，返回相似度 0~1

VLM Prompt 设计：
```
请识别这个 App 截图中所有可点击的交互元素。
包括：按钮、链接、Tab、图标、卡片、输入框、开关等。
不包括：纯文本展示、背景图片、状态栏。

返回 JSON 数组：
[
  {"id": 1, "desc": "搜索图标", "bbox": [x1, y1, x2, y2]},
  {"id": 2, "desc": "首页Tab", "bbox": [x1, y1, x2, y2]},
  ...
]

bbox 为像素坐标，左上角为原点。只返回 JSON，不要其他文字。
```

### 5.3 state.py - 状态管理

- `PageState` 数据结构：页面ID、首截图、pHash值、可点击元素列表、已点击元素集合
- `StateManager`：管理所有已访问页面状态
  - `add_page(screenshot)` → 新增页面，返回页面ID
  - `find_page(screenshot)` → pHash 匹配历史页面，返回页面ID或None
  - `is_same_page(img_a, img_b)` → 判断是否同一页面

### 5.4 crawler.py - DFS 遍历引擎

核心遍历逻辑，实现你流程图中的 DFS 算法：
- `crawl(package_name)` → 启动遍历
- `explore_page(page_id)` → 探索单个页面（递归）
- 维护遍历栈、截图保存

### 5.5 config.py - 配置

```python
config = {
    "max_scroll_per_page": 3,        # 每页最大滚动次数
    "page_similarity_threshold": 0.95, # 页面相同判定阈值
    "scroll_similarity_threshold": 0.95, # 滚动到底判定阈值
    "action_delay": 1.0,              # 操作后等待时间（秒）
    "screenshot_dir": "./screenshots", # 截图保存目录
    "vlm_endpoint": "http://localhost:11434", # Ollama 地址
    "vlm_model": "qwen2.5-vl:7b",    # VLM 模型名
}
```

## 六、截屏编号体系

沿用你流程图的设计：
- `N.0` → 页面 N 的首截图（进入页面时）
- `N.i` → 页面 N 点击第 i 个元素后的截图
- `N.0-M` → 从页面 M 返回到页面 N 时的截图

## 七、关键算法

### 页面去重（pHash）

```
新截图 → 计算 pHash → 与所有历史页面的首截图 pHash 比较
→ 汉明距离 < 阈值 → 已访问页面
→ 汉明距离 >= 阈值 → 新页面
```

### 滚动到底判断

```
滚动前截图 A → 向下滚动 → 滚动后截图 B
pHash(A, B) 相似度 > 0.95 → 到底了
```

### DFS 回溯

```
BACK 返回 → 截屏 → pHash 匹配历史页面
→ 找到匹配页面 NN → 恢复 NN 的状态（已点击元素列表）
→ 从 NN 的下一个未点击元素继续
```

## 八、项目结构

```
dfs_app/
├── crawler/
│   ├── __init__.py
│   ├── device.py       # adb 设备控制
│   ├── perceive.py     # VLM 元素识别 + pHash 页面对比
│   ├── state.py        # 页面状态管理
│   ├── crawler.py      # DFS 遍历引擎
│   └── config.py       # 配置
├── main.py             # 入口
├── requirements.txt
├── screenshots/        # 遍历截图输出
├── docs/
│   └── research_report.md
└── plans/
    └── design.md       # 本文档
```

## 九、依赖

- Python 3.10+
- opencv-python（pHash/SSIM 计算）
- Pillow（图片处理）
- requests（调用 VLM API）
- Ollama + qwen2.5-vl:7b（本地 VLM）或云端 VLM API

## 十、实现步骤

1. 实现 device.py（adb 截图、点击、返回、滚动）
2. 实现 perceive.py（pHash 对比 + VLM 元素识别）
3. 实现 state.py（页面状态管理、去重）
4. 实现 crawler.py（DFS 遍历主循环）
5. 实现 main.py（入口、配置加载）
6. 联调测试（用知乎等 App 实测）
