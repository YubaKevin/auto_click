import os
import sys
import time
import json
from datetime import datetime
from . import config, device, manifest, perceive
from .state import PageState, StateManager


class CrawlerStopped(Exception):
    """用户点击停止后的协作式中断（在长时间 HTTP 期间须等当前请求结束）。"""


class CrawlerAborted(Exception):
    """首屏加载超时等致命中止（非用户点停止）。"""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    print(f"[{ts}] {msg}", flush=True)


def _stdin_interactive() -> bool:
    """GUI / PyInstaller 常无可用 stdin，`input()` 会 EOFError。"""
    try:
        return sys.stdin is not None and sys.stdin.isatty()
    except (AttributeError, OSError):
        return False


def _detect_engine_label() -> str:
    mode = config.get("detect_mode", "rapid")
    if mode == "qwen_vl_dfs":
        model = (config.get("qwen_model") or "qwen3.5-plus").strip() or "qwen3.5-plus"
        return f"通义千问VL·DFS全理解（DashScope · {model}）"
    if mode == "qwen_vl":
        model = (config.get("qwen_model") or "qwen3.5-plus").strip() or "qwen3.5-plus"
        return f"通义千问VL（DashScope 在线 API · {model}）"
    return {
        "vlm": "VLM (Ollama)",
        "paddle_vl": "PaddleOCR-VL",
        "paddle": "PaddleOCR",
        "rapid": "RapidOCR",
    }.get(mode, mode)


def _analyze_phase_title() -> str:
    """用于流程日志：区分在线/本地大模型与纯检测。"""
    mode = config.get("detect_mode", "rapid")
    if mode in ("qwen_vl_dfs", "qwen_vl", "vlm"):
        return "大模型推理"
    return "元素检测"


def _format_screen_result_summary(elements: list, meta: dict | None) -> str:
    n = len(elements)
    if not meta:
        return f"可点击元素 {n} 个"
    ps = (meta.get("page_summary") or "").strip()
    lpt = (meta.get("logical_page_type") or "").strip()
    sig = (meta.get("stable_template_signature") or "").strip()
    parts: list[str] = [f"可点击 {n} 个"]
    if ps:
        ps_show = ps[:240] + ("…" if len(ps) > 240 else "")
        parts.append(f"页面摘要：{ps_show}")
    if lpt:
        parts.append(f"页面类型：{lpt}")
    if sig:
        sig_show = sig[:120] + ("…" if len(sig) > 120 else "")
        parts.append(f"模板签名：{sig_show}")
    rel = meta.get("relation")
    if isinstance(rel, dict) and rel:
        bits = []
        for k in (
            "same_logical_page_as_parent",
            "layout_skeleton_match_with_parent",
            "new_visible_entrypoints",
        ):
            if k in rel:
                bits.append(f"{k}={rel[k]}")
        if bits:
            parts.append("关系：" + ", ".join(bits))
    eh = (meta.get("exit_navigation_hint") or "").strip() if meta else ""
    if eh:
        parts.append(f"离开本屏建议：{eh}")
    return "；".join(parts)


def _is_content_like_page(page: PageState) -> bool:
    """资讯/文章详情、WebView 等长内容页（与穷尽滚动后的返回策略相关）。"""
    t = (page.logical_page_type or "").lower().strip()
    return t in ("detail", "webview")


def _dfs_effective_max_scroll(page: PageState) -> int:
    """qwen_vl_dfs 下按 logical_page_type 决定本页向下滚动次数；其它模式用 max_scroll_per_page。"""
    base = int(config.get("max_scroll_per_page", 3))
    if config.get("detect_mode") != "qwen_vl_dfs":
        return base
    t = (page.logical_page_type or "").lower().strip()
    if t in ("detail", "webview"):
        return int(config.get("max_scroll_content_page", 0))
    if t == "dialog":
        return int(config.get("max_scroll_dialog_page", 0))
    if t == "form":
        return int(config.get("max_scroll_form_page", 0))
    return base


def _dfs_scroll_policy_note(page: PageState, eff: int, base: int) -> str:
    """单行说明当前滚动上限的由来（便于日志复盘）。"""
    if config.get("detect_mode") != "qwen_vl_dfs":
        return ""
    t = (page.logical_page_type or "").lower().strip()
    if t in ("detail", "webview"):
        return f" 说明：内容/浏览器类页单独限滑（max_scroll_content_page），避免单页内刷长文。"
    if t == "dialog":
        return f" 说明：弹窗类默认不滑（max_scroll_dialog_page），优先点按钮关闭或继续。"
    if t == "form":
        return f" 说明：表单类默认不滑（max_scroll_form_page），优先填入口与提交类控件。"
    if eff != base:
        return f" 说明：本页上限({eff})与全局 {base} 不同（类型 {t!r}）。"
    return " 说明：当前类型使用全局每页滑动上限。"


def _should_skip_dfs_subtree(meta: dict, parent_page: PageState | None) -> bool:
    """逻辑同页 + 骨架一致 + 无新入口 → 跳过子树深挖。"""
    if parent_page is None:
        return False
    rel = meta.get("relation") or {}
    if rel.get("same_logical_page_as_parent") is not True:
        return False
    if rel.get("layout_skeleton_match_with_parent") is not True:
        return False
    ne = rel.get("new_visible_entrypoints")
    if ne is True:
        return False
    if ne == "unknown" or ne is None:
        return False
    return ne is False


# 与 config.navigation_gesture_sequence、device 中实现一致
_NAV_GESTURE_ALLOWED = frozenset(
    {
        "back",
        "edge_swipe_back",
        "swipe_left",
        "swipe_right",
        "swipe_down_dismiss",
    }
)
_DEFAULT_NAV_SEQUENCE = [
    "back",
    "edge_swipe_back",
    "swipe_left",
    "swipe_right",
    "swipe_down_dismiss",
]
_NAV_SHOT_SUFFIX = {
    "back": "after_back",
    "edge_swipe_back": "after_edge_swipe_back",
    "swipe_left": "after_swipe_left",
    "swipe_right": "after_swipe_right",
    "swipe_down_dismiss": "after_swipe_down_dismiss",
}
_NAV_GESTURE_LABEL_ZH = {
    "back": "Back",
    "edge_swipe_back": "边缘返回手势",
    "swipe_left": "左滑",
    "swipe_right": "右滑",
    "swipe_down_dismiss": "下滑关闭",
}


def _nav_sequence_from_config() -> list[str]:
    raw = config.get("navigation_gesture_sequence")
    if isinstance(raw, list) and raw:
        seq = [str(x).strip() for x in raw if str(x).strip() in _NAV_GESTURE_ALLOWED]
        if seq:
            return seq
    return list(_DEFAULT_NAV_SEQUENCE)


def _ordered_nav_gestures(exit_hint: str | None) -> list[str]:
    seq = _nav_sequence_from_config()
    eh = (exit_hint or "").strip().lower().replace("-", "_")
    if eh in _NAV_GESTURE_ALLOWED and eh in seq:
        return [eh] + [x for x in seq if x != eh]
    return list(seq)


def _auxiliary_nav_gestures_after_back(exit_hint: str | None) -> list[str]:
    """_navigate_back_to 中已执行 back 之后的补充手势（不含 back）。"""
    aux = [a for a in _ordered_nav_gestures(exit_hint) if a != "back"]
    if not aux:
        return ["swipe_left", "swipe_right"]
    return aux


def _execute_navigation_gesture(act: str) -> str:
    """执行手势，返回中文日志标签。"""
    if act == "back":
        device.back()
    elif act == "edge_swipe_back":
        device.edge_swipe_back()
    elif act == "swipe_left":
        device.swipe_left()
    elif act == "swipe_right":
        device.swipe_right()
    elif act == "swipe_down_dismiss":
        device.swipe_down_dismiss()
    else:
        raise ValueError(f"unknown navigation gesture: {act!r}")
    return _NAV_GESTURE_LABEL_ZH[act]


def _is_permission_like_summary(page_summary: str | None) -> bool:
    """与 perceive 提示词一致：摘要须包含权限相关用语；不含泛化「需要」以免误伤普通表单。"""
    if not page_summary:
        return False
    ps = page_summary.lower()
    keys = (
        "权限",
        "授权",
        "permission",
        "使用储存",
        "使用存储",
        "访问您的",
        "麦克风",
        "相机",
        "相册",
        "定位",
        "通知",
    )
    return any(k.lower() in ps for k in keys)


def _dismiss_tap_keywords() -> list[str]:
    kws = config.get("dismiss_tap_keywords")
    if isinstance(kws, list) and kws:
        return [str(x) for x in kws if str(x).strip()]
    return [
        "关闭",
        "取消",
        "返回",
        "×",
        "X",
        "x",
        "确定",
        "知道了",
        "我知道了",
    ]


class Crawler:
    def __init__(self, target_package: str = None):
        self.state_mgr = StateManager()
        self._target_package = target_package
        self._shot_counter = 0
        self.stopped = False
        self.shot_dir = None  # Set in crawl()
        self._last_known_resolve_source = None  # "llm" | "phash" | None
        self._aborted_target_app_recovery = False  # True 表示无法回到目标 App，已停止 DFS
        self._exploration_profile_applied: str | None = None
        self._stats: dict = {}

    def _reset_run_stats(self) -> None:
        self._stats = {
            "dfs_full_understanding_calls": 0,
            "llm_known_page_calls": 0,
            "exploration_profile_inference_calls": 0,
            "ineffective_taps": 0,
            "blacklist_skips": 0,
            "policy_skips": 0,
            "control_kind_skips": 0,
            "same_page_recheck_calls": 0,
            "llm_post_tap_same_screen_calls": 0,
        }

    def _same_page_post_tap_inference_enabled(self) -> bool:
        """点击后仍与首屏同 pHash 时是否再跑一次 DFS 全理解（见 config.same_page_post_tap_inference）。"""
        if config.get("detect_mode") != "qwen_vl_dfs":
            return False
        return bool(config.get("same_page_post_tap_inference", True))

    def _post_tap_same_screen(self, page: PageState, shot: str, thresh) -> tuple[bool, str]:
        """点击后是否与「本页首屏」同屏：pHash / 通义双图 / 组合（config.post_tap_same_screen_mode）。"""
        before = page.screenshot_path
        mode = (config.get("post_tap_same_screen_mode") or "phash_then_llm").strip().lower()
        if mode not in ("phash", "llm", "phash_then_llm"):
            mode = "phash_then_llm"

        if mode == "phash":
            same = perceive.is_same_page(before, shot, thresh)
            return same, "pHash→" + ("同屏" if same else "变屏")

        if mode == "llm":
            result = perceive.llm_post_tap_same_screen(
                before, shot, should_stop=lambda: self.stopped
            )
            if result is not None:
                self._stats["llm_post_tap_same_screen_calls"] = (
                    self._stats.get("llm_post_tap_same_screen_calls", 0) + 1
                )
                same, reason = result
                return same, f"通义双图→{'同屏' if same else '变屏'}（{reason}）"
            same = perceive.is_same_page(before, shot, thresh)
            return same, "通义双图失败，回退 pHash→" + ("同屏" if same else "变屏")

        # phash_then_llm
        ph_same = perceive.is_same_page(before, shot, thresh)
        if not ph_same:
            return False, "pHash→变屏（未调通义）"
        result = perceive.llm_post_tap_same_screen(
            before, shot, should_stop=lambda: self.stopped
        )
        if result is None:
            return True, "pHash→同屏，通义失败回退为同屏"
        self._stats["llm_post_tap_same_screen_calls"] = (
            self._stats.get("llm_post_tap_same_screen_calls", 0) + 1
        )
        same, reason = result
        if not same:
            return False, f"pHash→同屏，通义→变屏（{reason}）"
        return True, f"pHash→同屏，通义→同屏（{reason}）"

    def _sleep_chunked(self, sec: float) -> None:
        """可响应停止的等待。"""
        if sec <= 0:
            return
        end = time.monotonic() + sec
        while time.monotonic() < end:
            self._check_stopped()
            time.sleep(min(0.25, end - time.monotonic()))

    def _should_run_loading_detection(self) -> bool:
        if not config.get("enable_loading_screen_detection", True):
            return False
        if config.get("detect_mode") != "qwen_vl_dfs":
            return False
        key = (config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
        return bool(key)

    def _bootstrap_ready_screenshot(self) -> str:
        """首屏截图；若仍判定为加载中则在超时前提下轮询重截。"""
        shot = self._take_shot("1.0")
        if not self._should_run_loading_detection():
            return shot
        if not perceive.analyze_loading_screen_state(shot, lambda: self.stopped):
            return shot
        start = time.monotonic()
        max_wait = float(config.get("loading_ui_max_wait_sec", 5))
        poll = float(config.get("loading_check_poll_interval_sec", 1))
        n = 0
        while True:
            elapsed = time.monotonic() - start
            if elapsed >= max_wait:
                raise CrawlerAborted(
                    "加载中/骨架屏超过设定时间，已中止（可检查网络或调高「加载最长等待」）"
                )
            log(
                f"[crawler] 首屏仍判定为加载中，已等待 {elapsed:.1f}s / {max_wait}s，"
                f"{poll}s 后重试截屏…"
            )
            self._sleep_chunked(poll)
            self._check_stopped()
            n += 1
            shot = self._take_shot(f"1.0.loading_{n}")
            if not perceive.analyze_loading_screen_state(shot, lambda: self.stopped):
                log("[crawler] 首屏加载检测：界面已就绪")
                return shot

    def _apply_exploration_profile(self, shot: str) -> None:
        """按手动选择或首屏推断合并探索预设（滚动与 preamble 追加）。"""
        manual = (config.get("exploration_profile_manual") or "auto").strip().lower()
        if manual not in ("auto", "ecommerce", "content_webview", "generic"):
            manual = "auto"
        self._stats["exploration_profile_inference_calls"] = 0

        if manual != "auto":
            config.apply_exploration_preset(manual)
            self._exploration_profile_applied = manual
            log(f"[crawler] 探索预设：手动「{manual}」已合并（滚动上限 + 前置追加）")
            return

        if not config.get("app_profile_inference", True):
            config.apply_exploration_preset("generic")
            self._exploration_profile_applied = "generic"
            log("[crawler] 探索预设：未启用首屏推断，使用 generic")
            return

        if config.get("detect_mode") != "qwen_vl_dfs":
            config.apply_exploration_preset("generic")
            self._exploration_profile_applied = "generic"
            log("[crawler] 探索预设：非 qwen_vl_dfs，使用 generic")
            return

        key = (config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
        if not key:
            config.apply_exploration_preset("generic")
            self._exploration_profile_applied = "generic"
            log("[crawler] 探索预设：无通义 Key，使用 generic")
            return

        inf = perceive.infer_exploration_profile(
            shot, self._target_package, should_stop=lambda: self.stopped
        )
        self._stats["exploration_profile_inference_calls"] = 1
        self._exploration_profile_applied = inf.get("profile", "generic")
        config.apply_exploration_preset(self._exploration_profile_applied)
        log(
            f"[crawler] 探索预设：首屏推断为「{self._exploration_profile_applied}」并合并"
        )

    def _tap_allowed(self, el: dict, page: PageState) -> bool:
        """黑名单与弹窗策略：不满足则跳过该元素（仍计为已尝试）。"""
        desc = (el.get("desc") or "").strip()
        desc_l = desc.lower()
        ps = page.page_summary or ""
        lpt = (page.logical_page_type or "").lower()

        for kw in config.get("tap_blacklist_keywords") or []:
            s = str(kw).strip()
            if not s:
                continue
            if s.lower() in desc_l:
                self._stats["blacklist_skips"] += 1
                log(f"[crawler] 跳过元素（黑名单）[{el.get('id')}] {desc!r}")
                return False

        blocked_kinds = {
            str(x).strip().lower()
            for x in (config.get("tap_blacklist_control_kinds") or [])
            if str(x).strip()
        }
        if blocked_kinds:
            ck = (el.get("control_kind") or "other").strip().lower()
            if ck in blocked_kinds:
                self._stats["control_kind_skips"] = (
                    self._stats.get("control_kind_skips", 0) + 1
                )
                log(
                    f"[crawler] 跳过元素（控件类型黑名单 control_kind={ck}）"
                    f"[{el.get('id')}] {desc!r}"
                )
                return False

        # dialog：常规弹窗策略。form/other + 摘要含权限用语：视为权限页误标，仍套用权限/二次确认策略。
        dialog_like = lpt == "dialog" or (
            lpt in ("form", "other") and _is_permission_like_summary(ps)
        )
        if not dialog_like:
            return True

        permish = _is_permission_like_summary(ps)
        if permish:
            strat = (config.get("permission_dialog_strategy") or "deny").strip().lower()
            if strat == "skip":
                self._stats["policy_skips"] += 1
                log(f"[crawler] 跳过元素（权限策略 skip）[{el.get('id')}] {desc!r}")
                return False
            if strat == "deny":
                for g in config.get("permission_grant_keywords") or []:
                    if str(g).strip().lower() in desc_l:
                        self._stats["policy_skips"] += 1
                        log(f"[crawler] 跳过元素（权限拒绝授权）[…] {desc!r}")
                        return False
            elif strat == "allow":
                for d in config.get("permission_deny_keywords") or []:
                    if str(d).strip().lower() in desc_l:
                        self._stats["policy_skips"] += 1
                        log(f"[crawler] 跳过元素（权限允许策略）[…] {desc!r}")
                        return False
            return True

        sec = (config.get("secondary_confirm_strategy") or "prefer_cancel").strip().lower()
        if sec == "skip":
            self._stats["policy_skips"] += 1
            log(f"[crawler] 跳过元素（弹窗策略 secondary=skip）[{el.get('id')}] {desc!r}")
            return False

        if sec == "prefer_cancel":
            for dk in config.get("destructive_confirm_keywords") or []:
                if str(dk).strip().lower() in desc_l:
                    self._stats["policy_skips"] += 1
                    log(f"[crawler] 跳过元素（二次确认优先取消）[…] {desc!r}")
                    return False
        elif sec == "prefer_ok":
            cancel_kw = ("取消", "关闭", "暂不", "跳过", "以后再说", "下次再说")
            if any(c in desc for c in cancel_kw):
                self._stats["policy_skips"] += 1
                log(f"[crawler] 跳过元素（二次确认优先确定）[…] {desc!r}")
                return False
        return True

    def _write_run_summary(
        self,
        elapsed,
        interrupted: bool,
        aborted: bool,
        aborted_reason: str | None,
    ) -> None:
        if not self.shot_dir:
            return
        path = os.path.join(self.shot_dir, "run_summary.json")
        payload = {
            "target_package": self._target_package,
            "exploration_profile": self._exploration_profile_applied,
            "detect_mode": config.get("detect_mode"),
            "interrupted": interrupted,
            "aborted": aborted,
            "aborted_reason": aborted_reason,
            "page_count": len(self.state_mgr.pages),
            "screenshot_count": self._shot_counter,
            "elapsed_sec": round(elapsed.total_seconds(), 2),
            "stats": dict(self._stats),
        }
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            log(f"[crawler] 运行摘要已写入 {os.path.basename(path)}")
        except OSError as e:
            log(f"[crawler] 写入 run_summary.json 失败: {e}")

    def _visit_context_for(
        self, parent_page: PageState | None, scroll_note: str | None = None
    ) -> dict | None:
        if config.get("detect_mode") != "qwen_vl_dfs":
            return None
        visited: list[str] = []
        seen: set[str] = set()
        for p in self.state_mgr.pages.values():
            sig = (getattr(p, "stable_template_signature", None) or "").strip()
            if sig and sig not in seen:
                seen.add(sig)
                visited.append(sig)
        visited = visited[-15:]
        visited_pages_brief: list[dict] = []
        for p in sorted(self.state_mgr.pages.values(), key=lambda x: x.page_id)[-12:]:
            ps = (getattr(p, "page_summary", None) or "").strip()
            sig = (getattr(p, "stable_template_signature", None) or "").strip()
            visited_pages_brief.append(
                {
                    "page_id": p.page_id,
                    "page_summary": ps[:220] + ("…" if len(ps) > 220 else ""),
                    "logical_page_type": (getattr(p, "logical_page_type", None) or "").strip(),
                    "stable_template_signature": sig[:220] + ("…" if len(sig) > 220 else ""),
                }
            )
        parent_summary = None
        if parent_page is not None:
            parent_summary = (getattr(parent_page, "page_summary", None) or "").strip() or None
        ctx: dict = {
            "parent_page_summary": parent_summary,
            "visited_signatures": visited,
            "visited_pages_brief": visited_pages_brief,
        }
        if scroll_note:
            ctx["scroll_note"] = scroll_note
        return ctx

    def _analyze_screen(
        self,
        shot: str,
        parent_page: PageState | None,
        *,
        first_screen: bool = False,
        scroll_note: str | None = None,
        reason: str = "",
    ) -> tuple[list[dict], dict | None]:
        self._check_stopped()
        phase = _analyze_phase_title()
        engine = _detect_engine_label()
        shot_name = os.path.basename(shot)
        scene = f"场景={reason}" if (reason or "").strip() else ""
        head = f"[crawler] 分析页面：开始 · 截图={shot_name}"
        if scene:
            head += f" · {scene}"
        log(f"{head} · {phase} · {engine}")
        mode = config.get("detect_mode", "rapid")
        if mode != "qwen_vl_dfs":
            self._check_stopped()
            elements = perceive.detect_elements(shot)
            meta = None
        else:
            ctx_dfs = None if first_screen else self._visit_context_for(parent_page, scroll_note)
            meta = perceive.analyze_screen_qwen_vl_dfs(
                shot, ctx_dfs, should_stop=lambda: self.stopped
            )
            self._check_stopped()
            elements = meta["clickables"]
            self._stats["dfs_full_understanding_calls"] = (
                self._stats.get("dfs_full_understanding_calls", 0) + 1
            )
        summary = _format_screen_result_summary(elements, meta)
        log(f"[crawler] 分析页面：完成 · 截图={shot_name} · {phase}结果：{summary}")
        return elements, meta

    def stop(self):
        self.stopped = True

    def _check_stopped(self) -> None:
        """在每次可能改变设备/网络状态或耗时步骤前调用；若已停止则抛 CrawlerStopped。"""
        if self.stopped:
            raise CrawlerStopped()

    def _use_llm_known_page(self) -> bool:
        """已配置通义 Key 且为 qwen_vl* 模式时，默认用大模型判断重复页（config 可关）。"""
        mode = config.get("detect_mode", "rapid")
        if mode not in ("qwen_vl", "qwen_vl_dfs"):
            return False
        key = (config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
        if not key:
            return False
        return bool(config.get("llm_logical_known_page", True))

    def _resolve_known_page(self, shot: str) -> PageState | None:
        self._check_stopped()
        self._last_known_resolve_source = None
        thresh = config.get("page_similarity_threshold", 10)
        if self._use_llm_known_page():
            visits: list[dict] = []
            for p in sorted(self.state_mgr.pages.values(), key=lambda x: x.page_id):
                visits.append(
                    {
                        "page_id": p.page_id,
                        "page_summary": getattr(p, "page_summary", None) or "",
                        "stable_template_signature": getattr(p, "stable_template_signature", None)
                        or "",
                        "logical_page_type": getattr(p, "logical_page_type", None) or "",
                    }
                )
            if not visits:
                return None
            pid = perceive.match_known_page_qwen_vl(
                shot, visits, should_stop=lambda: self.stopped
            )
            self._stats["llm_known_page_calls"] = (
                self._stats.get("llm_known_page_calls", 0) + 1
            )
            if pid is not None and pid in self.state_mgr.pages:
                self._last_known_resolve_source = "llm"
                return self.state_mgr.pages[pid]
            if config.get("use_phash_fallback_for_duplicate", True):
                fp = self.state_mgr.find_page(shot, thresh)
                if fp:
                    self._last_known_resolve_source = "phash"
                    log(
                        f"[crawler] 已知页：pHash 兜底匹配 page {fp.page_id}（大模型未返回同页）"
                    )
                return fp
            return None
        fp = self.state_mgr.find_page(shot, thresh)
        if fp:
            self._last_known_resolve_source = "phash"
        return fp

    def _record_manifest(
        self,
        shot_abs: str,
        elements: list[dict],
        meta: dict | None,
        *,
        kind: str = "analyze",
        matched_page_id: int | None = None,
    ) -> None:
        self._check_stopped()
        if not config.get("save_screen_manifest", True):
            return
        if not self.shot_dir:
            return
        try:
            rel = os.path.relpath(shot_abs, self.shot_dir)
        except ValueError:
            rel = os.path.basename(shot_abs)
        try:
            phx = perceive.phash_hex_string(shot_abs)
        except Exception:
            phx = ""
        entry: dict = {
            "kind": kind,
            "screenshot": rel,
            "detect_mode": config.get("detect_mode"),
            "phash_hex": phx,
            "clickables": elements,
        }
        if kind == "llm_known_match":
            entry["matched_page_id"] = matched_page_id
        else:
            if meta:
                entry["page_summary"] = meta.get("page_summary")
                entry["stable_template_signature"] = meta.get("stable_template_signature")
                entry["logical_page_type"] = meta.get("logical_page_type")
                if meta.get("exit_navigation_hint"):
                    entry["exit_navigation_hint"] = meta.get("exit_navigation_hint")
                if meta.get("relation") is not None:
                    entry["relation"] = meta.get("relation")
                if meta.get("exploration_profile"):
                    entry["exploration_profile"] = meta.get("exploration_profile")
        manifest.append_manifest_entry(self.shot_dir, entry)

    def _maybe_debug_tap_marker(self, screenshot_path: str, bbox: list) -> None:
        """慢速调试：在用于点击的截图上绘制落点并另存 *_tapmark.png。"""
        if not config.get("debug_slow_tap_mode"):
            return
        p = device.save_screenshot_with_tap_marker(screenshot_path, bbox)
        if p:
            log(f"[crawler] 调试：落点标记截图 → {os.path.basename(p)}")

    def _take_shot(self, label: str) -> str:
        self._check_stopped()
        self._shot_counter += 1
        fname = f"{label}.png"
        path = os.path.join(self.shot_dir, fname)
        log(f"[crawler] 开始截图 → {fname}")
        device.screenshot(path)
        log(f"[crawler] 截图完成 → {fname}")
        return path

    def _check_app_jumped(self) -> bool:
        """Check if current app is different from target app."""
        if not self._target_package:
            return False
        current = device.get_current_package()
        return current != self._target_package and current != "unknown"

    def _return_to_target_app(self, max_back=5) -> bool:
        """Try to return to target app. Returns True if successful."""
        log(f"[crawler] App jumped out, trying to return...")
        # Try pressing back multiple times
        for i in range(max_back):
            self._check_stopped()
            device.back()
            if not self._check_app_jumped():
                log(f"[crawler] Returned to target app after {i+1} back(s)")
                return True
        # Back didn't work, relaunch app
        log(f"[crawler] Back failed, relaunching {self._target_package}")
        self._check_stopped()
        device.launch_app(self._target_package)
        return not self._check_app_jumped()

    def _recover_target_app_or_stop(self) -> bool:
        """若已跳出目标 App，尝试 Back/重开。成功返回 True；失败返回 False。

        失败时调用方必须停止当前 DFS（从 _explore return），不再继续点击/滚动/返回手势。
        """
        if not self._check_app_jumped():
            return True
        log("[crawler] 检测到已离开目标 App，尝试恢复…")
        if self._return_to_target_app():
            return True
        log("[crawler] 无法回到目标 App，停止后续 DFS 遍历")
        self._aborted_target_app_recovery = True
        return False

    def crawl(self):
        """Entry point: start DFS traversal from current screen."""
        start_time = datetime.now()
        interrupted = False
        aborted = False
        aborted_reason: str | None = None

        try:
            self._reset_run_stats()
            self._exploration_profile_applied = None
            self._aborted_target_app_recovery = False
            # Setup target package and screenshot dir
            if self._target_package:
                self._check_stopped()
                device.launch_app(self._target_package)
            else:
                self._check_stopped()
                self._target_package = device.get_current_package()

            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            base = config.resolve_screenshot_dir()
            pkg_short = self._target_package.split(".")[-1] if self._target_package else "unknown"
            self.shot_dir = os.path.join(base, f"{pkg_short}_{ts}")
            os.makedirs(self.shot_dir, exist_ok=True)

            device.backup_and_maybe_enable_show_touches()

            log(f"[crawler] Target app: {self._target_package}")
            log(f"[crawler] Screenshots -> {self.shot_dir}")
            mode0 = config.get("detect_mode", "rapid")
            key0 = (config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY") or "").strip()
            if mode0 in ("qwen_vl", "qwen_vl_dfs") and key0:
                llm_on = bool(config.get("llm_logical_known_page", True))
                ph_fb = bool(config.get("use_phash_fallback_for_duplicate", True))
                log(
                    f"[crawler] 通义 Key 已配置：重复页优先用大模型判断（llm_logical_known_page="
                    f"{'开' if llm_on else '关'}；pHash 兜底={'开' if ph_fb else '关'}）"
                )
            if config.get("debug_slow_tap_mode"):
                m = float(config.get("debug_action_delay_multiplier", 2.0))
                log(
                    f"[crawler] 慢速调试：操作间隔 ×{m}（action_delay），"
                    f"点击前在截图旁保存 *_tapmark.png（{config.get('debug_tap_marker_size', 10)}px 方块）"
                )
            d0 = float(config.get("first_screenshot_delay_sec", 3))
            if d0 > 0:
                log(f"[crawler] 首屏前等待 {d0}s…")
                self._sleep_chunked(d0)

            log("[crawler] Starting DFS traversal...")
            log("[crawler] Page 1（首屏截屏与加载检测）")
            shot = self._bootstrap_ready_screenshot()
            self._apply_exploration_profile(shot)

            log("[crawler] Page 1（首屏全理解）")
            elements, screen_meta = self._analyze_screen(shot, None, first_screen=True, reason="首屏")
            if screen_meta is None:
                screen_meta = {}
            screen_meta["exploration_profile"] = self._exploration_profile_applied
            page = self.state_mgr.add_page(
                shot,
                elements,
                page_summary=(screen_meta or {}).get("page_summary") or None,
                stable_template_signature=(screen_meta or {}).get("stable_template_signature")
                or None,
                logical_page_type=(screen_meta or {}).get("logical_page_type") or None,
                exit_navigation_hint=(screen_meta or {}).get("exit_navigation_hint"),
            )
            self._record_manifest(shot, elements, screen_meta)
            self._explore(page, is_root=True)
        except CrawlerStopped:
            interrupted = True
            log("[crawler] 已按停止请求中断遍历（递归 DFS 已退出）")
        except CrawlerAborted as e:
            aborted = True
            aborted_reason = str(e.reason)
            log(f"[crawler] 已中止：{aborted_reason}")
        finally:
            device.restore_show_touches_if_needed()
            elapsed = datetime.now() - start_time
            self._write_run_summary(
                elapsed, interrupted, aborted, aborted_reason if aborted else None
            )
            st = getattr(self, "_stats", None) or {}
            if st:
                log(
                    "[crawler] 统计："
                    f"DFS全理解 {st.get('dfs_full_understanding_calls', 0)} 次，"
                    f"已知页匹配 {st.get('llm_known_page_calls', 0)} 次，"
                    f"首屏类型推断 {st.get('exploration_profile_inference_calls', 0)} 次，"
                    f"无效点击(同屏) {st.get('ineffective_taps', 0)} 次，"
                    f"黑名单跳过 {st.get('blacklist_skips', 0)} 次，"
                    f"控件类型跳过 {st.get('control_kind_skips', 0)} 次，"
                    f"策略跳过 {st.get('policy_skips', 0)} 次，"
                    f"同屏复核推理 {st.get('same_page_recheck_calls', 0)} 次，"
                    f"通义双图同屏判定 {st.get('llm_post_tap_same_screen_calls', 0)} 次"
                )

        n_pages = len(self.state_mgr.pages)
        elapsed = datetime.now() - start_time
        mode = config.get("detect_mode", "rapid")
        if aborted:
            log(
                f"[crawler] === 遍历已中止 === 页面数: {n_pages}, 截图: {self._shot_counter} 张, 耗时: {elapsed}"
            )
            self._ask_dedup()
            return
        if not interrupted:
            if self._aborted_target_app_recovery:
                log(
                    f"[crawler] 结论：因无法回到目标 App，已停止后续 DFS（已记录 {n_pages} 个页面）"
                )
            elif mode in ("qwen_vl_dfs", "qwen_vl", "vlm"):
                log(
                    f"[crawler] 结论：根据大模型推理，深度探索到 {n_pages} 个页面"
                )
            else:
                log(
                    f"[crawler] 结论：深度遍历共 {n_pages} 个页面（{_detect_engine_label()}）"
                )
            log(
                f"[crawler] === 遍历结束 === 页面数: {n_pages}, 截图: {self._shot_counter} 张, 耗时: {elapsed}"
            )
            self._ask_dedup()
        else:
            log(
                f"[crawler] === 遍历已停止 === 页面数: {n_pages}, 截图: {self._shot_counter} 张, 耗时: {elapsed}"
            )

    def _dedup_screenshots(self, delete: bool) -> set[str]:
        """按 page_similarity_threshold 的 pHash 统计重复；可选删除。返回重复文件路径集合。"""
        self._check_stopped()
        files = [
            os.path.join(self.shot_dir, f)
            for f in os.listdir(self.shot_dir)
            if f.endswith(".png")
        ]
        if len(files) < 2:
            log("[dedup] 截图数量不足，无需去重")
            return set()

        hashes = [(f, perceive.phash(f)) for f in files]
        threshold = config.get("page_similarity_threshold", 10)

        duplicates = set()
        for i, (f1, h1) in enumerate(hashes):
            if f1 in duplicates:
                continue
            for f2, h2 in hashes[i + 1 :]:
                if f2 not in duplicates and perceive.hamming_distance(h1, h2) <= threshold:
                    duplicates.add(f2)

        unique_count = len(files) - len(duplicates)
        log(f"[dedup] 总截图: {len(files)} 张, 重复: {len(duplicates)} 张, 去重后: {unique_count} 张")

        if delete and duplicates:
            for f in duplicates:
                os.remove(f)
            log(f"[dedup] 已删除 {len(duplicates)} 张重复截图")

        return duplicates

    def _ask_dedup(self):
        """终端：input 交互；GUI：依 config.dedup_after_crawl / dedup_delete_repeats。"""
        if _stdin_interactive():
            ans = input("\n是否执行截图对比去重任务? (y/n): ").strip().lower()
            if ans != "y":
                return
            dups = self._dedup_screenshots(delete=False)
            if dups:
                ans2 = input("是否确认删除重复截图? (y/n): ").strip().lower()
                if ans2 == "y":
                    for f in dups:
                        os.remove(f)
                    log(f"[dedup] 已删除 {len(dups)} 张重复截图")
            return

        if config.get("dedup_after_crawl"):
            log("[dedup] 按界面选项执行截图去重分析…")
            self._dedup_screenshots(delete=bool(config.get("dedup_delete_repeats")))
            return

        log("[crawler] 未启用遍历后去重（可在界面勾选）；终端运行可用 y/n 交互去重。")

    def _return_via_back_then_swipes(
        self,
        parent_page: PageState,
        child_page_id: int,
        exit_hint: str | None = None,
    ) -> bool | None:
        """子页遍历结束后：按 config.navigation_gesture_sequence 与 exit_hint 排序尝试各手势。
        每次手势后与父页 pHash 比对。仍不匹配则视为可能已在首页或其它界面。
        返回 True=已回父页；False=手势试完仍未匹配；None=已跳出目标 App 且恢复失败（应停止 DFS）。"""
        self._check_stopped()
        thresh = config.get("page_similarity_threshold", 10)
        target = parent_page.screenshot_path
        p = parent_page.page_id
        c = child_page_id

        order = _ordered_nav_gestures(exit_hint)
        hint_disp = exit_hint if exit_hint else "未指定(见 config.navigation_gesture_sequence)"
        log(
            f"[crawler] 尝试返回父页 {p}：手势顺序 {order}（exit_navigation_hint={hint_disp}）"
        )

        for act in order:
            self._check_stopped()
            label = _execute_navigation_gesture(act)
            if not self._recover_target_app_or_stop():
                return None
            suf = _NAV_SHOT_SUFFIX.get(act, f"after_{act}")
            shot = self._take_shot(f"ret_c{c}_p{p}_{suf}")
            if perceive.is_same_page(target, shot, thresh):
                log(f"[crawler] 子页 {c} 结束: {label} 后已回到父页 {p}")
                return True

        log(
            f"[crawler] 子页 {c} 结束: 配置的手势序列后仍未匹配父页 {p}，"
            f"可能已在首页或其它界面，将尝试兜底返回"
        )
        return False

    def _try_auxiliary_gestures_to_match_target(
        self,
        target_path: str,
        page_id: int,
        shot_prefix: str,
        thresh,
        exit_hint: str | None = None,
    ) -> bool | None:
        """back 之后在同一屏上依次尝试边缘返回/横滑/下滑等，直到与 target_path 同页。
        True=已匹配；False=未匹配；None=已跳出目标 App 且恢复失败。"""
        for act in _auxiliary_nav_gestures_after_back(exit_hint):
            self._check_stopped()
            label = _execute_navigation_gesture(act)
            if not self._recover_target_app_or_stop():
                return None
            suf = _NAV_SHOT_SUFFIX.get(act, f"after_{act}")
            shot = self._take_shot(f"{page_id}.{shot_prefix}_{suf}")
            if perceive.is_same_page(target_path, shot, thresh):
                log(f"[crawler] 兜底返回 page {page_id}: {label} 后已匹配目标页截图")
                return True
        return False

    def _dialog_exhaust_merge_if_screen_changed(
        self,
        page,
        gesture_shot: str,
        page_thresh,
        *,
        reason: str,
        scroll_note: str,
        manifest_kind: str,
    ) -> bool:
        """弹窗穷尽手势后：若与「本页首屏」不同则全理解并合并元素，返回 True 表示应继续 while。"""
        if perceive.is_same_page(page.screenshot_path, gesture_shot, page_thresh):
            return False
        new_elements, meta = self._analyze_screen(
            gesture_shot, page, reason=reason, scroll_note=scroll_note
        )
        self._record_manifest(
            gesture_shot, new_elements, meta, kind=manifest_kind
        )
        if meta:
            h = meta.get("exit_navigation_hint")
            if h:
                page.exit_navigation_hint = h
            lpt = (meta.get("logical_page_type") or "").strip()
            if lpt:
                page.logical_page_type = lpt
        max_id = max((e["id"] for e in page.elements), default=0)
        for ne in new_elements:
            ne["id"] = ne["id"] + max_id
            ne["source_screenshot_path"] = gesture_shot
        page.elements.extend(new_elements)
        log(
            f"[crawler] Page {page.page_id}: 弹窗穷尽手势后画面已变，+{len(new_elements)} 个元素"
        )
        return True

    def _explore(self, page, is_root=False, parent_page: PageState | None = None):
        """DFS explore a single page: click each element, recurse into new pages."""
        self._check_stopped()
        n_el = len(page.elements)
        head = "首屏全理解完成，" if is_root else ""
        log(
            f"[crawler] Page {page.page_id}：{head}当前有 {n_el} 个元素可进行点击，"
            f"按 id 从小到大依次探索"
        )
        scroll_count = 0
        dialog_exhaust_swipe_tried = False
        base_max = int(config.get("max_scroll_per_page", 3))
        eff0 = _dfs_effective_max_scroll(page)
        if config.get("detect_mode") == "qwen_vl_dfs":
            log(
                f"[crawler] Page {page.page_id}: DFS 滚动策略 — logical_page_type={page.logical_page_type!r}, "
                f"本页向下滚动上限 {eff0}（全局 max_scroll_per_page={base_max}）。"
                f"{_dfs_scroll_policy_note(page, eff0, base_max)}"
            )
        page_thresh = config.get("page_similarity_threshold", 10)

        while True:
            self._check_stopped()
            el = page.next_unclicked()
            if el is None:
                # All visible elements clicked, try scrolling（上限随滚动后模型更新类型而变）
                eff_max = _dfs_effective_max_scroll(page)
                if scroll_count < eff_max:
                    prev_shot = self._take_shot(f"{page.page_id}.scroll_before_{scroll_count}")
                    log(
                        f"[crawler] 开始向下滚动（第 {scroll_count + 1}/{eff_max} 次）"
                    )
                    self._check_stopped()
                    device.scroll_down()
                    post_shot = self._take_shot(f"{page.page_id}.scroll_after_{scroll_count}")
                    scroll_count += 1
                    if not self._recover_target_app_or_stop():
                        return

                    if perceive.is_same_page(prev_shot, post_shot,
                                             config.get("scroll_similarity_threshold", 5)):
                        log(f"[crawler] Page {page.page_id}: reached bottom")
                        break

                    # New content after scroll, detect new elements
                    scroll_hint = (
                        "当前截图为本页面向下滚动后的新可视区域；父页摘要即本页此前摘要，relation 请按滚动场景判断。"
                        "若滚动后界面变为弹窗、权限、空白或加载中，请更新 logical_page_type 与 clickables。"
                    )
                    new_elements, scroll_meta = self._analyze_screen(
                        post_shot, page, scroll_note=scroll_hint, reason="滚动后"
                    )
                    self._record_manifest(post_shot, new_elements, scroll_meta)
                    if scroll_meta:
                        h = scroll_meta.get("exit_navigation_hint")
                        if h:
                            page.exit_navigation_hint = h
                        lpt = (scroll_meta.get("logical_page_type") or "").strip()
                        if lpt:
                            page.logical_page_type = lpt
                    max_id = max((e["id"] for e in page.elements), default=0)
                    for ne in new_elements:
                        ne["id"] = ne["id"] + max_id
                        ne["source_screenshot_path"] = post_shot
                        page.elements.append(ne)
                    log(f"[crawler] Page {page.page_id}: scrolled, +{len(new_elements)} elements")
                    if not new_elements:
                        log(
                            f"[crawler] Page {page.page_id}: 滚动后模型未给出新可点项（可能到底部、"
                            f"或需调 scroll_similarity_threshold / 页面仍在加载）"
                        )
                    continue
                else:
                    # 穷尽向下滚动：若仍为 dialog 且模型建议下滑关 Sheet，尝试一次（根页/子页均适用）
                    if (
                        config.get("dialog_exhaust_try_swipe_dismiss", True)
                        and config.get("detect_mode") == "qwen_vl_dfs"
                        and not dialog_exhaust_swipe_tried
                        and (page.logical_page_type or "").lower().strip() == "dialog"
                        and (page.exit_navigation_hint or "").lower().strip()
                        == "swipe_down_dismiss"
                    ):
                        dialog_exhaust_swipe_tried = True
                        self._check_stopped()
                        log(
                            "[crawler] 本页已穷尽可点项与向下滚动，"
                            "按 exit_navigation_hint=swipe_down_dismiss 尝试下滑关闭一次…"
                        )
                        nav_label = _execute_navigation_gesture("swipe_down_dismiss")
                        log(f"[crawler] 已执行：{nav_label}")
                        if not self._recover_target_app_or_stop():
                            return
                        dismiss_shot = self._take_shot(
                            f"{page.page_id}.dialog_exhaust_swipe_down"
                        )
                        swipe_hint = (
                            "当前截图为在弹窗/底部 Sheet 上执行一次下滑关闭手势后的界面；"
                            "若遮罩已消失或进入新页，请更新 logical_page_type、exit_navigation_hint 与 clickables。"
                        )
                        if self._dialog_exhaust_merge_if_screen_changed(
                            page,
                            dismiss_shot,
                            page_thresh,
                            reason="下滑关闭弹窗后",
                            scroll_note=swipe_hint,
                            manifest_kind="dialog_exhaust_swipe",
                        ):
                            scroll_count = 0
                            continue
                        log(
                            f"[crawler] Page {page.page_id}: 下滑关闭后仍与「本页首屏」同屏"
                        )
                        if config.get("dialog_exhaust_try_back_after_swipe", True):
                            self._check_stopped()
                            log(
                                "[crawler] 弹窗仍在：再试一次系统 BACK（常见于登录/半屏 Sheet）…"
                            )
                            device.back()
                            if not self._recover_target_app_or_stop():
                                return
                            back_shot = self._take_shot(
                                f"{page.page_id}.dialog_exhaust_back"
                            )
                            back_hint = (
                                "当前截图为在本页执行一次系统 BACK 键后的界面；"
                                "若已离开登录弹窗，请更新 logical_page_type、exit_navigation_hint 与 clickables。"
                            )
                            if self._dialog_exhaust_merge_if_screen_changed(
                                page,
                                back_shot,
                                page_thresh,
                                reason="弹窗穷尽后BACK",
                                scroll_note=back_hint,
                                manifest_kind="dialog_exhaust_back",
                            ):
                                scroll_count = 0
                                continue
                            log(
                                f"[crawler] Page {page.page_id}: BACK 后仍与「本页首屏」同屏，"
                                "结束本页探索"
                            )
                        else:
                            log(f"[crawler] Page {page.page_id}: 结束本页探索")
                    break

            # 当前屏须与该元素检测时的截图一致，否则跳过（避免滑动/跳转后仍点旧坐标）
            src = el.get("source_screenshot_path") or page.screenshot_path
            probe = self._take_shot(f"{page.page_id}.probe_{el['id']}")
            if not perceive.is_same_page(src, probe, page_thresh):
                log(
                    f"[crawler] Page {page.page_id}: skip [{el['id']}] {el.get('desc', '')} "
                    f"（当前屏与元素来源截图不一致）"
                )
                page.clicked.add(el["id"])
                continue

            if not self._tap_allowed(el, page):
                page.clicked.add(el["id"])
                continue

            # Click the element
            page.clicked.add(el["id"])
            bbox = el["bbox"]
            desc = el.get("desc", "")
            cx, cy, bbox_used = device.bbox_to_tap_xy_resolved(
                bbox, src, element_desc=desc
            )
            why = (el.get("explore_reason") or "").strip()
            why_s = f" | 探索理由：{why}" if why else ""
            log(
                f"[crawler] 开始执行模拟点击：页面 {page.page_id} 元素 [{el['id']}] {desc!r} → 坐标 ({cx},{cy}){why_s}"
            )
            self._maybe_debug_tap_marker(src, bbox_used)
            self._check_stopped()
            device.tap(cx, cy)
            log(
                "[crawler] 设备侧：adb tap 已执行，且 action_delay 等待已结束（"
                "与日志顺序一致；下一步为截屏）"
            )

            if self._check_app_jumped():
                if not self._recover_target_app_or_stop():
                    return
                continue

            # Take screenshot after click（必须在 tap 返回之后：tap 内已含 UI 等待）
            shot = self._take_shot(f"{page.page_id}.{el['id']}")

            # Check if page changed（pHash / 通义双图 / 组合 → config.post_tap_same_screen_mode）
            same_screen, same_note = self._post_tap_same_screen(page, shot, page_thresh)
            log(f"[crawler] 点击后与首屏同屏判定：{same_note}")
            if same_screen:
                if self._same_page_post_tap_inference_enabled():
                    note = (
                        "【同屏复核】上一步已在当前页执行点击，但程序判定（见日志「点击后与首屏同屏判定」）"
                        "点击后仍与「本页首屏」同屏。"
                        f"被点击元素 id={el['id']}，desc={desc!r}，落点约 ({cx},{cy})。"
                        "请根据当前截图判断：是关闭/取消未生效、点到了非可点区域、遮罩层级问题、"
                        "动画或加载未结束、还是需要系统返回/侧滑/其它手势等；"
                        "在 page_summary 中简要说明原因与建议。"
                    )
                    self._check_stopped()
                    recheck_els, recheck_meta = self._analyze_screen(
                        shot,
                        page,
                        reason="同屏复核",
                        scroll_note=note,
                    )
                    self._stats["same_page_recheck_calls"] = (
                        self._stats.get("same_page_recheck_calls", 0) + 1
                    )
                    self._record_manifest(
                        shot,
                        recheck_els,
                        recheck_meta,
                        kind="same_page_recheck",
                    )
                    log(
                        "[crawler] 同屏复核：已追加一次全理解推理；请查看上一条「分析页面：完成」摘要"
                    )
                elif (
                    config.get("detect_mode") == "qwen_vl_dfs"
                    and not config.get("same_page_post_tap_inference", True)
                ):
                    log(
                        "[crawler] 同屏复核已关闭（config.same_page_post_tap_inference=false）"
                    )
                self._stats["ineffective_taps"] = (
                    self._stats.get("ineffective_taps", 0) + 1
                )
                continue

            log(
                "[crawler] 设备侧：截屏已落盘 → 模型侧：已知页匹配（先于全屏 DFS 理解）"
            )
            # Page changed - 已知页：pHash 或大模型逻辑匹配（由 llm_logical_known_page 决定）
            self._check_stopped()
            known = self._resolve_known_page(shot)
            if known:
                src = getattr(self, "_last_known_resolve_source", None)
                if src == "llm":
                    how = "大模型逻辑已知页"
                elif src == "phash":
                    how = "pHash 已知页" + (
                        "（兜底）" if self._use_llm_known_page() else ""
                    )
                else:
                    how = "已知页"
                log(f"[crawler] Landed on known page {known.page_id} ({how}), skipping")
                if getattr(self, "_last_known_resolve_source", None) == "llm":
                    self._record_manifest(
                        shot, [], None, kind="llm_known_match", matched_page_id=known.page_id
                    )
                if self._return_via_back_then_swipes(
                    page, known.page_id, getattr(known, "exit_navigation_hint", None)
                ) is None:
                    return
                shot_chk = self._take_shot(f"{page.page_id}.after_known_return_try")
                if not perceive.is_same_page(page.screenshot_path, shot_chk, page_thresh):
                    self._navigate_back_to(page)
                continue

            # New page: DFS 全理解模式用大模型判断是否逻辑同页且无新入口 → 跳过子树
            log(f"[crawler] 检测到新页面，进入子页分析")
            self._check_stopped()
            new_elements, child_meta = self._analyze_screen(shot, page, reason="新页面")
            self._record_manifest(shot, new_elements, child_meta)
            if child_meta and _should_skip_dfs_subtree(child_meta, page):
                log(
                    f"[crawler] 大模型判定逻辑同页且无新可见入口，跳过子树 (from parent {page.page_id})"
                )
                if self._return_via_back_then_swipes(
                    page, el["id"], (child_meta or {}).get("exit_navigation_hint")
                ) is None:
                    return
                shot_chk = self._take_shot(f"{page.page_id}.after_skip_sub_try")
                if not perceive.is_same_page(page.screenshot_path, shot_chk, page_thresh):
                    self._navigate_back_to(page)
                continue

            self._check_stopped()
            new_page = self.state_mgr.add_page(
                shot,
                new_elements,
                page_summary=(child_meta or {}).get("page_summary") or None,
                stable_template_signature=(child_meta or {}).get("stable_template_signature")
                or None,
                logical_page_type=(child_meta or {}).get("logical_page_type") or None,
                exit_navigation_hint=(child_meta or {}).get("exit_navigation_hint"),
            )
            log(
                f"[crawler] NEW page {new_page.page_id}：当前有 {len(new_elements)} 个元素可进行点击，"
                f"按 id 顺序探索"
            )
            self._check_stopped()
            self._explore(new_page, parent_page=page)

            # 子页内已 Back/侧滑尝试回到当前页；若仍未匹配则走原有关闭/多次 Back 兜底
            shot_after = self._take_shot(f"{page.page_id}.after_sub_{new_page.page_id}")
            if not perceive.is_same_page(page.screenshot_path, shot_after, page_thresh):
                if not self._navigate_back_to(page):
                    return

        # 非根页遍历完：按模型 exit_navigation_hint 优先顺序尝试 Back / 左滑 / 右滑，回到父页
        if not is_root and parent_page is not None:
            if (
                config.get("detect_mode") == "qwen_vl_dfs"
                and _is_content_like_page(page)
                and page.next_unclicked() is None
            ):
                log(
                    f"[crawler] 内容类页（{page.logical_page_type}）已穷尽滚动与点击，"
                    f"返回父页 {parent_page.page_id}"
                )
            if self._return_via_back_then_swipes(
                parent_page, page.page_id, page.exit_navigation_hint
            ) is None:
                return
        elif not is_root:
            self._check_stopped()
            device.back()
            if not self._recover_target_app_or_stop():
                return

    def _navigate_back_to(self, target_page, max_attempts=3) -> bool:
        """Try to navigate back to target page. Returns True if successful."""
        thresh = config.get("page_similarity_threshold", 10)
        hint = getattr(target_page, "exit_navigation_hint", None)

        for attempt in range(max_attempts):
            self._check_stopped()
            shot = self._take_shot(f"{target_page.page_id}.nav_back_{attempt}")
            if not self._recover_target_app_or_stop():
                return False
            if perceive.is_same_page(target_page.screenshot_path, shot, thresh):
                return True

            # Try system back first
            self._check_stopped()
            device.back()
            shot2 = self._take_shot(f"{target_page.page_id}.nav_back_{attempt}_after")
            if not self._recover_target_app_or_stop():
                return False
            if perceive.is_same_page(target_page.screenshot_path, shot2, thresh):
                return True

            # Back 未回到目标页：再试边缘返回 / 横滑 / 下滑等（与 exit_navigation_hint、config 一致）
            aux = self._try_auxiliary_gestures_to_match_target(
                target_page.screenshot_path,
                target_page.page_id,
                f"nav_back_{attempt}",
                thresh,
                hint,
            )
            if aux is None:
                return False
            if aux:
                return True

            # Back didn't work, try finding close button
            if perceive.is_same_page(shot, shot2, thresh):
                self._check_stopped()
                elements = perceive.detect_elements(shot2)
                close_keywords = _dismiss_tap_keywords()
                for el in elements:
                    desc = el.get('desc', '')
                    if any(kw in desc for kw in close_keywords):
                        cx, cy, bbox_used = device.bbox_to_tap_xy_resolved(
                            el["bbox"], shot2, element_desc=desc
                        )
                        log(
                            f"[crawler] 开始执行模拟点击（返回兜底·dismiss 关键词）：{desc!r} → ({cx},{cy})"
                        )
                        self._maybe_debug_tap_marker(shot2, bbox_used)
                        self._check_stopped()
                        device.tap(cx, cy)
                        log(
                            "[crawler] 设备侧：adb tap 与 action_delay 已完成（返回兜底）"
                        )
                        shot_after_close = self._take_shot(
                            f"{target_page.page_id}.nav_close_chk_{attempt}"
                        )
                        if not self._recover_target_app_or_stop():
                            return False
                        if perceive.is_same_page(
                            target_page.screenshot_path, shot_after_close, thresh
                        ):
                            return True
                        if perceive.is_same_page(shot2, shot_after_close, thresh):
                            log(
                                "[crawler] dismiss 关键词点击后画面未变：可能未点到真实按钮（模型框偏差、"
                                "或截图与逻辑屏坐标不一致——见日志 [device] bbox_to_tap_xy / bbox_to_tap_xy_resolved）；再试 BACK"
                            )
                            self._check_stopped()
                            device.back()
                            if not self._recover_target_app_or_stop():
                                return False
                        break

        log(f"[crawler] Failed to navigate back to page {target_page.page_id}")
        return False


def crawl_apps(packages: list[str]):
    """Crawl multiple apps sequentially."""
    log(f"[crawler] Will crawl {len(packages)} apps: {packages}")
    for i, pkg in enumerate(packages, 1):
        log(f"[crawler] === App {i}/{len(packages)}: {pkg} ===")
        crawler = Crawler(target_package=pkg)
        crawler.crawl()
    log(f"[crawler] === All {len(packages)} apps completed ===")
