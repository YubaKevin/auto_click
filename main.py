import argparse
from crawler import config


def run_crawl():
    """在已写入 config 后执行爬取（延迟 import 以加快 CLI/GUI 冷启动）。"""
    config.ensure_dirs()
    from crawler.crawler import Crawler

    Crawler().crawl()


def main():
    parser = argparse.ArgumentParser(description="App Page DFS Crawler")
    parser.add_argument("--serial", help="adb device serial")
    parser.add_argument("--mode", choices=["ocr", "vlm"], default="ocr", help="element detection mode")
    parser.add_argument("--max-scroll", type=int, default=3)
    parser.add_argument("--output", default="./screenshots")
    parser.add_argument("--vlm-endpoint", default="http://localhost:11434")
    parser.add_argument("--vlm-model", default="qwen2.5vl:7b")
    args = parser.parse_args()

    config.update({
        "detect_mode": args.mode,
        "device_serial": args.serial,
        "max_scroll_per_page": args.max_scroll,
        "screenshot_dir": args.output,
        "vlm_endpoint": args.vlm_endpoint,
        "vlm_model": args.vlm_model,
    })
    run_crawl()


if __name__ == "__main__":
    main()
