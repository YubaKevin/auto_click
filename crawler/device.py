import subprocess
import time
import os
import sys
import json
import re
import tempfile
import xml.etree.ElementTree as ET

import ssl  # noqa: F401 — 须在 cv2 之前，见 perceive.py 说明

import cv2

from . import config, perceive


def _sleep_after_action() -> None:
    """操作后的等待；慢速调试时延长间隔。"""
    d = float(config.get("action_delay", 2.2))
    if config.get("debug_slow_tap_mode"):
        d *= float(config.get("debug_action_delay_multiplier", 2.0))
    time.sleep(d)


# 逻辑分辨率：首次 adb wm size 后写入 ~/.dfs_crawler_display_size.json，同机同 serial 长期复用
_DISPLAY_SIZE_CACHE_PATH = os.path.join(
    os.path.expanduser("~"), ".dfs_crawler_display_size.json"
)
_memory_display_size: tuple[int, int] | None = None
_memory_serial: str | None = None
_show_touches_backup: dict | None = None


def _get_adb_path():
    """Find adb: bundled (PyInstaller) or system PATH."""
    if getattr(sys, 'frozen', False):
        bundled = os.path.join(sys._MEIPASS, "adb")
        if os.path.isfile(bundled):
            return bundled
    return "adb"


def _adb(*args):
    serial = config.get("device_serial")
    cmd = [_get_adb_path()]
    if serial:
        cmd += ["-s", serial]
    cmd += list(args)
    r = subprocess.run(cmd, capture_output=True, timeout=30)
    return r.stdout


def screenshot(save_path: str) -> str:
    """Take screenshot and pull to save_path."""
    _adb("shell", "screencap", "-p", "/sdcard/screen.png")
    _adb("pull", "/sdcard/screen.png", save_path)
    return save_path


def _parse_wm_size_token(s: str) -> tuple[int, int] | None:
    try:
        part = s.strip().split()[0]
        a, b = part.lower().split("x", 1)
        return int(a), int(b)
    except (ValueError, IndexError):
        return None


def _fetch_wm_size_from_adb() -> tuple[int, int]:
    """调用 adb wm size 解析 Override / Physical。"""
    out = _adb("shell", "wm", "size").decode(errors="ignore")
    physical = None
    override = None
    for line in out.splitlines():
        line = line.strip()
        if "Override size" in line:
            override = _parse_wm_size_token(line.split(":", 1)[-1])
        elif "Physical size" in line:
            physical = _parse_wm_size_token(line.split(":", 1)[-1])
    if override:
        return override
    if physical:
        return physical
    return int(config.get("screen_width", 1080)), int(config.get("screen_height", 2400))


def _load_display_size_file(serial: str) -> tuple[int, int] | None:
    if not os.path.isfile(_DISPLAY_SIZE_CACHE_PATH):
        return None
    try:
        with open(_DISPLAY_SIZE_CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("serial", "") != serial:
            return None
        w, h = int(data["w"]), int(data["h"])
        if w > 0 and h > 0:
            return w, h
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def _save_display_size_file(serial: str, w: int, h: int) -> None:
    try:
        with open(_DISPLAY_SIZE_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump({"serial": serial, "w": w, "h": h}, f, indent=0)
    except OSError:
        pass


def invalidate_display_size_cache() -> None:
    """换机/改 wm 后可调用，或删除 ~/.dfs_crawler_display_size.json 后重跑。"""
    global _memory_display_size, _memory_serial
    _memory_display_size = None
    _memory_serial = None


def refresh_display_size_from_adb() -> tuple[int, int]:
    """从 adb 重新读取 `wm size`，写回缓存文件与内存。GUI「刷新 App 列表」时调用一次即可。"""
    global _memory_display_size, _memory_serial
    serial = config.get("device_serial") or ""
    w, h = _fetch_wm_size_from_adb()
    _save_display_size_file(serial, w, h)
    _memory_display_size = (w, h)
    _memory_serial = serial
    print(
        f"[device] adb wm size 刷新 → {w}x{h}，已保存 {_DISPLAY_SIZE_CACHE_PATH}",
        flush=True,
    )
    return w, h


def get_display_size() -> tuple[int, int]:
    """`input tap` / swipe 使用的逻辑分辨率。首次 adb wm size，写入用户目录 json，同 serial 长期复用。"""
    global _memory_display_size, _memory_serial
    serial = config.get("device_serial") or ""
    if _memory_display_size is not None and _memory_serial == serial:
        return _memory_display_size

    loaded = _load_display_size_file(serial)
    if loaded is not None:
        _memory_display_size = loaded
        _memory_serial = serial
        print(
            f"[device] wm 逻辑屏 {loaded[0]}x{loaded[1]}（来自已保存文件，serial={serial or '默认'}）",
            flush=True,
        )
        return _memory_display_size

    w, h = _fetch_wm_size_from_adb()
    _save_display_size_file(serial, w, h)
    _memory_display_size = (w, h)
    _memory_serial = serial
    print(
        f"[device] 首次 adb wm size → {w}x{h}，已保存 {_DISPLAY_SIZE_CACHE_PATH}",
        flush=True,
    )
    return _memory_display_size


def bbox_to_tap_xy(bbox: list, screenshot_path: str) -> tuple[int, int]:
    """将检测框（截图像素）映射到 adb input 坐标系；截图与 wm size 不一致时按比例缩放。

    说明：`adb shell input tap` 使用与 `wm size` 中 Override/Physical 一致的逻辑分辨率。
    若 screencap 拉下的 PNG 宽高与此不一致，会按比例缩放中心点。
    若仍点不中：可能是模型框偏差、系统浮层/ WebView、或厂商对坐标系的特殊处理，可对照本行日志核对。"""
    x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
    cx0, cy0 = (x1 + x2) / 2.0, (y1 + y2) / 2.0

    if not os.path.isfile(screenshot_path):
        dw, dh = get_display_size()
        print(
            f"[device] bbox_to_tap_xy: 无截图文件，使用框中心 ({cx0:.0f},{cy0:.0f})；逻辑屏 {dw}x{dh}",
            flush=True,
        )
        return int(round(cx0)), int(round(cy0))

    img = cv2.imread(screenshot_path)
    if img is None:
        dw, dh = get_display_size()
        print(
            f"[device] bbox_to_tap_xy: 无法读图，使用框中心 ({cx0:.0f},{cy0:.0f})；逻辑屏 {dw}x{dh}",
            flush=True,
        )
        return int(round(cx0)), int(round(cy0))

    dw, dh = get_display_size()

    ih, iw = img.shape[:2]
    cx, cy = cx0, cy0
    scaled = False
    if iw > 0 and ih > 0 and dw > 0 and dh > 0 and (iw, ih) != (dw, dh):
        cx = cx0 * dw / iw
        cy = cy0 * dh / ih
        scaled = True

    cx_i = max(0, min(dw - 1, int(round(cx)))) if dw > 0 else int(round(cx))
    cy_i = max(0, min(dh - 1, int(round(cy)))) if dh > 0 else int(round(cy))

    scale_note = f"已缩放 {iw}x{ih}→{dw}x{dh}" if scaled else "截图与逻辑屏同尺寸，未缩放"
    print(
        f"[device] bbox_to_tap_xy: 截图={iw}x{ih} 逻辑屏={dw}x{dh}（get_display_size 缓存）；{scale_note}；"
        f"框中心 ({cx0:.1f},{cy0:.1f}) → tap ({cx_i},{cy_i})",
        flush=True,
    )
    return cx_i, cy_i


_BOUNDS_RE = re.compile(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]")


def _parse_bounds_attr(raw: str | None) -> tuple[int, int, int, int] | None:
    if not raw:
        return None
    m = _BOUNDS_RE.search(raw)
    if not m:
        return None
    l, t, r, b = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4)))
    if r <= l or b <= t:
        return None
    return l, t, r, b


def _adb_run(
    args: list[str], *, timeout: float = 30.0
) -> subprocess.CompletedProcess:
    cmd = [_get_adb_path()]
    serial = config.get("device_serial")
    if serial:
        cmd += ["-s", serial]
    cmd += args
    return subprocess.run(cmd, capture_output=True, timeout=timeout)


def _uiautomator_dump_xml() -> str | None:
    """拉取当前无障碍树 XML；失败返回 None。"""
    timeout = float(config.get("tap_ui_automator_timeout_sec", 12))
    remote = "/sdcard/window_dump.xml"
    r1 = _adb_run(["shell", "uiautomator", "dump", remote], timeout=timeout)
    if r1.returncode != 0:
        r1 = _adb_run(
            ["shell", "uiautomator", "dump", "--compressed", remote], timeout=timeout
        )
    if r1.returncode != 0:
        err = (r1.stderr or b"").decode(errors="replace")[:200]
        print(
            f"[device] uiautomator dump 失败（code={r1.returncode}）：{err}",
            flush=True,
        )
        return None

    r2 = _adb_run(["shell", "cat", remote], timeout=min(10.0, timeout))
    if r2.returncode == 0 and r2.stdout:
        return r2.stdout.decode("utf-8", errors="replace")

    fd, tmp = tempfile.mkstemp(suffix=".xml", prefix="uidump_")
    os.close(fd)
    try:
        r3 = _adb_run(["pull", remote, tmp], timeout=min(15.0, timeout))
        if r3.returncode != 0:
            print(
                f"[device] uiautomator：cat/pull 均失败，无法读取 {remote}",
                flush=True,
            )
            return None
        with open(tmp, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError as e:
        print(f"[device] 读取 UI dump 临时文件失败: {e}", flush=True)
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _iter_uiautomator_nodes(xml_text: str) -> list[dict]:
    """解析 hierarchy 中所有 node，返回 bounds / clickable / text / content_desc。"""
    out: list[dict] = []
    try:
        root = ET.fromstring(xml_text.strip())
    except ET.ParseError as e:
        print(f"[device] UI dump XML 解析失败: {e}", flush=True)
        return out

    for node in root.iter("node"):
        b = _parse_bounds_attr(node.get("bounds"))
        if not b:
            continue
        l, t, r, btm = b
        ck = (node.get("clickable") or "").strip().lower() == "true"
        text = (node.get("text") or "").strip()
        desc = (node.get("content-desc") or "").strip()
        out.append(
            {
                "l": l,
                "t": t,
                "r": r,
                "b": btm,
                "clickable": ck,
                "text": text,
                "desc": desc,
                "area": (r - l) * (btm - t),
            }
        )
    return out


def _point_in_bounds(
    cx: int, cy: int, l: int, t: int, r: int, b: int, *, inclusive_end: bool = False
) -> bool:
    """Android 无障碍 bounds 一般为左闭右开；若仍点偏可试 inclusive_end。"""
    if inclusive_end:
        return l <= cx <= r and t <= cy <= b
    return l <= cx < r and t <= cy < b


def _center_of_bounds(l: int, t: int, r: int, b: int) -> tuple[int, int]:
    return (l + r) // 2, (t + b) // 2


def refine_tap_with_uiautomator(cx: int, cy: int) -> tuple[int, int, str]:
    """用无障碍树纠偏落点：优先含 (cx,cy) 的最小 clickable；失败则关键词备选。

    返回 (tap_x, tap_y, log_note)；log_note 为空表示未纠偏（调用方用原坐标）。
    """
    if not config.get("tap_refine_with_ui_automator", True):
        return cx, cy, ""

    xml = _uiautomator_dump_xml()
    if not xml or not xml.strip():
        return cx, cy, ""

    nodes = _iter_uiautomator_nodes(xml)
    if not nodes:
        print("[device] UI 树无可用 node", flush=True)
        return cx, cy, ""

    inclusive = bool(config.get("tap_ui_automator_bounds_inclusive", False))

    # 1) 含 VLM 中心点的最小面积 clickable
    candidates: list[dict] = []
    for n in nodes:
        if not n["clickable"]:
            continue
        if not _point_in_bounds(cx, cy, n["l"], n["t"], n["r"], n["b"], inclusive_end=inclusive):
            continue
        candidates.append(n)

    if candidates:
        best = min(candidates, key=lambda x: x["area"])
        tx, ty = _center_of_bounds(best["l"], best["t"], best["r"], best["b"])
        note = (
            f"无障碍最小可点击节点 area={best['area']} "
            f"bounds=[{best['l']},{best['t']}][{best['r']},{best['b']}] "
            f"← VLM ({cx},{cy})"
        )
        print(f"[device] UIAutomator 纠偏：{note} → tap ({tx},{ty})", flush=True)
        return tx, ty, note

    # 2) 关键词备选（关闭/取消等）
    if not config.get("tap_ui_automator_keyword_fallback", True):
        print(
            f"[device] UIAutomator：无含落点的 clickable，且未启用关键词备选",
            flush=True,
        )
        return cx, cy, ""

    raw_kw = config.get("tap_ui_automator_fallback_keywords")
    if raw_kw is None:
        keywords = list(config.get("dismiss_tap_keywords") or [])
    else:
        keywords = list(raw_kw)
    if not keywords:
        return cx, cy, ""

    matches: list[tuple[dict, float]] = []
    for n in nodes:
        if not n["clickable"]:
            continue
        hay = f"{n['text']}\n{n['desc']}"
        hit = False
        for kw in keywords:
            if not kw:
                continue
            if kw in hay:
                hit = True
                break
        if not hit:
            continue
        mx, my = _center_of_bounds(n["l"], n["t"], n["r"], n["b"])
        d = (mx - cx) ** 2 + (my - cy) ** 2
        matches.append((n, float(d)))

    if not matches:
        print(
            f"[device] UIAutomator：无含落点的 clickable，且关键词未命中（落点仍 ({cx},{cy})）",
            flush=True,
        )
        return cx, cy, ""

    best_n, _ = min(matches, key=lambda x: x[1])
    tx, ty = _center_of_bounds(best_n["l"], best_n["t"], best_n["r"], best_n["b"])
    note = (
        f"关键词备选 clickable text={best_n['text']!r} desc={best_n['desc']!r} "
        f"bounds=[{best_n['l']},{best_n['t']}][{best_n['r']},{best_n['b']}] ← 原 VLM ({cx},{cy})"
    )
    print(f"[device] UIAutomator 纠偏：{note} → tap ({tx},{ty})", flush=True)
    return tx, ty, note


def bbox_to_tap_xy_resolved(
    bbox: list,
    screenshot_path: str,
    *,
    element_desc: str | None = None,
) -> tuple[int, int, list]:
    """VLM 框 → 逻辑坐标（bbox_to_tap_xy）→ adb tap。
    可选：OCR 在框附近用文字 bbox 替代原框；再可选无障碍树纠偏。
    返回 (tap_x, tap_y, bbox_used)，bbox_used 为截图像素系下最终采用的框（用于调试落点标记）。"""
    bb = [float(v) for v in bbox[:4]]
    if config.get("tap_refine_with_ocr", False):
        try:
            ocr_bb = perceive.ocr_refine_vlm_bbox(bb, screenshot_path, element_desc)
            if ocr_bb is not None and len(ocr_bb) >= 4:
                bb = [float(x) for x in ocr_bb[:4]]
        except Exception as e:
            print(f"[device] OCR 纠偏跳过，使用 VLM 原框: {e}", flush=True)
    cx, cy = bbox_to_tap_xy(bb, screenshot_path)
    if not config.get("tap_refine_with_ui_automator", True):
        return cx, cy, bb
    try:
        nx, ny, note = refine_tap_with_uiautomator(cx, cy)
        if note:
            return nx, ny, bb
    except subprocess.TimeoutExpired:
        print("[device] UIAutomator 纠偏超时，使用 VLM 坐标", flush=True)
    except Exception as e:
        print(f"[device] UIAutomator 纠偏异常，使用 VLM 坐标: {e}", flush=True)
    return cx, cy, bb


def save_screenshot_with_tap_marker(
    screenshot_path: str,
    bbox: list,
    *,
    marker_size: int | None = None,
) -> str | None:
    """在用于点击坐标参考的截图上，按 bbox 中心画方形标记并另存为 *_tapmark.png（便于对照是否点偏）。"""
    if not screenshot_path or not os.path.isfile(screenshot_path):
        return None
    ms = int(marker_size if marker_size is not None else config.get("debug_tap_marker_size", 10))
    ms = max(3, min(64, ms))
    half = ms // 2
    try:
        x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
    except (TypeError, ValueError, IndexError):
        return None
    cx, cy = int(round((x1 + x2) / 2.0)), int(round((y1 + y2) / 2.0))
    img = cv2.imread(screenshot_path)
    if img is None:
        return None
    ih, iw = img.shape[:2]
    xa = max(0, cx - half)
    ya = max(0, cy - half)
    xb = min(iw - 1, cx + half - (1 - ms % 2))
    yb = min(ih - 1, cy + half - (1 - ms % 2))
    if xa > xb:
        xa = xb = min(iw - 1, max(0, cx))
    if ya > yb:
        ya = yb = min(ih - 1, max(0, cy))
    cv2.rectangle(img, (xa, ya), (xb, yb), (0, 0, 255), thickness=-1)
    base, ext = os.path.splitext(screenshot_path)
    out = f"{base}_tapmark{ext}"
    cv2.imwrite(out, img)
    return out


def backup_and_maybe_enable_show_touches() -> None:
    """尝试开启系统「显示点按操作反馈」；成功则备份原值以便结束时恢复。"""
    global _show_touches_backup
    if not config.get("debug_try_show_touches"):
        return
    if _show_touches_backup is not None:
        return
    try:
        sys_v = _adb("shell", "settings", "get", "system", "show_touches").decode(
            errors="ignore"
        ).strip()
        sec_v = _adb("shell", "settings", "get", "secure", "show_touches").decode(
            errors="ignore"
        ).strip()
    except Exception:
        sys_v, sec_v = "null", "null"
    _show_touches_backup = {"system": sys_v, "secure": sec_v}
    try:
        _adb("shell", "settings", "put", "system", "show_touches", "1")
        _adb("shell", "settings", "put", "secure", "show_touches", "1")
        print(
            "[device] 已尝试开启 show_touches；真机上应出现点按涟漪（若无效请在开发者选项手动开启）",
            flush=True,
        )
    except Exception as e:
        print(f"[device] 开启 show_touches 失败: {e}", flush=True)


def restore_show_touches_if_needed() -> None:
    global _show_touches_backup
    if not _show_touches_backup:
        return
    b = _show_touches_backup
    _show_touches_backup = None
    for ns, val in b.items():
        v = val if val and val.lower() not in ("null", "none") else "0"
        try:
            _adb("shell", "settings", "put", ns, "show_touches", v)
        except Exception:
            pass
    print("[device] 已恢复 show_touches 原设置", flush=True)


def tap(x: int, y: int):
    """同步顺序：先 adb input tap（阻塞至 shell 返回），再 sleep(action_delay)。
    返回后表示设备指令已发出且已等待 UI 间隔，调用方再截屏或大模型推理。"""
    _adb("shell", "input", "tap", str(x), str(y))
    _sleep_after_action()


def back():
    _adb("shell", "input", "keyevent", "BACK")
    _sleep_after_action()


def scroll_down():
    """Scroll down one screen."""
    w, h = get_display_size()
    x = w // 2
    dur = str(int(config.get("swipe_duration_ms", 300)))
    _adb(
        "shell",
        "input",
        "swipe",
        str(x),
        str(int(h * 0.7)),
        str(x),
        str(int(h * 0.3)),
        dur,
    )
    _sleep_after_action()


def _horizontal_swipe_x_coords() -> tuple[int, int, int]:
    """返回 (x_left, x_right, y_center)，x 已按留白比例内缩。"""
    w, h = get_display_size()
    r = float(config.get("swipe_edge_margin_ratio", 0.15))
    r = max(0.05, min(0.4, r))
    xl = max(1, int(w * r))
    xr = max(xl + 1, int(w * (1.0 - r)))
    return xl, xr, h // 2


def swipe_left():
    """手指向左滑（起点靠右、终点靠左），模拟用户左滑。常用于侧滑返回、删列表项等。"""
    xl, xr, y = _horizontal_swipe_x_coords()
    dur = str(int(config.get("swipe_duration_ms", 300)))
    _adb("shell", "input", "swipe", str(xr), str(y), str(xl), str(y), dur)
    _sleep_after_action()


def swipe_right():
    """手指向右滑（起点靠左、终点靠右），模拟用户右滑。常用于前进、拉出侧栏等。"""
    xl, xr, y = _horizontal_swipe_x_coords()
    dur = str(int(config.get("swipe_duration_ms", 300)))
    _adb("shell", "input", "swipe", str(xl), str(y), str(xr), str(y), dur)
    _sleep_after_action()


def edge_swipe_back():
    """从左边缘向右短滑，模拟 Android 全面屏「侧滑返回」手势（部分 App 只认此手势）。"""
    w, h = get_display_size()
    y = h // 2
    x1 = max(2, int(w * 0.02))
    x2 = min(w - 1, int(w * 0.20))
    dur = str(int(config.get("swipe_duration_ms", 300)))
    _adb("shell", "input", "swipe", str(x1), str(y), str(x2), str(y), dur)
    _sleep_after_action()


def swipe_down_dismiss():
    """自上而下的短滑，用于关闭底部 Sheet、下拉浮层等（与 scroll_down 方向/幅度不同）。
    起点/终点高度比例可配：部分 App 需从 Sheet 上缘（较高 y 比例）长拖至屏底才触发 dismiss。"""
    w, h = get_display_size()
    x = w // 2
    r1 = float(config.get("swipe_down_dismiss_y1_ratio", 0.32))
    r2 = float(config.get("swipe_down_dismiss_y2_ratio", 0.88))
    r1 = max(0.12, min(0.55, r1))
    r2 = max(r1 + 0.08, min(0.98, r2))
    y1 = int(h * r1)
    y2 = int(h * r2)
    dur = str(int(config.get("swipe_duration_ms", 300)))
    _adb("shell", "input", "swipe", str(x), str(y1), str(x), str(y2), dur)
    _sleep_after_action()


def swipe(x1: int, y1: int, x2: int, y2: int, duration_ms: int | None = None):
    """任意直线滑动（逻辑像素坐标）。duration_ms 默认读 config swipe_duration_ms。"""
    dur = str(int(duration_ms if duration_ms is not None else config.get("swipe_duration_ms", 300)))
    _adb("shell", "input", "swipe", str(x1), str(y1), str(x2), str(y2), dur)
    _sleep_after_action()


def get_current_package() -> str:
    """Get current foreground app package name."""
    out = _adb("shell", "dumpsys", "activity", "activities")
    for line in out.decode(errors="ignore").splitlines():
        if "mResumedActivity" in line or "mFocusedActivity" in line:
            parts = line.split()
            for p in parts:
                if "/" in p and "." in p:
                    return p.split("/")[0].lstrip("{")
    return "unknown"


def list_packages(third_party_only=True) -> list[str]:
    """List installed packages. If third_party_only, exclude system apps."""
    flag = "-3" if third_party_only else ""
    out = _adb("shell", "pm", "list", "packages", flag)
    packages = []
    for line in out.decode(errors="ignore").splitlines():
        if line.startswith("package:"):
            packages.append(line[8:].strip())
    return sorted(packages)


def launch_app(package: str):
    """Launch app by package name."""
    _adb("shell", "monkey", "-p", package, "-c", "android.intent.category.LAUNCHER", "1")
    time.sleep(2)


def get_current_activity() -> str:
    out = _adb("shell", "dumpsys", "activity", "activities")
    for line in out.decode(errors="ignore").splitlines():
        if "mResumedActivity" in line or "mFocusedActivity" in line:
            # Extract activity name from line like: mResumedActivity: ActivityRecord{... com.pkg/.Activity ...}
            parts = line.split()
            for p in parts:
                if "/" in p and "." in p:
                    return p.rstrip("}")
            return line.strip()
    return "unknown"
