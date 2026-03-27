#!/usr/bin/env python3
"""
最小通义千问 VL 调用（与 perceive 中 DashScope 接口一致），用于验证 API Key 与网络。
用法：
  export DASHSCOPE_API_KEY=sk-xxx
  python tools/test_qwen_call.py
  python tools/test_qwen_call.py --model qwen3.5-plus
  python tools/test_qwen_call.py --model qwen3-max
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# 32×32 白图（DashScope 对 VL 输入有最短边下限，1×1 会报 InvalidParameter）
_MIN_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAACAAAAAgCAYAAABzenr0AAAAKUlEQVR42u3OIQEAAAACIP+f1hkWWEB6FgEBAQEBAQEBAQEBAQEBgXdgl/rw4tnPBf0AAAAASUVORK5CYII="
)


def main() -> int:
    p = argparse.ArgumentParser(description="测试通义千问 VL（DashScope）")
    p.add_argument("--model", default="qwen3.5-plus", help="模型名，与 GUI / 百炼控制台一致")
    p.add_argument("--api-key", default="", help="默认读环境变量 DASHSCOPE_API_KEY 或 crawler.config")
    args = p.parse_args()

    api_key = (args.api_key or "").strip()
    if not api_key:
        api_key = (os.environ.get("DASHSCOPE_API_KEY") or "").strip()
    if not api_key:
        try:
            from crawler import config

            api_key = (config.get("qwen_api_key") or "").strip()
        except Exception:
            pass

    if not api_key:
        print(
            "未找到 API Key。请设置环境变量 DASHSCOPE_API_KEY，或使用：\n"
            "  python tools/test_qwen_call.py --api-key sk-xxx",
            file=sys.stderr,
        )
        return 1

    prompt = '请只回复 JSON：{"ok":true,"msg":"pong"}，不要其它文字。'

    import requests

    url = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
    body = {
        "model": args.model,
        "input": {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"image": f"data:image/png;base64,{_MIN_PNG_B64}"},
                        {"text": prompt},
                    ],
                }
            ]
        },
    }

    print("请求:", url)
    print("模型:", args.model)
    try:
        r = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=120,
        )
        data = r.json()
    except Exception as e:
        print("请求异常:", e, file=sys.stderr)
        return 2

    print("HTTP", r.status_code)
    print("响应:", json.dumps(data, ensure_ascii=False, indent=2)[:4000])

    if "code" in data and str(data.get("code")) != "200":
        print("千问返回非成功 code，请检查 Key、余额与模型名。", file=sys.stderr)
        return 3

    print("\n千问调用成功（与打包 App 使用同一类接口）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
