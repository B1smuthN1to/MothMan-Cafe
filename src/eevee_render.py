"""One headless Blender process per cut, with native .blend or directed JS scenes."""
from bisect import bisect_right
from contextlib import ExitStack, contextmanager
from functools import lru_cache
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time

if os.name == 'nt':
    import msvcrt
else:
    import fcntl

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]


def _lock_nonblocking(fh) -> bool:
    if os.name == 'nt':
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fh) -> None:
    if os.name == 'nt':
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@contextmanager
def blender_slot(max_workers: int | None = None, lock_dir: Path | None = None, poll_interval: float = 0.25):
    """Acquire one cross-process Blender render slot (default max 2 via STUDIO_MAX_BLENDER)."""
    cap = max(1, int(max_workers if max_workers is not None else os.environ.get('STUDIO_MAX_BLENDER', '2')))
    directory = Path(lock_dir) if lock_dir is not None else (ROOT / 'work' / '.locks')
    directory.mkdir(parents=True, exist_ok=True)
    waiting_logged = False
    while True:
        for slot in range(cap):
            lock_path = directory / f'blender-slot-{slot}.lock'
            fh = open(lock_path, 'a+b')
            try:
                fh.seek(0, os.SEEK_END)
                if fh.tell() == 0:
                    fh.write(b' ')
                    fh.flush()
                if _lock_nonblocking(fh):
                    try:
                        yield slot
                    finally:
                        try:
                            _unlock(fh)
                        finally:
                            fh.close()
                    return
                fh.close()
            except Exception:
                fh.close()
                raise
        if not waiting_logged:
            print(f'[eevee_render] All {cap} Blender slot(s) busy; waiting...', flush=True)
            waiting_logged = True
        time.sleep(poll_interval)


def _blender_popen_kwargs() -> dict:
    """Keep headless Blender below normal priority on Windows so the desktop stays responsive."""
    if os.name == 'nt' and hasattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS'):
        return {'creationflags': subprocess.BELOW_NORMAL_PRIORITY_CLASS}
    return {}


def blender_binary():
    configured = os.environ.get('BLENDER_BIN') or shutil.which('blender')
    if configured:
        return configured
    folder = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Blender Foundation'
    candidates = sorted(folder.glob('Blender 5.*/blender.exe'))
    if not candidates:
        raise FileNotFoundError('Install Blender 5 or set BLENDER_BIN to its executable')
    return str(candidates[-1])


@lru_cache(maxsize=64)
def _font(size):
    font = ImageFont.truetype(str(ROOT / 'assets/font/Montserrat.ttf'), size)
    font.set_variation_by_axes([900])
    return font


def caption(image, cues, t, fill='white'):
    i = bisect_right(cues, t, key=lambda cue: cue[0]) - 1
    if i < 0 or t >= cues[i][1]:
        return
    start, _, label = cues[i]
    w, h = image.size
    wide = w > h
    u = min((t-start)/.15, 1) - 1
    size = max(24, round((h*.068 if wide else w*.072) * (1 + u*u*(.38*u+.28))))
    font = _font(size)
    limit = w * (.56 if wide else .84)
    if font.getlength(label) > limit:
        font = _font(max(20, int(size*limit/font.getlength(label))))
    x, y = (w*.5,h*.86) if wide else (w*.48,h*.685)
    dx, dy = font.getlength(label)/2 + size*.28, size*.70
    draw = ImageDraw.Draw(image)
    draw.rectangle((x-dx,y-dy,x+dx,y+dy),fill='#050608')
    draw.text((x,y),label,font=font,anchor='mm',fill=fill)


class EeveeFrames:
    def __init__(self, process, path, page, captions):
        self.process, self.path, self.page, self.captions = process, path, page, captions

    def _render_to_path(self, t, out_path: Path | None = None) -> Path:
        if self.page:
            data = self.page.evaluate('t => window.__STUDIO__.sampleEevee(t)', float(t))
            target = self.path
        elif out_path is not None:
            target = Path(out_path)
            data = json.dumps({'t': float(t), 'out': str(target)})
        else:
            target = self.path
            data = json.dumps({'t': float(t)})
        self.process.stdin.write(data + '\n')
        self.process.stdin.flush()
        for line in self.process.stdout:
            if line.strip() == 'EEVEE_FRAME_READY':
                return target
            if 'Saved:' not in line:
                print(line.rstrip(), flush=True)
        raise RuntimeError(f'Blender stopped at {t:.3f}s (exit {self.process.wait()})')

    def render_image(self, t):
        path = self._render_to_path(t)
        with Image.open(path) as im:
            image = im.convert('RGB')
        if self.captions:
            caption(image,self.captions,t)
        return image

    def save_png(self, t, target_path: Path) -> None:
        """Write frame PNG atomically, writing straight from Blender for native .blend scenes."""
        target_path = Path(target_path)
        tmp_path = target_path.with_suffix('.png.tmp')
        if self.captions:
            self.render_image(t).save(tmp_path, format='PNG', compress_level=0)
        else:
            src_path = self._render_to_path(t, out_path=tmp_path)
            if src_path != tmp_path:
                shutil.copyfile(src_path, tmp_path)
        tmp_path.replace(target_path)

    def render_rgb_bytes(self,t):
        return self.render_image(t).tobytes()


@contextmanager
def render_session(scene_module, width, height, *, style='roblox', captions_data=None):
    from three_render import ThreeSession, resolve_scene_file
    if style in ('analog','lowpoly') and not scene_module.endswith('.blend'):
        with ThreeSession(scene_module,width,height,style=style,captions_data=captions_data) as retro:
            yield retro
        return
    native = scene_module.endswith('.blend')
    scene = ROOT / scene_module if native else resolve_scene_file(scene_module)
    if not scene.is_file():
        raise FileNotFoundError(scene)
    with ExitStack() as stack:
        page = None
        if not native:
            stage = stack.enter_context(ThreeSession(scene_module,width,height,style=style))
            page = stage._page
        folder = Path(stack.enter_context(TemporaryDirectory()))
        worker = Path(__file__).with_name('eevee_worker.py')
        command = [blender_binary(), '-b', '--factory-startup', '--disable-autoexec', '--python-exit-code', '1']
        raw_threads = str(os.environ.get('STUDIO_BLENDER_THREADS', '')).strip()
        if raw_threads.isdigit() and int(raw_threads) > 0:
            command.extend(['-t', str(int(raw_threads))])
        command.extend(['-P', str(worker), '--', str(scene), str(folder), str(width), str(height)])
        print('Production renderer: Blender EEVEE', flush=True)
        stack.enter_context(blender_slot())
        with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              text=True,encoding='utf-8',errors='replace',**_blender_popen_kwargs()) as process:
            try:
                yield EeveeFrames(process,folder/'frame.png',page,captions_data)
            finally:
                process.stdin.close()
                process.stdout.read()
