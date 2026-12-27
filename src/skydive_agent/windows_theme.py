"""Shared monochrome design tokens and accessible Tk controls for MiniSkydive Windows."""
from __future__ import annotations

BG = "#FFFFFF"
SURFACE = "#EFEFEF"
SURFACE_ACTIVE = "#E2E2E2"
DISABLED_BG = "#E8E8E8"
INK = "#111111"
INK_HOVER = "#303030"
MUTED = "#525252"
SUBTLE = "#595959"
RULE = "#E5E5E5"
BORDER_INPUT = "#D4D4D4"
GREEN = "#16A34A"
GREEN_TEXT = "#15803D"
ERROR = "#B91C1C"
WARN = "#92400E"

UI_FONT = "Segoe UI"
MONO_FONT = "Consolas"


def ui_scale(root, width_ref: float, height_ref: float, max_scale: float = 1.45) -> float:
    """Scale UI metrics consistently across 100%-200% Windows DPI without clipping small screens."""
    try:
        dpi_scale = float(root.winfo_fpixels("1i")) / 96.0
        sw = max(640, int(root.winfo_screenwidth()))
        sh = max(480, int(root.winfo_screenheight()))
    except Exception:
        return 1.0
    return max(0.75, min(max_scale, dpi_scale, (sw - 36) / width_ref, (sh - 86) / height_ref))


def set_button_enabled(button, enabled: bool, *, primary: bool = False) -> None:
    """Keep disabled buttons readable with distinct muted fill instead of faded primary tint."""
    if not hasattr(button, "configure"):
        return
    if enabled:
        normal_bg = getattr(button, "_normal_bg", INK if primary else SURFACE)
        button.configure(
            state="normal",
            bg=normal_bg,
            fg=BG if primary else INK,
            activebackground=INK_HOVER if primary else SURFACE_ACTIVE,
            activeforeground=BG if primary else INK,
            disabledforeground=SUBTLE,
        )
    else:
        button.configure(
            state="disabled",
            bg=DISABLED_BG,
            fg=SUBTLE,
            disabledforeground=SUBTLE,
        )


def make_button(tk, parent, text: str, command, px, *, primary: bool = False, width: int | None = None, **kw):
    """Create a flat button with an explicit keyboard focus outline and readable disabled contrast."""
    opts = {
        "text": text,
        "command": command,
        "relief": "flat",
        "bd": 0,
        "bg": INK if primary else SURFACE,
        "fg": BG if primary else INK,
        "activebackground": INK_HOVER if primary else SURFACE_ACTIVE,
        "activeforeground": BG if primary else INK,
        "disabledforeground": SUBTLE,
        "highlightthickness": 1,
        "highlightbackground": kw.pop("highlightbackground", parent["bg"] if hasattr(parent, "__getitem__") else BG),
        "highlightcolor": INK,
        "takefocus": 1,
        "cursor": "hand2",
        "font": (UI_FONT, -px(13), "bold" if primary else "normal"),
        "padx": px(16),
        "pady": px(8),
    }
    if width is not None:
        opts["width"] = width
    opts.update(kw)
    return tk.Button(parent, **opts)


def make_entry(tk, parent, px, *, mono: bool = False, secret: bool = False, width: int = 12, **kw):
    """Create a crisp hairline-bordered input with a high-contrast focus outline."""
    family = MONO_FONT if mono else UI_FONT
    opts = {
        "width": width,
        "font": (family, -px(13 if mono else 14)),
        "bg": SURFACE,
        "fg": INK,
        "insertbackground": INK,
        "selectbackground": INK,
        "selectforeground": BG,
        "disabledbackground": DISABLED_BG,
        "disabledforeground": SUBTLE,
        "show": "•" if secret else "",
        "relief": "flat",
        "bd": 0,
        "highlightthickness": 1,
        "highlightbackground": BORDER_INPUT,
        "highlightcolor": INK,
    }
    opts.update(kw)
    return tk.Entry(parent, **opts)


def divider(tk, parent, **pack_kw):
    """1px hairline divider instead of nested bordered cards."""
    line = tk.Frame(parent, bg=RULE, height=1, bd=0)
    defaults = {"fill": "x"}
    defaults.update(pack_kw)
    line.pack(**defaults)
    return line


def center_window(win, width: int, height: int, parent=None) -> None:
    """Center a dialog cleanly on its parent or primary screen without exceeding bounds."""
    win.update_idletasks()
    sw = max(width, int(win.winfo_screenwidth()))
    sh = max(height, int(win.winfo_screenheight()))
    if parent is not None and hasattr(parent, "winfo_viewable") and parent.winfo_viewable():
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    else:
        x = (sw - width) // 2
        y = (sh - height) // 2
    x = max(12, min(x, sw - width - 12))
    y = max(12, min(y, sh - height - 48))
    win.geometry(f"{width}x{height}+{x}+{y}")
