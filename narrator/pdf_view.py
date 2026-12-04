"""A focused, single-page PDF viewer with narration highlights."""

from __future__ import annotations

import re
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from PIL import Image, ImageDraw, ImageTk

try:
    import pymupdf as fitz
except ImportError:  # pragma: no cover - older PyMuPDF
    import fitz  # type: ignore

from .models import Highlight

MARGIN = 24
HIGHLIGHT_FILL = (255, 214, 64, 92)
HIGHLIGHT_OUTLINE = (224, 141, 0, 255)
PAGE_FILL = (255, 214, 64, 28)


class PdfDocumentError(RuntimeError):
    pass


class PdfViewer(ttk.Frame):
    def __init__(
        self,
        master,
        *,
        on_page_changed=None,
        on_highlight_message=None,
        on_view_changed=None,
    ):
        super().__init__(master)
        self._on_page_changed = on_page_changed
        self._on_highlight_message = on_highlight_message
        self._on_view_changed = on_view_changed

        self.canvas = tk.Canvas(
            self,
            background="#20242a",
            highlightthickness=0,
            borderwidth=0,
            xscrollincrement=16,
            yscrollincrement=16,
        )
        self.v_scroll = ttk.Scrollbar(
            self, orient="vertical", command=self.canvas.yview
        )
        self.h_scroll = ttk.Scrollbar(
            self, orient="horizontal", command=self.canvas.xview
        )
        self.canvas.configure(
            yscrollcommand=self.v_scroll.set, xscrollcommand=self.h_scroll.set
        )
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.v_scroll.grid(row=0, column=1, sticky="ns")
        self.h_scroll.grid(row=1, column=0, sticky="ew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)

        self._doc = None
        self._path: Path | None = None
        self._page_index = 0
        self._target: Highlight | None = None
        self._fit_width = True
        self._zoom = 1.0
        self._last_zoom = 1.0
        self._photo = None
        self._image_id = None
        self._border_ids: list[int] = []
        self._render_job = None
        self._reset_scroll_pending = False
        self._scroll_target_pending = False
        self._last_target_message: str | None = None
        self._last_message_emitted: str | None = None

        self.canvas.bind("<Configure>", self._on_canvas_configure)
        self.canvas.bind("<Button-4>", lambda event: self._wheel(event, -1))
        self.canvas.bind("<Button-5>", lambda event: self._wheel(event, 1))
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.canvas.bind("<Control-Button-4>", lambda event: self._zoom_wheel(event, 1))
        self.canvas.bind("<Control-Button-5>", lambda event: self._zoom_wheel(event, -1))
        self.canvas.bind("<Control-MouseWheel>", self._zoom_wheel)

    # ------------------------------------------------------------------ files
    @property
    def page_count(self) -> int:
        return self._doc.page_count if self._doc is not None else 0

    @property
    def page_index(self) -> int:
        return self._page_index

    @property
    def page_number(self) -> int:
        return self._page_index + 1 if self._doc is not None else 0

    @property
    def path(self) -> Path | None:
        return self._path

    def open_pdf(self, path: str | Path) -> None:
        path = Path(path)
        try:
            doc = fitz.open(str(path))
        except Exception as exc:
            raise PdfDocumentError(f"Could not open PDF:\n{exc}") from exc
        if doc.needs_pass:
            doc.close()
            raise PdfDocumentError(
                "This PDF is password protected. Please unlock it first."
            )
        if doc.page_count == 0:
            doc.close()
            raise PdfDocumentError("This PDF has no pages.")

        self._close_document()
        self._doc = doc
        self._path = path
        self._page_index = 0
        self._target = None
        self._fit_width = True
        self._reset_scroll_pending = True
        self._last_target_message = None
        self._last_message_emitted = None
        self._schedule_render(delay=20)
        if self._on_page_changed:
            self._on_page_changed(0)

    def close_document(self) -> None:
        self._close_document()
        self._clear_canvas()

    def _close_document(self) -> None:
        if self._render_job is not None:
            try:
                self.after_cancel(self._render_job)
            except Exception:
                pass
            self._render_job = None
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None
        self._photo = None
        self._path = None

    def _clear_canvas(self) -> None:
        self.canvas.delete("all")
        self._image_id = None
        self._border_ids = []
        self.canvas.configure(scrollregion=(0, 0, 1, 1))

    # -------------------------------------------------------------- navigation
    def show_page(self, page_index: int, *, target: Highlight | None = None) -> None:
        if self._doc is None:
            self._target = target
            return
        page_index = max(0, min(page_index, self._doc.page_count - 1))
        changed = page_index != self._page_index
        self._page_index = page_index
        self._target = target
        self._last_target_message = None
        self._reset_scroll_pending = changed
        self._scroll_target_pending = target is not None
        self._schedule_render(delay=0)
        if changed and self._on_page_changed:
            self._on_page_changed(page_index)

    def set_target(self, target: Highlight | None, *, scroll: bool = True) -> None:
        self._target = target
        self._scroll_target_pending = scroll and target is not None
        self._last_target_message = None
        self._schedule_render(delay=0)

    def next_page(self) -> None:
        if self._doc is not None:
            self.show_page(self._page_index + 1)

    def previous_page(self) -> None:
        if self._doc is not None:
            self.show_page(self._page_index - 1)

    def fit_width(self) -> None:
        self._fit_width = True
        self._reset_scroll_pending = True
        self._notify_view_changed("Fit width")
        self._schedule_render(delay=0)

    def zoom_in(self) -> None:
        self._change_zoom(1.2)

    def zoom_out(self) -> None:
        self._change_zoom(1 / 1.2)

    def _change_zoom(self, factor: float) -> None:
        if self._doc is None:
            return
        base = self._last_zoom if self._last_zoom else 1.0
        self._fit_width = False
        self._zoom = max(0.25, min(6.0, base * factor))
        self._notify_view_changed(f"{int(round(self._zoom * 100))}%")
        self._schedule_render(delay=0)

    def _zoom_wheel(self, event, direction: int | None = None):
        if not getattr(event, "state", 0) & 0x0004:
            return None
        if direction is None:
            direction = 1 if getattr(event, "delta", 0) > 0 else -1
        if direction > 0:
            self.zoom_in()
        else:
            self.zoom_out()
        return "break"

    def _wheel(self, event, direction: int | None = None) -> str:
        if direction is None:
            delta = getattr(event, "delta", 0)
            direction = -1 if delta > 0 else 1
        if getattr(event, "state", 0) & 0x0001:  # shift
            self.canvas.xview_scroll(direction * 3, "units")
        else:
            self.canvas.yview_scroll(direction * 3, "units")
        return "break"

    # ----------------------------------------------------------------- render
    def _on_canvas_configure(self, event) -> None:
        if event.widget is not self.canvas:
            return
        if self._fit_width and self._doc is not None:
            self._schedule_render(delay=140)

    def _schedule_render(self, *, delay: int) -> None:
        if self._render_job is not None:
            try:
                self.after_cancel(self._render_job)
            except Exception:
                pass
        self._render_job = self.after(delay, self._render_now)

    def _render_now(self) -> None:
        self._render_job = None
        if self._doc is None:
            return
        try:
            page = self._doc.load_page(self._page_index)
            page_rect = page.rect
            page_width = max(1.0, page_rect.width)
            page_height = max(1.0, page_rect.height)
            view_width = max(1, self.canvas.winfo_width())
            view_height = max(1, self.canvas.winfo_height())
            if view_width <= 2:
                self._schedule_render(delay=80)
                return

            if self._fit_width:
                zoom = max(0.12, (view_width - 2 * MARGIN) / page_width)
            else:
                zoom = self._zoom
            max_dimension = max(page_width * zoom, page_height * zoom)
            if max_dimension > 5600:
                zoom *= 5600 / max_dimension
            self._last_zoom = zoom

            matrix = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=matrix, alpha=False, colorspace=fitz.csRGB)
            image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)

            target_rects, target_message = self._target_rects(page, zoom)
            if target_rects:
                overlay = Image.new("RGBA", image.size, (0, 0, 0, 0))
                draw = ImageDraw.Draw(overlay)
                full_page = (
                    self._target is not None and self._target.kind == "page"
                )
                for rect in target_rects:
                    x0, y0, x1, y1 = (
                        max(0, int(rect[0])),
                        max(0, int(rect[1])),
                        min(image.width - 1, int(rect[2])),
                        min(image.height - 1, int(rect[3])),
                    )
                    if x1 <= x0 or y1 <= y0:
                        continue
                    draw.rectangle(
                        (x0, y0, x1, y1),
                        fill=HIGHLIGHT_FILL if not full_page else PAGE_FILL,
                        outline=HIGHLIGHT_OUTLINE,
                        width=3 if not full_page else 4,
                    )
                image = Image.alpha_composite(image.convert("RGBA"), overlay).convert(
                    "RGB"
                )

            self._photo = ImageTk.PhotoImage(image)
            self.canvas.delete("all")
            image_width, image_height = image.size
            x = max(MARGIN, (view_width - image_width) // 2)
            y = MARGIN
            self._image_id = self.canvas.create_image(
                x, y, anchor="nw", image=self._photo
            )
            border_color = (
                "#d89a1e"
                if target_message and target_message.startswith("No match")
                else "#11151a"
            )
            self._border_ids = [
                self.canvas.create_rectangle(
                    x,
                    y,
                    x + image_width,
                    y + image_height,
                    outline=border_color,
                    width=2,
                )
            ]
            scroll_width = max(view_width, image_width + 2 * MARGIN)
            scroll_height = max(view_height, image_height + 2 * MARGIN)
            self.canvas.configure(scrollregion=(0, 0, scroll_width, scroll_height))

            self._emit_target_message(target_message)

            if self._scroll_target_pending and target_rects:
                self._scroll_target_pending = False
                self._reset_scroll_pending = False
                target_bounds = (
                    min(rect[0] for rect in target_rects) + x,
                    min(rect[1] for rect in target_rects) + y,
                    max(rect[2] for rect in target_rects) + x,
                    max(rect[3] for rect in target_rects) + y,
                )
                self.after_idle(
                    lambda: self._scroll_to_bounds(
                        target_bounds, image_width + 2 * MARGIN, image_height + 2 * MARGIN
                    )
                )
            elif self._reset_scroll_pending:
                self._reset_scroll_pending = False
                self.canvas.xview_moveto(0)
                self.canvas.yview_moveto(0)
        except Exception as exc:  # pragma: no cover - rendering edge cases
            self._clear_canvas()
            self._emit_target_message(f"Could not render this page: {exc}")

    def _target_rects(self, page, zoom: float):
        target = self._target
        if target is None:
            return [], None
        try:
            if target.kind == "page":
                return [
                    (
                        0,
                        0,
                        page.rect.width * zoom,
                        page.rect.height * zoom,
                    )
                ], None
            if target.kind == "text" and target.text:
                rects = page.search_for(target.text)
                if not rects:
                    normalized = re.sub(r"\s+", " ", target.text).strip()
                    if normalized != target.text:
                        rects = page.search_for(normalized)
                if not rects:
                    return [], f'No match for "{_shorten(target.text)}" on this page'
                mapped = []
                for rect in rects:
                    display_rect = rect * page.rotation_matrix
                    mapped.append(
                        (
                            display_rect.x0 * zoom,
                            display_rect.y0 * zoom,
                            display_rect.x1 * zoom,
                            display_rect.y1 * zoom,
                        )
                    )
                return _merge_overlapping(mapped), None

            if target.kind == "rect" and target.rect:
                x0, y0, x1, y1 = target.rect
                if target.normalized:
                    # Fractions are relative to the page as displayed, so no
                    # rotation transform is needed.
                    x0 *= page.rect.width
                    x1 *= page.rect.width
                    y0 *= page.rect.height
                    y1 *= page.rect.height
                    display_rect = fitz.Rect(x0, y0, x1, y1)
                else:
                    # PDF-point boxes follow the page's own coordinate system
                    # and must be mapped through its /Rotate transform.
                    display_rect = fitz.Rect(x0, y0, x1, y1) * page.rotation_matrix
                clip = fitz.Rect(0, 0, page.rect.width, page.rect.height)
                display_rect &= clip
                if display_rect.is_empty:
                    return [], "The highlight rectangle is outside this page"
                return [
                    (
                        display_rect.x0 * zoom,
                        display_rect.y0 * zoom,
                        display_rect.x1 * zoom,
                        display_rect.y1 * zoom,
                    )
                ], None
        except Exception as exc:
            return [], f"Could not resolve highlight: {exc}"
        return [], None

    def _emit_target_message(self, message: str | None) -> None:
        self._last_target_message = message
        if message == self._last_message_emitted:
            return
        self._last_message_emitted = message
        if self._on_highlight_message:
            self._on_highlight_message(message)

    def _scroll_to_bounds(self, bounds, scroll_width: float, scroll_height: float) -> None:
        x0, y0, x1, y1 = bounds
        view_width = max(1, self.canvas.winfo_width())
        view_height = max(1, self.canvas.winfo_height())
        center_x = (x0 + x1) / 2
        center_y = (y0 + y1) / 2
        if scroll_width > view_width:
            fraction = (center_x - view_width / 2) / max(1, scroll_width)
            self.canvas.xview_moveto(max(0.0, min(1.0, fraction)))
        else:
            self.canvas.xview_moveto(0.0)
        if scroll_height > view_height:
            fraction = (center_y - view_height / 2) / max(1, scroll_height)
            self.canvas.yview_moveto(max(0.0, min(1.0, fraction)))
        else:
            self.canvas.yview_moveto(0.0)

    def _notify_view_changed(self, label: str) -> None:
        if self._on_view_changed:
            self._on_view_changed(label)


def _merge_overlapping(rects: list[tuple[float, float, float, float]]):
    """Merge horizontally adjacent search hits on the same line."""

    if len(rects) <= 1:
        return rects
    ordered = sorted(rects, key=lambda item: (round(item[1], 1), item[0]))
    merged: list[list[float]] = []
    for rect in ordered:
        if not merged:
            merged.append(list(rect))
            continue
        previous = merged[-1]
        same_line = abs(previous[1] - rect[1]) < 4 and abs(previous[3] - rect[3]) < 4
        if same_line and rect[0] <= previous[2] + 8:
            previous[2] = max(previous[2], rect[2])
            previous[1] = min(previous[1], rect[1])
            previous[3] = max(previous[3], rect[3])
        else:
            merged.append(list(rect))
    return [tuple(rect) for rect in merged]


def _shorten(text: str, length: int = 60) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= length:
        return compact
    return compact[: length - 1].rstrip() + "…"
