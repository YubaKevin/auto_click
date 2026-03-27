import numpy as np
from dataclasses import dataclass, field
from . import perceive


@dataclass
class PageState:
    page_id: int
    screenshot_path: str
    phash: np.ndarray
    elements: list[dict] = field(default_factory=list)
    clicked: set[int] = field(default_factory=set)  # set of element ids
    page_summary: str | None = None
    stable_template_signature: str | None = None
    logical_page_type: str | None = None
    # qwen_vl_dfs：模型建议的离开本屏手势（见 perceive.exit_navigation_hint）
    exit_navigation_hint: str | None = None

    def next_unclicked(self) -> dict | None:
        for el in self.elements:
            if el["id"] not in self.clicked:
                return el
        return None


class StateManager:
    def __init__(self):
        self.pages: dict[int, PageState] = {}
        self._next_id = 1

    def add_page(
        self,
        screenshot_path: str,
        elements: list[dict],
        *,
        page_summary: str | None = None,
        stable_template_signature: str | None = None,
        logical_page_type: str | None = None,
        exit_navigation_hint: str | None = None,
    ) -> PageState:
        pid = self._next_id
        self._next_id += 1
        for e in elements:
            e.setdefault("source_screenshot_path", screenshot_path)
        ph = perceive.phash(screenshot_path)
        page = PageState(
            pid,
            screenshot_path,
            ph,
            elements,
            page_summary=page_summary,
            stable_template_signature=stable_template_signature,
            logical_page_type=logical_page_type,
            exit_navigation_hint=exit_navigation_hint,
        )
        self.pages[pid] = page
        return page

    def find_page(self, screenshot_path: str, threshold=10) -> PageState | None:
        ph = perceive.phash(screenshot_path)
        best, best_dist = None, float("inf")
        for page in self.pages.values():
            dist = perceive.hamming_distance(ph, page.phash)
            if dist < best_dist:
                best, best_dist = page, dist
        if best and best_dist <= threshold:
            return best
        return None
