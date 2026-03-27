"""
macOS 图形界面：配置参数并运行 DFS 爬取，日志输出在窗口内。
"""
import queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk


def _pump_log(root: tk.Tk, text: tk.Text, q: queue.Queue, pending: list[str]) -> None:
    try:
        while True:
            pending.append(q.get_nowait())
    except queue.Empty:
        pass
    if pending:
        chunk = "".join(pending)
        pending.clear()
        text.insert(tk.END, chunk)
        text.see(tk.END)
    root.after(120, lambda: _pump_log(root, text, q, pending))


class _QueueWriter:
    def __init__(self, q: queue.Queue):
        self._q = q

    def write(self, s: str) -> int:
        if s:
            self._q.put(s)
        return len(s)

    def flush(self) -> None:
        pass


def _run_crawl_thread(log_q: queue.Queue, cfg: dict, on_done) -> None:
    w = _QueueWriter(log_q)
    old_out, old_err = sys.stdout, sys.stderr
    try:
        sys.stdout = sys.stderr = w
        from crawler import config

        config.update(cfg)
        config.ensure_dirs()
        from crawler.crawler import Crawler

        Crawler().crawl()
    except Exception:
        import traceback

        traceback.print_exc()
    finally:
        sys.stdout, sys.stderr = old_out, old_err
        on_done()


def main() -> None:
    root = tk.Tk()
    root.title("DFS Crawler")
    root.minsize(520, 480)

    frm = ttk.Frame(root, padding=10)
    frm.grid(row=0, column=0, sticky="nsew")
    root.rowconfigure(0, weight=1)
    root.columnconfigure(0, weight=1)
    frm.columnconfigure(1, weight=1)

    r = 0
    ttk.Label(frm, text="设备 serial（可选）").grid(row=r, column=0, sticky="w", pady=2)
    serial_var = tk.StringVar()
    ttk.Entry(frm, textvariable=serial_var).grid(row=r, column=1, sticky="ew", pady=2)
    r += 1

    ttk.Label(frm, text="检测模式").grid(row=r, column=0, sticky="w", pady=2)
    mode_var = tk.StringVar(value="ocr")
    ttk.Combobox(frm, textvariable=mode_var, values=("ocr", "vlm"), state="readonly", width=18).grid(
        row=r, column=1, sticky="w", pady=2
    )
    r += 1

    ttk.Label(frm, text="每页最大滑动次数").grid(row=r, column=0, sticky="w", pady=2)
    scroll_var = tk.StringVar(value="3")
    ttk.Spinbox(frm, from_=0, to=20, textvariable=scroll_var, width=8).grid(
        row=r, column=1, sticky="w", pady=2
    )
    r += 1

    ttk.Label(frm, text="截图输出目录").grid(row=r, column=0, sticky="w", pady=2)
    out_row = ttk.Frame(frm)
    out_row.grid(row=r, column=1, sticky="ew", pady=2)
    out_row.columnconfigure(0, weight=1)
    output_var = tk.StringVar(value="./screenshots")
    ttk.Entry(out_row, textvariable=output_var).grid(row=0, column=0, sticky="ew")

    def browse_out() -> None:
        p = filedialog.askdirectory(title="选择截图目录")
        if p:
            output_var.set(p)

    ttk.Button(out_row, text="浏览…", command=browse_out).grid(row=0, column=1, padx=(6, 0))
    r += 1

    ttk.Label(frm, text="VLM 地址").grid(row=r, column=0, sticky="w", pady=2)
    vlm_url_var = tk.StringVar(value="http://localhost:11434")
    ttk.Entry(frm, textvariable=vlm_url_var).grid(row=r, column=1, sticky="ew", pady=2)
    r += 1

    ttk.Label(frm, text="VLM 模型名").grid(row=r, column=0, sticky="w", pady=2)
    vlm_model_var = tk.StringVar(value="qwen2.5vl:7b")
    ttk.Entry(frm, textvariable=vlm_model_var).grid(row=r, column=1, sticky="ew", pady=2)
    r += 1

    log_q: queue.Queue = queue.Queue()
    pending: list[str] = []

    log_frame = ttk.LabelFrame(frm, text="运行日志", padding=4)
    log_frame.grid(row=r, column=0, columnspan=2, sticky="nsew", pady=(8, 4))
    frm.rowconfigure(r, weight=1)
    log_frame.rowconfigure(0, weight=1)
    log_frame.columnconfigure(0, weight=1)
    r += 1

    text = tk.Text(log_frame, height=14, wrap="word", font=("Menlo", 11))
    text.grid(row=0, column=0, sticky="nsew")
    sb = ttk.Scrollbar(log_frame, command=text.yview)
    sb.grid(row=0, column=1, sticky="ns")
    text.configure(yscrollcommand=sb.set)

    _pump_log(root, text, log_q, pending)

    running = {"v": False}
    start_btn: ttk.Button | None = None

    def set_running(on: bool) -> None:
        running["v"] = on
        if start_btn:
            start_btn.configure(state=("disabled" if on else "normal"))

    def on_thread_done() -> None:
        root.after(0, lambda: set_running(False))

    def start() -> None:
        if running["v"]:
            return
        try:
            max_scroll = int(scroll_var.get().strip())
        except ValueError:
            messagebox.showerror("参数错误", "每页最大滑动次数必须是整数。")
            return
        mode = mode_var.get().strip()
        if mode not in ("ocr", "vlm"):
            messagebox.showerror("参数错误", "模式请选择 ocr 或 vlm。")
            return
        serial = serial_var.get().strip() or None
        cfg = {
            "detect_mode": mode,
            "device_serial": serial,
            "max_scroll_per_page": max_scroll,
            "screenshot_dir": output_var.get().strip() or "./screenshots",
            "vlm_endpoint": vlm_url_var.get().strip(),
            "vlm_model": vlm_model_var.get().strip(),
        }
        text.insert(tk.END, "\n—— 开始运行 ——\n")
        text.see(tk.END)
        set_running(True)
        threading.Thread(
            target=_run_crawl_thread,
            args=(log_q, cfg, on_thread_done),
            daemon=True,
        ).start()

    btn_row = ttk.Frame(frm)
    btn_row.grid(row=r, column=0, columnspan=2, pady=(6, 0))
    start_btn = ttk.Button(btn_row, text="开始爬取", command=start)
    start_btn.pack(side=tk.LEFT)
    ttk.Button(btn_row, text="退出", command=root.destroy).pack(side=tk.LEFT, padx=(8, 0))

    root.mainloop()


if __name__ == "__main__":
    main()
