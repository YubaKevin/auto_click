# AppAgent vs Mobile-Agent vs Fastbot 调研报告

## 一、AppAgent 架构分析

### 核心模块
| 模块 | 文件 | 职责 |
|------|------|------|
| 设备控制 | `and_controller.py` | adb 截图、UI树dump、tap/swipe/text/back |
| 元素感知 | `and_controller.py` → `traverse_tree()` | 解析 uiautomator XML，提取 clickable/focusable 元素 |
| 元素标注 | `utils.py` → `draw_bbox_multi()` | 在截图上给每个元素标数字编号（Set-of-Mark） |
| 网格模式 | `utils.py` → `draw_grid()` | 当元素标注不够精确时，切换为网格坐标模式 |
| 模型调用 | `model.py` | 支持 OpenAI API 和 Qwen（通义千问），可扩展 |
| 响应解析 | `model.py` → `parse_explore_rsp()` | 从 LLM 文本输出中正则提取 action（tap/text/swipe/grid） |
| 任务执行 | `task_executor.py` | 主循环：截图→标注→LLM决策→执行→循环 |
| Prompt | `prompts.py` | 任务模板、自探索模板、反思模板、文档生成模板 |

### 工作流程
```
1. adb screencap 截图
2. uiautomator dump 获取 XML UI 树
3. 解析 XML，提取 clickable=true 的元素列表 + bbox
4. 在截图上标注元素编号（1, 2, 3...）
5. 将标注后的截图 + prompt 发给 LLM
6. LLM 返回: Observation → Thought → Action → Summary
7. 解析 Action（如 tap(5)），映射到元素坐标，执行 adb 操作
8. 循环直到 FINISH 或达到最大轮次
```

### 关键设计
- **Set-of-Mark（SoM）**：在截图上标注数字编号，LLM 只需返回编号而非坐标，大幅提升定位准确性
- **双模式**：普通模式（元素编号）+ 网格模式（Grid），网格模式用于 SoM 无法覆盖的场景
- **文档系统**：可以先"学习"App（自探索/人工演示），生成每个 UI 元素的功能文档，后续任务执行时参考文档
- **反思机制**：操作后对比前后截图，判断操作是否有效（SUCCESS/BACK/CONTINUE/INEFFECTIVE）

### 元素感知方式
**依赖 uiautomator XML**，不是纯视觉：
- 通过 `adb shell uiautomator dump` 获取 UI 树
- 解析 `clickable=true` / `focusable=true` 属性
- 用 `resource-id` + `content-desc` + `class` + `bounds` 构建元素 ID
- 用 `MIN_DIST` 阈值去重相近元素

---

## 二、Mobile-Agent v2 架构分析

### 核心模块
| 模块 | 文件 | 职责 |
|------|------|------|
| 设备控制 | `controller.py` | adb 截图、tap/slide/type/back/home |
| 文字识别 | `text_localization.py` | OCR 检测+识别（ModelScope pipeline） |
| 图标识别 | `icon_localization.py` | GroundingDINO 目标检测，识别图标位置 |
| 图标描述 | `run.py` → `process_image()` | 裁剪图标区域，用 Qwen-VL 生成图标描述 |
| 模型调用 | `api.py` | OpenAI 兼容 API 调用（GPT-4o） |
| Prompt | `prompt.py` | 行动/反思/记忆/进度 四类 prompt |
| 主循环 | `run.py` | 多 Agent 协作：行动Agent + 反思Agent + 记忆Agent + 规划Agent |

### 工作流程
```
1. adb screencap 截图
2. OCR 识别截图中所有文字 + 坐标
3. GroundingDINO 检测截图中所有图标 + 坐标
4. 裁剪每个图标，用 Qwen-VL 生成图标描述
5. 合并文字+图标信息，构建 perception_infos
6. 将截图 + perception_infos + prompt 发给 GPT-4o（行动Agent）
7. GPT-4o 返回 Thought + Action + Operation
8. 执行 Action（Tap/Swipe/Type/Back/Home/Stop）
9. 反思Agent：对比前后截图，判断操作是否正确（A/B/C）
10. 记忆Agent：提取页面重要信息存入 memory
11. 规划Agent：更新已完成内容，跟踪进度
12. 循环
```

### 关键设计
- **纯视觉感知**：不依赖 uiautomator，完全通过 OCR + GroundingDINO + Qwen-VL 感知页面
- **多 Agent 架构**：
  - 行动 Agent（GPT-4o）：决定下一步操作
  - 反思 Agent（GPT-4o）：对比前后截图判断操作效果
  - 记忆 Agent（GPT-4o）：提取和记忆页面关键信息
  - 规划 Agent（GPT-4-turbo）：跟踪任务完成进度
- **坐标直接输出**：LLM 直接输出像素坐标 `Tap (x, y)`，不用元素编号
- **键盘状态检测**：通过 OCR 检测 "ADB Keyboard" 文字判断键盘是否弹出
- **错误恢复**：反思 Agent 判断操作失败时自动 back 回退

### 元素感知方式
**纯视觉，三层感知**：
1. **OCR 层**：ModelScope 的 OCR 检测+识别 pipeline，获取所有文字及坐标
2. **图标检测层**：GroundingDINO 目标检测模型，用 "icon" 作为 prompt 检测所有图标
3. **图标理解层**：裁剪每个图标，用 Qwen-VL 生成自然语言描述

---

## 三、对比总结

| 维度 | AppAgent | Mobile-Agent v2 |
|------|----------|-----------------|
| **元素感知** | uiautomator XML（依赖 UI 树） | OCR + GroundingDINO + Qwen-VL（纯视觉） |
| **定位方式** | SoM 编号（LLM 返回编号） | 直接坐标（LLM 返回像素坐标） |
| **定位精度** | ⭐⭐⭐⭐⭐ 高（元素 bbox 精确） | ⭐⭐⭐ 中（坐标可能偏移） |
| **技术栈兼容** | ❌ 原生/RN 可以，Flutter/WebView 不行 | ✅ 全兼容（纯视觉不依赖 UI 树） |
| **Agent 架构** | 单 Agent + 反思 | 多 Agent（行动+反思+记忆+规划） |
| **模型依赖** | OpenAI / Qwen（1个模型） | GPT-4o + Qwen-VL + GroundingDINO + OCR（4个模型） |
| **部署复杂度** | ⭐ 低 | ⭐⭐⭐⭐ 高（需要本地 GPU 跑检测模型） |
| **API 成本** | 低（每步 1 次 LLM 调用） | 高（每步 2-4 次 LLM 调用 + 图标描述） |
| **速度** | 快（~2-3s/步） | 慢（~8-15s/步，图标描述是瓶颈） |
| **文档/学习** | ✅ 支持（自探索生成元素文档） | ❌ 无 |
| **记忆机制** | ❌ 无 | ✅ 有（记忆 Agent 提取关键信息） |
| **页面遍历** | ❌ 无（面向任务执行） | ❌ 无（面向任务执行） |

---

## 四、Fastbot (字节跳动) 架构分析

### 项目概述
Fastbot 是字节跳动开源的 **基于模型的 GUI 测试工具**，专门用于 App 稳定性测试。它是目前业界最成熟的 App 自动遍历工具之一，核心特点是用 **强化学习（SARSA）** 指导 GUI 探索。

### 技术架构
```
Java 层（基于 Android Monkey 改造）
  ├── 设备交互：获取 UI 树、执行操作（继承 Monkey 框架）
  ├── 截图、Activity 信息采集
  └── 将 GUI 信息传给 Native 层
        ↓ JNI
C++ Native 层（核心算法）
  ├── State：页面状态（Activity名 + Widget树 hash）
  ├── Action：可执行操作（CLICK/BACK/NOP 等）
  ├── Widget：UI 元素（从 Element 构建）
  ├── Graph：状态转移图（State → Action → State）
  ├── ModelReusableAgent：强化学习 Agent
  └── ReuseModel：可持久化的模型（FlatBuffer 序列化）
```

### 核心算法：SARSA 强化学习
- **State**：Activity 名 + UI 树中所有 Widget 的 hash 组合
- **Action**：每个 clickable Widget 生成一个 Action（CLICK/LONG_PRESS/SCROLL 等）+ BACK
- **Reward**：
  - 进入新 Activity → 高奖励
  - 进入已访问但访问次数少的 State → 中等奖励
  - 停留在同一 State → 低/负奖励
- **Q-Value 更新**：SARSA 算法（α=0.25, ε=0.05, γ=0.8）
- **Action 选择**：ε-greedy 策略（95% 选 Q 值最高的 Action，5% 随机探索）

### 关键设计
| 设计 | 说明 |
|------|------|
| **State Hash** | `hash(ActivityName) * 31 XOR combineHash(Widgets)`，相同页面结构 = 相同 State |
| **Widget 合并** | 列表中重复 Widget（如列表项）合并，避免 State 爆炸 |
| **模型复用** | 模型序列化为 FlatBuffer 文件（`/sdcard/fastbot_*.fbm`），下次运行可复用 |
| **Action 饱和** | 一个 Action 被执行次数 ≥ 合并 Widget 数量时标记为饱和，降低优先级 |
| **Alpha 动态调整** | 访问次数 > 20000 时降低学习率，避免过拟合 |
| **概率计算** | `probabilityOfVisitingNewActivities()` 计算 Action 导向新 Activity 的概率 |

### 元素感知方式
- **完全依赖 Android 系统 UI 树**（通过 Monkey 框架的 `AccessibilityNodeInfo`）
- 不使用截图做感知，截图仅用于记录
- 从 UI 树构建 Element → Widget → State → Action 链
- 每秒可执行 12 个 Action（极快，因为不需要截图分析）

### 优势
- ✅ **极快**：12 actions/秒，远超其他方案
- ✅ **智能探索**：强化学习自动学习哪些操作更有价值
- ✅ **模型可复用**：上次学到的模型下次可以继续用
- ✅ **Activity 覆盖率统计**：自动输出覆盖率报告
- ✅ **Crash/ANR 检测**：自动记录崩溃日志
- ✅ **成熟稳定**：字节跳动内部大规模使用

### 局限（实测验证）

**1. 完全依赖 UI 树，Flutter/WebView/游戏无法工作**
- Fastbot 通过 AccessibilityNodeInfo 获取 UI 树
- Flutter 自绘引擎、WebView 内部 DOM、游戏画面都拿不到元素信息
- 遇到这些技术栈时 Fastbot 只能盲目随机点击

**2. 无语义理解，无法处理登录等复杂流程**
- 实测知乎：3 分钟只覆盖 2.66%（8/301 Activity）
- 核心原因：知乎大部分页面需要登录，Fastbot 不理解"登录"语义
- 它会反复触发登录页但无法完成登录，导致被卡住
- 同理无法处理：验证码、滑块验证、引导页、复杂表单

**3. 弹窗和异常页面处理能力弱**
- 虽然能检测到 Activity 切换，但不理解弹窗内容
- 广告弹窗、权限请求、隐私协议等会打断正常遍历流程
- 黑名单只能按 Activity 名过滤，无法按内容过滤

**4. Android 版本兼容性问题**
- 实测 Android 16 (API 36) 直接崩溃（freezeRotation 方法签名变更）
- 官方只支持到 Android 14，新版本需要修改源码重新编译

**5. 部署和二次开发门槛高**
- Java + C++ 混合架构，需要 NDK/CMake/Gradle 编译环境
- 修改探索策略需要改 C++ 代码并重新编译 so 文件
- Android 专属，不支持 iOS（有独立的 Fastbot_iOS 项目）

**6. 页面去重粒度粗**
- 以 Activity 为单位统计覆盖率
- 同一个 Activity 内的不同 Fragment/页面状态无法区分
- 例如知乎的 HostActivity 承载了大量不同页面，但 Fastbot 只算 1 个

---

## 五、三者对比总结

| 维度 | AppAgent | Mobile-Agent v2 | Fastbot |
|------|----------|-----------------|---------|
| **定位** | AI 任务执行 | AI 任务执行 | App 稳定性测试/遍历 |
| **元素感知** | uiautomator XML | OCR+GroundingDINO+Qwen-VL | Android AccessibilityNodeInfo |
| **探索策略** | LLM 决策（无遍历） | LLM 决策（无遍历） | SARSA 强化学习 |
| **速度** | ~3s/步 | ~10s/步 | ~0.08s/步（12/秒） |
| **技术栈兼容** | 原生/RN ✅ Flutter ❌ | 全兼容 ✅ | 原生/RN ✅ Flutter ❌ |
| **页面遍历** | ❌ | ❌ | ✅ 核心功能 |
| **覆盖率统计** | ❌ | ❌ | ✅ Activity 覆盖率 |
| **Crash 检测** | ❌ | ❌ | ✅ |
| **模型复用** | 文档复用 | ❌ | ✅ Q-Value 模型复用 |
| **语义理解** | ✅ LLM 理解页面 | ✅ LLM 理解页面 | ❌ 纯结构 hash |
| **部署难度** | 低（Python+API） | 高（需GPU） | 中（需编译APK） |
| **API 成本** | ~$0.01/步 | ~$0.03/步 | 免费（无 API） |
| **开发语言** | Python | Python | Java + C++ |

---

## 六、对我们方案的启发

### 各项目可复用的设计
1. **Fastbot 的 State Hash**：Activity 名 + Widget 树 hash 组合作为页面唯一标识，这是最成熟的页面去重方案
2. **Fastbot 的强化学习探索**：SARSA + ε-greedy，比简单 DFS/BFS 更智能，优先探索高价值路径
3. **Fastbot 的 Widget 合并**：列表中重复元素合并，避免状态爆炸
4. **Fastbot 的模型复用**：序列化保存，下次运行可继续
5. **AppAgent 的 SoM 标注**：在截图上标注编号让 LLM 选择，比直接输出坐标更准确
6. **Mobile-Agent 的纯视觉感知**：OCR + 图标检测，不依赖 UI 树，兼容所有技术栈
7. **Mobile-Agent 的反思机制**：对比前后截图判断操作效果

### 核心差距分析
Fastbot 已经是一个成熟的 App 遍历工具，但它的核心局限是 **完全依赖 UI 树**，对 Flutter/WebView 无能为力。我们的目标是做一个 **兼容所有技术栈** 的遍历工具。

关键问题：**如何在保持 Fastbot 级别的遍历能力的同时，支持 Flutter/WebView？**

### 推荐方案
**Fastbot 思路 + AI 视觉降级**：

- 核心遍历逻辑参考 Fastbot（State/Action/Graph + 强化学习）
- 元素感知采用分层策略：能拿到 UI 树时用 UI 树（快+准），拿不到时降级到 AI 视觉
- 用 Python 实现，降低开发和部署门槛

```
┌─────────────────────────────────────────────┐
│          遍历引擎（参考 Fastbot）             │
│  - State/Action/Graph 状态转移图             │
│  - 强化学习（SARSA）或优先级探索策略          │
│  - 页面去重：Activity + UI结构hash / 截图hash │
│  - 覆盖率统计、Crash 检测                    │
├─────────────────────────────────────────────┤
│          页面感知层（分层降级）               │
│  L1：uiautomator dump → 解析 clickable 元素  │
│      （原生/RN App，快速精确）               │
│  L2：截图 + LLM 视觉分析 → 识别可点击元素    │
│      （Flutter/WebView/混合App，通用兜底）    │
│  自动检测：UI树元素数 < 阈值 → 切换到 L2     │
├─────────────────────────────────────────────┤
│          操作执行层                          │
│  adb: 截图、tap、swipe、back、text           │
│  异常处理：弹窗检测、crash恢复、超时重试      │
└─────────────────────────────────────────────┘
```
