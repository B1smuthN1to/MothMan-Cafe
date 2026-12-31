"""Render an EEVEE storyboard or vertical / widescreen MP4 into review/."""
import argparse
import os
from pathlib import Path
from time import perf_counter

from PIL import Image, ImageDraw, ImageFont

from editor import encode_sequence, load_captions, movie
from publish import record_render
from stories import EPISODES, FPS, get_episode, review_dir
from three_render import ThreeSession
from eevee_render import render_session

FONT_PATH = Path(__file__).resolve().parents[1] / 'assets' / 'font' / 'Montserrat.ttf'


def _load_ui_font(size: int):
    if FONT_PATH.is_file():
        f = ImageFont.truetype(FONT_PATH, size)
        f.set_variation_by_axes([800])
        return f
    return ImageFont.load_default()


def build_storyboard_sheet(capture_fn, ep, *, aspect: str = '9:16') -> tuple[Image.Image, Image.Image]:
    """Build 20-panel storyboard with a top Frame-1 (0.0s) & 1.0s Muted Scroll-Stop Hook strip."""
    tile_w, tile_h = (320, 180) if aspect == '16:9' else (252, 448)
    grid_w, grid_h = 5 * tile_w, 4 * tile_h

    frame0 = capture_fn(0.0)
    frame1 = capture_fn(min(1.0, max(0.0, ep.duration - 0.1)))

    banner_h = 44
    hook_pad = 16
    hook_row_h = banner_h + tile_h + hook_pad + 26
    sheet = Image.new('RGB', (grid_w, hook_row_h + grid_h), (13, 17, 24))
    draw = ImageDraw.Draw(sheet)
    title_font = _load_ui_font(20)
    label_font = _load_ui_font(15)

    draw.rectangle((0, 0, grid_w, banner_h), fill=(22, 28, 40))
    draw.text(
        (18, banner_h // 2),
        f'FRAME 1 (0.00s) & 1.00s  |  MUTED HOOK CHECK ({aspect}) - DOES THIS STOP THE SCROLL WITH SOUND OFF?',
        font=title_font,
        fill=(255, 223, 122),
        anchor='lm',
    )

    pair_gap = 28
    pair_total_w = tile_w * 2 + pair_gap
    start_x = (grid_w - pair_total_w) // 2
    y_tile = banner_h + 10
    for idx, (label, img) in enumerate((
        ('0.00s - FRAME 1 HOOK (MUST SHOW STRANGE/TENSE VISUAL)', frame0),
        ('1.00s - HOOK ACTION / RULE REVEAL', frame1),
    )):
        x = start_x + idx * (tile_w + pair_gap)
        sheet.paste(img.resize((tile_w, tile_h), Image.Resampling.LANCZOS), (x, y_tile))
        draw.rectangle((x - 1, y_tile - 1, x + tile_w, y_tile + tile_h), outline=(217, 38, 38) if idx == 0 else (72, 94, 130), width=2)
        draw.text((x + tile_w // 2, y_tile + tile_h + 14), label, font=label_font, fill=(228, 232, 240), anchor='mm')

    draw.rectangle((0, hook_row_h - 6, grid_w, hook_row_h), fill=(28, 35, 48))

    starts = [cue[0] for cue in ep.script] + [ep.duration]
    samples = list(ep.storyboard_times) or [a + .46 * (b - a) for a, b in zip(starts, starts[1:])]
    if len(samples) < 20:
        samples.insert(0, 0)
    if len(samples) < 20:
        samples.append(ep.duration - .6)
    while len(samples) < 20:
        gap = max(range(len(samples) - 1), key=lambda i: samples[i + 1] - samples[i])
        samples.insert(gap + 1, .5 * (samples[gap] + samples[gap + 1]))

    for n, t in enumerate(samples):
        im = capture_fn(t)
        sheet.paste(im.resize((tile_w, tile_h), Image.Resampling.LANCZOS), (n % 5 * tile_w, hook_row_h + n // 5 * tile_h))

    return sheet, frame0


def _resolve_fps(fps: int | None = None) -> int:
    raw = fps if fps is not None else os.environ.get('STUDIO_FPS', str(FPS))
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return FPS
    return val if 1 <= val <= 120 else FPS


def render_frame_sequence(
    session,
    frames_dir: Path,
    total: int,
    *,
    fps: int | None = None,
    resume: bool = False,
    frame_range: tuple[int, int] | None = None,
) -> int:
    """Render frames atomically as PNGs, supporting --resume and targeted [start, end) retakes."""
    use_fps = _resolve_fps(fps)
    frames_dir = Path(frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    if frame_range is not None:
        start_idx = max(0, int(frame_range[0]))
        end_idx = min(int(total), int(frame_range[1]))
    else:
        start_idx, end_idx = 0, int(total)
    rendered = 0
    for frame in range(start_idx, end_idx):
        target_path = frames_dir / f'frame_{frame:06d}.png'
        if resume and frame_range is None and target_path.is_file() and target_path.stat().st_size > 0:
            continue
        if hasattr(session, 'save_png') and not getattr(session, 'captions', None):
            session.save_png(frame / use_fps, target_path)
        else:
            img = session.render_image(frame / use_fps)
            tmp_path = target_path.with_suffix('.png.tmp')
            img.save(tmp_path, format='PNG', compress_level=0)
            tmp_path.replace(target_path)
        rendered += 1
        if (frame + 1) % 300 == 0:
            print(f'{frame + 1}/{total}', flush=True)
    return rendered


def encode_frame_sequence(
    story: str,
    frames_dir: Path,
    size: tuple[int, int],
    total: int,
    *,
    fps: int | None = None,
    scored: bool = False,
    aspect: str = '9:16',
    clean_only: bool = False,
) -> None:
    """Encode a complete PNG frame sequence directly via FFmpeg (no PIL round-trip)."""
    encode_sequence(
        story, frames_dir, size[0], size[1],
        fps=_resolve_fps(fps), scored=scored, aspect=aspect, clean_only=clean_only,
    )


def run(
    story,
    preview,
    scored=False,
    aspect='9:16',
    no_captions=False,
    clean_only=False,
    resume=False,
    frames_dir=None,
    frame_range=None,
    no_encode=False,
    encode_only=False,
    fps=None,
):
    ep = get_episode(story)
    ep.validate_script()
    target = review_dir(story)
    target.mkdir(parents=True, exist_ok=True)
    start = perf_counter()
    if aspect == '16:9':
        size = (960, 540) if preview else (1920, 1080)
    else:
        size = (720, 1280) if preview else (1080, 1920)

    use_fps = _resolve_fps(fps)
    total = ep.duration * use_fps
    use_sequence = bool(resume or frames_dir is not None or frame_range is not None or no_encode or encode_only)
    seq_dir = Path(frames_dir) if frames_dir is not None else (
        Path(__file__).resolve().parents[1] / 'work' / 'frames' / f"{story}-{aspect.replace(':', 'x')}"
    )

    if encode_only:
        encode_frame_sequence(story, seq_dir, size, total, fps=use_fps, scored=scored, aspect=aspect, clean_only=clean_only)
        record_render(story, preview=False)
        print(f'{story} ({aspect}, {use_fps}fps) encoded from {seq_dir} in {perf_counter() - start:.1f}s')
        return

    captions_data = None if no_captions else load_captions(story)
    capture = {'eevee': render_session, 'three': ThreeSession}[ep.renderer]
    with capture(ep.scene_module, *size, style=ep.style, captions_data=captions_data) as session:
        if preview:
            sheet, frame0 = build_storyboard_sheet(session.render_image, ep, aspect=aspect)
            hook_name = 'frame1-hook-16x9.png' if aspect == '16:9' else 'frame1-hook.png'
            board_name = 'storyboard-16x9.jpg' if aspect == '16:9' else 'storyboard.jpg'
            frame0.save(target / hook_name)
            sheet.save(target / board_name, quality=95, subsampling=0)
        elif use_sequence:
            rendered = render_frame_sequence(
                session,
                seq_dir,
                total,
                fps=use_fps,
                resume=resume,
                frame_range=tuple(frame_range) if frame_range is not None else None,
            )
            print(f'{story} ({aspect}, {use_fps}fps) rendered {rendered} frame(s) into {seq_dir}', flush=True)
        else:
            with movie(story, *size, scored=scored, aspect=aspect, clean_only=clean_only, fps=use_fps) as write:
                for frame in range(total):
                    write(session.render_rgb_bytes(frame / use_fps))
                    if (frame + 1) % 300 == 0:
                        print(f'{frame + 1}/{total}', flush=True)

    if not preview and use_sequence and not no_encode:
        encode_frame_sequence(story, seq_dir, size, total, fps=use_fps, scored=scored, aspect=aspect, clean_only=clean_only)
    if not no_encode or preview:
        record_render(story, preview=preview)
    print(f'{story} ({aspect}, {use_fps}fps) completed in {perf_counter() - start:.1f}s')


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('story', choices=EPISODES)
    args.add_argument('--preview', action='store_true', help='render Frame-1 hook + 20-panel storyboard instead of MP4s')
    args.add_argument('--scored', action='store_true', help='in 9:16 mode, also render Scored.mp4 with background music')
    args.add_argument('--aspect', choices=('9:16', '16:9'), default='9:16', help='output aspect ratio (default 9:16)')
    args.add_argument('--no-captions', action='store_true', help='omit burned-in punch captions (useful for 16:9 masters)')
    args.add_argument('--clean', action='store_true', help='in 16:9 mode, use voice+foley clean.wav instead of mix.wav')
    args.add_argument('--resume', action='store_true', help='render to resumable PNG sequence and skip completed frames')
    args.add_argument('--frames-dir', type=Path, default=None, help='override PNG frame cache directory')
    args.add_argument('--range', dest='frame_range', nargs=2, type=int, metavar=('START', 'END'), default=None,
                      help='re-render only frame indices [START, END) into the frame cache')
    args.add_argument('--no-encode', action='store_true', help='write PNG frames only without encoding MP4')
    args.add_argument('--encode-only', action='store_true', help='encode existing PNG frame cache into MP4 without Blender')
    args.add_argument('--fps', type=int, default=None, help='output frame rate override (e.g. 24 or 30; default STUDIO_FPS or 30)')
    cli = args.parse_args()
    run(cli.story, cli.preview, scored=cli.scored, aspect=cli.aspect,
        no_captions=cli.no_captions, clean_only=cli.clean,
        resume=cli.resume, frames_dir=cli.frames_dir, frame_range=cli.frame_range,
        no_encode=cli.no_encode, encode_only=cli.encode_only, fps=cli.fps)
