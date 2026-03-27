import os
import sys

CONFIG = {
    "detect_mode": "rapid",  # "rapid", "paddle", "paddle_vl", "vlm", "qwen_vl", or "qwen_vl_dfs"
    "max_scroll_per_page": 3,
    # qwen_vl_dfs：按 logical_page_type 区分向下滚动（避免单页空转；弹窗/表单默认不滑）
    "max_scroll_content_page": 0,
    "max_scroll_dialog_page": 0,
    "max_scroll_form_page": 0,
    "page_similarity_threshold": 10,
    "scroll_similarity_threshold": 5,
    # 子页返回父页、_navigate_back_to 兜底：依次尝试的手势名（见 crawler 与 device）
    "navigation_gesture_sequence": [
        "back",
        "edge_swipe_back",
        "swipe_left",
        "swipe_right",
        "swipe_down_dismiss",
    ],
    # 返回兜底 OCR：desc 含下列子串则尝试点击（可覆盖弹窗/引导/权限等）
    "dismiss_tap_keywords": [
        "关闭",
        "取消",
        "返回",
        "×",
        "X",
        "x",
        "确定",
        "知道了",
        "我知道了",
        "跳过",
        "暂不",
        "以后再说",
        "下次再说",
        "忽略",
        "完成",
        "好的",
        "下一步",
        "暂不登录",
        "暂不授权",
    ],
    "action_delay": 2.2,
    # adb input swipe：水平滑动的时长(ms)、两端留白比例(相对屏宽)
    "swipe_duration_ms": 300,
    "swipe_edge_margin_ratio": 0.15,
    # swipe_down_dismiss：纵向起点/终点（屏高比例），略上移起点、拉长终点更易拖关底部 Sheet
    "swipe_down_dismiss_y1_ratio": 0.32,
    "swipe_down_dismiss_y2_ratio": 0.88,
    "screenshot_dir": "./screenshots",
    # paddle（精准）可选：留空则 HF 缓存或在线下载；有值则仅用该目录下离线 det/rec
    "paddle_model_dir": "",
    # paddle_vl：必填离线目录（GUI 校验）
    "paddle_vl_model_dir": "",
    # vlm：Ollama 模型根目录，设置环境变量 OLLAMA_MODELS，仅用本地已存在的模型
    "ollama_models_dir": "",
    "vlm_endpoint": "http://localhost:11434",
    "vlm_model": "qwen2.5vl:7b",
    # qwen_vl：百炼 DashScope 多模态（GUI 下拉含 qwen3.5-plus、qwen3-max、qwen-vl-* 等）
    "qwen_api_key": "",  # 或设置环境变量 DASHSCOPE_API_KEY
    "qwen_model": "qwen3.5-plus",
    # 通义 VL 普通识别、已知页匹配 超时（秒）
    "qwen_vl_timeout": 60,
    "qwen_vl_match_timeout": 90,
    # 非空则替换 perceive.LLM_EXPLORATION_MISSION_PREAMBLE（DFS 全理解 / 已知页匹配 / 通义 VL 两步识别共用）
    "llm_exploration_mission_preamble_override": "",
    # qwen_vl_dfs：单次多模态耗时可能较长
    "qwen_vl_dfs_timeout": 120,
    # 首屏推断、加载检测等短请求超时（秒）
    "qwen_vl_aux_llm_timeout": 45,
    # 通义模式且已配置 Key 时：默认用大模型判断「是否回到已访问过的逻辑页」（更像人做 DFS、少重复）
    "llm_logical_known_page": True,
    # 大模型未判为同一页时，是否仍用 pHash 兜底（建议 True，减少漏判）
    "use_phash_fallback_for_duplicate": True,
    # qwen_vl_dfs：点击后 pHash 仍判定与首屏同屏时，是否再跑一次全理解（区分未点中、需手势等）
    "same_page_post_tap_inference": True,
    # 点击后与「本页首屏」是否算同屏：phash=仅感知哈希；llm=仅通义双图；phash_then_llm=pHash 判同后再通义（省调用）
    "post_tap_same_screen_mode": "phash_then_llm",
    # qwen_vl_dfs：dialog 且模型建议 swipe_down_dismiss 时，本页可点项与向下滚动均穷尽后再试一次下滑关闭（避免只点关闭、不执行手势）
    "dialog_exhaust_try_swipe_dismiss": True,
    # 下滑关闭仍同屏时，再试一次系统 BACK（多数登录 Sheet/弹窗可关；若误退整页可关此项）
    "dialog_exhaust_try_back_after_swipe": True,
    # 在每次截图任务目录写入 screen_manifest.json
    "save_screen_manifest": True,
    "device_serial": None,
    "screen_width": 1080,
    "screen_height": 2400,
    # 非 TTY（如 GUI）时由界面勾选触发；终端仍可用 input() 交互
    "dedup_after_crawl": False,
    "dedup_delete_repeats": False,
    # 慢速调试：延长 action_delay、在截图上标注落点；可选尝试系统 show_touches
    "debug_slow_tap_mode": False,
    "debug_action_delay_multiplier": 2.0,
    "debug_tap_marker_size": 10,
    "debug_try_show_touches": False,
    # —— 首屏推断、加载检测、探索预设（qwen_vl_dfs + 通义 Key）——
    "app_profile_inference": True,
    # auto：首屏截图后调用通义推断；否则直接套用对应预设
    "exploration_profile_manual": "auto",
    "first_screenshot_delay_sec": 3.0,
    "enable_loading_screen_detection": True,
    "loading_ui_max_wait_sec": 5.0,
    "loading_check_poll_interval_sec": 1.0,
    # 在 override 或内置 preamble 之后再拼接（用于按应用类型追加策略）
    "llm_exploration_mission_preamble_append": "",
    # 点击黑名单：desc 子串匹配（不区分大小写）则跳过
    "tap_blacklist_keywords": [],
    # 模型为每个可点击项标注的 control_kind，若出现在此列表则跳过（空列表表示不按类型过滤）
    # 推荐默认：输入、支付、高危、外链/分享、广告；系统设置与开关默认不勾，可按需加入
    "tap_blacklist_control_kinds": [
        "text_input",
        "search_entry",
        "payment",
        "destructive",
        "external",
        "ad",
    ],
    "destructive_confirm_keywords": [
        "支付",
        "付款",
        "立即支付",
        "确认支付",
        "删除",
        "确认删除",
        "注销",
    ],
    "permission_grant_keywords": [
        "允许",
        "同意",
        "始终允许",
        "仅在使用中允许",
        "使用应用时允许",
    ],
    "permission_deny_keywords": ["拒绝", "不允许", "禁止"],
    # 权限类弹窗：deny=不点授权类；allow=不点拒绝类；skip=不点任何（由程序尝试返回）
    "permission_dialog_strategy": "deny",
    # 二次确认类弹窗：prefer_cancel=不点高危确认；prefer_ok=不点纯取消；skip=不点任何
    "secondary_confirm_strategy": "prefer_cancel",
    # 默认 False：点击仅用 adb「input tap」，坐标 = VLM 框中心经 bbox_to_tap_xy 映射到 wm size（与截图比例一致）。
    # True 时额外做 uiautomator dump 纠偏（含落点的 clickable / 关键词关闭按钮），易与模型意图不一致导致点偏。
    "tap_refine_with_ui_automator": False,
    # VLM 框偏大/偏时：在框附近裁剪后跑 OCR，用与框相交的文字 bbox 替代原框再取中心（需 rapidocr 或 paddle）
    "tap_refine_with_ocr": True,
    "tap_refine_ocr_engine": "rapid",  # rapid | paddle
    "tap_refine_ocr_min_conf": 0.45,
    # 相对 VLM 框宽高扩展再裁剪做 OCR，略大于框以包住整行字；过大则变慢
    "tap_refine_ocr_crop_pad_ratio": 0.15,
    "tap_ui_automator_timeout_sec": 12,
    "tap_ui_automator_keyword_fallback": True,
    # 非空则仅用该列表做关键词备选；None 表示复用 dismiss_tap_keywords
    "tap_ui_automator_fallback_keywords": None,
    # 极少数 ROM 的 bounds 为全闭区间；默认 false（左闭右开）
    "tap_ui_automator_bounds_inclusive": False,
}


# 探索预设：apply_exploration_preset 合并进 CONFIG（滚动上限 + preamble 追加）
EXPLORATION_PRESETS = {
    "ecommerce": {
        "max_scroll_per_page": 2,
        "max_scroll_content_page": 0,
        "max_scroll_dialog_page": 0,
        "max_scroll_form_page": 1,
        "llm_exploration_mission_preamble_append": (
            "【本任务应用类型预设：电商】\n"
            "优先覆盖：首页底栏 Tab、商品列表进入商详、购物车、结算/订单确认路径上的界面；"
            "避免在首页 Feed 内无限下滑。商详与长文页少滑，优先点返回或跨模块入口。\n"
            "严禁点击最终「确认支付/立即付款/输入支付密码」等完成交易的控件；"
            "如遇登录/绑卡/实名，优先点跳过、关闭、返回，不填写真实信息。"
        ),
    },
    "content_webview": {
        "max_scroll_per_page": 3,
        "max_scroll_content_page": 0,
        "max_scroll_dialog_page": 0,
        "max_scroll_form_page": 0,
        "llm_exploration_mission_preamble_append": (
            "【本任务应用类型预设：资讯/WebView】\n"
            "优先覆盖：频道、栏目、列表中的不同文章/详情入口；单篇正文内少滑、少点正文内链。"
            "全屏 WebView 以「返回上一列表/上一频道」为主，避免在同一 H5 内无限深链。"
        ),
    },
    "generic": {
        "max_scroll_per_page": 3,
        "max_scroll_content_page": 0,
        "max_scroll_dialog_page": 0,
        "max_scroll_form_page": 0,
        "llm_exploration_mission_preamble_append": "",
    },
}


# 与 perceive / GUI 一致的 control_kind 枚举（模型应从中选一；未知则按 other）
CONTROL_KIND_ALLOWED = frozenset(
    {
        "text_input",
        "search_entry",
        "payment",
        "destructive",
        "external",
        "ad",
        "system_settings",
        "toggle",
        "nav",
        "list_item",
        "tab",
        "button",
        "other",
    }
)


def apply_exploration_preset(profile_id: str) -> dict:
    """将探索预设合并到 CONFIG。返回本次写入的键值（便于日志）。"""
    pid = (profile_id or "").strip().lower().replace("-", "_")
    if pid not in EXPLORATION_PRESETS:
        pid = "generic"
    p = EXPLORATION_PRESETS[pid]
    keys = (
        "max_scroll_per_page",
        "max_scroll_content_page",
        "max_scroll_dialog_page",
        "max_scroll_form_page",
        "llm_exploration_mission_preamble_append",
    )
    out = {k: p[k] for k in keys if k in p}
    CONFIG.update(out)
    return out


def get(key, default=None):
    return CONFIG.get(key, default)

def update(overrides: dict):
    CONFIG.update(overrides)


def resolve_screenshot_dir() -> str:
    """Absolute, writable base directory for screenshots.

    PyInstaller .app often has a read-only cwd; relative paths must not be
    resolved against cwd when frozen.
    """
    raw = CONFIG.get("screenshot_dir")
    if raw is None or not str(raw).strip():
        raw = os.path.join("~", "Desktop", "dfs_screenshots")
    base = os.path.expanduser(str(raw).strip())
    frozen = getattr(sys, "frozen", False)
    if not os.path.isabs(base):
        if frozen:
            base = os.path.join(os.path.expanduser("~"), "Desktop", "dfs_screenshots")
        else:
            base = os.path.abspath(base)
    return base


def ensure_dirs():
    os.makedirs(resolve_screenshot_dir(), exist_ok=True)
