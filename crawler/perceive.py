# 须在 cv2 之前：OpenCV 自带 OpenSSL dylib，若先加载会导致后续 import ssl/_ssl 失败（PyInstaller .app 下 HTTPS 报「SSL module is not available」）
import ssl  # noqa: F401
from typing import Callable

import cv2
import numpy as np
import json
import base64
import os
import re
import tempfile
import time
import requests
from datetime import datetime
from . import config


def _log(msg):
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    print(f"[{ts}] {msg}")


# 通义等推理调用共用：目标、去重、挡路场景与 App 类型 — 修改此处即可全局生效
LLM_EXPLORATION_MISSION_PREAMBLE = """【全局探索任务 — 所有相关请求均须遵守】
你是协助自动化遍历 **当前正在测试的那一个 Android 应用** 的分析助手。单次任务可以有多轮请求；下列原则在每一轮都有效。

1) **总目标**：在时间与资源允许范围内，**尽可能多地覆盖该应用内「不同的逻辑页面 / 功能路由」**（以「模板 + 业务角色」区分，而非像素级重复）。探索应**优先广度和新路由**，而非在同一屏内长时间阅读、刷信息流或无限下滑。

2) **逻辑页去重（推理责任）**：结合页面摘要、模板签名、界面类型与访问历史，判断当前屏是否与**已经到达过的某一逻辑页实质相同**（同一路由、同模板仅数据不同）。若相同，应**避免**再把它当成全新分支去重复展开、重复点击同一批入口；若你输出「已知页匹配」类结论，须有利于程序**少做无效重复**。

3) **挡路与低价值流程**：对 **登录/注册墙、权限说明、网络错误、新手蒙层、强引导弹窗、需大量真实个人信息的表单** 等，优先识别能 **关闭、跳过、稍后再说、取消、返回** 的控件，使界面回到**可继续探索主导航**的状态；**不要**假设能代替真实用户完成登录或填写敏感信息。对 **小型阻塞弹窗 / 对话框**，优先「关掉再继续」，必要时配合 **返回上一级** 的语义（由程序侧用手势/Back 执行）。

4) **App 类型与策略（自行推理，不得偏离总目标）**：根据截图推断应用大致类别（如 **内容/资讯、工具、学习、电商、社交** 等），**自行决定**本屏上哪些入口更可能通向**新模块、新模板页**；但**不得**把探索改成「刷内容」或「测业务正确性」——**唯一主线仍是：发现尽可能多的不同页面与入口**。不同类别只在**优先级与取舍**上变化（例如工具类侧重功能入口，内容类慎把单篇正文内链当主探索对象），**不要**偏离「多页面覆盖」。

5) **输出纪律**：只使用用户消息中给出的截图与文字为真源；坐标与字段须可被程序解析；不要编造屏幕外或不可见的控件。

6) **logical_page_type 与 page_summary 标注纪律（影响程序侧权限/弹窗策略，须严格遵守）**：
   - **系统权限 / 首次授权 / Android 权限对话框**（含相机、麦克风、定位、相册/存储、通知、电话等）：一律标为 **logical_page_type = dialog**（全屏或半屏均可）。**page_summary 中必须出现可识别为权限场景的用语**，例如包含「权限」「授权」「Permission」之一，或明确写出「相机 / 定位 / 麦克风 / 相册 / 存储 / 通知」等具体权限名，勿用模糊一句话带过。
   - **全屏登录 / 注册 / 绑定手机**（以输入框为主、占满屏幕）：标为 **form**；若为**可关闭的蒙层**且主区域仍是下层 App，则标为 **dialog**。
   - **挡路流程中的主按钮**：若存在「跳过、关闭、取消、暂不登录、游客进入、以后再说」等，**不要在 clickables 中优先列出**「登录 / 注册 / 立即登录 / 本机号码一键登录」等会**深入账号流程**的按钮；仅当**无任何**关闭/跳过路径、且该按钮是回到可探索主界面的**唯一**出口时，才可列入并写明 explore_reason。
   - **独立搜索入口**（仅放大镜、搜索图标、打开搜索页而无输入框为主）：控件标为 **control_kind = search_entry**（勿标成 nav/button 逃避约束）；**默认不要**将其列入 clickables；若该 App 的频道/模块**必须**经搜索才能到达新路由，可列入一条并说明原因。"""


def _effective_llm_mission_preamble() -> str:
    """内置 LLM_EXPLORATION_MISSION_PREAMBLE；override 非空则替换；再拼接 config.llm_exploration_mission_preamble_append。"""
    o = config.get("llm_exploration_mission_preamble_override")
    if isinstance(o, str) and o.strip():
        base = o.strip()
    else:
        base = LLM_EXPLORATION_MISSION_PREAMBLE
    ap = config.get("llm_exploration_mission_preamble_append")
    if isinstance(ap, str) and ap.strip():
        return base + "\n\n" + ap.strip()
    return base


def _dashscope_vl_call(img_path: str, prompt: str, timeout: int) -> str:
    """通义多模态单轮；返回 assistant 文本，失败返回空串。"""
    api_key = config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        return ""
    with open(img_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()
    try:
        resp = requests.post(
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": config.get("qwen_model", "qwen3.5-plus"),
                "input": {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"image": f"data:image/png;base64,{img_b64}"},
                                {"text": prompt},
                            ],
                        }
                    ]
                },
            },
            timeout=timeout,
        )
        data = resp.json()
        if "code" in data and data["code"] != "200":
            _log(f"[perceive] 通义辅助请求错误: {data.get('message', data)}")
            return ""
        return (
            data.get("output", {})
            .get("choices", [{}])[0]
            .get("message", {})
            .get("content", [{}])[0]
            .get("text", "")
        )
    except Exception as e:
        _log(f"[perceive] 通义辅助请求失败: {e}")
        return ""


def _aux_llm_timeout() -> int:
    t = int(config.get("qwen_vl_aux_llm_timeout", 45))
    return max(15, min(t, 120))


def infer_exploration_profile(
    img_path: str,
    package_name: str | None,
    should_stop: Callable[[], bool] | None = None,
) -> dict:
    """根据首屏截图推断探索预设：ecommerce / content_webview / generic。"""
    pkg = (package_name or "").strip() or "unknown"
    prompt = f"""{_effective_llm_mission_preamble()}

【任务】仅根据截图推断「当前 Android 应用」的大致业务类型，用于后续自动选择遍历策略（不涉及点击坐标）。
包名（仅供参考）：{pkg}

从下列**恰好选一**输出 JSON（不要 markdown，不要其它文字）：
{{"exploration_profile":"ecommerce|content_webview|generic","rationale":"一句话原因"}}

- ecommerce：购物、电商、外卖、团购、票务交易类（含商品列表、购物车、下单流程）。
- content_webview：新闻、资讯、浏览器、以文章/H5/WebView 阅读为主。
- generic：工具、社交、视频、学习、金融、游戏等其它或未确定。"""

    if should_stop and should_stop():
        return {"profile": "generic", "rationale": "skipped"}
    text = _dashscope_vl_call(img_path, prompt, _aux_llm_timeout())
    if should_stop and should_stop():
        return {"profile": "generic", "rationale": "skipped"}
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    raw = _extract_json_object_slice(text)
    if not raw:
        _log("[perceive] infer_exploration_profile: 无 JSON，回退 generic")
        return {"profile": "generic", "rationale": ""}
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return {"profile": "generic", "rationale": ""}
    if not isinstance(obj, dict):
        return {"profile": "generic", "rationale": ""}
    prof = str(obj.get("exploration_profile", "generic")).strip().lower()
    if prof not in ("ecommerce", "content_webview", "generic"):
        prof = "generic"
    rat = str(obj.get("rationale", "")).strip()
    if rat:
        _log(f"[perceive] 首屏应用类型推断: {prof} — {rat[:200]}")
    return {"profile": prof, "rationale": rat}


def analyze_loading_screen_state(
    img_path: str,
    should_stop: Callable[[], bool] | None = None,
) -> bool:
    """若界面主要为加载中、转圈、骨架屏、全屏空白等待，返回 True。"""
    prompt = """只看这张手机截图。若当前**主要**为以下之一则回答 JSON：{{"is_loading":true}}
- 全屏或大面积加载转圈、进度条、骨架占位（shimmer/skeleton）
- 明显「加载中」「请稍候」且可操作区域极少
否则 {{"is_loading":false}}
不要 markdown，不要解释。"""

    if should_stop and should_stop():
        return False
    text = _dashscope_vl_call(img_path, prompt, _aux_llm_timeout())
    if should_stop and should_stop():
        return False
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    raw = _extract_json_object_slice(text)
    if not raw:
        return False
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return False
    if not isinstance(obj, dict):
        return False
    v = obj.get("is_loading")
    return v is True or str(v).lower() in ("true", "1", "yes")


def _image_wh_for_prompt(img_path: str) -> tuple[int, int] | None:
    img = cv2.imread(img_path)
    if img is None:
        return None
    h, w = img.shape[:2]
    return w, h


def _vlm_two_step_detection_prompt(img_path: str) -> str:
    """先概括页面内容，再列可点击项；输出 JSON 对象含 page_summary + clickables。"""
    wh = _image_wh_for_prompt(img_path)
    if wh:
        w, h = wh
        size_line = f"截图像素尺寸为 {w}（宽）×{h}（高）。bbox 必须为 [左, 上, 右, 下] 整数像素，且满足 0≤x≤{w}、0≤y≤{h}。"
    else:
        size_line = "bbox 为相对本截图左上角的像素坐标 [左, 上, 右, 下]，须自洽且右>左、下>上。"

    return f"""{_effective_llm_mission_preamble()}

请按两步分析这张手机 App 截图（用于自动化界面遍历）。

第一步 — 页面内容：说明当前界面类型与主要区域（如顶栏、Tab、列表/卡片、底栏、弹窗等），2～4 句话，写入 JSON 的 page_summary 字段。

第二步 — 可点击项：仅针对当前画面内**可见**区域，列出点击后可能产生交互的控件（按钮、Tab、列表行、图标按钮、卡片、开关、输入框等）。不要猜测屏幕外内容。纯展示文案、装饰背景、与业务无关的状态栏可不列入。

{size_line}

只输出一个 JSON 对象，不要 markdown 代码块，不要其它文字。格式：
{{"page_summary": "……", "clickables": [{{"id": 1, "desc": "简短描述", "bbox": [x1, y1, x2, y2]}}, …]}}

id 从 1 起连续编号；clickables 按自上而下、从左到右排序。"""


def _parse_vlm_clickables_response(text: str, log_prefix: str) -> list[dict]:
    """解析 {page_summary, clickables} 或旧版纯 JSON 数组。"""
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    text = re.sub(r'"\s+(\w+)"', r'"\1"', text)

    def _extract_object_slice(s: str) -> str | None:
        i = s.find("{")
        if i < 0:
            return None
        depth = 0
        for j in range(i, len(s)):
            if s[j] == "{":
                depth += 1
            elif s[j] == "}":
                depth -= 1
                if depth == 0:
                    return s[i : j + 1]
        return None

    obj_s = _extract_object_slice(text)
    if obj_s:
        try:
            obj = json.loads(obj_s)
            if isinstance(obj, dict):
                summ = obj.get("page_summary") or obj.get("screen_overview")
                if summ and isinstance(summ, str) and summ.strip():
                    tail = "…" if len(summ) > 280 else ""
                    _log(f"{log_prefix} 页面理解: {summ.strip()[:280]}{tail}")
                raw = obj.get("clickables")
                if isinstance(raw, list):
                    return raw
        except json.JSONDecodeError:
            pass

    try:
        start = text.index("[")
        end = text.rindex("]") + 1
        elements = json.loads(text[start:end])
        if isinstance(elements, list):
            _log(f"{log_prefix} 使用数组格式解析（无 page_summary）")
            return elements
    except (ValueError, json.JSONDecodeError):
        pass

    try:
        start = text.index("[")
        partial = text[start:].rstrip(",\n ") + "]"
        partial = re.sub(r",\s*\{[^}]*$", "", partial)
        elements = json.loads(partial)
        if isinstance(elements, list):
            _log(f"{log_prefix} 数组部分解析")
            return elements
    except (ValueError, json.JSONDecodeError):
        pass

    _log(f"{log_prefix} JSON 解析失败: {text[:200]}")
    return []


def _ensure_paddlex_config_yaml(relative_path: str, mode_label: str) -> None:
    """relative_path 如 pipelines/OCR.yaml。PyInstaller 须在 datas 中包含整棵 paddlex/configs。"""
    import paddlex as _pdx

    path = os.path.join(os.path.dirname(_pdx.__file__), "configs", *relative_path.split("/"))
    if not os.path.isfile(path):
        raise FileNotFoundError(
            f"PaddleX 缺少配置 {relative_path}，{mode_label}无法初始化。"
            "若使用打包 App，请在 .spec 的 datas 中加入 paddlex/configs。"
            f" 当前期望: {path}"
        )


_ocr_engines = {}


def _paddle_engine_key() -> tuple:
    return ("paddle", (config.get("paddle_model_dir") or "").strip())


def _resolve_paddle_offline_subdirs(local_root: str) -> tuple[str, str] | None:
    """本地根目录下需含 PP-OCRv5_server_det 与 PP-OCRv5_server_rec 子目录。"""
    root = os.path.expanduser(local_root.strip())
    if not root or not os.path.isdir(root):
        return None
    det = os.path.join(root, "PP-OCRv5_server_det")
    rec = os.path.join(root, "PP-OCRv5_server_rec")
    if os.path.isdir(det) and os.path.isdir(rec):
        return det, rec
    return None


def _latest_hf_hub_snapshot(repo_id: str) -> str | None:
    """Resolve HuggingFace hub cache dir for a repo, e.g. PaddlePaddle/PP-OCRv5_server_det."""
    parts = repo_id.strip().split("/")
    if len(parts) != 2:
        return None
    folder = f"models--{parts[0]}--{parts[1]}"
    root = os.path.expanduser(os.path.join("~/.cache/huggingface/hub", folder, "snapshots"))
    if not os.path.isdir(root):
        return None
    subs = [
        os.path.join(root, name)
        for name in os.listdir(root)
        if os.path.isdir(os.path.join(root, name))
    ]
    if not subs:
        return None
    subs.sort(key=lambda p: os.path.getmtime(p), reverse=True)
    return subs[0]


def _get_ocr(ocr_type: str):
    """Get OCR engine by type: 'rapid' or 'paddle'."""
    global _ocr_engines
    if ocr_type == "rapid":
        if ocr_type not in _ocr_engines:
            print("[perceive] 加载 RapidOCR 模型（内置）...")
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engines[ocr_type] = RapidOCR()
            print("[perceive] RapidOCR 加载完成")
        return _ocr_engines[ocr_type]

    # paddle
    key = _paddle_engine_key()
    if key in _ocr_engines:
        return _ocr_engines[key]

    paddle_dir = os.path.expanduser("~/.paddleocr/whl")
    os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")

    kw: dict = {
        "lang": "ch",
        "use_doc_orientation_classify": False,
        "use_doc_unwarping": False,
        "use_textline_orientation": False,
    }
    user_root = (config.get("paddle_model_dir") or "").strip()

    if user_root:
        # 精准 + 指定目录：仅离线，不触发在线下载
        pair = _resolve_paddle_offline_subdirs(user_root)
        if not pair:
            raise FileNotFoundError(
                f"PaddleOCR 本地目录无效或缺少子目录 PP-OCRv5_server_det / PP-OCRv5_server_rec: "
                f"{os.path.expanduser(user_root)}"
            )
        det_snap, rec_snap = pair
        _log("[perceive] PaddleOCR（精准）使用所选本地目录（离线）")
        kw["text_detection_model_name"] = "PP-OCRv5_server_det"
        kw["text_detection_model_dir"] = det_snap
        kw["text_recognition_model_name"] = "PP-OCRv5_server_rec"
        kw["text_recognition_model_dir"] = rec_snap
    else:
        # 精准 + 未指定目录：允许 HF 缓存或在线下载
        det_snap = _latest_hf_hub_snapshot("PaddlePaddle/PP-OCRv5_server_det")
        rec_snap = _latest_hf_hub_snapshot("PaddlePaddle/PP-OCRv5_server_rec")
        if det_snap and rec_snap:
            _log("[perceive] PaddleOCR（精准）使用本机 HuggingFace 缓存（离线）")
            kw["text_detection_model_name"] = "PP-OCRv5_server_det"
            kw["text_detection_model_dir"] = det_snap
            kw["text_recognition_model_name"] = "PP-OCRv5_server_rec"
            kw["text_recognition_model_dir"] = rec_snap
        elif os.path.exists(paddle_dir):
            _log(f"[perceive] PaddleOCR（精准）使用 ~/.paddleocr 缓存，必要时在线拉取 → {paddle_dir}")
        else:
            _log(f"[perceive] PaddleOCR（精准）将尝试在线下载到 {paddle_dir}（需能访问模型源）...")
            print("[perceive] 下载过程可能需要几分钟；离线请填写「模型目录」或先下载 HF 权重。")

    _ensure_paddlex_config_yaml("pipelines/OCR.yaml", "精准模式")

    from paddleocr import PaddleOCR
    _ocr_engines[key] = PaddleOCR(**kw)
    print("[perceive] PaddleOCR 加载完成")
    return _ocr_engines[key]


def detect_elements_rapid(img_path: str) -> list[dict]:
    """Use RapidOCR (fast, 10MB model)."""
    t0 = time.time()
    try:
        ocr = _get_ocr("rapid")
        result, _ = ocr(img_path)
    except Exception as e:
        _log(f"[perceive] RapidOCR 错误: {e}")
        return []
    _log(f"[perceive] RapidOCR 识别完成 ({time.time() - t0:.1f}s)")
    elements = []
    if not result:
        print("[perceive] RapidOCR: 未检测到文字")
        return elements
    for i, line in enumerate(result, 1):
        box, text, conf = line
        if float(conf) < 0.5 or not text.strip():
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        elements.append({
            "id": i,
            "desc": text.strip(),
            "bbox": [int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))]
        })
    _log(f"[perceive] RapidOCR: 检测到 {len(elements)} 个元素")
    return elements


def detect_elements_paddle(img_path: str) -> list[dict]:
    """Use PaddleOCR PP-OCRv5 (accurate, 200MB model)."""
    t0 = time.time()
    try:
        ocr = _get_ocr("paddle")
        result = ocr.predict(img_path)
    except Exception as e:
        _log(f"[perceive] PaddleOCR 错误: {e}")
        print(
            "[perceive] 提示: 可改用「rapid」；或在「模型目录」放置 PP-OCRv5_server_det 与 "
            "PP-OCRv5_server_rec 子目录（精准离线）；或使用 HF 缓存。"
        )
        return []
    _log(f"[perceive] PaddleOCR 识别完成 ({time.time() - t0:.1f}s)")
    elements = []
    if not result:
        print("[perceive] PaddleOCR: 未检测到文字")
        return elements
    r = result[0]
    texts, scores, boxes = r.get('rec_texts', []), r.get('rec_scores', []), r.get('rec_boxes', [])
    for i, (text, score, box) in enumerate(zip(texts, scores, boxes), 1):
        if score < 0.5 or not text.strip():
            continue
        elements.append({
            "id": i,
            "desc": text.strip(),
            "bbox": [int(box[0]), int(box[1]), int(box[2]), int(box[3])]
        })
    _log(f"[perceive] PaddleOCR: 检测到 {len(elements)} 个元素")
    return elements


_paddle_vl_pipelines: dict[str, object] = {}


def detect_elements_paddle_vl(img_path: str) -> list[dict]:
    """Use PaddleOCR-VL from user-selected offline directory only (no in-app download)."""
    t0 = time.time()
    configured = (config.get("paddle_vl_model_dir") or "").strip()
    model_dir = os.path.expanduser(configured) if configured else os.path.expanduser(
        "~/.paddlex/official_models/PaddleOCR-VL-1.5"
    )
    if not os.path.isdir(model_dir):
        _log(f"[perceive] ❌ PaddleOCR-VL 本地目录不存在: {model_dir}")
        print("[perceive] 请在界面「模型目录」选择已下载的 PaddleOCR-VL 离线模型目录（不在应用内联网下载）。")
        return []

    try:
        _ensure_paddlex_config_yaml("pipelines/PaddleOCR-VL-1.5.yaml", "PaddleOCR-VL")
    except FileNotFoundError as e:
        _log(f"[perceive] ❌ {e}")
        return []

    pl = _paddle_vl_pipelines.get(model_dir)
    if pl is None:
        _log(f"[perceive] 加载 PaddleOCR-VL（离线）({model_dir})...")
        print("[perceive] 首次加载可能需要1-2分钟...")
        try:
            from paddlex.inference.pipelines.paddleocr_vl import PaddleOCRVLPipeline
            pl = PaddleOCRVLPipeline(config={
                'use_doc_preprocessor': False,
                'use_layout_detection': False,
                'SubModules': {'VLRecognition': {'model_name': 'PaddleOCR-VL-1.5-0.9B', 'model_dir': model_dir}}
            })
            _paddle_vl_pipelines[model_dir] = pl
            print("[perceive] PaddleOCR-VL 加载完成")
        except Exception as e:
            _log(f"[perceive] PaddleOCR-VL 加载失败: {e}")
            return []
    try:
        result = list(pl.predict(img_path, prompt='识别图中所有可点击的按钮和链接'))
    except Exception as e:
        _log(f"[perceive] PaddleOCR-VL-1.5 识别错误: {e}")
        return []
    _log(f"[perceive] PaddleOCR-VL-1.5 识别完成 ({time.time() - t0:.1f}s)")
    elements = []
    if result and 'parsing_res_list' in result[0]:
        for i, item in enumerate(result[0].get('parsing_res_list', []), 1):
            if 'text' in item:
                elements.append({"id": i, "desc": item['text'], "bbox": item.get('bbox', [0,0,0,0])})
    _log(f"[perceive] PaddleOCR-VL-1.5: 检测到 {len(elements)} 个元素")
    return elements


def detect_elements_vlm(img_path: str) -> list[dict]:
    """Call local Ollama VLM only; optional OLLAMA_MODELS from config for offline model root."""
    omd = (config.get("ollama_models_dir") or "").strip()
    if omd:
        os.environ["OLLAMA_MODELS"] = os.path.expanduser(omd)

    endpoint = config.get("vlm_endpoint", "http://localhost:11434")
    model = config.get("vlm_model", "qwen2.5vl:7b")

    # 检查 Ollama 是否运行
    _log(f"[perceive] 连接 Ollama ({endpoint})...")
    try:
        r = requests.get(f"{endpoint}/api/tags", timeout=5)
        if r.status_code != 200:
            _log("[perceive] ❌ Ollama 未运行，请先启动: ollama serve")
            return []
        models = [m['name'] for m in r.json().get('models', [])]
        if not any(model in m for m in models):
            _log(f"[perceive] ❌ 在 OLLAMA_MODELS 下未找到模型: {model}")
            _log(f"[perceive] 请将离线权重放入所选「模型目录」，并确保 ollama serve 已启动。已列出: {models}")
            return []
    except requests.exceptions.ConnectionError:
        _log(f"[perceive] ❌ 无法连接 Ollama ({endpoint})")
        print("[perceive] 请先启动 Ollama: ollama serve")
        return []
    except Exception as e:
        _log(f"[perceive] Ollama 检查失败: {e}")
        return []
    
    _log(f"[perceive] 使用模型: {model}")
    with open(img_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()

    prompt = _vlm_two_step_detection_prompt(img_path)

    t0 = time.time()
    print("[perceive] VLM 正在识别（可能需要30-60秒）...")
    try:
        resp = requests.post(f"{endpoint}/api/generate", json={
            "model": model,
            "prompt": prompt,
            "images": [img_b64],
            "stream": False,
            "options": {"num_predict": 4096},
        }, timeout=300)
        data = resp.json()
        if "error" in data:
            _log(f"[perceive] VLM 错误: {data['error']}")
            return []
        text = data.get("response", "")
    except requests.exceptions.Timeout:
        _log(f"[perceive] VLM 超时 ({time.time() - t0:.0f}s)")
        return []
    except Exception as e:
        _log(f"[perceive] VLM 请求失败: {e}")
        return []
    _log(f"[perceive] VLM 识别完成 ({time.time() - t0:.1f}s)")
    elements = _parse_vlm_clickables_response(text, "[perceive] VLM")
    _log(f"[perceive] VLM: 检测到 {len(elements)} 个可点击元素")
    return elements


def _extract_json_object_slice(s: str) -> str | None:
    i = s.find("{")
    if i < 0:
        return None
    depth = 0
    for j in range(i, len(s)):
        if s[j] == "{":
            depth += 1
        elif s[j] == "}":
            depth -= 1
            if depth == 0:
                return s[i : j + 1]
    return None


def _coerce_opt_bool(v) -> bool | None:
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        if v == 1:
            return True
        if v == 0:
            return False
        return None
    if isinstance(v, str):
        low = v.strip().lower()
        if low in ("true", "yes", "1"):
            return True
        if low in ("false", "no", "0"):
            return False
    return None


def _coerce_new_visible_entrypoints(v) -> bool | str | None:
    if v is True or v is False:
        return v
    if isinstance(v, str) and v.strip().lower() == "unknown":
        return "unknown"
    b = _coerce_opt_bool(v)
    return b


def _clamp_int_bbox(bbox: list, w: int, h: int) -> list[int]:
    try:
        x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
    except (TypeError, ValueError):
        return [0, 0, 1, 1]
    x1, y1, x2, y2 = int(round(x1)), int(round(y1)), int(round(x2)), int(round(y2))
    x1 = max(0, min(w, x1))
    x2 = max(0, min(w, x2))
    y1 = max(0, min(h, y1))
    y2 = max(0, min(h, y2))
    if x2 <= x1:
        x2 = min(w, x1 + 1)
    if y2 <= y1:
        y2 = min(h, y1 + 1)
    return [x1, y1, x2, y2]


def _build_qwen_dfs_visit_context_block(visit_context: dict | None) -> str:
    if not visit_context:
        return """【访问上下文】
无（当前为根界面或无前序父页摘要）。relation 中 layout_skeleton_match_with_parent、same_logical_page_as_parent 填 null；new_visible_entrypoints 填 true 或 unknown。"""
    parent = visit_context.get("parent_page_summary")
    visited = visit_context.get("visited_signatures") or []
    parent_line = (parent or "").strip() or "无"
    lines = "\n".join(f"- {s}" for s in visited) if visited else "- （尚无）"
    brief = visit_context.get("visited_pages_brief") or []
    if brief:
        blines = []
        for b in brief:
            blines.append(
                f"- page_id={b.get('page_id')}: type={b.get('logical_page_type') or '?'}\n"
                f"  summary={b.get('page_summary') or '（无）'}\n"
                f"  template_signature={b.get('stable_template_signature') or '（无）'}"
            )
        brief_block = "\n".join(blines)
    else:
        brief_block = "- （尚无）"
    extra = visit_context.get("scroll_note")
    extra_block = f"\n【说明】{extra}\n" if extra else ""
    return f"""【访问上下文】
父页 page_summary（从父界面点击进入后的子界面分析时填写对照；根界面填「无」）：
{parent_line}

【本次遍历已访问过的页面摘要（按 page_id；用于避免重复探索同一逻辑页）】
{brief_block}
若当前屏与上述某一项**明显为同一模板/同一类路由**（仅列表数据、滚动位置或局部细节不同），应在 relation 中**如实**标注 same_logical_page_as_parent；clickables 中**不要**再把与已遍历路径相同的入口当作高优先级新路由。

已访问过的 stable_template_signature 列表（模板签名，用于避免重复叙事）：
{lines}
{extra_block}
若根界面或无父页，relation 中涉及父页的字段用 null。"""


def _qwen_vl_dfs_prompt(img_path: str, visit_context: dict | None) -> str:
    wh = _image_wh_for_prompt(img_path)
    if wh:
        w, h = wh
        size_line = f"【截图尺寸】宽 {w} px，高 {h} px。bbox 为整数 [左, 上, 右, 下]，须满足 0≤左<右≤{w}，0≤上<下≤{h}。"
    else:
        w, h = 0, 0
        size_line = "【截图尺寸】以实际图像为准。bbox 为相对本截图左上角的像素矩形 [左, 上, 右, 下]，右>左、下>上。"

    ctx_block = _build_qwen_dfs_visit_context_block(visit_context)

    return f"""{_effective_llm_mission_preamble()}

你是 Android 应用界面分析助手，输出用于自动化 DFS 深度遍历（截图 → 解析 → ADB 点击）。必须严格、可解析。

【与本请求对齐的细则】
- **值不值得点**：以「点击后是否更可能进入**新的界面层级或功能路由**」为准；上文全局任务已说明登录/弹窗/表单与 App 类型取舍，此处不再重复。
- **长正文 / 资讯详情 / 全屏 WebView / 单列信息流**：优先列出 **顶栏返回、Tab、相关推荐、下一篇入口、分享/更多菜单、能离开本页或进入其它模块** 的控件；**慎列**正文内链、评论区、无限滚动区域内的细粒度链接（除非它们明显通向**新模板页面**）。程序侧会**限制此类页的向下滚动次数**，避免在单页内空转。

【推理顺序 — 必须遵守】
① **先**根据截图完成「当前是什么样的页面」的完整判断（先在心里想清楚，再写 page_summary、logical_page_type、stable_template_signature）。
② **再**在①的结论上，结合【全局探索任务】与【与本请求对齐的细则】，**自行判断**哪些控件**值得为「深度探索 App」而尝试点击**：优先能进入**新界面、新流程、新列表/详情、新 Tab、弹窗、设置**等可扩展探索树的控件；弱化或省略仅展开正文、纯装饰、重复入口、与**跨页探索**无关的项。
③ 同一物理控件只给一个 bbox；不要猜测屏外内容。

【图像】用户消息中附带当前屏幕截图（唯一真源）。所有 bbox 相对该截图像素坐标，原点左上，x 向右、y 向下。
{size_line}

{ctx_block}

【任务 1 — 页面定性（先完成）】
- page_summary：用 2～4 句话写清：这是什么界面、主要区域（顶栏/Tab/列表/底栏/弹窗/WebView 等）、用户在此屏最可能在做什么。
- 若存在以下情况，必须在 page_summary 中**明确写出对应字样**（勿省略），便于下游识别：
  - **系统权限 / 授权**：摘要中须含「权限」或「授权」或「Permission」，或写明具体权限名（相机、定位、麦克风、相册、存储、通知等其一或多者）。
  - **登录或注册墙 / 网络错误与重试 / 空列表或加载失败 / 新手引导或蒙层 / 系统更新提示** 等亦须点明。
- 此类挡路屏应在 clickables 中**优先**列出能**关闭弹窗、跳过引导、恢复可用探索**的控件（explore_reason 说明为何有助于继续 DFS）；**不要**优先列出会深入账号体系或敏感提交的按钮（与全局任务第 6 条一致）。

【任务 2 — 逻辑页与模板】
- logical_page_type：从下列选一：home, list, detail, form, dialog, webview, settings, other
  - **dialog**：模态弹窗、底部动作表、二次确认框；**以及**系统权限、首次授权、敏感操作确认等**阻塞式**界面（无论是否全屏）。程序将**默认不在此类屏内反复向下滚动**，并可能对权限/高危按钮应用策略。
  - **form**：以**输入、登录、注册、绑定**为主的全屏页（主视觉是输入框与提交，而非短暂蒙层）。程序**默认不依赖长滚动**探索此类屏；若实为权限页，**不要**标成 form，应标 **dialog**。
  - **list / home**：列表与首页往往有多入口，可适度多列 clickables，但**避免**把同一模板行的重复项都塞满；若整屏是无限信息流且难以通向新路由，慎列仅「加载更多」区域。
- **易错纠正**：不要把「系统权限对话框」标成 **other**；不要把「仅放大镜/搜索图标入口」当成普通 **nav** —— 见任务 3 的 **search_entry**。
- stable_template_signature：一句话描述去掉具体数据后的界面骨架，用于报告合并（不要写具体商品名或具体文章标题）。

【任务 3 — 探索用可点击项（在任务 1～2 之后输出）】
只列**当前可见**、且**你判断值得为「覆盖 App 各页面」而尝试点击**的控件。你必须结合 App 类型与当前屏角色**自行取舍**：每项必须带 explore_reason：一句话说明**为何值得为 DFS 点**（须点明与**新路由/新界面**的关系，而非仅「可点」）。若某控件技术上可点但对**跨页深度探索**价值低，**不要**列入 clickables。
自上而下、从左到右排序，id 从 1 连续递增。desc 简短，可加前缀如 [Tab]、[列表行]、[底栏]、[路由]。

- **底部主导航（强约束）**：当 **logical_page_type** 为 **home** 或 **list**，且截图**最下方**存在**固定底栏**（常见为 3～5 个图标或文字 Tab，如首页/直答/消息/我的），**必须**在 clickables 中为**当前可见的每一个**底栏入口各输出一条（`control_kind` 用 **nav**；`desc` 建议带 `[底栏]` 前缀以便区分顶栏 Tab）。**禁止**因「已经在首页」或「与顶栏频道类似」而省略底栏项——底栏通常对应**不同顶层业务模块**，与顶栏横向频道**不是**同一类入口，省略会导致自动化遗漏整块功能树。

每项必须增加 **control_kind**（从下列**恰好选一**，小写英文）：
- **text_input**：输入框、搜索框、密码框、验证码框等以输入为主（程序可能配置为不点击）。
- **search_entry**：仅打开搜索能力或搜索页的入口（如顶栏**放大镜**、独立「搜索」图标/Tab、无长输入条或输入非主交互）；**不要**与 text_input 混用。程序可能配置为与输入框类似**不点击**；若列入 clickables，须在 explore_reason 说明为何不可绕开。
- **payment**：支付、下单、结算、立即付款、去支付等与交易直接相关。
- **destructive**：删除、注销账号、清空数据、解除绑定等不可逆或高危操作。
- **external**：打开浏览器、跳转外部 App、系统分享面板、复制外链等易离开当前应用。
- **ad**：广告、推广、下载第三方、信息流广告位。
- **system_settings**：进入系统设置、应用详情页、通知设置等系统级页面入口。
- **toggle**：开关（Switch），可能改变隐私/账号等状态。
- **nav**：顶栏/底栏导航、返回、更多菜单（非弹窗内单一按钮时）。
- **list_item**：列表行、卡片主区域（进入详情）。
- **tab**：Tab 标签。
- **button**：普通按钮、浮层内按钮（非上述专用类型时）。
- **other**：其它或未归类。

【任务 4 — 与父页关系】
阅读【访问上下文】。若存在父页摘要且当前是从父页进入后的界面：
- layout_skeleton_match_with_parent：当前屏与父页是否布局骨架一致（同模板，仅内容或滚动可能不同）
- new_visible_entrypoints：相对父页是否出现新的可见入口（新 Tab、新按钮、新类型列表项等）。不确定则填字符串 unknown
- same_logical_page_as_parent：是否逻辑上与父页为同一类屏（换数据不换结构）

无父页时上述三字段均为 null。

【DFS 说明】若 same_logical_page_as_parent 为 true 且 layout_skeleton_match_with_parent 为 true 且 new_visible_entrypoints 为 false，程序可跳过对此屏的子树深挖；若为 unknown 则程序仍会继续点击探索。

【任务 5 — 离开本屏的推荐返回手势】
exit_navigation_hint：从下列**恰好选一**（小写英文）：back、edge_swipe_back、swipe_left、swipe_right、swipe_down_dismiss、unknown。
- 若为文章/资讯详情、长列表正文、全屏 WebView 等**内容页**（通常对应 logical_page_type 为 detail 或 webview）：根据顶栏是否有「返回」箭头、是否侧滑返回、是否 Tab 容器等，推断用户**最可能**用来退出到上一级的操作。
- 常见：有明确左上角返回箭头 → back；仅支持全面屏边缘返回、无虚拟键 → edge_swipe_back；列表/卡片侧滑 → swipe_left 或 swipe_right；底部 Sheet/半屏弹层可下滑关掉 → swipe_down_dismiss；无法判断 → unknown。

【输出】只输出一个 JSON 对象，禁止 markdown、禁止其它文字。结构：
{{"page_summary":"…","logical_page_type":"…","stable_template_signature":"…","exit_navigation_hint":"back|edge_swipe_back|swipe_left|swipe_right|swipe_down_dismiss|unknown","relation":{{"layout_skeleton_match_with_parent":true/false/null,"new_visible_entrypoints":true/false/"unknown"/null,"same_logical_page_as_parent":true/false/null}},"clickables":[{{"id":1,"desc":"…","control_kind":"button","explore_reason":"一句话","bbox":[左,上,右,下]}}]}}"""


def _normalize_control_kind(raw) -> str:
    """模型输出的控件语义类型，归一化到 config.CONTROL_KIND_ALLOWED。"""
    allowed = getattr(config, "CONTROL_KIND_ALLOWED", frozenset())
    if raw is None:
        return "other"
    s = str(raw).strip().lower().replace("-", "_")
    if s in allowed:
        return s
    return "other"


def _parse_exit_navigation_hint(raw) -> str | None:
    """模型输出：back / edge_swipe_back / swipe_left / swipe_right / swipe_down_dismiss；unknown 则未指定。"""
    if raw is None:
        return None
    s = str(raw).strip().lower().replace("-", "_")
    if s in (
        "back",
        "edge_swipe_back",
        "swipe_left",
        "swipe_right",
        "swipe_down_dismiss",
    ):
        return s
    return None


def _parse_qwen_dfs_response(text: str, img_path: str) -> dict:
    """返回 clickables, page_summary, logical_page_type, stable_template_signature, relation。"""
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    raw = _extract_json_object_slice(text)
    wh = _image_wh_for_prompt(img_path)
    w, h = wh if wh else (10**9, 10**9)

    empty = {
        "clickables": [],
        "page_summary": "",
        "logical_page_type": "other",
        "stable_template_signature": "",
        "exit_navigation_hint": None,
        "relation": {
            "layout_skeleton_match_with_parent": None,
            "new_visible_entrypoints": None,
            "same_logical_page_as_parent": None,
        },
    }
    if not raw:
        _log("[perceive] qwen_vl_dfs JSON 对象未找到")
        return empty
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError as e:
        _log(f"[perceive] qwen_vl_dfs JSON 解析失败: {e}")
        return empty
    if not isinstance(obj, dict):
        return empty

    rel_in = obj.get("relation") if isinstance(obj.get("relation"), dict) else {}
    relation = {
        "layout_skeleton_match_with_parent": _coerce_opt_bool(rel_in.get("layout_skeleton_match_with_parent")),
        "new_visible_entrypoints": _coerce_new_visible_entrypoints(rel_in.get("new_visible_entrypoints")),
        "same_logical_page_as_parent": _coerce_opt_bool(rel_in.get("same_logical_page_as_parent")),
    }

    clickables = obj.get("clickables")
    if not isinstance(clickables, list):
        clickables = []

    out_els = []
    for i, item in enumerate(clickables, 1):
        if not isinstance(item, dict):
            continue
        bid = item.get("id", i)
        try:
            bid = int(bid)
        except (TypeError, ValueError):
            bid = i
        desc = str(item.get("desc", "")).strip() or f"item_{bid}"
        bbox = item.get("bbox")
        if not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
            continue
        bbox = _clamp_int_bbox(list(bbox), w, h)
        el = {
            "id": bid,
            "desc": desc,
            "bbox": bbox,
            "control_kind": _normalize_control_kind(item.get("control_kind")),
        }
        er = item.get("explore_reason")
        if er is not None and str(er).strip():
            el["explore_reason"] = str(er).strip()[:300]
        out_els.append(el)

    out_els.sort(key=lambda e: e["id"])
    for j, e in enumerate(out_els, 1):
        e["id"] = j

    ps = obj.get("page_summary")
    page_summary = str(ps).strip() if ps is not None else ""
    if page_summary:
        _log(f"[perceive] qwen_vl_dfs 页面理解: {page_summary[:240]}{'…' if len(page_summary) > 240 else ''}")

    lpt = obj.get("logical_page_type")
    logical_page_type = str(lpt).strip() if lpt else "other"
    sts = obj.get("stable_template_signature")
    sig = str(sts).strip() if sts else ""
    exit_hint = _parse_exit_navigation_hint(obj.get("exit_navigation_hint"))

    return {
        "clickables": out_els,
        "page_summary": page_summary,
        "logical_page_type": logical_page_type,
        "stable_template_signature": sig,
        "exit_navigation_hint": exit_hint,
        "relation": relation,
    }


def analyze_screen_qwen_vl_dfs(
    img_path: str,
    visit_context: dict | None = None,
    should_stop: Callable[[], bool] | None = None,
) -> dict:
    """通义千问 VL：整屏 DFS 理解（page_summary + relation + clickables）。visit_context: parent_page_summary, visited_signatures。
    should_stop：若返回 True，在发起 HTTP 前或收到响应后放弃本次结果（无法中断已发出的 requests 阻塞）。"""
    api_key = config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        _log("[perceive] ❌ 未配置通义千问API Key (qwen_api_key 或 DASHSCOPE_API_KEY)")
        return _parse_qwen_dfs_response("", img_path)

    if should_stop and should_stop():
        _log("[perceive] 已跳过 DFS 全理解（用户停止）")
        return _parse_qwen_dfs_response("", img_path)

    with open(img_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()

    prompt = _qwen_vl_dfs_prompt(img_path, visit_context)
    timeout = int(config.get("qwen_vl_dfs_timeout", 120))

    t0 = time.time()
    _log(f"[perceive] 调用通义千问VL（DFS 全理解模式）… read_timeout={timeout}s")
    try:
        resp = requests.post(
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": config.get("qwen_model", "qwen3.5-plus"),
                "input": {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"image": f"data:image/png;base64,{img_b64}"},
                                {"text": prompt},
                            ],
                        }
                    ]
                },
            },
            timeout=timeout,
        )
        data = resp.json()
        if "code" in data and data["code"] != "200":
            _log(f"[perceive] 通义千问错误: {data.get('message', data)}")
            return _parse_qwen_dfs_response("", img_path)
        text = (
            data.get("output", {})
            .get("choices", [{}])[0]
            .get("message", {})
            .get("content", [{}])[0]
            .get("text", "")
        )
    except Exception as e:
        _log(f"[perceive] 通义千问 DFS 请求失败: {e}")
        return _parse_qwen_dfs_response("", img_path)

    if should_stop and should_stop():
        _log("[perceive] 已丢弃 DFS 响应（用户停止）")
        return _parse_qwen_dfs_response("", img_path)

    _log(f"[perceive] 通义千问VL DFS 完成 ({time.time() - t0:.1f}s)")
    result = _parse_qwen_dfs_response(text, img_path)
    _log(f"[perceive] qwen_vl_dfs: {len(result['clickables'])} 个可点击元素")
    return result


def match_known_page_qwen_vl(
    img_path: str,
    visited: list[dict],
    should_stop: Callable[[], bool] | None = None,
) -> int | None:
    """当前截图是否与已访问页「逻辑同页」。visited: page_id, page_summary, stable_template_signature, logical_page_type。"""
    if not visited:
        return None
    api_key = config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        _log("[perceive] ❌ 已知页匹配需要通义 API Key")
        return None
    if should_stop and should_stop():
        return None

    lines = []
    for v in visited:
        pid = v.get("page_id")
        lines.append(
            f"- page_id={pid}: type={v.get('logical_page_type') or '?'}\n"
            f"  summary={v.get('page_summary') or '（无）'}\n"
            f"  template_signature={v.get('stable_template_signature') or '（无）'}"
        )
    catalog = "\n".join(lines)

    prompt = f"""{_effective_llm_mission_preamble()}

你是 Android 界面分析助手。下面是一张**当前屏幕**截图，以及本次遍历中已经记录过的页面列表（按语义/模板描述，非像素）。

【已访问页面】
{catalog}

【任务】
判断当前截图是否与列表中**某一个已访问页在逻辑上属于同一界面**（同一模板/同一类屏，仅内容或数据不同也算同一逻辑页）。不要要求像素一致。
**DFS 去重**：若实质相同、只是重复进入同一路由（如又从列表 A 进了详情），应**匹配**该 page_id，以便程序**不再**重复展开子树。

【输出】
只输出一个 JSON 对象，不要 markdown。格式：
{{"matched_page_id": <整数 page_id 或 null>, "reason": "一句话"}}

若无法对应到任一项，matched_page_id 必须为 null。"""

    with open(img_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()

    timeout = int(config.get("qwen_vl_match_timeout", 90))
    t0 = time.time()
    _log("[perceive] 通义千问VL：逻辑已知页匹配…")
    try:
        resp = requests.post(
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": config.get("qwen_model", "qwen3.5-plus"),
                "input": {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"image": f"data:image/png;base64,{img_b64}"},
                                {"text": prompt},
                            ],
                        }
                    ]
                },
            },
            timeout=timeout,
        )
        data = resp.json()
        if "code" in data and data["code"] != "200":
            _log(f"[perceive] 已知页匹配 API 错误: {data.get('message', data)}")
            return None
        text = (
            data.get("output", {})
            .get("choices", [{}])[0]
            .get("message", {})
            .get("content", [{}])[0]
            .get("text", "")
        )
    except Exception as e:
        _log(f"[perceive] 已知页匹配请求失败: {e}")
        return None

    if should_stop and should_stop():
        return None

    _log(f"[perceive] 已知页匹配完成 ({time.time() - t0:.1f}s)")
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    raw = _extract_json_object_slice(text)
    if not raw:
        return None
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    mid = obj.get("matched_page_id")
    if mid is None or (isinstance(mid, str) and mid.strip().lower() in ("null", "none", "")):
        return None
    try:
        pid = int(mid)
    except (TypeError, ValueError):
        return None
    reason = obj.get("reason")
    if reason:
        _log(f"[perceive] 已知页匹配: page_id={pid} — {str(reason)[:120]}")
    return pid


def llm_post_tap_same_screen(
    before_path: str,
    after_path: str,
    should_stop: Callable[[], bool] | None = None,
) -> tuple[bool, str] | None:
    """通义 VL 双图对比：点击后是否仍与点击前同一屏。成功返回 (same_screen, reason)；无 Key/失败返回 None。"""
    api_key = config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        _log("[perceive] 点击前后同屏判定需要通义 API Key")
        return None
    if not os.path.isfile(before_path) or not os.path.isfile(after_path):
        return None
    if should_stop and should_stop():
        return None

    with open(before_path, "rb") as f:
        b64_before = base64.b64encode(f.read()).decode()
    with open(after_path, "rb") as f:
        b64_after = base64.b64encode(f.read()).decode()

    prompt = """你是 Android 界面分析助手。用户消息中有**两张截图**，按顺序分别为：
【图1】某次点击**之前**的界面（本页首屏/操作前）。
【图2】同一次点击**之后**的当前界面。

【任务】
判断点击后是否与点击前**仍可视为同一屏**（同一页面/同一路由、弹窗未关闭仍算同一屏）。
- 若仅有**加载动画、局部高亮、键盘弹出/收起、轻微滚动、无实质路由或模板变化**，仍算 **same_screen=true**。
- 若**进入新页面、弹窗/蒙层已关闭并露出明显不同的下层、WebView 整页跳转、模板骨架变化**，算 **same_screen=false**。

【输出】
只输出一个 JSON 对象，禁止 markdown。格式：
{"same_screen": true 或 false, "reason": "一句话说明"}"""

    timeout = int(config.get("qwen_vl_aux_llm_timeout", 45))
    t0 = time.time()
    _log("[perceive] 通义千问VL：点击前后同屏判定（双图）…")
    try:
        resp = requests.post(
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json={
                "model": config.get("qwen_model", "qwen3.5-plus"),
                "input": {
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"image": f"data:image/png;base64,{b64_before}"},
                                {"image": f"data:image/png;base64,{b64_after}"},
                                {"text": prompt},
                            ],
                        }
                    ]
                },
            },
            timeout=timeout,
        )
        data = resp.json()
        if "code" in data and data["code"] != "200":
            _log(f"[perceive] 同屏判定 API 错误: {data.get('message', data)}")
            return None
        text = (
            data.get("output", {})
            .get("choices", [{}])[0]
            .get("message", {})
            .get("content", [{}])[0]
            .get("text", "")
        )
    except Exception as e:
        _log(f"[perceive] 同屏判定请求失败: {e}")
        return None

    if should_stop and should_stop():
        return None

    _log(f"[perceive] 同屏判定完成 ({time.time() - t0:.1f}s)")
    text = re.sub(r"```(?:json)?\s*", "", text).strip()
    raw = _extract_json_object_slice(text)
    if not raw:
        return None
    try:
        obj = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(obj, dict):
        return None
    ss = obj.get("same_screen")
    if isinstance(ss, str):
        low = ss.strip().lower()
        if low in ("true", "1", "yes"):
            ss = True
        elif low in ("false", "0", "no"):
            ss = False
        else:
            return None
    elif ss is None:
        return None
    else:
        ss = bool(ss)
    reason = obj.get("reason")
    rs = str(reason).strip() if reason is not None else ""
    if rs:
        _log(f"[perceive] 同屏判定: same_screen={ss} — {rs[:160]}{'…' if len(rs) > 160 else ''}")
    return (ss, rs or ("同屏" if ss else "变屏"))


def detect_elements_qwen_vl(img_path: str) -> list[dict]:
    """Call Qwen-VL (通义千问VL) API for UI element detection."""
    api_key = config.get("qwen_api_key") or os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        _log("[perceive] ❌ 未配置通义千问API Key (qwen_api_key 或 DASHSCOPE_API_KEY)")
        return []
    
    with open(img_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()
    
    prompt = _vlm_two_step_detection_prompt(img_path)

    t0 = time.time()
    _log("[perceive] 调用通义千问VL...")
    try:
        resp = requests.post(
            "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            },
            json={
                "model": config.get("qwen_model", "qwen3.5-plus"),
                "input": {
                    "messages": [{
                        "role": "user",
                        "content": [
                            {"image": f"data:image/png;base64,{img_b64}"},
                            {"text": prompt}
                        ]
                    }]
                }
            },
            timeout=int(config.get("qwen_vl_timeout", 60)),
        )
        data = resp.json()
        if "code" in data and data["code"] != "200":
            _log(f"[perceive] 通义千问错误: {data.get('message', data)}")
            return []
        text = data.get("output", {}).get("choices", [{}])[0].get("message", {}).get("content", [{}])[0].get("text", "")
    except Exception as e:
        _log(f"[perceive] 通义千问请求失败: {e}")
        return []
    
    _log(f"[perceive] 通义千问VL完成 ({time.time() - t0:.1f}s)")

    elements = _parse_vlm_clickables_response(text, "[perceive] 通义千问VL")
    _log(f"[perceive] 通义千问VL: 检测到 {len(elements)} 个可点击元素")
    return elements


def detect_elements(img_path: str) -> list[dict]:
    """Dispatch based on config: 'rapid', 'paddle', 'paddle_vl', 'vlm', 'qwen_vl', or 'qwen_vl_dfs'."""
    mode = config.get("detect_mode", "rapid")
    if mode == "qwen_vl_dfs":
        return analyze_screen_qwen_vl_dfs(img_path, None)["clickables"]
    if mode == "qwen_vl":
        return detect_elements_qwen_vl(img_path)
    elif mode == "vlm":
        return detect_elements_vlm(img_path)
    elif mode == "paddle_vl":
        return detect_elements_paddle_vl(img_path)
    elif mode == "paddle":
        return detect_elements_paddle(img_path)
    return detect_elements_rapid(img_path)


def _bbox_area(b: list) -> float:
    x1, y1, x2, y2 = [float(v) for v in b[:4]]
    return max(0.0, x2 - x1) * max(0.0, y2 - y1)


def _bbox_intersection_area(a: list, b: list) -> float:
    ax1, ay1, ax2, ay2 = [float(v) for v in a[:4]]
    bx1, by1, bx2, by2 = [float(v) for v in b[:4]]
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    return (ix2 - ix1) * (iy2 - iy1)


def _ocr_text_match_score(desc: str | None, ocr_text: str) -> float:
    """0~1：元素描述与 OCR 行文本是否一致（含去标签、子串）。"""
    if not desc or not ocr_text:
        return 0.0
    d = re.sub(r"\[[^\]]+\]\s*", "", desc)
    d = re.sub(r"\s+", "", d).strip().lower()
    t = re.sub(r"\s+", "", ocr_text).strip().lower()
    if not d or not t:
        return 0.0
    if t in d or d in t:
        return 1.0
    # 简单字符重叠率
    ds, ts = set(d), set(t)
    if not ds or not ts:
        return 0.0
    return len(ds & ts) / max(len(ds), len(ts))


def _ocr_lines_rapid_path(img_path: str) -> list[dict]:
    try:
        ocr = _get_ocr("rapid")
        result, _ = ocr(img_path)
    except Exception as e:
        _log(f"[perceive] OCR refine RapidOCR: {e}")
        return []
    min_conf = float(config.get("tap_refine_ocr_min_conf", 0.45))
    out: list[dict] = []
    for line in result or []:
        box, text, conf = line
        if float(conf) < min_conf:
            continue
        t = (text or "").strip()
        if not t:
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        out.append(
            {
                "text": t,
                "bbox": [float(min(xs)), float(min(ys)), float(max(xs)), float(max(ys))],
                "conf": float(conf),
            }
        )
    return out


def _ocr_lines_paddle_path(img_path: str) -> list[dict]:
    try:
        ocr = _get_ocr("paddle")
        result = ocr.predict(img_path)
    except Exception as e:
        _log(f"[perceive] OCR refine PaddleOCR: {e}")
        return []
    min_conf = float(config.get("tap_refine_ocr_min_conf", 0.45))
    out: list[dict] = []
    if not result:
        return out
    r = result[0]
    texts = r.get("rec_texts", []) or []
    scores = r.get("rec_scores", []) or []
    boxes = r.get("rec_boxes", []) or []
    for text, score, box in zip(texts, scores, boxes):
        if float(score) < min_conf:
            continue
        t = (text or "").strip()
        if not t:
            continue
        out.append(
            {
                "text": t,
                "bbox": [float(box[0]), float(box[1]), float(box[2]), float(box[3])],
                "conf": float(score),
            }
        )
    return out


def ocr_lines_from_image(img_path: str) -> list[dict]:
    """单张图 OCR 行列表：text + bbox(截图坐标) + conf。"""
    eng = (config.get("tap_refine_ocr_engine") or "rapid").strip().lower()
    if eng == "paddle":
        return _ocr_lines_paddle_path(img_path)
    return _ocr_lines_rapid_path(img_path)


def ocr_refine_vlm_bbox(
    vlm_bbox: list,
    img_path: str,
    element_desc: str | None = None,
) -> list[float] | None:
    """
    在 VLM 框附近裁剪后 OCR，用与 VLM 框相交的文字块 bbox 替代原框（取中心更准）。
    返回截图坐标系 [x1,y1,x2,y2]；失败返回 None。
    """
    if not config.get("tap_refine_with_ocr", False):
        return None
    if not img_path or not os.path.isfile(img_path):
        return None
    try:
        vx1, vy1, vx2, vy2 = [float(v) for v in vlm_bbox[:4]]
    except (TypeError, ValueError, IndexError):
        return None
    if vx2 <= vx1 or vy2 <= vy1:
        return None

    img = cv2.imread(img_path)
    if img is None:
        return None
    ih, iw = img.shape[:2]
    vx1 = max(0.0, min(float(iw - 1), vx1))
    vx2 = max(0.0, min(float(iw), vx2))
    vy1 = max(0.0, min(float(ih - 1), vy1))
    vy2 = max(0.0, min(float(ih), vy2))
    if vx2 <= vx1 + 1 or vy2 <= vy1 + 1:
        return None

    vlm = [vx1, vy1, vx2, vy2]
    pr = float(config.get("tap_refine_ocr_crop_pad_ratio", 0.15))
    bw = vx2 - vx1
    bh = vy2 - vy1
    pad_x = max(8.0, pr * bw)
    pad_y = max(8.0, pr * bh)
    cx1 = int(max(0, vx1 - pad_x))
    cy1 = int(max(0, vy1 - pad_y))
    cx2 = int(min(iw, vx2 + pad_x))
    cy2 = int(min(ih, vy2 + pad_y))
    if cx2 - cx1 < 8 or cy2 - cy1 < 8:
        return None

    crop = img[cy1:cy2, cx1:cx2]
    fd, tmp = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        cv2.imwrite(tmp, crop)
        lines = ocr_lines_from_image(tmp)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

    if not lines:
        return None

    vlm_area = max(1.0, _bbox_area(vlm))
    best: tuple[float, list[float]] | None = None  # (score, bbox)

    for line in lines:
        ox1, oy1, ox2, oy2 = line["bbox"]
        gb = [ox1 + cx1, oy1 + cy1, ox2 + cx1, oy2 + cy1]
        ia = _bbox_intersection_area(vlm, gb)
        if ia <= 0:
            # 中心落在 VLM 框内也算（整行字略偏出框时）
            mcx = (gb[0] + gb[2]) / 2.0
            mcy = (gb[1] + gb[3]) / 2.0
            if not (vx1 <= mcx <= vx2 and vy1 <= mcy <= vy2):
                continue
            ia = 1.0

        m = _ocr_text_match_score(element_desc, line["text"])
        score = m * 120.0 + (ia / vlm_area) * 60.0 + line["conf"] * 15.0
        if best is None or score > best[0]:
            best = (score, gb)

    if best is None:
        return None
    bb = best[1]
    _log(
        f"[perceive] OCR 纠偏：VLM 框 {vlm_bbox[:4]} → 文字框 {bb} "
        f"score={best[0]:.1f} desc={element_desc!r}"
    )
    return bb


def phash(img_path: str, hash_size=16) -> np.ndarray:
    img = cv2.imread(img_path, cv2.IMREAD_GRAYSCALE)
    img = cv2.resize(img, (hash_size + 1, hash_size))
    diff = img[:, 1:] > img[:, :-1]
    return diff.flatten()


def phash_hex_string(img_path: str) -> str:
    """pHash 布尔向量转为 hex，便于 manifest 记录。"""
    h = phash(img_path)
    packed = np.packbits(np.asarray(h, dtype=np.uint8))
    return packed.tobytes().hex()


def hamming_distance(hash_a: np.ndarray, hash_b: np.ndarray) -> int:
    return int(np.sum(hash_a != hash_b))


def compare_pages(img_a: str, img_b: str) -> float:
    return hamming_distance(phash(img_a), phash(img_b))


def is_same_page(img_a: str, img_b: str, threshold=None) -> bool:
    if threshold is None:
        threshold = config.get("page_similarity_threshold", 10)
    return compare_pages(img_a, img_b) <= threshold
