"""Local synthetic pixel/visual readability benchmark (Group 04).

Evaluates real JPEG resize/encode fidelity using the desktop pipeline on synthetic
patterns in RAM (no screenshots, no disk writes, no AI network calls). Measures pixel
detail survival rather than claiming AI OCR accuracy.
"""
from __future__ import annotations

from statistics import median
import io
import time
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .actions.windows_executor import _capture_size
from .windows_desktop import encode as desktop_encode


def _load_font(px_size: int):
    for face in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(face, max(6, px_size))
        except OSError:
            continue
    return ImageFont.load_default()


def _render_pattern_tile(tile_size: tuple[int, int]) -> tuple[Image.Image, dict[str, Any]]:
    """Build a bounded synthetic visual board covering all 9 Group 04 inspection categories."""
    w, h = tile_size
    im = Image.new("RGB", (w, h), "#FFFFFF")
    draw = ImageDraw.Draw(im)
    meta: dict[str, Any] = {"pixel_bands": [], "text_sizes": [], "buttons": [], "similar": [], "occluded": None}

    # 1. Pixel detail 1..16 px bands (top-left)
    x0 = 16
    for px in (1, 2, 3, 4, 6, 8, 12, 16):
        band_y = 18 if px <= 8 else 48
        if px == 12:
            x0 = 16
        band_h = 21
        for step in range(4):
            bx = x0 + step * px * 2
            if bx + px < w // 2 - 20:
                draw.rectangle((bx, band_y, bx + px - 1, band_y + band_h), fill="#111111")
        meta["pixel_bands"].append({"px": px, "box": (x0, band_y, min(w // 2 - 20, x0 + px * 8), band_y + band_h)})
        x0 += max(18, px * 9)

    # 2 & 9. Text 8..24 px + Vietnamese diacritics (top-right / left-mid)
    y_txt = 76
    for sz in (8, 10, 12, 14, 16, 20, 24):
        if y_txt + sz + 8 > h - 65:
            break
        font = _load_font(sz)
        sample = "Mở tệp · Lưu ảnh · Đóng" if sz >= 12 else "Á Ắ Ổ Ư Đ"
        draw.text((24, y_txt), sample, fill="#111111", font=font)
        meta["text_sizes"].append({"size": sz, "box": (24, y_txt, min(w - 24, 24 + len(sample) * sz), y_txt + sz + 4)})
        y_txt += sz + 10

    # 3. Small clickable buttons & 4. Icon-only targets
    btn_y = max(y_txt + 12, h - 150)
    for idx, (bw, bh) in enumerate(((16, 16), (24, 24), (44, 22), (68, 28))):
        bx = 24 + idx * 84
        draw.rounded_rectangle((bx, btn_y, bx + bw, btn_y + bh), radius=3, fill="#111111")
        meta["buttons"].append({"size": (bw, bh), "box": (bx, btn_y, bx + bw, btn_y + bh)})

    # Icon-only gear/search shapes
    ix, iy = 352, 32
    draw.ellipse((ix, iy, ix + 28, iy + 28), outline="#111111", width=3)
    draw.line((ix + 23, iy + 23, ix + 34, iy + 34), fill="#111111", width=3)

    # 5. White/Black high-contrast blocks
    cx = 470
    draw.rectangle((cx, 32, cx + 52, 68), fill="#111111")
    draw.rectangle((cx + 6, 38, cx + 46, 62), outline="#FFFFFF", width=2)
    draw.rectangle((cx + 60, 32, cx + 112, 68), fill="#FFFFFF", outline="#111111", width=2)

    # 6. Two near-identical buttons differing by small detail
    sx = 416
    sy = 96
    draw.rounded_rectangle((sx, sy, sx + 96, sy + 32), radius=5, fill="#1559C7")
    draw.rounded_rectangle((sx + 108, sy, sx + 204, sy + 32), radius=5, fill="#1559C7")
    f14 = _load_font(14)
    draw.text((sx + 14, sy + 7), "Lưu tệp", fill="#FFFFFF", font=f14)
    draw.text((sx + 122, sy + 7), "Lưu tất", fill="#FFFFFF", font=f14)
    meta["similar"] = [(sx, sy, sx + 96, sy + 32), (sx + 108, sy, sx + 204, sy + 32)]

    # 7. Partially occluded target
    ox, oy = sx, 150
    draw.rounded_rectangle((ox, oy, ox + 110, oy + 34), radius=5, fill="#16A34A")
    draw.rectangle((ox + 56, oy - 6, ox + 124, oy + 40), fill="#525252")
    meta["occluded"] = (ox, oy, ox + 110, oy + 34)

    meta["icon"] = (ix, iy, ix+35, iy+35)
    meta["contrast"] = (cx, 32, cx+112, 68)
    return im, meta


def _roundtrip(im: Image.Image, target_screen: tuple[int, int], edge: int, quality: int) -> tuple[Image.Image, int, float]:
    """Scale synthetic tile proportionally as if it were on `target_screen`, encode JPEG, and decode."""
    sw, sh = max(1, target_screen[0]), max(1, target_screen[1])
    out_w, out_h = _capture_size((sw, sh), edge)
    scale = min(out_w / float(sw), out_h / float(sh))
    tile_target = (max(2, round(im.width * scale)), max(2, round(im.height * scale)))

    raw = bytearray(im.tobytes('raw', 'BGRX'))
    times = []
    for _ in range(3):
        start = time.perf_counter()
        jpeg, _ = desktop_encode(raw, im.size, max(tile_target), quality)
        times.append((time.perf_counter() - start) * 1000)
    with Image.open(io.BytesIO(jpeg)) as dec:
        decoded = dec.convert('RGB').resize(im.size, Image.Resampling.BILINEAR)
    return decoded, len(jpeg), round(median(times), 2)


def _score_fidelity(orig: Image.Image, rec: Image.Image, meta: dict[str, Any]) -> dict[str, Any]:
    a = np.asarray(orig.convert("L"), dtype=np.int16)
    b = np.asarray(rec.convert("L"), dtype=np.int16)

    # 1. Smallest surviving pixel band (contrast delta >= 55 on vertical transitions)
    surviving_px = None
    for band in meta["pixel_bands"]:
        x0, y0, x1, y1 = band["box"]
        crop = b[y0:y1, x0:x1]
        if crop.size == 0:
            continue
        col_profile = crop.mean(axis=0)
        # Inspect the 4 alternating dark/light pairs, not just the outer edge.
        stripes = col_profile.reshape(8, band['px']).mean(axis=1)
        contrast = float(np.min(stripes[1::2] - stripes[::2]))
        if contrast >= 55.0 and surviving_px is None:
            surviving_px = band["px"]

    # 2 & 9. Text & Vietnamese diacritic sharpness preservation (std/contrast ratio vs original)
    legible_text_px = None
    for item in meta["text_sizes"]:
        x0, y0, x1, y1 = item["box"]
        oa = a[y0:y1, x0:x1]
        ob = b[y0:y1, x0:x1]
        if oa.size == 0:
            continue
        orig_ink = float((oa < 160).sum())
        if orig_ink > 0:
            dark_keep = float((ob[oa < 140] < 180).mean()) if (oa < 140).any() else 0.0
            if dark_keep >= 0.55 and legible_text_px is None:
                legible_text_px = item["size"]

    # 3. Similar button separability
    b1, b2 = meta["similar"]
    p1 = b[b1[1]:b1[3], b1[0]:b1[2]]
    p2 = b[b2[1]:b2[3], b2[0]:b2[2]]
    mh = min(p1.shape[0], p2.shape[0])
    mw = min(p1.shape[1], p2.shape[1])
    diff_similar = float(np.abs(p1[:mh, :mw] - p2[:mh, :mw]).mean()) if mh > 0 and mw > 0 else 0.0

    def retention(box):
        x, y, x1, y1 = box
        before, after = a[y:y1, x:x1], b[y:y1, x:x1]
        return round(100 * (1 - float(np.abs(before-after).mean())/255), 1)

    # 4. Overall MAE on tile
    mae = float(np.abs(a - b).mean())
    detail_score = max(0.0, min(100.0, 100.0 - mae * 2.2 - (0 if surviving_px and surviving_px <= 2 else 12)))

    return {
        "detail_px": surviving_px,
        "text_threshold_px": legible_text_px,
        "similar_delta": round(diff_similar, 1),
        "regions": {k: retention(meta[k]) for k in ('icon', 'contrast', 'occluded')},
        "small_buttons": min(retention(button['box']) for button in meta['buttons']),
        "mae": round(mae, 2),
        "score": round(detail_score, 1),
    }


def _candidate_specs(screen_size: tuple[int, int], level: str, hw: dict[str, Any]) -> list[tuple[int, int]]:
    longest = max(640, min(3840, max(screen_size)))
    load = hw.get("load_pct")
    on_bat = hw.get("on_battery")
    ram_free = hw.get("ram_free_mb")
    constrained = (
        (isinstance(load, (int, float)) and load >= 75.0)
        or on_bat is True
        or (isinstance(ram_free, int) and ram_free < 1500)
    )
    if level == "quick":
        base_edge = min(longest, 1470 if longest >= 1920 and not constrained else 1280)
        return [(max(640, base_edge), 65)]
    if level == "standard":
        mid = min(longest, 1920 if longest >= 1920 else longest)
        low = min(longest, 1440 if longest >= 1920 else 1280)
        return [(low, 65), (mid, 75)] if not constrained else [(low, 60), (mid, 70)]
    # advanced: evaluate 3 candidates up to native (capped at 3840)
    candidates = [
        (min(longest, 1600), 70),
        (min(longest, 2560 if longest >= 2560 else 1920), 80),
        (longest, 85),
    ]
    # Deduplicate preserving order
    seen = set()
    unique = []
    for pair in candidates:
        if pair not in seen:
            seen.add(pair)
            unique.append(pair)
    return unique


def evaluate(
    size: tuple[int, int],
    level: str = "standard",
    hardware: dict[str, Any] | None = None,
    cancelled=None,
    *, manual=None,
) -> dict[str, Any]:
    """Evaluate local JPEG compression & resize candidates and pick balanced image settings."""
    hw = hardware or {}
    sw, sh = map(int, size)
    if min(sw, sh) < 1 or level not in ("quick", "standard", "advanced"):
        raise ValueError("Mức đo hoặc kích thước không hợp lệ.")
    tile_w, tile_h = 680, 400
    board, meta = _render_pattern_tile((tile_w, tile_h))

    # Measure 1:1 ROI reference alongside scaled full-screen candidates
    roi_img, _, _ = _roundtrip(board, (tile_w, tile_h), max(tile_w, tile_h), 85)
    roi_metrics = _score_fidelity(board, roi_img, meta)

    samples: list[dict[str, Any]] = []
    candidates = _candidate_specs((sw, sh), level, hw) if manual is None else [manual]
    for edge, quality in candidates:
        if cancelled is not None and cancelled.is_set():
            raise RuntimeError("Đã hủy đo ảnh.")
        rec_img, tile_bytes, enc_ms = _roundtrip(board, (sw, sh), edge, quality)
        metrics = _score_fidelity(board, rec_img, meta)
        samples.append({
            "edge": edge,
            "quality": quality,
            "bytes": tile_bytes,
            "encode_ms": enc_ms,
            **metrics,
        })

    constrained = (hw.get('load_pct') or 0) >= 75 or hw.get('on_battery') is True or (
        hw.get('ram_free_mb') is not None and hw['ram_free_mb'] < 1500)
    def rank(s):
        # Relative pixel budget is a cost proxy, not a predicted duration or bill.
        w, h = _capture_size((sw, sh), s['edge'])
        cost = w*h / 1_000_000 + s['bytes']/20000 + s['encode_ms']/10
        return s['score'] - (4 if constrained else 1.25)*cost - (s['detail_px'] or 16)
    chosen = max(samples, key=rank)

    need_roi = (chosen.get("detail_px") or 99) > 2 or (chosen.get("text_threshold_px") or 99) > 12
    strategy = "Toàn màn hình"
    edge = int(max(640, min(3840, chosen["edge"])))
    quality = int(max(30, min(95, chosen["quality"])))
    detail_px = chosen.get("detail_px")
    text_px = chosen.get("text_threshold_px")
    summary = (
        f"Ảnh {edge} px · JPEG {quality} · giữ chi tiết từ {detail_px} px"
        if detail_px
        else f"Ảnh {edge} px · JPEG {quality}"
    )
    rationale = (
        f"Chọn {strategy} ({edge} px, JPEG {quality}) dựa trên màn hình {sw}×{sh}; "
        f"cắt vùng 1:1 đạt {roi_metrics['score']:.0f}/100 so với toàn màn hình {chosen['score']:.0f}/100."
    )

    return {
        "edge": edge,
        "quality": quality,
        "strategy": strategy,
        "manual": manual is not None,
        "constrained": constrained,
        "roi_helpful": need_roi and roi_metrics["score"] > chosen["score"],
        "detail_px": detail_px,
        "text_threshold_px": text_px,
        "encode_ms": chosen["encode_ms"],
        "bytes": chosen["bytes"],
        "roi_score": roi_metrics["score"],
        "full_score": chosen["score"],
        "samples": samples,
        "tests_covered": [
            "pixel_1_16", "text_8_24", "small_buttons", "icon_only",
            "bw_contrast", "similar_buttons", "occluded_button", "vietnamese_diacritics",
        ],
        "summary": summary,
        "rationale": rationale,
    }


def format_image(data: dict[str, Any]) -> list[str]:
    detail = f"{data['detail_px']} px" if data.get("detail_px") else "Không rõ"
    text_thr = f"{data['text_threshold_px']} px" if data.get("text_threshold_px") else "Không rõ"
    kb = round((data.get("bytes") or 0) / 1024)
    source = 'Giữ thông số đã đặt' if data.get('manual') else ('Ưu tiên tiết kiệm do tải, RAM hoặc pin' if data.get('constrained') else 'Cân bằng độ nét và chi phí')
    lines = [
        f"{source}: cạnh dài ≤ {data.get('edge')} px · JPEG {data.get('quality')} · chế độ {data.get('strategy')}",
        f"Độ tương phản mẫu (không phải OCR): vạch {detail} · chữ có dấu từ {text_thr}",
        f"Mẫu 680×400, trung vị 3 lần: {kb} KB · {data.get('encode_ms')} ms (điểm {data.get('full_score')}/100; ROI 1:1 {data.get('roi_score')}/100)",
        "Đánh đổi: ảnh nét hơn tăng dung lượng truyền và chi phí API; ảnh mẫu tổng hợp không phản ánh hết mọi ứng dụng thật.",
    ]
    for row in data.get('samples', []):
        lines.append(f"{row['edge']} px / JPEG {row['quality']}: {row['bytes']} byte · {row['encode_ms']} ms · sai số xám {row['mae']}/255 · chênh 2 nút {row['similar_delta']}/255")
    if data.get('roi_helpful'):
        lines.append('Vùng cắt 1:1 sắc hơn; Mini vẫn dùng toàn khung để giữ đúng ánh xạ tọa độ.')
    return lines
