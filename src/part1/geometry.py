"""Small exact 2D helpers. All rectangles are axis-aligned, located by
bottom-left corner: (x, y, w, h)."""
from __future__ import annotations

Rect = tuple[float, float, float, float]


def rect_valid(r: Rect) -> bool:
    _, _, w, h = r
    return w > 0 and h > 0


def intersection_area(a: Rect, b: Rect) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = min(ax + aw, bx + bw) - max(ax, bx)
    iy = min(ay + ah, by + bh) - max(ay, by)
    if ix <= 0 or iy <= 0:  # touching edges is NOT an overlap
        return 0.0
    return ix * iy


def rects_overlap(a: Rect, b: Rect) -> bool:
    return intersection_area(a, b) > 0


def clip_to_panel(r: Rect, width: float, height: float) -> Rect | None:
    """Part of an out-of-bounds opening that actually lies in the panel.
    Returns None if nothing remains."""
    x, y, w, h = r
    x0, y0 = max(x, 0.0), max(y, 0.0)
    x1, y1 = min(x + w, width), min(y + h, height)
    if x1 <= x0 or y1 <= y0:
        return None
    return (x0, y0, x1 - x0, y1 - y0)


def union_area(rects: list[Rect]) -> float:
    """Exact area of the union of axis-aligned rectangles via coordinate
    compression. O(n^2 log n) — fine for a handful of openings per panel."""
    rects = [r for r in rects if rect_valid(r)]
    if not rects:
        return 0.0
    xs = sorted({v for x, _, w, _ in rects for v in (x, x + w)})
    ys = sorted({v for _, y, _, h in rects for v in (y, y + h)})
    total = 0.0
    for i in range(len(xs) - 1):
        for j in range(len(ys) - 1):
            cx = (xs[i] + xs[i + 1]) / 2
            cy = (ys[j] + ys[j + 1]) / 2
            if any(x <= cx <= x + w and y <= cy <= y + h
                   for x, y, w, h in rects):
                total += (xs[i + 1] - xs[i]) * (ys[j + 1] - ys[j])
    return total


def point_in_rect(px: float, py: float, r: Rect) -> bool:
    """Boundary counts as inside: an embed cast on an opening's edge is a
    physical clash (decision documented in DECISIONS.md)."""
    x, y, w, h = r
    return x <= px <= x + w and y <= py <= y + h


def edge_clearances(opening: Rect, width: float, height: float) -> dict:
    x, y, w, h = opening
    return {
        "left": x,
        "right": width - (x + w),
        "bottom": y,
        "top": height - (y + h),
    }
