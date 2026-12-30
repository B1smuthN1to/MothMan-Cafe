"""Generate high-impact 9:16 (1080x1920) or 16:9 YouTube (1920x1080) thumbnails.

Built around three profile-grid rules:
  1. Readable in half a second at tiny phone-grid sizes (gradient poster type, glow, contrast scrim).
  2. One huge focal subject, one readable face (--zoom / --focus), and 3 words max.
  3. Matches the video's visual lane (roblox punch, lowpoly dread, or analog VHS/CRT) from real frames.

Supports EEVEE and retro episode IDs, rendered MP4s (--video, with optional --auto-frame), or
existing stills (--image), auto-generates a mobile profile grid check (<name>-grid-check.png),
and supports --compare to emit 3 side-by-side 180x240 layout variants (<name>-variants.png).
"""
import argparse
import math
import random
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageStat

from stories import EPISODES, get_episode, publish_dir, review_dir
from eevee_render import render_session

FONT = Path(__file__).resolve().parents[1] / 'assets' / 'font' / 'Montserrat.ttf'
_IMPACT_PATHS = (
    Path(r'C:\Windows\Fonts\impact.ttf'),
    Path(r'C:\Windows\Fonts\bahnschrift.ttf'),
)
_MONO_PATHS = (
    Path(r'C:\Windows\Fonts\consolab.ttf'),
    Path(r'C:\Windows\Fonts\courbd.ttf'),
)


def _load_font(size: int, family: str = 'montserrat') -> ImageFont.FreeTypeFont:
    size = max(10, int(size))
    if family == 'condensed':
        for candidate in _IMPACT_PATHS:
            if candidate.is_file():
                f = ImageFont.truetype(str(candidate), size)
                if candidate.name.lower() == 'bahnschrift.ttf':
                    try:
                        f.set_variation_by_axes([700, 75])
                    except Exception:
                        pass
                return f
    elif family == 'mono':
        for candidate in _MONO_PATHS:
            if candidate.is_file():
                return ImageFont.truetype(str(candidate), size)
    f = ImageFont.truetype(str(FONT), size)
    try:
        f.set_variation_by_axes([900])
    except Exception:
        pass
    return f


def _resolve_font_family(font_choice: str, style: str) -> str:
    if font_choice == 'impact':
        return 'condensed'
    if font_choice == 'montserrat':
        return 'montserrat'
    # Auto: condensed poster type for punchy 3D/lowpoly covers; Montserrat 900 works great too
    return 'condensed' if style in ('roblox', 'lowpoly') else 'montserrat'


def _ffmpeg_bin() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which('ffmpeg')
        if exe:
            return exe
        raise RuntimeError('FFmpeg not found. Run `studio.cmd bootstrap` or install ffmpeg.')


def _probe_video_duration(video_path: Path) -> float:
    cmd = [_ffmpeg_bin(), '-hide_banner', '-i', str(video_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    match = re.search(r'Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)', proc.stderr or '')
    if not match:
        return 0.0
    hours, minutes, secs = float(match.group(1)), float(match.group(2)), float(match.group(3))
    return hours * 3600.0 + minutes * 60.0 + secs


def _extract_video_frame(video_path: Path, time_sec: float) -> Image.Image:
    if not video_path.exists():
        raise FileNotFoundError(f'Video not found: {video_path}')
    with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as tmp:
        tmp_path = Path(tmp.name)
    try:
        cmd = [
            _ffmpeg_bin(), '-y', '-hide_banner', '-loglevel', 'error',
            '-ss', f'{max(0.0, float(time_sec)):.3f}',
            '-i', str(video_path),
            '-frames:v', '1',
            str(tmp_path),
        ]
        subprocess.run(cmd, check=True)
        with Image.open(tmp_path) as frame:
            return frame.convert('RGB')
    finally:
        tmp_path.unlink(missing_ok=True)


def _score_frame(im: Image.Image) -> float:
    """Score frame suitability for a thumbnail (sharpness + contrast, penalizing flat/dark/blown)."""
    gray = im.convert('L').resize((180, 180), Image.Resampling.BILINEAR)
    stat = ImageStat.Stat(gray)
    mean = stat.mean[0]
    std = stat.stddev[0]
    edges = gray.filter(ImageFilter.FIND_EDGES)
    edge_mean = ImageStat.Stat(edges).mean[0]
    edge_std = ImageStat.Stat(edges).stddev[0]

    # Penalize near-black or completely blown-out frames heavily
    exposure_penalty = 1.0
    if mean < 22:
        exposure_penalty = max(0.08, mean / 22.0)
    elif mean > 235:
        exposure_penalty = max(0.08, (255.0 - mean) / 20.0)
    return (std * 0.9 + edge_mean * 1.4 + edge_std * 0.8) * exposure_penalty


def _pick_best_video_frame(video_path: Path, samples: int = 10) -> tuple[Image.Image, float]:
    dur = _probe_video_duration(video_path)
    if dur <= 3.0:
        return _extract_video_frame(video_path, max(0.0, dur * 0.35)), max(0.0, dur * 0.35)
    start = 1.5
    end = max(start + 0.5, dur - 1.5)
    count = max(3, int(samples))
    best_score = -1.0
    best_time = start
    best_img = None
    for i in range(count):
        t = start + (end - start) * (i / (count - 1))
        frame = _extract_video_frame(video_path, t)
        score = _score_frame(frame)
        if score > best_score:
            best_score = score
            best_time = t
            best_img = frame
    return best_img, best_time


def _crop_and_zoom(im: Image.Image, target_size: tuple[int, int],
                   zoom: float = 1.0, focus: tuple[float, float] = (0.5, 0.45)) -> Image.Image:
    """Cover-fit image to target_size, then punch in by `zoom` around normalized `focus` (x, y)."""
    tw, th = target_size
    sw, sh = im.size
    zoom = max(1.0, float(zoom))
    fx = min(1.0, max(0.0, float(focus[0])))
    fy = min(1.0, max(0.0, float(focus[1])))

    target_ar = tw / th
    src_ar = sw / sh
    if src_ar > target_ar:
        base_h = sh
        base_w = sh * target_ar
    else:
        base_w = sw
        base_h = sw / target_ar

    crop_w = base_w / zoom
    crop_h = base_h / zoom
    cx = sw * fx
    cy = sh * fy
    x0 = min(max(0.0, cx - crop_w * 0.5), sw - crop_w)
    y0 = min(max(0.0, cy - crop_h * 0.5), sh - crop_h)
    box = (int(round(x0)), int(round(y0)), int(round(x0 + crop_w)), int(round(y0 + crop_h)))
    return im.crop(box).resize((tw, th), Image.Resampling.LANCZOS)


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    s = hex_color.strip().lstrip('#')
    if len(s) == 3:
        s = ''.join(ch * 2 for ch in s)
    if len(s) != 6:
        return (255, 224, 71)
    return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)


def _mix_rgb(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = min(1.0, max(0.0, t))
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _accent_gradient_stops(hex_color: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    """Return bright-top to rich-saturated-bottom RGB gradient pair for any accent color."""
    base = _hex_to_rgb(hex_color)
    # Default yellow (#ffe047) shifts nicely into vivid gold-orange (#ff8c00)
    if hex_color.strip().lower() in ('#ffe047', '#ffd43b', '#ffdf7a'):
        return (255, 245, 138), (255, 140, 12)
    top = _mix_rgb(base, (255, 255, 255), 0.36)
    bottom = _mix_rgb(base, (20, 10, 0), 0.28)
    return top, bottom


def _apply_s_curve(rgb: Image.Image, strength: float = 0.22) -> Image.Image:
    """Apply a smooth S-curve tone LUT for deep blacks and crisp highlights."""
    lut = []
    for i in range(256):
        x = i / 255.0
        # Smoothstep blend against linear
        s = x * x * (3.0 - 2.0 * x)
        y = x + (s - x) * strength
        lut.append(max(0, min(255, int(round(y * 255.0)))))
    return rgb.point(lut * 3)


def _add_highlight_bloom(rgb: Image.Image, threshold: int = 192, radius: int = 18, strength: float = 0.28) -> Image.Image:
    """Softly bloom bright highlights (eyes, lamps, headlights) so dark scenes feel cinematic."""
    gray = rgb.convert('L')
    mask_lut = [0 if i < threshold else int(min(255, (i - threshold) / max(1, 255 - threshold) * 255)) for i in range(256)]
    mask = gray.point(mask_lut)
    highlights = Image.composite(rgb, Image.new('RGB', rgb.size, (0, 0, 0)), mask)
    blur = highlights.filter(ImageFilter.GaussianBlur(radius))
    if strength != 1.0:
        blur = ImageEnhance.Brightness(blur).enhance(strength)
    return ImageChops.screen(rgb, blur)


def _apply_split_tone(rgb: Image.Image, shadow_rgb: tuple[int, int, int], highlight_rgb: tuple[int, int, int],
                      amount: float = 0.14) -> Image.Image:
    """Subtle cool-shadow / warm-highlight color grade for poster depth."""
    w, h = rgb.size
    small = rgb.convert('L').resize((max(1, w // 4), max(1, h // 4)), Image.Resampling.BILINEAR)
    s_lut = [max(0, min(255, int((255 - i) * amount))) for i in range(256)]
    h_lut = [max(0, min(255, int(i * amount * 0.85))) for i in range(256)]
    s_mask = small.point(s_lut).resize((w, h), Image.Resampling.BILINEAR)
    h_mask = small.point(h_lut).resize((w, h), Image.Resampling.BILINEAR)
    out = Image.composite(Image.new('RGB', (w, h), shadow_rgb), rgb, s_mask)
    out = Image.composite(Image.new('RGB', (w, h), highlight_rgb), out, h_mask)
    return Image.blend(rgb, out, 0.55)


def _apply_radial_vignette(rgba: Image.Image, focus: tuple[float, float], strength: float = 0.55) -> None:
    """Darken outer edges smoothly around the normalized focal subject."""
    w, h = rgba.size
    gw, gh = 160, 160
    fx = min(1.0, max(0.0, focus[0])) * gw
    fy = min(1.0, max(0.0, focus[1])) * gh
    max_d = math.hypot(gw * 0.72, gh * 0.72)
    mask = Image.new('L', (gw, gh), 0)
    px = mask.load()
    for y in range(gh):
        dy = (y - fy)
        for x in range(gw):
            d = math.hypot(x - fx, dy) / max_d
            t = max(0.0, min(1.0, (d - 0.34) / 0.82))
            px[x, y] = int(round((t ** 1.75) * 255.0 * strength))
    vig_alpha = mask.resize((w, h), Image.Resampling.BILINEAR)
    overlay = Image.new('RGBA', (w, h), (3, 5, 10, 0))
    overlay.putalpha(vig_alpha)
    rgba.alpha_composite(overlay)


def _add_film_grain(rgba: Image.Image, strength: int = 16, seed: int = 13) -> None:
    """Add fast deterministic tileable monochrome grain for analog/lowpoly grit."""
    rng = random.Random(seed)
    gw, gh = 256, 256
    tile = Image.new('RGBA', (gw, gh), (0, 0, 0, 0))
    px = tile.load()
    for y in range(gh):
        for x in range(gw):
            v = rng.randint(0, 255)
            px[x, y] = (v, v, v, strength)
    w, h = rgba.size
    grain = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    for y in range(0, h, gh):
        for x in range(0, w, gw):
            grain.paste(tile, (x, y))
    rgba.alpha_composite(grain)


def _grade_frame(im: Image.Image, style: str, focus: tuple[float, float] = (0.5, 0.45)) -> Image.Image:
    """Apply lane-matched cinematic color, bloom, micro-contrast, and focal vignette."""
    rgb = im.convert('RGB')
    if style == 'analog':
        rgb = _apply_s_curve(rgb, 0.28)
        rgb = ImageEnhance.Color(rgb).enhance(0.84)
        rgb = ImageEnhance.Brightness(rgb).enhance(1.04)
        rgb = _apply_split_tone(rgb, (14, 34, 46), (255, 206, 152), amount=0.20)
        rgb = _add_highlight_bloom(rgb, threshold=184, radius=20, strength=0.34)
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2.0, percent=125, threshold=3))
        r, g, b = rgb.split()
        r = ImageChops.offset(r, 2, 0)
        b = ImageChops.offset(b, -2, 0)
        rgb = Image.merge('RGB', (r, g, b))
        rgba = rgb.convert('RGBA')
        _apply_radial_vignette(rgba, focus, strength=0.62)
        scan = Image.new('RGBA', rgba.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(scan)
        w, h = rgba.size
        for y in range(0, h, 3):
            sd.line((0, y, w, y), fill=(0, 0, 0, 22))
        rgba.alpha_composite(scan)
        _add_film_grain(rgba, strength=14)
        return rgba

    if style == 'lowpoly':
        rgb = _apply_s_curve(rgb, 0.30)
        rgb = ImageEnhance.Color(rgb).enhance(0.96)
        rgb = ImageEnhance.Brightness(rgb).enhance(1.05)
        rgb = _apply_split_tone(rgb, (18, 20, 42), (255, 210, 160), amount=0.16)
        rgb = _add_highlight_bloom(rgb, threshold=190, radius=18, strength=0.28)
        rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2.2, percent=135, threshold=3))
        rgba = rgb.convert('RGBA')
        _apply_radial_vignette(rgba, focus, strength=0.66)
        _add_film_grain(rgba, strength=12, seed=7)
        return rgba

    # Default 'roblox' high-CTR poster punch
    rgb = _apply_s_curve(rgb, 0.24)
    rgb = ImageEnhance.Brightness(rgb).enhance(1.06)
    rgb = ImageEnhance.Color(rgb).enhance(1.20)
    rgb = _apply_split_tone(rgb, (12, 22, 40), (255, 226, 178), amount=0.12)
    rgb = _add_highlight_bloom(rgb, threshold=196, radius=16, strength=0.26)
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2.2, percent=135, threshold=3))
    rgba = rgb.convert('RGBA')
    _apply_radial_vignette(rgba, focus, strength=0.48)
    return rgba


def _draw_analog_hud(base: Image.Image, aspect: str) -> None:
    """Subtle VHS REC indicator kept safely inside TikTok's 3:4 center crop."""
    w, h = base.size
    hud_font = _load_font(28 if aspect == '9:16' else 26, family='mono')
    x = 76 if aspect == '9:16' else 58
    y = 268 if aspect == '9:16' else 48
    d = ImageDraw.Draw(base)
    # Soft dark halo for legibility over bright frames
    d.ellipse((x - 1, y + 5, x + 21, y + 27), fill=(0, 0, 0, 155))
    d.ellipse((x, y + 6, x + 20, y + 26), fill=(240, 42, 42, 235))
    d.text((x + 30, y + 16), 'REC', font=hud_font, fill=(245, 248, 255, 220), anchor='lm',
           stroke_width=3, stroke_fill=(0, 0, 0, 180))
    px = w - x
    d.text((px, y + 16), 'PLAY >', font=hud_font, fill=(235, 240, 248, 195), anchor='rm',
           stroke_width=3, stroke_fill=(0, 0, 0, 180))


def _scrim_vertical(size: tuple[int, int], text_pos: str) -> Image.Image:
    """Dark gradient behind the text zone + subtle opposite edge vignette."""
    w, h = size
    mask = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(mask)
    top_depth = 820 if text_pos == 'top' else 360
    top_alpha = 212 if text_pos == 'top' else 110
    for y in range(top_depth):
        t = 1.0 - y / top_depth
        a = int(top_alpha * (t ** 1.45))
        d.line((0, y, w, y), fill=(4, 6, 12, a))

    bot_depth = 760 if text_pos == 'bottom' else 340
    bot_alpha = 222 if text_pos == 'bottom' else 115
    for y in range(h - bot_depth, h):
        t = (y - (h - bot_depth)) / bot_depth
        a = int(bot_alpha * (t ** 1.45))
        d.line((0, y, w, y), fill=(4, 6, 12, a))
    return mask


def _scrim_wide(size: tuple[int, int]) -> Image.Image:
    w, h = size
    mask = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(mask)
    fade_w = int(w * 0.60)
    for x in range(fade_w):
        t = 1.0 - x / fade_w
        a = int(222 * (t ** 1.3))
        d.line((x, 0, x, h), fill=(4, 6, 12, a))
    for y in range(h - 220, h):
        t = (y - (h - 220)) / 220
        a = int(115 * (t ** 1.4))
        d.line((0, y, w, y), fill=(4, 6, 12, a))
    return mask


def _fit_font(text: str, max_width: int, start_size: int, min_size: int, family: str) -> tuple[ImageFont.FreeTypeFont, int]:
    size = int(start_size)
    while size > min_size and _load_font(size, family).getlength(text) > max_width:
        size -= 2
    return _load_font(size, family), size


def _split_lines_hierarchy(
    text: str,
    max_width: int,
    start_size: int,
    *,
    min_size: int = 72,
    family: str = 'montserrat',
    accent_target: str | None = None,
) -> list[tuple[str, ImageFont.FreeTypeFont, int]]:
    """Split text into poster lines where the punchline (accent line) towers above the setup line."""
    raw_lines = [line.strip() for line in text.split('\\n') if line.strip()]
    if len(raw_lines) > 1:
        lines = raw_lines
    else:
        words = text.split()
        if len(words) <= 1:
            f, s = _fit_font(text, max_width, int(start_size * 1.18), min_size, family)
            return [(text, f, s)]
        # Pick the 2-line split that maximizes punchline height and readability
        if len(words) == 2:
            lines = [words[0], words[1]]
        elif len(words) == 3:
            # Prefer 2+1 when last word is accent, or 1+2 when first word is shorter punch
            if accent_target and words[0].strip('.,!?:;\'"').upper() == accent_target:
                lines = [words[0], ' '.join(words[1:])]
            else:
                lines = [' '.join(words[:2]), words[2]]
        else:
            best = None
            for idx in range(1, len(words)):
                cand = [' '.join(words[:idx]), ' '.join(words[idx:])]
                _, s0 = _fit_font(cand[0], max_width, start_size, min_size, family)
                _, s1 = _fit_font(cand[1], max_width, start_size, min_size, family)
                score = min(s0, s1) - abs(len(cand[0]) - len(cand[1])) * 1.2
                if best is None or score > best[0]:
                    best = (score, cand)
            lines = best[1]

    # Identify which line carries the accent punch word for scale hierarchy
    accent_idx = len(lines) - 1
    if accent_target:
        for i, line in enumerate(lines):
            if any(w.strip('.,!?:;\'"').upper() == accent_target for w in line.split()):
                accent_idx = i
                break

    out = []
    for i, line in enumerate(lines):
        if len(lines) == 1:
            target = int(start_size * 1.05)
        elif i == accent_idx:
            target = int(start_size * 1.28)
        else:
            target = int(start_size * 0.86)
        f, s = _fit_font(line, max_width, target, min_size, family)
        out.append((line, f, s))
    return out


def _render_gradient_word_rgba(
    text: str,
    font: ImageFont.FreeTypeFont,
    top_rgb: tuple[int, int, int],
    bottom_rgb: tuple[int, int, int],
    stroke_w: int,
) -> tuple[Image.Image, int]:
    """Render one word with a vertical gradient fill and crisp dark stroke."""
    pad = stroke_w + 18
    bbox = font.getbbox(text, stroke_width=stroke_w)
    w = max(4, (bbox[2] - bbox[0]) + pad * 2)
    h = max(4, (bbox[3] - bbox[1]) + pad * 2)
    ox = pad - bbox[0]
    oy = pad - bbox[1]

    # Stroke base
    layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.text((ox, oy), text, font=font, fill=(6, 8, 13, 255), stroke_width=stroke_w, stroke_fill=(6, 8, 13, 255))

    # Vertical gradient fill masked to crisp glyph interior
    fill_mask = Image.new('L', (w, h), 0)
    ImageDraw.Draw(fill_mask).text((ox, oy), text, font=font, fill=255)
    gbbox = fill_mask.getbbox()
    gy0, gy1 = (gbbox[1], gbbox[3]) if gbbox else (0, h)
    span = max(1, gy1 - gy0)
    grad = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(gy0, gy1 + 1):
        t = (y - gy0) / span
        col = _mix_rgb(top_rgb, bottom_rgb, t)
        gd.line((0, y, w, y), fill=(*col, 255))
    grad.putalpha(fill_mask)
    layer.alpha_composite(grad)

    # Midline vertical offset so we can anchor cleanly at cy
    cy_offset = int(round((bbox[1] + bbox[3]) * 0.5)) + oy - bbox[1] - (bbox[3] - bbox[1]) // 2
    return layer, ox


def _draw_styled_line(
    base: Image.Image,
    cx: int,
    cy: int,
    line: str,
    font: ImageFont.FreeTypeFont,
    *,
    main_color: str,
    accent_color: str,
    accent_target: str | None,
    stroke_w: int,
    align: str = 'center',
    glow_accent: bool = True,
) -> None:
    words = line.split()
    space_w = font.getlength(' ')
    word_widths = [font.getlength(w) for w in words]
    total_w = sum(word_widths) + space_w * max(0, len(words) - 1)
    x = cx - total_w * 0.5 if align == 'center' else float(cx)

    main_top = _hex_to_rgb(main_color)
    main_bot = _mix_rgb(main_top, (176, 192, 214), 0.72)
    acc_top, acc_bot = _accent_gradient_stops(accent_color)
    acc_glow_rgb = _hex_to_rgb(accent_color)

    shadow = Image.new('RGBA', base.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    glow = Image.new('RGBA', base.size, (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)

    cursor = x
    for w_text, w_px in zip(words, word_widths):
        clean = w_text.strip('.,!?:;\'"').upper()
        is_accent = accent_target is not None and clean == accent_target
        sd.text((cursor + 4, cy + 12), w_text, font=font, fill=(0, 0, 0, 235), anchor='lm',
                stroke_width=stroke_w + 4, stroke_fill=(0, 0, 0, 235))
        if is_accent and glow_accent:
            gd.text((cursor, cy), w_text, font=font, fill=(*acc_glow_rgb, 150), anchor='lm',
                    stroke_width=stroke_w + 6, stroke_fill=(*acc_glow_rgb, 120))
        cursor += w_px + space_w

    base.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(10)))
    if glow_accent:
        base.alpha_composite(glow.filter(ImageFilter.GaussianBlur(15)))

    cursor = x
    for w_text, w_px in zip(words, word_widths):
        clean = w_text.strip('.,!?:;\'"').upper()
        is_accent = accent_target is not None and clean == accent_target
        top_c, bot_c = (acc_top, acc_bot) if is_accent else (main_top, main_bot)
        stamp, ox = _render_gradient_word_rgba(w_text, font, top_c, bot_c, stroke_w)
        paste_x = int(round(cursor - ox))
        paste_y = int(round(cy - stamp.height * 0.5))
        base.alpha_composite(stamp, (paste_x, paste_y))
        cursor += w_px + space_w


def _draw_badge(base: Image.Image, cx: int, cy: int, badge: str, badge_color: str, *, align: str = 'center') -> tuple[int, int]:
    """Draw a sleek high-contrast tag pill with top highlight."""
    bf = _load_font(42, family='mono')
    text = badge.upper()
    l, t, r, b = bf.getbbox(text)
    pw, ph = (r - l) + 58, (b - t) + 24
    x0 = cx - pw // 2 if align == 'center' else cx
    y0 = cy - ph // 2
    x1, y1 = x0 + pw, y0 + ph

    shadow = Image.new('RGBA', base.size, (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle((x0, y0 + 6, x1, y1 + 6), 14, fill=(0, 0, 0, 200))
    base.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(6)))

    d = ImageDraw.Draw(base)
    d.rounded_rectangle((x0, y0, x1, y1), 14, fill=badge_color, outline='#06080d', width=3)
    d.line((x0 + 14, y0 + 3, x1 - 14, y0 + 3), fill=(255, 255, 255, 115), width=2)
    d.text(((x0 + x1) // 2, (y0 + y1) // 2 - 1), text, font=bf, fill='#ffffff', anchor='mm')
    return pw, ph


def _compose_cover(
    raw: Image.Image,
    *,
    resolved_style: str,
    title: str,
    subtitle: str,
    badge: str,
    accent: str,
    accent_word: str,
    badge_color: str,
    sub_color: str,
    aspect: str,
    zoom: float,
    focus: tuple[float, float],
    text_pos: str,
    font_choice: str,
    hud: bool,
) -> Image.Image:
    size = (1920, 1080) if aspect == '16:9' else (1080, 1920)
    framed = _crop_and_zoom(raw, size, zoom=zoom, focus=focus)
    im = _grade_frame(framed, resolved_style, focus=focus)
    im.alpha_composite(_scrim_wide(im.size) if aspect == '16:9' else _scrim_vertical(im.size, text_pos))
    if hud and resolved_style == 'analog':
        _draw_analog_hud(im, aspect)

    words = title.replace('\\n', ' ').split()
    accent_target = None
    if words and accent_word.lower() != 'none':
        if accent_word.lower() == 'last':
            accent_target = words[-1].strip('.,!?:;\'"').upper()
        elif accent_word.lower() == 'first':
            accent_target = words[0].strip('.,!?:;\'"').upper()
        else:
            accent_target = accent_word.strip('.,!?:;\'"').upper()

    family = _resolve_font_family(font_choice, resolved_style)
    main_text_color = '#f4f7fc' if resolved_style == 'analog' else '#ffffff'

    if aspect == '16:9':
        left_x = 100
        y = 195
        if badge:
            _, ph = _draw_badge(im, left_x, y + 28, badge, badge_color, align='left')
            y += ph + 78

        if title:
            styled_lines = _split_lines_hierarchy(
                title.upper(), 900, 152, min_size=82, family=family, accent_target=accent_target,
            )
            for idx, (line, tf, tsize) in enumerate(styled_lines):
                cy = y + int(round(tsize * 0.48))
                _draw_styled_line(
                    im, left_x, cy, line, tf,
                    main_color=main_text_color, accent_color=accent,
                    accent_target=accent_target, stroke_w=max(10, tsize // 11), align='left',
                )
                y += int(round(tsize * (0.94 if idx < len(styled_lines) - 1 else 1.02)))
            y += 18

        if subtitle:
            sf, ssize = _fit_font(subtitle.upper(), 860, 50, 32, 'montserrat')
            _draw_styled_line(
                im, left_x, y + ssize // 2, subtitle.upper(), sf,
                main_color=sub_color, accent_color=sub_color,
                accent_target=None, stroke_w=7, align='left', glow_accent=False,
            )
    else:
        # Keep text safely inside TikTok 3:4 center crop (y=240..1680) and user's 860px max width
        styled_lines = (
            _split_lines_hierarchy(
                title.upper(), 860, 148, min_size=80, family=family, accent_target=accent_target,
            )
            if title else []
        )
        line_steps = [int(round(s * (0.94 if idx < len(styled_lines) - 1 else 1.0)))
                      for idx, (_, _, s) in enumerate(styled_lines)]
        block_h = sum(line_steps)

        if text_pos == 'bottom':
            top_y = 1590 - block_h - (54 if subtitle else 0)
        else:
            top_y = 390 if not badge else 440

        if badge:
            by = 345 if text_pos == 'top' else top_y - 46
            _draw_badge(im, 540, by, badge, badge_color, align='center')

        y = top_y
        for idx, (line, tf, tsize) in enumerate(styled_lines):
            cy = y + int(round(tsize * 0.48))
            _draw_styled_line(
                im, 540, cy, line, tf,
                main_color=main_text_color, accent_color=accent,
                accent_target=accent_target, stroke_w=max(10, tsize // 11), align='center',
            )
            y += line_steps[idx]

        if subtitle:
            sf, ssize = _fit_font(subtitle.upper(), 860, 46, 30, 'montserrat')
            _draw_styled_line(
                im, 540, y + int(round(ssize * 0.65)), subtitle.upper(), sf,
                main_color=sub_color, accent_color=sub_color,
                accent_target=None, stroke_w=7, align='center', glow_accent=False,
            )
    return im


def _save_grid_check(im: Image.Image, out_path: Path, aspect: str) -> Path:
    """Save a realistic dark-mode phone profile grid preview to verify 0.5-second readability."""
    grid_path = out_path.with_name(f'{out_path.stem}-grid-check.png')
    label_font = _load_font(15, 'montserrat')
    sub_font = _load_font(12, 'montserrat')

    if aspect == '16:9':
        canvas = Image.new('RGB', (600, 260), (15, 17, 23))
        d = ImageDraw.Draw(canvas)
        d.text((24, 16), 'HALF-SECOND MOBILE CHECK (16:9 YOUTUBE)', font=label_font, fill='#e6edf7')
        tile_main = im.convert('RGB').resize((320, 180), Image.Resampling.LANCZOS)
        tile_mini = im.convert('RGB').resize((180, 101), Image.Resampling.LANCZOS)
        canvas.paste(tile_main, (24, 48))
        canvas.paste(tile_mini, (372, 48))
        d.text((24, 234), 'Mobile Home (320px)', font=sub_font, fill='#9aa4b2')
        d.text((372, 158), 'Watch Next (180px)', font=sub_font, fill='#9aa4b2')
    else:
        canvas = Image.new('RGB', (440, 405), (15, 17, 23))
        d = ImageDraw.Draw(canvas)
        d.text((20, 14), 'HALF-SECOND PHONE GRID CHECK', font=label_font, fill='#e6edf7')
        rgb = im.convert('RGB')
        w, h = rgb.size
        crop_h = int(round(w * 4 / 3))
        top = max(0, (h - crop_h) // 2)
        tile_3x4 = rgb.crop((0, top, w, top + crop_h)).resize((180, 240), Image.Resampling.LANCZOS)
        tile_9x16 = rgb.resize((180, 320), Image.Resampling.LANCZOS)
        canvas.paste(tile_3x4, (24, 48))
        canvas.paste(tile_9x16, (232, 48))
        d.text((24, 298), 'TikTok / IG Grid (3:4)', font=sub_font, fill='#9aa4b2')
        d.text((24, 316), '180x240 actual tile', font=sub_font, fill='#6d7787')
        d.text((232, 376), 'YT Shorts Tile (9:16)', font=sub_font, fill='#9aa4b2')

    canvas.save(grid_path, quality=95)
    return grid_path


def _save_compare_sheet(
    raw: Image.Image,
    out_path: Path,
    *,
    resolved_style: str,
    title: str,
    subtitle: str,
    badge: str,
    accent: str,
    accent_word: str,
    badge_color: str,
    sub_color: str,
    aspect: str,
    zoom: float,
    focus: tuple[float, float],
    text_pos: str,
    font_choice: str,
    hud: bool,
) -> Path:
    """Save 3 side-by-side grid tiles (A: default, B: flipped text zone, C: tighter zoom)."""
    opp = 'bottom' if text_pos == 'top' else 'top'
    specs = [
        ('A: SELECTED', zoom, text_pos),
        ('B: FLIPPED', zoom, opp),
        ('C: TIGHT ZOOM', min(1.85, max(1.28, zoom * 1.25)), text_pos),
    ]
    label_font = _load_font(14, 'montserrat')
    tile_w, tile_h = (280, 158) if aspect == '16:9' else (180, 240)
    gap = 18
    pad = 20
    canvas = Image.new('RGB', (pad * 2 + tile_w * 3 + gap * 2, tile_h + 74), (15, 17, 23))
    d = ImageDraw.Draw(canvas)
    d.text((pad, 14), 'COVER VARIANT COMPARE (PICK IN 1 SECOND)', font=label_font, fill='#e6edf7')

    for i, (label, z, pos) in enumerate(specs):
        variant = _compose_cover(
            raw, resolved_style=resolved_style, title=title, subtitle=subtitle, badge=badge,
            accent=accent, accent_word=accent_word, badge_color=badge_color, sub_color=sub_color,
            aspect=aspect, zoom=z, focus=focus, text_pos=pos, font_choice=font_choice, hud=hud,
        ).convert('RGB')
        if aspect != '16:9':
            w, h = variant.size
            crop_h = int(round(w * 4 / 3))
            top = max(0, (h - crop_h) // 2)
            variant = variant.crop((0, top, w, top + crop_h))
        tile = variant.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        x = pad + i * (tile_w + gap)
        canvas.paste(tile, (x, 42))
        d.text((x, 48 + tile_h), f'{label} ({pos}, {z:.2f}x)', font=_load_font(11, 'montserrat'), fill='#9aa4b2')

    cmp_path = out_path.with_name(f'{out_path.stem}-variants.png')
    canvas.save(cmp_path, quality=95)
    return cmp_path


def render_thumbnail(
    story: str | None = None,
    time_sec: float = 0.0,
    *,
    video_path: str | Path | None = None,
    image_path: str | Path | None = None,
    style: str | None = None,
    badge: str = '',
    title: str = '',
    subtitle: str = '',
    accent: str = '#ffe047',
    accent_word: str = 'last',
    badge_color: str = '#d92626',
    sub_color: str = '#ffdf7a',
    aspect: str = '9:16',
    zoom: float = 1.0,
    focus: tuple[float, float] = (0.5, 0.45),
    text_pos: str = 'top',
    font_choice: str = 'auto',
    hud: bool = True,
    auto_frame: bool = False,
    compare: bool = False,
    allow_long: bool = False,
    grid_check: bool = True,
    out_path: str | Path | None = None,
) -> Path:
    words = title.replace('\\n', ' ').split()
    if len(words) > 3 and not allow_long:
        raise ValueError(
            f'Rule #2: thumbnail titles must be 3 words max for half-second mobile readability '
            f'(got {len(words)} words: "{title}"). Shorten to 1-3 punchy words or pass --allow-long.'
        )

    size = (1920, 1080) if aspect == '16:9' else (1080, 1920)
    resolved_style = style or 'roblox'

    if image_path:
        with Image.open(image_path) as src:
            raw = src.convert('RGB')
    elif video_path:
        vp = Path(video_path)
        if auto_frame:
            raw, _picked_t = _pick_best_video_frame(vp)
        else:
            raw = _extract_video_frame(vp, time_sec)
    elif story:
        ep = get_episode(story)
        resolved_style = style or getattr(ep, 'style', 'roblox')
        with render_session(ep.scene_module, *size, style=resolved_style, captions_data=None) as session:
            raw = session.render_image(time_sec)
    else:
        raise ValueError('Provide an episode ID, --video <mp4>, or --image <png/jpg>.')

    im = _compose_cover(
        raw, resolved_style=resolved_style, title=title, subtitle=subtitle, badge=badge,
        accent=accent, accent_word=accent_word, badge_color=badge_color, sub_color=sub_color,
        aspect=aspect, zoom=zoom, focus=focus, text_pos=text_pos, font_choice=font_choice, hud=hud,
    )

    if out_path is None:
        if story:
            pub = publish_dir(story)
            folder = pub if pub.exists() else review_dir(story)
        elif video_path:
            folder = Path(video_path).parent
        else:
            folder = Path(image_path).parent
        default_name = 'thumbnail-youtube.png' if aspect == '16:9' else 'thumbnail.png'
        out = folder / default_name
    else:
        out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.convert('RGB').save(out, quality=95)

    if grid_check:
        _save_grid_check(im, out, aspect)
    if compare:
        _save_compare_sheet(
            raw, out, resolved_style=resolved_style, title=title, subtitle=subtitle, badge=badge,
            accent=accent, accent_word=accent_word, badge_color=badge_color, sub_color=sub_color,
            aspect=aspect, zoom=zoom, focus=focus, text_pos=text_pos, font_choice=font_choice, hud=hud,
        )
    return out


def _parse_focus(raw: str) -> tuple[float, float]:
    parts = [p.strip() for p in raw.split(',')]
    if len(parts) != 2:
        raise argparse.ArgumentTypeError('--focus must be X,Y (e.g. 0.5,0.4)')
    return float(parts[0]), float(parts[1])


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('story', nargs='?', default=None, choices=list(EPISODES) or None,
                     help='Registered episode ID (omit when using --video or --image)')
    cli.add_argument('--video', default=None, help='Source MP4 path (captures frame at --time via FFmpeg)')
    cli.add_argument('--auto-frame', action='store_true',
                     help='Automatically score sampled video frames and pick the sharpest high-contrast shot')
    cli.add_argument('--image', default=None, help='Source PNG/JPG still path')
    cli.add_argument('--time', type=float, default=0.0, help='Timestamp in seconds to capture')
    cli.add_argument('--title', default='', help='Punchy cover hook (3 words max by default)')
    cli.add_argument('--accent', default='#ffe047', help='Highlight word hex color (default #ffe047 yellow)')
    cli.add_argument('--accent-word', default='last',
                     help='Word to highlight in --accent color: last, first, none, or an exact word')
    cli.add_argument('--style', choices=('roblox', 'lowpoly', 'analog'), default=None,
                     help='Visual grade preset matching the video lane')
    cli.add_argument('--font', choices=('auto', 'impact', 'montserrat'), default='auto',
                     help='Display font choice (default auto)')
    cli.add_argument('--no-hud', action='store_true', help='Disable subtle REC/PLAY HUD on analog covers')
    cli.add_argument('--zoom', type=float, default=1.0, help='Punch-in zoom on focal face/subject (e.g. 1.35)')
    cli.add_argument('--focus', type=_parse_focus, default=(0.5, 0.45),
                     help='Normalized X,Y focal point for --zoom (default 0.5,0.45)')
    cli.add_argument('--text-pos', choices=('top', 'bottom'), default='top',
                     help='Text zone for 9:16 covers inside the TikTok 3:4 safe crop (default top)')
    cli.add_argument('--badge', default='', help='Optional small pill badge (off by default for cleaner grid reads)')
    cli.add_argument('--badge-color', default='#d92626', help='Optional pill badge hex color')
    cli.add_argument('--subtitle', default='', help='Optional secondary line (off by default)')
    cli.add_argument('--sub-color', default='#ffdf7a', help='Subtitle hex color')
    cli.add_argument('--aspect', choices=('9:16', '16:9'), default='9:16', help='Cover dimensions (default 9:16)')
    cli.add_argument('--compare', action='store_true', help='Save 3-variant mobile grid comparison (<name>-variants.png)')
    cli.add_argument('--allow-long', action='store_true', help='Bypass the 3-word max rule')
    cli.add_argument('--no-grid-check', action='store_true', help='Skip saving <name>-grid-check.png')
    cli.add_argument('--out', default=None, help='Optional output PNG path')
    args = cli.parse_args()
    path = render_thumbnail(
        args.story,
        args.time,
        video_path=args.video,
        image_path=args.image,
        style=args.style,
        badge=args.badge,
        title=args.title,
        subtitle=args.subtitle,
        accent=args.accent,
        accent_word=args.accent_word,
        badge_color=args.badge_color,
        sub_color=args.sub_color,
        aspect=args.aspect,
        zoom=args.zoom,
        focus=args.focus,
        text_pos=args.text_pos,
        font_choice=args.font,
        hud=not args.no_hud,
        auto_frame=args.auto_frame,
        compare=args.compare,
        allow_long=args.allow_long,
        grid_check=not args.no_grid_check,
        out_path=args.out,
    )
    print(f'Saved thumbnail: {path}')
    if not args.no_grid_check:
        print(f'Saved grid check: {path.with_name(path.stem + "-grid-check.png")}')
    if args.compare:
        print(f'Saved variants: {path.with_name(path.stem + "-variants.png")}')
