"""macOS GUI App using PyQt6"""
import sys
import os
import threading
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                              QHBoxLayout, QLabel, QLineEdit, QComboBox,
                              QSpinBox, QDoubleSpinBox, QPushButton, QTextEdit, QPlainTextEdit,
                              QFileDialog, QMessageBox, QCheckBox, QListWidget,
                              QListWidgetItem, QAbstractItemView, QDialog,
                              QSplitter, QScrollArea, QSizePolicy, QInputDialog)
from PyQt6.QtCore import QObject, pyqtSignal, QUrl, Qt
from PyQt6.QtGui import QDesktopServices


def _discover_paddle_vl_model_dir() -> str | None:
    """~/.paddlex/official_models 下匹配 PaddleOCR*VL* 的目录；仅启动调用一次。"""
    root = os.path.expanduser("~/.paddlex/official_models")
    if not os.path.isdir(root):
        return None
    candidates: list[str] = []
    try:
        for name in os.listdir(root):
            p = os.path.join(root, name)
            if not os.path.isdir(p):
                continue
            nl = name.lower()
            if "paddleocr" in nl and "vl" in nl:
                candidates.append(os.path.abspath(p))
    except OSError:
        return None
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]
    for c in candidates:
        if "1.5" in os.path.basename(c):
            return c
    return max(candidates, key=os.path.getmtime)


def _discover_ollama_models_dir() -> str | None:
    """OLLAMA_MODELS 或 ~/.ollama/models；仅启动调用一次。"""
    env = (os.environ.get("OLLAMA_MODELS") or "").strip()
    if env:
        p = os.path.abspath(os.path.expanduser(env))
        if os.path.isdir(p):
            return p
    home = os.path.abspath(os.path.expanduser("~/.ollama/models"))
    if os.path.isdir(home):
        return home
    return None


USAGE_GUIDE_TEXT = """DFS Crawler — 使用说明

一、准备工作
• 手机开启「开发者选项」与「USB 调试」，用数据线连接电脑。
• 电脑已安装 adb，终端执行 adb devices 能看到设备（本 App 打包时可能内置 adb，路径因环境而异）。
• 使用通义千问模式时：需能访问阿里云 DashScope；在下方填写 API Key，或预先设置环境变量 DASHSCOPE_API_KEY。

二、基本操作
1. 设备 Serial：多设备时填写；留空则用默认设备。
2. 刷新 App 列表：加载已安装的第三方应用；同时会执行一次 adb「wm size」并显示逻辑屏宽高（用于点击坐标映射），在列表中可多选要遍历的包名。
3. 不选任何 App：从当前屏幕开始，遍历当前前台应用。
4. 检测模式：
   - rapid：内置 OCR，速度快。
   - paddle / paddle_vl / vlm：本地或 Ollama，按界面提示配置模型目录。
   - qwen_vl：通义 VL 在线识别可点击区域。
   - qwen_vl_dfs：通义 VL 深度理解（页面摘要、模板签名、与父页关系、可点列表）；适合复杂界面与 DFS 策略。
5. 通义模式专用（选 qwen_vl / qwen_vl_dfs 后出现）：
   - 填写 API Key；通义模型可从下拉选择（如 qwen3.5-plus、qwen3-max、qwen-vl-max），也可手动输入其它百炼模型 ID；可改超时（秒）。
   - 「用大模型判断重复页」：勾选后，判断是否「曾到过该逻辑页」优先调用通义（语义）；不勾选则仅用截图 pHash。
   - 「大模型未判重时 pHash 兜底」：在大模型未认定为同页时，再用 pHash 试一次（默认勾选，减少漏判）。
   - 「保存 screen_manifest.json」：在本次任务截图子目录下记录每屏识别结果，便于复盘。
   - 「查看/修改提示词」按钮：打开对话框编辑全局前置；留空并保存则使用内置默认；保存后立即写入配置，下次开始遍历即生效。
   - 「探索策略」（仅 DFS 全理解）：首屏等待秒数、加载检测（转圈/骨架超时则中止）、首屏推断电商/资讯/通用并套用预设、描述黑名单与**控件类型黑名单**（模型 control_kind）、权限与二次确认弹窗策略；统计与 run_summary.json 见日志。
6. 每页最大滑动：当前屏点完后自动向下滚动，继续识别新露出的区域。
   内容类页滑动(DFS)：仅 qwen_vl_dfs 且模型判定为详情/WebView 时单独生效；默认 0，避免在单页内无限下滑，优先探索其它路由。
   弹窗/表单类页的滑动次数由源码 crawler/config.py 中 max_scroll_dialog_page、max_scroll_form_page 控制（默认 0）。
7. 截图目录：建议使用「浏览」选绝对路径；打包 App 时相对路径可能解析到桌面 dfs_screenshots。
8. 慢速调试（可选）：勾选后在每次模拟点击前，于**用于算坐标的截图**旁另存带红色落点方块的 `*_tapmark.png`（便于对照是否点偏）；并延长操作间隔。勾选「显示点按反馈」会尝试通过 adb 打开系统触摸涟漪，结束遍历后恢复。
9. 点击「开始遍历」；运行中可点「停止」。

三、运行时在做什么（简述）
• 深度优先：进入子界面后尽量点完再返回上一层。
• 点击前会校验当前画面与元素来源截图是否一致（避免误点旧坐标）。
• 慢速调试：另存带落点标记的截图；真机无法通过 ADB 在屏幕任意位置画像素，需看系统「显示点按反馈」或对照 *_tapmark.png。
• 通义 DFS 模式：若模型判断与父页逻辑同页且无新入口，可跳过对该屏的子树深挖。
• 结束后可选：按 pHash 对截图做去重分析（可勾选删除重复文件）。

四、常见问题
• 通义报错或超时：检查网络、Key 余额、适当增大超时。
• 点不准：部分机型截图分辨率与触控坐标系不一致，程序会尝试按比例映射；仍异常时可调大「操作间隔」等（见源码 config action_delay）。
• 无法遍历某些 App：风控、黑屏、禁止调试时任何自动化都可能失效。

五、输出位置
每次运行会在「截图目录」下新建子文件夹（包名后缀_时间戳），内含 PNG 截图；若开启 manifest，另有 screen_manifest.json。
"""


class LogSignal(QObject):
    log = pyqtSignal(str)


class LogWriter:
    def __init__(self, signal):
        self.signal = signal
    def write(self, s):
        if s.strip():
            self.signal.log.emit(s)
    def flush(self):
        pass


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("DFS Crawler")
        self.setMinimumSize(720, 560)
        self.resize(1024, 720)
        self._preamble_override = ""

        w = QWidget()
        self.setCentralWidget(w)
        outer = QVBoxLayout(w)
        outer.setContentsMargins(6, 6, 6, 6)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)

        # 左侧：配置与按钮（可滚动）
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        top_inner = QWidget()
        layout = QVBoxLayout(top_inner)
        layout.setContentsMargins(4, 4, 4, 4)
        
        # Serial
        row = QHBoxLayout()
        row.addWidget(QLabel("设备 Serial:"))
        self.serial_edit = QLineEdit()
        self.serial_edit.setPlaceholderText("留空自动检测")
        row.addWidget(self.serial_edit)
        self.refresh_apps_btn = QPushButton("刷新App列表")
        self.refresh_apps_btn.clicked.connect(self.refresh_app_list)
        row.addWidget(self.refresh_apps_btn)
        layout.addLayout(row)

        row_wm = QHBoxLayout()
        row_wm.addWidget(QLabel("逻辑屏 (adb wm size):"))
        self.display_size_label = QLabel("—（点击「刷新App列表」获取）")
        self.display_size_label.setStyleSheet("color: gray;")
        row_wm.addWidget(self.display_size_label)
        row_wm.addStretch()
        layout.addLayout(row_wm)
        
        # App list
        layout.addWidget(QLabel("选择要遍历的App (可多选，留空则遍历当前屏幕):"))
        self.app_list = QListWidget()
        self.app_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.app_list.setMaximumHeight(120)
        layout.addWidget(self.app_list)
        
        # Mode
        row = QHBoxLayout()
        row.addWidget(QLabel("检测模式:"))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(
            [
                "rapid (快速)",
                "paddle (精准)",
                "paddle_vl (VL大模型)",
                "vlm (Ollama)",
                "qwen_vl (通义千问)",
                "qwen_vl_dfs (通义千问·DFS全理解)",
            ]
        )
        self.mode_combo.currentIndexChanged.connect(self.update_mode_hint)
        row.addWidget(self.mode_combo)
        row.addStretch()
        layout.addLayout(row)
        
        # Mode hint
        self.mode_hint = QLabel("✅ 内置模型，开箱即用")
        self.mode_hint.setStyleSheet("color: gray; font-size: 11px; padding-left: 5px;")
        layout.addWidget(self.mode_hint)

        # 模型目录（rapid 隐藏；精准可选；VL / Ollama 必填或指定离线根目录）
        self.model_dir_widget = QWidget()
        md_layout = QVBoxLayout(self.model_dir_widget)
        md_layout.setContentsMargins(0, 0, 0, 0)
        md_row = QHBoxLayout()
        self.model_dir_label = QLabel("模型目录:")
        md_row.addWidget(self.model_dir_label)
        self.model_dir_edit = QLineEdit()
        md_row.addWidget(self.model_dir_edit)
        md_browse = QPushButton("浏览")
        md_browse.clicked.connect(self.browse_model_dir)
        md_row.addWidget(md_browse)
        md_layout.addLayout(md_row)
        self.model_path_hint = QLabel(
            "模型路径说明：建议「浏览」选绝对路径。若填相对路径，均相对于启动本程序时的"
            "「当前工作目录」（打包 App 时 cwd 往往不可控，模型目录请务必用绝对路径）。"
        )
        self.model_path_hint.setWordWrap(True)
        self.model_path_hint.setStyleSheet("color: gray; font-size: 11px; padding-left: 2px;")
        md_layout.addWidget(self.model_path_hint)
        layout.addWidget(self.model_dir_widget)
        
        # API Key (for qwen_vl)
        self.api_key_widget = QWidget()
        ak_layout = QHBoxLayout(self.api_key_widget)
        ak_layout.setContentsMargins(0, 0, 0, 0)
        ak_layout.addWidget(QLabel("API Key:"))
        self.api_key_edit = QLineEdit()
        self.api_key_edit.setPlaceholderText("通义千问API Key（或设置环境变量 DASHSCOPE_API_KEY）")
        self.api_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        ak_layout.addWidget(self.api_key_edit)
        self.api_key_widget.setVisible(False)
        layout.addWidget(self.api_key_widget)

        # 通义：模型名 / 超时 / 已知页策略 / manifest（与 API Key 一起使用）
        self.qwen_opts = QWidget()
        qo = QVBoxLayout(self.qwen_opts)
        qo.setContentsMargins(0, 0, 0, 0)
        row_m = QHBoxLayout()
        row_m.addWidget(QLabel("通义模型:"))
        self.qwen_model_combo = QComboBox()
        self.qwen_model_combo.setEditable(True)
        self.qwen_model_combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        # 与百炼控制台模型市场 ID 一致（qwen3.5-plus、qwen3-max、qwen-vl-*）
        for mid in (
            "qwen3.5-plus",
            "qwen3-max",
            "qwen-vl-max",
            "qwen-vl-plus",
        ):
            self.qwen_model_combo.addItem(mid)
        self.qwen_model_combo.setCurrentText("qwen3.5-plus")
        le = self.qwen_model_combo.lineEdit()
        if le is not None:
            le.setPlaceholderText("下拉选择或输入百炼模型 ID")
        self.qwen_model_combo.setMinimumWidth(220)
        self.qwen_model_combo.setToolTip(
            "百炼多模态常用：qwen3.5-plus、qwen3-max；画面理解专用：qwen-vl-max、qwen-vl-plus。\n"
            "也可输入控制台展示的其它模型名。"
        )
        row_m.addWidget(self.qwen_model_combo)
        qo.addLayout(row_m)
        row_t = QHBoxLayout()
        row_t.addWidget(QLabel("VL 识别超时(秒):"))
        self.qwen_vl_timeout_spin = QSpinBox()
        self.qwen_vl_timeout_spin.setRange(30, 900)
        self.qwen_vl_timeout_spin.setValue(60)
        row_t.addWidget(self.qwen_vl_timeout_spin)
        row_t.addWidget(QLabel("DFS 全理解超时(秒):"))
        self.qwen_dfs_timeout_spin = QSpinBox()
        self.qwen_dfs_timeout_spin.setRange(30, 900)
        self.qwen_dfs_timeout_spin.setValue(120)
        row_t.addWidget(self.qwen_dfs_timeout_spin)
        row_t.addStretch()
        qo.addLayout(row_t)
        self.llm_known_chk = QCheckBox(
            "用大模型判断重复页（推荐开启；通义 Key + DFS 模式时少重复进入同一路由）"
        )
        self.llm_known_chk.setChecked(True)
        qo.addWidget(self.llm_known_chk)
        self.phash_fallback_chk = QCheckBox(
            "大模型未判为同页时，用 pHash 再兜底一次（推荐开启）"
        )
        self.phash_fallback_chk.setChecked(True)
        self.phash_fallback_chk.setToolTip(
            "关闭后仅信大模型语义判重；开启则大模型未命中时仍用截图指纹匹配，减少漏判重复页。"
        )
        qo.addWidget(self.phash_fallback_chk)
        self.manifest_chk = QCheckBox("保存每屏识别到任务目录 screen_manifest.json")
        self.manifest_chk.setChecked(True)
        qo.addWidget(self.manifest_chk)
        preamble_row = QHBoxLayout()
        self.preamble_status_label = QLabel("全局前置提示词：当前使用内置默认")
        self.preamble_status_label.setStyleSheet("color: gray; font-size: 11px;")
        self.preamble_status_label.setWordWrap(True)
        preamble_row.addWidget(self.preamble_status_label, stretch=1)
        self.preamble_btn = QPushButton("查看/修改提示词")
        self.preamble_btn.setToolTip(
            "编辑后点「保存」立即写入配置；下次点击「开始遍历」即使用新提示词。"
        )
        self.preamble_btn.clicked.connect(self.open_preamble_dialog)
        preamble_row.addWidget(self.preamble_btn)
        qo.addLayout(preamble_row)
        self.qwen_opts.setVisible(False)
        layout.addWidget(self.qwen_opts)
        
        # Max scroll
        row = QHBoxLayout()
        row.addWidget(QLabel("每页最大滑动:"))
        self.scroll_spin = QSpinBox()
        self.scroll_spin.setRange(0, 20)
        self.scroll_spin.setValue(3)
        row.addWidget(self.scroll_spin)
        row.addStretch()
        layout.addLayout(row)
        row_cs = QHBoxLayout()
        row_cs.addWidget(QLabel("内容类页滑动(详情/WebView，DFS):"))
        self.content_scroll_spin = QSpinBox()
        self.content_scroll_spin.setRange(0, 20)
        self.content_scroll_spin.setValue(0)
        self.content_scroll_spin.setToolTip(
            "仅 qwen_vl_dfs 且 logical_page_type 为 detail/webview 时生效。"
            "默认 0：不在单页长文/信息流内反复下滑，优先通过点击走向其它页面。"
        )
        row_cs.addWidget(self.content_scroll_spin)
        row_cs.addStretch()
        layout.addLayout(row_cs)

        # 首屏推断、加载检测、黑名单与弹窗策略（通义 DFS）
        self.explore_policy_widget = QWidget()
        ep = QVBoxLayout(self.explore_policy_widget)
        ep.setContentsMargins(0, 0, 0, 0)
        ep.addWidget(QLabel("探索策略（仅 qwen_vl_dfs + 通义 Key）:"))
        self.profile_inference_chk = QCheckBox("首屏推断应用类型并套用预设（电商 / 资讯 / 通用）")
        self.profile_inference_chk.setChecked(True)
        self.profile_inference_chk.setToolTip(
            "首屏截图后调用通义推断类型，合并滚动上限与前置追加；关闭则仅用手动预设。"
        )
        ep.addWidget(self.profile_inference_chk)
        row_pf = QHBoxLayout()
        row_pf.addWidget(QLabel("手动预设覆盖:"))
        self.profile_manual_combo = QComboBox()
        self.profile_manual_combo.addItems(
            [
                "自动（首屏推断）",
                "电商",
                "资讯/WebView",
                "通用",
            ]
        )
        self.profile_manual_combo.setToolTip(
            "选「自动」且勾选推断时使用首屏模型结果；选其它项则跳过推断直接套用该预设。"
        )
        row_pf.addWidget(self.profile_manual_combo)
        row_pf.addStretch()
        ep.addLayout(row_pf)
        row_wait = QHBoxLayout()
        row_wait.addWidget(QLabel("首屏等待(秒):"))
        self.first_shot_delay_spin = QDoubleSpinBox()
        self.first_shot_delay_spin.setRange(0, 60)
        self.first_shot_delay_spin.setSingleStep(0.5)
        self.first_shot_delay_spin.setValue(3)
        row_wait.addWidget(self.first_shot_delay_spin)
        row_wait.addWidget(QLabel("加载检测:"))
        self.loading_detect_chk = QCheckBox("启用")
        self.loading_detect_chk.setChecked(True)
        row_wait.addWidget(self.loading_detect_chk)
        row_wait.addWidget(QLabel("加载最长等待(秒):"))
        self.loading_max_spin = QDoubleSpinBox()
        self.loading_max_spin.setRange(1, 120)
        self.loading_max_spin.setValue(5)
        self.loading_max_spin.setToolTip(
            "若通义判定首屏仍为转圈/骨架屏，在累计等待超过此时长后中止并提示网络或界面异常。"
        )
        row_wait.addWidget(self.loading_max_spin)
        row_wait.addStretch()
        ep.addLayout(row_wait)
        ep.addWidget(QLabel("点击黑名单（每行一条，匹配控件描述子串，不区分大小写）:"))
        self.blacklist_edit = QPlainTextEdit()
        self.blacklist_edit.setPlaceholderText(
            "例如：立即支付\n确认付款\n删除账号\n留空则仅用下方内置高危词（destructive 等，见 config）"
        )
        self.blacklist_edit.setMaximumHeight(72)
        ep.addWidget(self.blacklist_edit)
        ep.addWidget(
            QLabel("控件类型黑名单（模型标注 control_kind；勾选表示禁止点击该类型）:")
        )
        row_k1 = QHBoxLayout()
        self.ck_kind_text_input = QCheckBox("输入框 text_input")
        self.ck_kind_search_entry = QCheckBox("搜索入口 search_entry")
        self.ck_kind_payment = QCheckBox("支付 payment")
        self.ck_kind_destructive = QCheckBox("高危 destructive")
        self.ck_kind_external = QCheckBox("外链/分享 external")
        self.ck_kind_ad = QCheckBox("广告 ad")
        for c in (
            self.ck_kind_text_input,
            self.ck_kind_search_entry,
            self.ck_kind_payment,
            self.ck_kind_destructive,
            self.ck_kind_external,
            self.ck_kind_ad,
        ):
            c.setChecked(True)
            row_k1.addWidget(c)
        row_k1.addStretch()
        ep.addLayout(row_k1)
        row_k2 = QHBoxLayout()
        self.ck_kind_system_settings = QCheckBox("系统设置 system_settings")
        self.ck_kind_toggle = QCheckBox("开关 toggle")
        self.ck_kind_system_settings.setChecked(False)
        self.ck_kind_toggle.setChecked(False)
        row_k2.addWidget(self.ck_kind_system_settings)
        row_k2.addWidget(self.ck_kind_toggle)
        row_k2.addStretch()
        ep.addLayout(row_k2)
        row_pol = QHBoxLayout()
        row_pol.addWidget(QLabel("权限弹窗:"))
        self.permission_combo = QComboBox()
        self.permission_combo.addItems(["拒绝授权（不点允许/同意）", "允许授权（不点拒绝）", "跳过不点"])
        row_pol.addWidget(self.permission_combo)
        row_pol.addWidget(QLabel("二次确认:"))
        self.secondary_combo = QComboBox()
        self.secondary_combo.addItems(["优先取消（不点支付/删除等）", "优先确定（不点取消）", "跳过不点"])
        row_pol.addWidget(self.secondary_combo)
        row_pol.addStretch()
        ep.addLayout(row_pol)
        self.explore_policy_widget.setVisible(False)
        layout.addWidget(self.explore_policy_widget)
        
        # Output dir
        row = QHBoxLayout()
        row.addWidget(QLabel("截图目录:"))
        default_output = os.path.expanduser("~/Desktop/dfs_screenshots")
        self.output_edit = QLineEdit(default_output)
        row.addWidget(self.output_edit)
        browse_btn = QPushButton("浏览")
        browse_btn.clicked.connect(self.browse_output)
        row.addWidget(browse_btn)
        open_out_btn = QPushButton("打开")
        open_out_btn.clicked.connect(self.open_output_dir)
        row.addWidget(open_out_btn)
        layout.addLayout(row)
        self.output_hint = QLabel(
            "截图路径说明：优先用绝对路径或「浏览」。若填相对路径——用源码/命令行运行时相对于"
            "「当前工作目录」；用 PyInstaller 打包的 App 运行时，相对路径会固定解析到"
            "「桌面/dfs_screenshots」（与 crawler/config.resolve_screenshot_dir 一致）。"
        )
        self.output_hint.setWordWrap(True)
        self.output_hint.setStyleSheet("color: gray; font-size: 11px; padding-left: 2px;")
        layout.addWidget(self.output_hint)

        row_dbg = QHBoxLayout()
        self.debug_slow_tap_chk = QCheckBox(
            "慢速调试：延长操作间隔，并在点击用截图上保存落点标记（*_tapmark.png）"
        )
        self.debug_slow_tap_chk.setToolTip(
            "在用于计算坐标的 PNG 上按 bbox 中心绘制红色方块（默认 10×10 像素）并另存，"
            "便于对照模型框与真实点击；真机无法通过 ADB 画任意像素点，故以截图标注为准。"
        )
        row_dbg.addWidget(self.debug_slow_tap_chk)
        self.debug_show_touches_chk = QCheckBox("同时尝试开启系统「显示点按反馈」")
        self.debug_show_touches_chk.setToolTip(
            "遍历结束后恢复原设置。若无效请在 开发者选项 中手动开启「显示点按操作反馈」。"
        )
        row_dbg.addWidget(self.debug_show_touches_chk)
        row_dbg.addStretch()
        layout.addLayout(row_dbg)

        # 遍历结束后去重（替代无 stdin 时的 input）
        self.dedup_chk = QCheckBox("遍历结束后执行截图去重分析（pHash，阈值同「页面相似度」配置）")
        layout.addWidget(self.dedup_chk)
        self.dedup_delete_chk = QCheckBox("同时删除判定为重复的截图文件（不可恢复）")
        self.dedup_delete_chk.setEnabled(False)
        self.dedup_chk.toggled.connect(self._on_dedup_toggled)
        layout.addWidget(self.dedup_delete_chk)

        # Buttons
        row = QHBoxLayout()
        self.usage_btn = QPushButton("使用说明")
        self.usage_btn.clicked.connect(self.show_usage_guide)
        row.addWidget(self.usage_btn)
        row.addStretch()
        self.start_btn = QPushButton("开始遍历")
        self.start_btn.clicked.connect(self.start_crawl)
        row.addWidget(self.start_btn)
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stop_crawl)
        row.addWidget(self.stop_btn)
        layout.addLayout(row)

        scroll.setWidget(top_inner)
        scroll.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )

        # 右侧：日志（与左侧约 1:1，可拖动分割条）
        log_panel = QWidget()
        log_layout = QVBoxLayout(log_panel)
        log_layout.setContentsMargins(0, 0, 0, 0)
        log_layout.addWidget(QLabel("日志:"))
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        self.log_text.setMinimumWidth(240)
        self.log_text.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        log_layout.addWidget(self.log_text)

        splitter.addWidget(scroll)
        splitter.addWidget(log_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([500, 524])

        outer.addWidget(splitter)

        self.log_signal = LogSignal()
        self.log_signal.log.connect(self.append_log)
        self.running = False
        self.crawler = None
        self._discovered_paddle_vl = _discover_paddle_vl_model_dir()
        self._discovered_ollama = _discover_ollama_models_dir()
        self.update_mode_hint(self.mode_combo.currentIndex())
        try:
            from crawler import config as _cfg

            po = (_cfg.get("llm_exploration_mission_preamble_override") or "").strip()
            if po:
                self._preamble_override = po
                self._refresh_preamble_status_label()
        except Exception:
            pass

    def _on_dedup_toggled(self, checked: bool):
        self.dedup_delete_chk.setEnabled(checked)
        if not checked:
            self.dedup_delete_chk.setChecked(False)

    def _exploration_profile_manual_from_gui(self) -> str:
        i = self.profile_manual_combo.currentIndex()
        return ("auto", "ecommerce", "content_webview", "generic")[min(i, 3)]

    def _permission_strategy_from_gui(self) -> str:
        return ("deny", "allow", "skip")[self.permission_combo.currentIndex()]

    def _secondary_strategy_from_gui(self) -> str:
        return ("prefer_cancel", "prefer_ok", "skip")[self.secondary_combo.currentIndex()]

    def _tap_blacklist_from_gui(self) -> list[str]:
        t = self.blacklist_edit.toPlainText()
        return [ln.strip() for ln in t.splitlines() if ln.strip()]

    def _tap_blacklist_control_kinds_from_gui(self) -> list[str]:
        pairs = [
            (self.ck_kind_text_input, "text_input"),
            (self.ck_kind_search_entry, "search_entry"),
            (self.ck_kind_payment, "payment"),
            (self.ck_kind_destructive, "destructive"),
            (self.ck_kind_external, "external"),
            (self.ck_kind_ad, "ad"),
            (self.ck_kind_system_settings, "system_settings"),
            (self.ck_kind_toggle, "toggle"),
        ]
        return [kind for chk, kind in pairs if chk.isChecked()]
    
    def browse_model_dir(self):
        d = QFileDialog.getExistingDirectory(self, "选择本地模型目录")
        if d:
            self.model_dir_edit.setText(d)
    
    def browse_output(self):
        d = QFileDialog.getExistingDirectory(self, "选择截图目录")
        if d:
            self.output_edit.setText(d)

    def refresh_app_list(self):
        """Refresh installed app list from device."""
        self.app_list.clear()
        self.append_log("正在获取App列表...")
        try:
            from crawler import device, config
            serial = self.serial_edit.text().strip()
            if serial:
                config.update({"device_serial": serial})
            else:
                config.update({"device_serial": None})
            try:
                w, h = device.refresh_display_size_from_adb()
                self.display_size_label.setText(f"{w} × {h}")
                self.display_size_label.setStyleSheet("")
                self.append_log(f"逻辑屏: {w} × {h}（已缓存，用于点击坐标映射）")
            except Exception as e:
                self.display_size_label.setText("获取失败")
                self.display_size_label.setStyleSheet("color: #c00;")
                self.append_log(f"获取逻辑屏尺寸失败: {e}")
            packages = device.list_packages(third_party_only=True)
            for pkg in packages:
                self.app_list.addItem(pkg)
            self.append_log(f"获取到 {len(packages)} 个第三方App")
        except Exception as e:
            self.append_log(f"获取App列表失败: {e}")

    def open_output_dir(self):
        raw = self.output_edit.text().strip()
        path = os.path.abspath(os.path.expanduser(raw)) if raw else ""
        if not path or not os.path.isdir(path):
            QMessageBox.warning(
                self,
                "截图目录",
                "该路径不是已存在的文件夹。请先「浏览」选择目录，或运行遍历生成截图后再打开。",
            )
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))
    
    def append_log(self, text):
        self.log_text.append(text.rstrip())

    def show_usage_guide(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("使用说明")
        dlg.setMinimumSize(520, 440)
        v = QVBoxLayout(dlg)
        te = QTextEdit()
        te.setReadOnly(True)
        te.setPlainText(USAGE_GUIDE_TEXT)
        te.setStyleSheet("font-size: 13px;")
        v.addWidget(te)
        close_btn = QPushButton("关闭")
        close_btn.clicked.connect(dlg.accept)
        v.addWidget(close_btn)
        dlg.exec()

    def _refresh_preamble_status_label(self):
        o = (self._preamble_override or "").strip()
        if not o:
            self.preamble_status_label.setText("全局前置提示词：当前使用内置默认")
        else:
            n = len(o)
            self.preamble_status_label.setText(f"全局前置提示词：已自定义（{n} 字）")

    def _apply_preamble_to_config(self):
        try:
            from crawler import config

            config.update(
                {
                    "llm_exploration_mission_preamble_override": (
                        self._preamble_override or ""
                    ).strip()
                }
            )
        except Exception:
            pass

    def open_preamble_dialog(self):
        from crawler.perceive import LLM_EXPLORATION_MISSION_PREAMBLE

        dlg = QDialog(self)
        dlg.setWindowTitle("查看/修改全局前置提示词")
        dlg.resize(680, 520)
        v = QVBoxLayout(dlg)
        hint = QLabel(
            "作用于：DFS 全理解、已知页重复判断、通义 VL 两步识别。\n"
            "• 留空并点「保存」= 使用内置默认（源码 LLM_EXPLORATION_MISSION_PREAMBLE）。\n"
            "• 填写内容 = 完全替换内置段落。\n"
            "「填入内置默认」可将编辑区替换为默认全文，便于在此基础上修改。"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray; font-size: 12px;")
        v.addWidget(hint)
        te = QPlainTextEdit()
        te.setPlainText(self._preamble_override)
        te.setMinimumHeight(300)
        te.setPlaceholderText("留空并保存表示使用内置默认提示词。")
        v.addWidget(te)

        row = QHBoxLayout()
        btn_fill = QPushButton("填入内置默认")
        btn_clear = QPushButton("清空（使用内置）")
        btn_fill.clicked.connect(lambda: te.setPlainText(LLM_EXPLORATION_MISSION_PREAMBLE))
        btn_clear.clicked.connect(te.clear)
        row.addWidget(btn_fill)
        row.addWidget(btn_clear)
        row.addStretch()
        v.addLayout(row)

        row2 = QHBoxLayout()
        row2.addStretch()
        btn_save = QPushButton("保存")
        btn_cancel = QPushButton("取消")
        btn_save.setDefault(True)
        row2.addWidget(btn_save)
        row2.addWidget(btn_cancel)
        v.addLayout(row2)

        def do_save():
            self._preamble_override = te.toPlainText().strip()
            self._refresh_preamble_status_label()
            self._apply_preamble_to_config()
            self.append_log(
                "[GUI] 全局前置提示词已保存，已写入配置；开始遍历时将使用当前内容。"
            )
            dlg.accept()

        btn_save.clicked.connect(do_save)
        btn_cancel.clicked.connect(dlg.reject)

        dlg.exec()

    def start_crawl(self):
        if self.running:
            return
        self.running = True
        self.start_btn.setEnabled(False)
        self.stop_btn.setEnabled(True)
        self.log_text.clear()
        
        mode_text = self.mode_combo.currentText().split()[0]  # "rapid (快速)" -> "rapid"
        model_path = self.model_dir_edit.text().strip()

        if mode_text in ("qwen_vl", "qwen_vl_dfs"):
            gui_key = self.api_key_edit.text().strip()
            env_key = (os.environ.get("DASHSCOPE_API_KEY") or "").strip()
            if not gui_key and not env_key:
                entered, ok = QInputDialog.getText(
                    self,
                    "API Key",
                    "使用通义千问需要 DashScope API Key。\n"
                    "请输入密钥（将填入下方「API Key」框）；或点取消后在界面填写 / 设置环境变量 DASHSCOPE_API_KEY。",
                    QLineEdit.EchoMode.Password,
                )
                if ok and entered.strip():
                    self.api_key_edit.setText(entered.strip())
                else:
                    QMessageBox.warning(
                        self,
                        "API Key",
                        "未填写 API Key，无法开始遍历。\n"
                        "请在「API Key」框中填写，或设置环境变量 DASHSCOPE_API_KEY。",
                    )
                    self.api_key_edit.setFocus()
                    self.running = False
                    self.start_btn.setEnabled(True)
                    self.stop_btn.setEnabled(False)
                    return

        if mode_text == "paddle_vl" and not model_path:
            QMessageBox.warning(
                self,
                "模型目录",
                "PaddleOCR-VL 仅使用本地离线模型，请先点击「浏览」选择已下载的模型目录。",
            )
            self.running = False
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            return

        if mode_text == "vlm" and not model_path:
            QMessageBox.warning(
                self,
                "模型目录",
                "Ollama 模式需指定本地模型根目录（对应环境变量 OLLAMA_MODELS），\n"
                "请放入已离线准备好的模型文件后再选择该目录。",
            )
            self.running = False
            self.start_btn.setEnabled(True)
            self.stop_btn.setEnabled(False)
            return

        cfg = {
            "detect_mode": mode_text,
            "device_serial": self.serial_edit.text() or None,
            "max_scroll_per_page": self.scroll_spin.value(),
            "max_scroll_content_page": self.content_scroll_spin.value(),
            "screenshot_dir": self.output_edit.text(),
            "paddle_model_dir": model_path if mode_text == "paddle" else "",
            "paddle_vl_model_dir": model_path if mode_text == "paddle_vl" else "",
            "ollama_models_dir": model_path if mode_text == "vlm" else "",
            "qwen_api_key": self.api_key_edit.text().strip()
            if mode_text in ("qwen_vl", "qwen_vl_dfs")
            else "",
            "qwen_model": self.qwen_model_combo.currentText().strip() or "qwen3.5-plus",
            "qwen_vl_timeout": self.qwen_vl_timeout_spin.value(),
            "qwen_vl_dfs_timeout": self.qwen_dfs_timeout_spin.value(),
            "llm_logical_known_page": (
                self.llm_known_chk.isChecked()
                if mode_text in ("qwen_vl", "qwen_vl_dfs")
                else False
            ),
            "use_phash_fallback_for_duplicate": (
                self.phash_fallback_chk.isChecked()
                if mode_text in ("qwen_vl", "qwen_vl_dfs")
                else True
            ),
            "save_screen_manifest": self.manifest_chk.isChecked(),
            "llm_exploration_mission_preamble_override": (
                (self._preamble_override or "").strip()
                if mode_text in ("qwen_vl", "qwen_vl_dfs")
                else ""
            ),
            "dedup_after_crawl": self.dedup_chk.isChecked(),
            "dedup_delete_repeats": self.dedup_chk.isChecked() and self.dedup_delete_chk.isChecked(),
            "debug_slow_tap_mode": self.debug_slow_tap_chk.isChecked(),
            "debug_try_show_touches": self.debug_show_touches_chk.isChecked(),
            # 首屏推断 / 加载 / 黑名单（GUI 在 DFS 模式下写入；其它模式由默认值占位）
            "app_profile_inference": (
                self.profile_inference_chk.isChecked()
                if mode_text == "qwen_vl_dfs"
                else True
            ),
            "exploration_profile_manual": (
                self._exploration_profile_manual_from_gui()
                if mode_text == "qwen_vl_dfs"
                else "auto"
            ),
            "first_screenshot_delay_sec": float(self.first_shot_delay_spin.value()),
            "enable_loading_screen_detection": (
                self.loading_detect_chk.isChecked()
                if mode_text == "qwen_vl_dfs"
                else True
            ),
            "loading_ui_max_wait_sec": float(self.loading_max_spin.value()),
            "tap_blacklist_keywords": (
                self._tap_blacklist_from_gui()
                if mode_text == "qwen_vl_dfs"
                else []
            ),
            "tap_blacklist_control_kinds": (
                self._tap_blacklist_control_kinds_from_gui()
                if mode_text == "qwen_vl_dfs"
                else []
            ),
            "permission_dialog_strategy": (
                self._permission_strategy_from_gui()
                if mode_text == "qwen_vl_dfs"
                else "deny"
            ),
            "secondary_confirm_strategy": (
                self._secondary_strategy_from_gui()
                if mode_text == "qwen_vl_dfs"
                else "prefer_cancel"
            ),
            "llm_exploration_mission_preamble_append": "",
        }
        
        # Get selected apps
        selected_apps = [item.text() for item in self.app_list.selectedItems()]
        
        def run():
            old_out, old_err = sys.stdout, sys.stderr
            writer = LogWriter(self.log_signal)
            sys.stdout = sys.stderr = writer
            try:
                from crawler import config
                from crawler.crawler import Crawler

                if selected_apps:
                    for i, pkg in enumerate(selected_apps, 1):
                        if not self.running:
                            break
                        print(f"\n=== App {i}/{len(selected_apps)}: {pkg} ===")
                        config.update(cfg)
                        config.ensure_dirs()
                        self.crawler = Crawler(target_package=pkg)
                        self.crawler.crawl()
                else:
                    config.update(cfg)
                    config.ensure_dirs()
                    self.crawler = Crawler()
                    self.crawler.crawl()
            except Exception as e:
                import traceback
                traceback.print_exc()
            finally:
                sys.stdout, sys.stderr = old_out, old_err
                self.log_signal.log.emit("\n=== 遍历结束 ===")
                self.running = False
                self.crawler = None
        
        threading.Thread(target=run, daemon=True).start()
    
    def stop_crawl(self):
        if self.crawler:
            self.crawler.stop()
        self.running = False
        self.start_btn.setEnabled(True)
        self.stop_btn.setEnabled(False)
        self.log_signal.log.emit(
            "\n=== 用户停止 ===\n"
            "（若正在等待通义 HTTP，须等当前请求结束或超时后才会完全停住；"
            "DFS 递归已改为立即停止后续步骤。）"
        )
    
    def update_mode_hint(self, index):
        hints = [
            "✅ 内置模型，无需模型目录",
            "精准：模型目录可留空（HF/在线）或选本地文件夹（内含 PP-OCRv5_server_det 与 PP-OCRv5_server_rec）",
            "VL大模型：仅离线 — 请选择已下载的 PaddleOCR-VL 模型目录",
            "Ollama：仅离线 — 请选择 Ollama 模型根目录（设置 OLLAMA_MODELS），并启动 ollama serve",
            "通义千问VL：在线 API — 填 Key；下方可下拉选模型、超时、重复页判断与 manifest",
            "通义千问·DFS全理解：下方可下拉选模型与超时；可勾选大模型判重、pHash 兜底与 manifest 落盘",
        ]
        self.mode_hint.setText(hints[index])

        self.model_dir_widget.setVisible(index not in [0, 4, 5])
        self.api_key_widget.setVisible(index in (4, 5))
        self.qwen_opts.setVisible(index in (4, 5))
        self.explore_policy_widget.setVisible(index == 5)
        if index == 1:
            self.model_dir_label.setText("模型目录（可选）:")
            self.model_dir_edit.setPlaceholderText(
                "留空=HF缓存或在线下载；或选含 det/rec 子目录的本地文件夹"
            )
            cur = self.model_dir_edit.text().strip().replace("\\", "/").lower()
            if "paddlex" in cur or "ollama" in cur:
                self.model_dir_edit.clear()
        elif index == 2:
            self.model_dir_label.setText("模型目录（必填）:")
            self.model_dir_edit.setPlaceholderText("例如 ~/.paddlex/official_models/PaddleOCR-VL-1.5")
            cur = self.model_dir_edit.text().strip().replace("\\", "/").lower()
            if not cur or "ollama" in cur:
                fallback = os.path.expanduser("~/.paddlex/official_models/PaddleOCR-VL-1.5")
                self.model_dir_edit.setText(self._discovered_paddle_vl or fallback)
        elif index == 3:
            self.model_dir_label.setText("模型目录（必填）:")
            self.model_dir_edit.setPlaceholderText("Ollama 模型根目录，如 ~/.ollama/models 或自定义 OLLAMA_MODELS")
            cur = self.model_dir_edit.text().strip().replace("\\", "/").lower()
            if not cur or "paddlex" in cur:
                fallback = os.path.expanduser("~/.ollama/models")
                self.model_dir_edit.setText(self._discovered_ollama or fallback)


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
