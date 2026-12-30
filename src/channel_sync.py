"""Private per-user channel registry and daily performance puller for YouTube, TikTok, and Instagram."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET
import zipfile

import requests

import channel_metrics

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CHANNELS = ROOT / 'work' / 'channels.json'
DEFAULT_HISTORY = ROOT / 'work' / 'channel-sync-history.jsonl'
VALID_PLATFORMS = ('youtube', 'tiktok', 'instagram')
_HOSTS = {
    'youtube': ('youtube.com', 'www.youtube.com', 'm.youtube.com'),
    'tiktok': ('tiktok.com', 'www.tiktok.com', 'm.tiktok.com'),
    'instagram': ('instagram.com', 'www.instagram.com', 'm.instagram.com'),
}
_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)
_TIMEOUT = 20


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _write_json_atomic(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile('w', dir=path.parent, encoding='utf-8', delete=False)
    try:
        with tmp:
            json.dump(data, tmp, ensure_ascii=False, indent=2)
            tmp.write('\n')
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    return path


def load_channels(path: Path = DEFAULT_CHANNELS) -> dict:
    if not path.exists():
        return {'version': 1, 'channels': []}
    raw = path.read_text(encoding='utf-8').strip()
    if not raw:
        return {'version': 1, 'channels': []}
    data = json.loads(raw)
    if not isinstance(data, dict) or not isinstance(data.get('channels'), list):
        raise ValueError(f'Corrupt channel config at {path}')
    return data


def save_channels(data: dict, path: Path = DEFAULT_CHANNELS) -> Path:
    return _write_json_atomic(path, data)


def append_history(record: dict, path: Path = DEFAULT_HISTORY) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a', encoding='utf-8') as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + '\n')
    return path


def normalize_channel(
    platform: str,
    raw_url_or_handle: str,
    series_format: str = 'default',
    *,
    niche: str = 'horror',
) -> dict:
    """Normalize a bare handle, @handle, or https:// URL into a canonical private channel record."""
    plat = platform.strip().lower()
    if plat not in VALID_PLATFORMS:
        raise ValueError(f'Unsupported platform {platform!r}; choose from {", ".join(VALID_PLATFORMS)}')
    raw = (raw_url_or_handle or '').strip()
    if not raw:
        raise ValueError(f'Provide a {plat} handle or https:// URL.')

    fmt = (series_format or 'default').strip() or 'default'
    clean_niche = (niche or 'horror').strip().lower() or 'horror'
    channel_id = ''
    if '://' in raw:
        parts = urlsplit(raw)
        if parts.scheme != 'https' or not parts.hostname:
            raise ValueError('Use an https:// URL or a @handle.')
        host = parts.hostname.lower()
        if host not in _HOSTS[plat]:
            raise ValueError(f'Expected a {plat} URL, got host {host!r}.')
        seg = [s for s in parts.path.split('/') if s]
        if not seg:
            raise ValueError(f'Missing channel path in URL: {raw}')
        if plat == 'youtube' and seg[0] == 'channel' and len(seg) >= 2 and seg[1].startswith('UC'):
            channel_id = seg[1]
            handle = seg[1]
            url = f'https://www.youtube.com/channel/{channel_id}'
        elif plat == 'youtube' and seg[0].startswith('@'):
            handle = seg[0]
            url = f'https://www.youtube.com/{handle}'
        elif plat == 'youtube':
            handle = seg[-1]
            url = f'https://www.youtube.com/{"/".join(seg)}'
        elif plat == 'tiktok':
            handle = seg[0] if seg[0].startswith('@') else f'@{seg[0]}'
            url = f'https://www.tiktok.com/{handle}'
        else:
            handle = seg[0].lstrip('@')
            url = f'https://www.instagram.com/{handle}/'
    else:
        clean = raw.strip('/')
        if not re.fullmatch(r'@?[A-Za-z0-9._-]{1,100}', clean):
            raise ValueError(f'Invalid {plat} handle: {raw!r}')
        bare = clean.lstrip('@')
        if plat == 'youtube':
            if bare.startswith('UC') and len(bare) >= 20:
                channel_id = bare
                handle = bare
                url = f'https://www.youtube.com/channel/{channel_id}'
            else:
                handle = f'@{bare}'
                url = f'https://www.youtube.com/{handle}'
        elif plat == 'tiktok':
            handle = f'@{bare}'
            url = f'https://www.tiktok.com/{handle}'
        else:
            handle = bare
            url = f'https://www.instagram.com/{handle}/'

    entry = {
        'platform': plat,
        'handle': handle,
        'url': url,
        'niche': clean_niche,
        'series_format': fmt,
        'enabled': True,
        'updated_at': _now_iso(),
    }
    if channel_id:
        entry['channel_id'] = channel_id
    return entry


def upsert_channel(
    platform: str,
    raw_url_or_handle: str,
    series_format: str = 'default',
    *,
    niche: str = 'horror',
    channels_path: Path = DEFAULT_CHANNELS,
) -> tuple[dict, Path]:
    entry = normalize_channel(platform, raw_url_or_handle, series_format, niche=niche)
    data = load_channels(channels_path)
    items = list(data.get('channels') or [])
    for i, prev in enumerate(items):
        if prev.get('platform') == entry['platform'] and prev.get('url') == entry['url']:
            if prev.get('channel_id') and not entry.get('channel_id'):
                entry['channel_id'] = prev['channel_id']
            items[i] = entry
            break
    else:
        items.append(entry)
    data['channels'] = items
    saved = save_channels(data, channels_path)
    return entry, saved


def remove_channel(
    platform: str,
    url_or_handle: str = '',
    *,
    channels_path: Path = DEFAULT_CHANNELS,
) -> int:
    plat = platform.strip().lower()
    data = load_channels(channels_path)
    target = url_or_handle.strip().lower()
    kept = []
    removed = 0
    for item in data.get('channels') or []:
        match_plat = item.get('platform') == plat
        match_ref = not target or target in (
            str(item.get('url', '')).lower(),
            str(item.get('handle', '')).lower(),
            str(item.get('handle', '')).lstrip('@').lower(),
        )
        if match_plat and match_ref:
            removed += 1
        else:
            kept.append(item)
    data['channels'] = kept
    save_channels(data, channels_path)
    return removed


def setup_channels_interactive(
    *,
    channels_path: Path = DEFAULT_CHANNELS,
    input_fn=input,
    print_fn=print,
) -> dict:
    """Prompt a new user for their own private channels and save them locally (git-ignored)."""
    print_fn('Private channel setup (saved locally to work/channels.json, never committed to Git).')
    print_fn('Enter a handle (e.g. @yourchannel) or https:// URL. Press Enter to skip a platform.')
    default_niche = (input_fn('Default content niche [horror]: ') or '').strip().lower() or 'horror'
    default_fmt = (input_fn('Default series format lane [default]: ') or '').strip() or 'default'
    added = []
    for plat, prompt in (
        ('youtube', 'YouTube channel URL or @handle (optional): '),
        ('tiktok', 'TikTok @handle or URL (optional): '),
        ('instagram', 'Instagram @handle or URL (optional): '),
    ):
        raw = (input_fn(prompt) or '').strip()
        if not raw:
            continue
        fmt = (input_fn(f'  Series format for {plat} [{default_fmt}]: ') or '').strip() or default_fmt
        entry, _ = upsert_channel(plat, raw, fmt, niche=default_niche, channels_path=channels_path)
        added.append(entry)
    if added:
        print_fn(f'Saved {len(added)} channel(s) to {channels_path} (private, git-ignored).')
    else:
        print_fn(f'No channels added yet. Run setup again or use: studio.cmd src/channel_sync.py add --platform youtube --url @handle')
    return load_channels(channels_path)


def _parse_compact_count(raw: str | int | float | None) -> int:
    if isinstance(raw, (int, float)):
        return max(0, int(raw))
    text = str(raw or '').replace(',', '').strip().upper()
    m = re.search(r'(\d+(?:\.\d+)?)\s*(THOUSAND|MILLION|BILLION|[KMB])?\b', text)
    if not m:
        return 0
    num = float(m.group(1))
    mult = {
        'K': 1_000, 'THOUSAND': 1_000,
        'M': 1_000_000, 'MILLION': 1_000_000,
        'B': 1_000_000_000, 'BILLION': 1_000_000_000,
    }.get(m.group(2) or '', 1)
    return int(round(num * mult))


def _iso_from_unix(ts: int | float | str | None) -> str:
    try:
        val = float(ts or 0)
        if val <= 0:
            return ''
        return datetime.fromtimestamp(val, tz=timezone.utc).strftime('%Y-%m-%d')
    except (ValueError, OSError, OverflowError):
        return ''


def parse_youtube_channel_id(html: str) -> str:
    """Extract a UC... channel ID from YouTube channel HTML."""
    for pat in (
        r'"externalId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"',
        r'channel_id=(UC[A-Za-z0-9_-]{20,})',
        r'"channelId"\s*:\s*"(UC[A-Za-z0-9_-]{20,})"',
    ):
        m = re.search(pat, html or '')
        if m:
            return m.group(1)
    return ''


def parse_youtube_rss(xml_text: str) -> list[dict]:
    """Parse YouTube's public Atom RSS feed into normalized post dicts."""
    ns = {
        'atom': 'http://www.w3.org/2005/Atom',
        'yt': 'http://www.youtube.com/xml/schemas/2015',
        'media': 'http://search.yahoo.com/mrss/',
    }
    root = ET.fromstring(xml_text)
    posts = []
    for entry in root.findall('atom:entry', ns):
        title = (entry.findtext('atom:title', '', ns) or '').strip()
        if not title:
            continue
        vid = (entry.findtext('yt:videoId', '', ns) or '').strip()
        pub = (entry.findtext('atom:published', '', ns) or '').strip()[:10]
        link_el = entry.find('atom:link', ns)
        url = link_el.attrib.get('href', '') if link_el is not None else ''
        views = 0
        group = entry.find('media:group', ns)
        if group is not None:
            comm = group.find('media:community', ns)
            if comm is not None:
                stats = comm.find('media:statistics', ns)
                if stats is not None:
                    views = _parse_compact_count(stats.attrib.get('views', 0))
        kind = 'short' if '/shorts/' in url else 'short'
        posts.append({
            'title': title,
            'views': views,
            'date': pub,
            'url': url,
            'video_id': vid,
            'duration': 0.0,
            'kind': kind,
        })
    return posts


def _extract_json_object(text: str, marker: str) -> dict | None:
    idx = text.find(marker)
    if idx < 0:
        return None
    brace = text.find('{', idx + len(marker))
    if brace < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for pos in range(brace, len(text)):
        ch = text[pos]
        if in_str:
            if esc:
                esc = False
            elif ch == '\\':
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == '{':
                depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[brace:pos + 1])
                    except json.JSONDecodeError:
                        return None
    return None


def _parse_duration_text(raw: str) -> float:
    parts = [p for p in str(raw or '').strip().split(':') if p.isdigit()]
    if not parts:
        return 0.0
    total = 0
    for p in parts:
        total = total * 60 + int(p)
    return float(total)


def parse_youtube_initial_data(html: str) -> list[dict]:
    """Best-effort fallback parser for YouTube ytInitialData videos/Shorts renderers."""
    data = _extract_json_object(html or '', 'var ytInitialData =') or _extract_json_object(html or '', 'ytInitialData =')
    if not data:
        return []
    posts: list[dict] = []
    seen: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            if 'videoRenderer' in node and isinstance(node['videoRenderer'], dict):
                vr = node['videoRenderer']
                vid = str(vr.get('videoId', ''))
                title_obj = vr.get('title', {})
                title = (
                    title_obj.get('simpleText')
                    or ''.join(r.get('text', '') for r in title_obj.get('runs', []))
                ).strip()
                view_obj = vr.get('viewCountText', {})
                view_raw = view_obj.get('simpleText') or ''.join(r.get('text', '') for r in view_obj.get('runs', []))
                dur_raw = (vr.get('lengthText') or {}).get('simpleText', '')
                dur = _parse_duration_text(dur_raw)
                if title and vid and vid not in seen:
                    seen.add(vid)
                    posts.append({
                        'title': title,
                        'views': _parse_compact_count(view_raw),
                        'date': '',
                        'url': f'https://www.youtube.com/watch?v={vid}',
                        'video_id': vid,
                        'duration': dur,
                        'kind': 'longform' if dur >= 480.0 else 'short',
                    })
            if 'reelItemRenderer' in node and isinstance(node['reelItemRenderer'], dict):
                rr = node['reelItemRenderer']
                vid = str(rr.get('videoId', ''))
                title = str((rr.get('headline') or {}).get('simpleText', '')).strip()
                view_raw = str((rr.get('viewCountText') or {}).get('simpleText', ''))
                if title and vid and vid not in seen:
                    seen.add(vid)
                    posts.append({
                        'title': title,
                        'views': _parse_compact_count(view_raw),
                        'date': '',
                        'url': f'https://www.youtube.com/shorts/{vid}',
                        'video_id': vid,
                        'duration': 0.0,
                        'kind': 'short',
                    })
            if 'shortsLockupViewModel' in node and isinstance(node['shortsLockupViewModel'], dict):
                sv = node['shortsLockupViewModel']
                vid = str(
                    (((sv.get('onTap') or {}).get('innertubeCommand') or {}).get('reelWatchEndpoint') or {}).get('videoId')
                    or str(sv.get('entityId') or '').removeprefix('shorts-shelf-item-')
                ).strip()
                meta = sv.get('overlayMetadata') or {}
                title = str((meta.get('primaryText') or {}).get('content') or '').strip()
                view_raw = str((meta.get('secondaryText') or {}).get('content') or '').strip()
                acc = str(sv.get('accessibilityText') or '').strip()
                if not title and acc:
                    title = re.sub(r',\s*[\d.,]+\s*(?:thousand|million|billion|[KMB])?\s*views?.*$', '', acc, flags=re.I).strip()
                if not view_raw and acc:
                    m_acc = re.search(r'([\d.,]+\s*(?:thousand|million|billion|[KMB])?)\s*views?', acc, flags=re.I)
                    view_raw = m_acc.group(1) if m_acc else ''
                if title and vid and vid not in seen:
                    seen.add(vid)
                    posts.append({
                        'title': title,
                        'views': _parse_compact_count(view_raw),
                        'date': '',
                        'url': f'https://www.youtube.com/shorts/{vid}',
                        'video_id': vid,
                        'duration': 0.0,
                        'kind': 'short',
                    })
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(data)
    return posts


def _is_gated_html(html: str) -> bool:
    low = (html or '').lower()
    markers = (
        'verify you are human',
        'captcha',
        'cf-challenge',
        'loginpage',
        'accounts/login',
        'please log in',
        'security check',
    )
    return any(m in low for m in markers)


def parse_tiktok_profile_html(html: str) -> tuple[list[dict], str]:
    """Parse public TikTok profile HTML JSON without bypassing challenges. Returns (posts, status)."""
    if not html:
        return [], 'empty'
    if _is_gated_html(html) and 'ItemModule' not in html and '__UNIVERSAL_DATA_FOR_REHYDRATION__' not in html:
        return [], 'gated'

    m = re.search(r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
    if m:
        try:
            blob = json.loads(m.group(1))
        except json.JSONDecodeError:
            blob = None
        if isinstance(blob, dict):
            posts = _extract_tiktok_items(blob)
            if posts:
                return posts, 'ok'

    m2 = re.search(r'<script[^>]+id="SIGI_STATE"[^>]*>(.*?)</script>', html, re.S)
    if m2:
        try:
            blob = json.loads(m2.group(1))
        except json.JSONDecodeError:
            blob = None
        if isinstance(blob, dict):
            posts = _extract_tiktok_items(blob)
            if posts:
                return posts, 'ok'

    return [], 'gated' if _is_gated_html(html) else 'no_data'


def _extract_tiktok_items(blob: dict) -> list[dict]:
    posts: list[dict] = []
    seen: set[str] = set()

    item_mod = blob.get('ItemModule')
    if isinstance(item_mod, dict):
        for vid, item in item_mod.items():
            if not isinstance(item, dict) or vid in seen:
                continue
            seen.add(vid)
            stats = item.get('stats') or {}
            video = item.get('video') or {}
            title = str(item.get('desc') or vid).strip()
            posts.append({
                'title': title,
                'views': _parse_compact_count(stats.get('playCount', 0)),
                'date': _iso_from_unix(item.get('createTime')),
                'duration': float(video.get('duration') or 0),
                'kind': 'short',
                'video_id': str(vid),
            })

    scope = blob.get('__DEFAULT_SCOPE__')
    if isinstance(scope, dict):
        def walk(node):
            if isinstance(node, dict):
                vid = node.get('id')
                stats = node.get('stats')
                if isinstance(vid, str) and isinstance(stats, dict) and 'playCount' in stats and vid not in seen:
                    seen.add(vid)
                    video = node.get('video') or {}
                    title = str(node.get('desc') or vid).strip()
                    posts.append({
                        'title': title,
                        'views': _parse_compact_count(stats.get('playCount', 0)),
                        'date': _iso_from_unix(node.get('createTime')),
                        'duration': float(video.get('duration') or 0),
                        'kind': 'short',
                        'video_id': vid,
                    })
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(scope)

    return posts


def parse_instagram_profile_html(html: str) -> tuple[list[dict], str]:
    """Parse public Instagram profile metadata without bypassing login walls. Returns (posts, status)."""
    if not html:
        return [], 'empty'
    if _is_gated_html(html) and 'edge_owner_to_timeline_media' not in html and 'video_view_count' not in html:
        return [], 'gated'

    posts: list[dict] = []
    seen: set[str] = set()
    for pat in (
        r'window\._sharedData\s*=\s*(\{.*?\});</script>',
        r'<script[^>]+type="application/json"[^>]*>(.*?edge_owner_to_timeline_media.*?)</script>',
    ):
        for m in re.finditer(pat, html, re.S):
            try:
                blob = json.loads(m.group(1))
            except json.JSONDecodeError:
                continue
            def walk(node):
                if isinstance(node, dict):
                    edges = node.get('edge_owner_to_timeline_media', {}).get('edges') if isinstance(node.get('edge_owner_to_timeline_media'), dict) else None
                    if isinstance(edges, list):
                        for edge in edges:
                            n = edge.get('node') if isinstance(edge, dict) else None
                            if not isinstance(n, dict):
                                continue
                            code = str(n.get('shortcode') or n.get('id') or '')
                            if not code or code in seen:
                                continue
                            views = _parse_compact_count(n.get('video_view_count') or n.get('video_play_count') or 0)
                            if views <= 0 and not n.get('is_video'):
                                continue
                            seen.add(code)
                            cap_edges = (n.get('edge_media_to_caption') or {}).get('edges') or []
                            cap = ''
                            if cap_edges and isinstance(cap_edges[0], dict):
                                cap = str((cap_edges[0].get('node') or {}).get('text') or '')
                            title = (cap.splitlines()[0] if cap else code).strip()[:120]
                            posts.append({
                                'title': title,
                                'views': views,
                                'date': _iso_from_unix(n.get('taken_at_timestamp')),
                                'duration': float(n.get('video_duration') or 0),
                                'kind': 'short',
                                'video_id': code,
                            })
                    for v in node.values():
                        walk(v)
                elif isinstance(node, list):
                    for v in node:
                        walk(v)
            walk(blob)
    if posts:
        return posts, 'ok'
    return [], 'gated' if _is_gated_html(html) else 'no_data'


def _default_fetch(url: str) -> str:
    resp = requests.get(url, headers={'User-Agent': _UA, 'Accept-Language': 'en-US,en;q=0.9'}, timeout=_TIMEOUT)
    resp.raise_for_status()
    return resp.text


def _pull_tiktok_api(
    handle: str,
    *,
    requester=None,
    account_lookup=None,
    profile_path: Path | None = None,
    dry_run: bool = False,
) -> tuple[list[dict], str, str] | None:
    """Pull TikTok post stats via the official Display API (`video.list`) when an account is connected."""
    try:
        import social_accounts
    except Exception:
        return None
    lookup = account_lookup or social_accounts.find_connected_account
    conn = lookup('tiktok', handle)
    if not conn:
        return None
    summary, sec = conn
    token = sec.get('access_token', '')
    if not token:
        return None
    req = requester or social_accounts.api_request
    url = (
        'https://open.tiktokapis.com/v2/video/list/'
        '?fields=id,title,create_time,duration,view_count,like_count,comment_count,share_count'
    )
    status, _, raw = req(
        'POST',
        url,
        'tiktok',
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json; charset=UTF-8',
        },
        body=json.dumps({'max_count': 20}).encode('utf-8'),
    )
    if status == 401 and sec.get('refresh_token') and account_lookup is None:
        try:
            social_accounts.refresh_token(summary['id'])
            conn = lookup('tiktok', handle)
            if conn and conn[1].get('access_token'):
                status, _, raw = req(
                    'POST',
                    url,
                    'tiktok',
                    headers={
                        'Authorization': f"Bearer {conn[1]['access_token']}",
                        'Content-Type': 'application/json; charset=UTF-8',
                    },
                    body=json.dumps({'max_count': 20}).encode('utf-8'),
                )
        except ValueError:
            pass
    if not 200 <= status < 300:
        return [], 'api_error', (
            f'TikTok Display API returned HTTP {status}. Confirm the `video.list` scope is enabled '
            'and reconnect the account in Social Accounts.'
        )
    try:
        payload = json.loads(raw.decode('utf-8', errors='replace')) if isinstance(raw, (bytes, bytearray)) else json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return [], 'api_error', 'TikTok Display API returned invalid JSON.'
    videos = (payload.get('data') or {}).get('videos') or []
    posts: list[dict] = []
    for item in videos:
        if not isinstance(item, dict):
            continue
        vid = str(item.get('id') or '')
        title = str(item.get('title') or item.get('video_description') or vid).strip()[:160]
        if not title:
            continue
        posts.append({
            'title': title,
            'views': _parse_compact_count(item.get('view_count', 0)),
            'likes': _parse_compact_count(item.get('like_count', 0)),
            'comments': _parse_compact_count(item.get('comment_count', 0)),
            'shares': _parse_compact_count(item.get('share_count', 0)),
            'date': _iso_from_unix(item.get('create_time')),
            'duration': float(item.get('duration') or 0),
            'kind': 'short',
            'video_id': vid,
        })
    # Best-effort follower snapshot via `user.info.stats` (never fails video pull if scope isn't granted)
    stats_note = ''
    if not dry_run and profile_path is not None:
        active_tok = (conn[1].get('access_token') if conn else '') or token
        try:
            s_st, _, s_raw = req(
                'GET',
                'https://open.tiktokapis.com/v2/user/info/?fields=follower_count,following_count,likes_count,video_count',
                'tiktok',
                headers={'Authorization': f'Bearer {active_tok}'},
            )
            if 200 <= s_st < 300:
                s_payload = json.loads(s_raw.decode('utf-8', errors='replace')) if isinstance(s_raw, (bytes, bytearray)) else json.loads(s_raw)
                u = ((s_payload.get('data') or {}).get('user')) or {}
                if 'follower_count' in u and u.get('follower_count') is not None:
                    f_cnt = int(u.get('follower_count') or 0)
                    channel_metrics.log_follower_snapshot(
                        'tiktok',
                        f_cnt,
                        likes_total=int(u.get('likes_count') or 0),
                        video_count=int(u.get('video_count') or 0),
                        profile_path=profile_path,
                    )
                    stats_note = f' Followers: {f_cnt:,}.'
        except Exception:
            pass
    return posts, 'ok', f'Fetched {len(posts)} TikTok post(s) via official Display API.{stats_note}'


def _pull_instagram_api(handle: str, *, requester=None, account_lookup=None) -> tuple[list[dict], str, str] | None:
    """Pull Instagram Reels/video stats via the official Graph API when an account is connected."""
    try:
        import social_accounts
    except Exception:
        return None
    lookup = account_lookup or social_accounts.find_connected_account
    conn = lookup('instagram', handle)
    if not conn:
        return None
    summary, sec = conn
    token = sec.get('access_token', '')
    ig_user_id = str((summary.get('extra') or {}).get('ig_user_id') or summary.get('account_id') or '').strip()
    if not token or not ig_user_id:
        return None
    req = requester or social_accounts.api_request
    media_url = (
        f'https://graph.facebook.com/v22.0/{ig_user_id}/media'
        f'?fields=id,caption,timestamp,like_count,comments_count,media_type&limit=20&access_token={token}'
    )
    status, _, raw = req('GET', media_url, 'instagram')
    if not 200 <= status < 300:
        return [], 'api_error', (
            f'Instagram Graph API returned HTTP {status}. Confirm `instagram_basic` and '
            '`instagram_manage_insights` scopes and reconnect in Social Accounts.'
        )
    try:
        payload = json.loads(raw.decode('utf-8', errors='replace')) if isinstance(raw, (bytes, bytearray)) else json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return [], 'api_error', 'Instagram Graph API returned invalid JSON.'

    posts: list[dict] = []
    for item in payload.get('data') or []:
        if not isinstance(item, dict):
            continue
        mtype = str(item.get('media_type') or '').upper()
        if mtype and mtype not in ('VIDEO', 'REELS'):
            continue
        mid = str(item.get('id') or '')
        if not mid:
            continue
        cap = str(item.get('caption') or '').strip()
        title = (cap.splitlines()[0] if cap else mid).strip()[:160]
        views = 0
        shares = 0
        ins_url = (
            f'https://graph.facebook.com/v22.0/{mid}/insights'
            f'?metric=views,plays,shares&access_token={token}'
        )
        try:
            i_status, _, i_raw = req('GET', ins_url, 'instagram')
            if 200 <= i_status < 300:
                ins_data = json.loads(i_raw.decode('utf-8', errors='replace')) if isinstance(i_raw, (bytes, bytearray)) else json.loads(i_raw)
                metrics = {}
                for row in ins_data.get('data') or []:
                    vals = row.get('values') or []
                    if isinstance(row, dict) and vals and isinstance(vals[0], dict):
                        metrics[row.get('name')] = _parse_compact_count(vals[0].get('value', 0))
                views = metrics.get('views') or metrics.get('plays') or 0
                shares = metrics.get('shares') or 0
        except Exception:
            pass
        posts.append({
            'title': title,
            'views': views,
            'likes': _parse_compact_count(item.get('like_count', 0)),
            'comments': _parse_compact_count(item.get('comments_count', 0)),
            'shares': shares,
            'date': str(item.get('timestamp') or '')[:10],
            'duration': 0.0,
            'kind': 'short',
            'video_id': mid,
        })
    return posts, 'ok', f'Fetched {len(posts)} Instagram Reel(s) via official Graph API.'


def _pull_channel(channel: dict, fetch, channels_data: dict) -> tuple[list[dict], str, str]:
    """Return (posts, status, message) for one channel record."""
    plat = channel['platform']
    url = channel['url']
    if plat == 'youtube':
        cid = channel.get('channel_id', '')
        html = ''
        if not cid:
            html = fetch(url)
            cid = parse_youtube_channel_id(html)
            if cid:
                channel['channel_id'] = cid
        rss_note = ''
        if cid:
            rss_url = f'https://www.youtube.com/feeds/videos.xml?channel_id={cid}'
            try:
                posts = parse_youtube_rss(fetch(rss_url))
                if posts:
                    return posts, 'ok', f'Fetched {len(posts)} post(s) via YouTube RSS.'
            except Exception as exc:
                rss_note = f' (RSS unavailable: {type(exc).__name__})'
        # Fallback to public /shorts and /videos ytInitialData when RSS returns 503 or empty.
        combined: list[dict] = []
        seen_ids: set[str] = set()
        base = url.rstrip('/')
        for tab_url in (f'{base}/shorts', f'{base}/videos', url):
            try:
                page_html = html if (tab_url == url and html) else fetch(tab_url)
            except Exception:
                continue
            for item in parse_youtube_initial_data(page_html):
                vid = item.get('video_id') or item.get('title')
                if vid not in seen_ids:
                    seen_ids.add(vid)
                    combined.append(item)
            if combined and tab_url.endswith('/videos'):
                break
        if combined:
            return combined, 'ok', f'Fetched {len(combined)} post(s) via YouTube public page{rss_note}.'
        return [], 'no_data', f'No public YouTube videos parsed from {url}{rss_note}.'

    if plat == 'tiktok':
        if fetch is _default_fetch:
            api_res = _pull_tiktok_api(
                channel.get('handle', ''),
                profile_path=channel_metrics.DEFAULT_PROFILE if 'profile_path' not in channel else channel['profile_path'],
                dry_run=bool(channel.get('_dry_run', False)),
            )
            if api_res is not None:
                return api_res
        html = fetch(url)
        posts, status = parse_tiktok_profile_html(html)
        if status == 'gated':
            return [], 'gated', (
                f'TikTok gated automated access for {url}. '
                'Connect TikTok in Social Accounts (Display API `video.list`) for automatic pulls, '
                'or use `channel_sync.py import --platform tiktok --file export.csv`.'
            )
        if posts:
            return posts, 'ok', f'Fetched {len(posts)} TikTok post(s).'
        return [], status, f'No public TikTok posts parsed from {url} ({status}).'

    if plat == 'instagram':
        if fetch is _default_fetch:
            api_res = _pull_instagram_api(channel.get('handle', ''))
            if api_res is not None:
                return api_res
        html = fetch(url)
        posts, status = parse_instagram_profile_html(html)
        if status == 'gated':
            return [], 'gated', (
                f'Instagram login wall encountered for {url}. '
                'Connect Instagram in Social Accounts (Graph API `instagram_manage_insights`) for automatic pulls, '
                'or use `channel_sync.py import --platform instagram --file export.csv`.'
            )
        if posts:
            return posts, 'ok', f'Fetched {len(posts)} Instagram Reel(s).'
        return [], status, f'No public Instagram Reels parsed from {url} ({status}).'

    return [], 'error', f'Unsupported platform: {plat}'


def pull_all(
    *,
    channels_path: Path = DEFAULT_CHANNELS,
    profile_path: Path = channel_metrics.DEFAULT_PROFILE,
    history_path: Path = DEFAULT_HISTORY,
    platform: str = 'all',
    dry_run: bool = False,
    fetcher=None,
) -> dict:
    """Pull stats for enabled private channels and upsert them into work/channel-profile.json."""
    data = load_channels(channels_path)
    enabled = [
        c for c in data.get('channels') or []
        if c.get('enabled', True) and (platform == 'all' or c.get('platform') == platform)
    ]
    if not enabled:
        if fetcher is None and sys.stdin.isatty():
            data = setup_channels_interactive(channels_path=channels_path)
            enabled = [
                c for c in data.get('channels') or []
                if c.get('enabled', True) and (platform == 'all' or c.get('platform') == platform)
            ]
        if not enabled:
            return {
                'timestamp': _now_iso(),
                'needs_setup': True,
                'updated': 0,
                'skipped': 0,
                'warnings': ['No channels configured yet. Run: studio.cmd src/channel_sync.py setup'],
                'channels': [],
            }

    fetch = fetcher or _default_fetch
    updated = 0
    skipped = 0
    warnings: list[str] = []
    results: list[dict] = []
    ids_dirty = False

    for ch in enabled:
        before_cid = ch.get('channel_id', '')
        try:
            call_ch = {**ch, 'profile_path': profile_path, '_dry_run': dry_run}
            posts, status, msg = _pull_channel(call_ch, fetch, data)
            if call_ch.get('channel_id') and call_ch.get('channel_id') != ch.get('channel_id'):
                ch['channel_id'] = call_ch['channel_id']
        except Exception as exc:
            posts, status, msg = [], 'error', f"{ch['platform']} ({ch['handle']}): {exc}"
        if ch.get('channel_id', '') != before_cid:
            ids_dirty = True
        if status != 'ok':
            warnings.append(msg)
        logged = 0
        for p in posts:
            title = (p.get('title') or '').strip()
            if not title:
                skipped += 1
                continue
            if not dry_run:
                channel_metrics.log_post(
                    platform=ch['platform'],
                    title=title,
                    views=int(p.get('views', 0)),
                    series_format=p.get('series_format') or ch.get('series_format') or 'default',
                    duration=float(p.get('duration', 0.0)),
                    kind=p.get('kind', 'short'),
                    post_date=p.get('date', ''),
                    slug=p.get('slug', ''),
                    profile_path=profile_path,
                )
            logged += 1
            updated += 1
        results.append({
            'platform': ch['platform'],
            'handle': ch['handle'],
            'url': ch['url'],
            'status': status,
            'count': logged,
            'message': msg,
        })

    if ids_dirty and not dry_run:
        save_channels(data, channels_path)

    summary = {
        'timestamp': _now_iso(),
        'needs_setup': False,
        'dry_run': dry_run,
        'updated': updated,
        'skipped': skipped,
        'warnings': warnings,
        'channels': results,
    }
    if not dry_run:
        append_history(summary, history_path)
    return summary


_TITLE_ALIASES = ('title', 'video title', 'post title', 'caption', 'description', 'name')
_VIEW_ALIASES = ('views', 'video views', 'total views', 'plays', 'play count', 'impressions')
_DURATION_ALIASES = ('duration', 'video duration', 'length')
_DATE_ALIASES = ('date', 'date posted', 'post date', 'publish date', 'created')
_FORMAT_ALIASES = ('series_format', 'format', 'series')


def _pick_field(lower_row: dict, aliases: tuple[str, ...], default=''):
    for key in aliases:
        val = lower_row.get(key)
        if val is not None and str(val).strip() != '':
            return val
    return default


def _import_csv_rows(plat: str, rows: list[dict], series_format: str, profile_path: Path) -> dict:
    if not rows:
        return {'kind': 'empty', 'count': 0}
    headers = {str(k or '').strip().lower() for k in rows[0].keys()}
    has_title = any(a in headers for a in _TITLE_ALIASES)
    is_followers = ('date' in headers and any(k in headers for k in ('followers', 'total followers', 'follower count')) and not has_title and 'video views' not in headers)
    is_overview = ('date' in headers and 'video views' in headers and not has_title)

    if is_followers:
        count = 0
        for row in rows:
            lr = {str(k or '').strip().lower(): v for k, v in row.items()}
            d = str(lr.get('date') or '').strip()[:10]
            if not d:
                continue
            val = lr.get('followers') or lr.get('total followers') or lr.get('follower count') or 0
            f_cnt = _parse_compact_count(val)
            channel_metrics.log_follower_snapshot(plat, f_cnt, snapshot_date=d, profile_path=profile_path)
            count += 1
        return {'kind': 'followers', 'count': count}

    if is_overview:
        daily = []
        tot_views = tot_likes = tot_comments = tot_shares = tot_profile = active_days = 0
        for row in rows:
            lr = {str(k or '').strip().lower(): v for k, v in row.items()}
            d = str(lr.get('date') or '').strip()
            if not d:
                continue
            vv = _parse_compact_count(lr.get('video views', 0))
            pv = _parse_compact_count(lr.get('profile views', 0))
            lk = _parse_compact_count(lr.get('likes', 0))
            cm = _parse_compact_count(lr.get('comments', 0))
            sh = _parse_compact_count(lr.get('shares', 0))
            if vv > 0:
                active_days += 1
            tot_views += vv
            tot_profile += pv
            tot_likes += lk
            tot_comments += cm
            tot_shares += sh
            daily.append({
                'date': d, 'video_views': vv, 'profile_views': pv,
                'likes': lk, 'comments': cm, 'shares': sh,
            })
        prof = channel_metrics.load_profile(profile_path)
        overviews = prof.get('daily_overview') if isinstance(prof.get('daily_overview'), dict) else {}
        like_rate = round((tot_likes / tot_views) * 100, 2) if tot_views > 0 else 0.0
        overviews[plat] = {
            'updated_at': _now_iso(),
            'days': len(daily),
            'active_days': active_days,
            'total_views': tot_views,
            'total_profile_views': tot_profile,
            'total_likes': tot_likes,
            'total_comments': tot_comments,
            'total_shares': tot_shares,
            'like_rate_pct': like_rate,
            'rows': daily,
        }
        prof['daily_overview'] = overviews
        channel_metrics.save_profile(prof, profile_path)
        return {
            'kind': 'overview',
            'count': len(daily),
            'days': len(daily),
            'active_days': active_days,
            'total_views': tot_views,
            'total_likes': tot_likes,
            'total_comments': tot_comments,
            'total_shares': tot_shares,
            'like_rate_pct': like_rate,
        }

    count = 0
    for row in rows:
        lr = {str(k or '').strip().lower(): v for k, v in row.items()}
        title = str(_pick_field(lr, _TITLE_ALIASES, '')).strip()
        if not title:
            continue
        raw_dur = str(_pick_field(lr, _DURATION_ALIASES, '') or '').strip()
        dur = _parse_duration_text(raw_dur) if ':' in raw_dur else float(raw_dur or 0.0)
        kind_raw = str(lr.get('kind') or 'short').strip().lower()
        channel_metrics.log_post(
            platform=plat,
            title=title,
            views=_parse_compact_count(_pick_field(lr, _VIEW_ALIASES, 0)),
            series_format=str(_pick_field(lr, _FORMAT_ALIASES, series_format or 'default')).strip() or 'default',
            duration=dur,
            kind=kind_raw if kind_raw in ('short', 'longform') else 'short',
            post_date=str(_pick_field(lr, _DATE_ALIASES, '')).strip(),
            slug=str(lr.get('slug') or '').strip(),
            profile_path=profile_path,
        )
        count += 1
    return {'kind': 'posts', 'count': count}


def import_bytes(
    platform: str,
    filename: str,
    raw_bytes: bytes,
    series_format: str = 'default',
    *,
    profile_path: Path = channel_metrics.DEFAULT_PROFILE,
) -> dict:
    """Import exported CSV, JSON, or TikTok Studio ZIP bytes into work/channel-profile.json."""
    plat = platform.strip().lower()
    if plat not in VALID_PLATFORMS:
        raise ValueError(f'Unsupported platform {platform!r}; choose from {", ".join(VALID_PLATFORMS)}')
    suffix = Path(filename or 'export.csv').suffix.lower()
    if suffix == '.json':
        raw = json.loads(raw_bytes.decode('utf-8-sig'))
        if isinstance(raw, dict):
            raw = raw.get('posts', [])
        if not isinstance(raw, list):
            raise ValueError('JSON import must be a list of posts or {"posts": [...]}.')
        return _import_csv_rows(plat, raw, series_format, profile_path)
    if suffix == '.zip':
        results = []
        with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
            for name in zf.namelist():
                if name.startswith('__MACOSX/') or not name.lower().endswith('.csv'):
                    continue
                text = zf.read(name).decode('utf-8-sig', errors='replace')
                rows = list(csv.DictReader(io.StringIO(text)))
                res = _import_csv_rows(plat, rows, series_format, profile_path)
                res['file'] = name
                results.append(res)
        if not results:
            raise ValueError('ZIP archive contained no CSV files.')
        primary = next((r for r in results if r['kind'] == 'posts' and r['count'] > 0), results[0])
        return {**primary, 'files': results}
    text = raw_bytes.decode('utf-8-sig', errors='replace')
    rows = list(csv.DictReader(io.StringIO(text)))
    return _import_csv_rows(plat, rows, series_format, profile_path)


def import_posts(
    platform: str,
    file_path: Path,
    series_format: str = 'default',
    *,
    profile_path: Path = channel_metrics.DEFAULT_PROFILE,
) -> int:
    """Import exported post metrics from CSV, JSON, or TikTok Studio ZIP into work/channel-profile.json."""
    res = import_bytes(
        platform,
        file_path.name,
        file_path.read_bytes(),
        series_format,
        profile_path=profile_path,
    )
    return int(res.get('count', 0))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--channels', type=Path, default=DEFAULT_CHANNELS, help='Override work/channels.json path')
    parser.add_argument('--profile', type=Path, default=channel_metrics.DEFAULT_PROFILE, help='Override channel-profile.json path')
    parser.add_argument('--history', type=Path, default=DEFAULT_HISTORY, help='Override sync history JSONL path')
    sub = parser.add_subparsers(dest='command')

    sub.add_parser('setup', help='Interactively add your own private channels')

    p_add = sub.add_parser('add', help='Add or update one private channel')
    p_add.add_argument('--platform', required=True, choices=VALID_PLATFORMS)
    p_add.add_argument('--url', required=True, help='Channel https:// URL or @handle')
    p_add.add_argument('--niche', default='horror', help='Content niche (e.g. horror, comedy, true-story)')
    p_add.add_argument('--format', default='default', dest='series_format', help='Default series format lane')

    sub.add_parser('list', help='List configured private channels')

    p_rm = sub.add_parser('remove', help='Remove a configured private channel')
    p_rm.add_argument('--platform', required=True, choices=VALID_PLATFORMS)
    p_rm.add_argument('--url', default='', help='Optional handle or URL filter')

    p_pull = sub.add_parser('pull', help='Pull daily performance stats into work/channel-profile.json')
    p_pull.add_argument('--platform', default='all', choices=('all', *VALID_PLATFORMS))
    p_pull.add_argument('--dry-run', action='store_true', help='Parse and print without saving')
    p_pull.add_argument('--json', action='store_true', dest='as_json', help='Output JSON summary')

    p_imp = sub.add_parser('import', help='Import exported CSV or JSON metrics when a platform gates HTTP access')
    p_imp.add_argument('--platform', required=True, choices=VALID_PLATFORMS)
    p_imp.add_argument('--file', required=True, type=Path, dest='file_path')
    p_imp.add_argument('--format', default='default', dest='series_format')
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or 'list'

    if cmd == 'setup':
        setup_channels_interactive(channels_path=args.channels)
        return 0
    if cmd == 'add':
        entry, saved = upsert_channel(args.platform, args.url, args.series_format, niche=args.niche, channels_path=args.channels)
        print(f"Saved [{entry['platform']}] {entry['handle']} ({entry['url']}) -> {saved}")
        return 0
    if cmd == 'list':
        items = load_channels(args.channels).get('channels') or []
        if not items:
            print('No channels configured yet. Run: studio.cmd src/channel_sync.py setup')
            return 0
        for c in items:
            state = 'enabled' if c.get('enabled', True) else 'disabled'
            print(f"  [{c['platform']:9}] {c['handle']:24} niche={c.get('niche', 'horror'):10} format={c.get('series_format', 'default'):14} {state}  {c['url']}")
        return 0
    if cmd == 'remove':
        n = remove_channel(args.platform, args.url, channels_path=args.channels)
        print(f'Removed {n} channel(s) from {args.channels}.')
        return 0
    if cmd == 'pull':
        summary = pull_all(
            channels_path=args.channels,
            profile_path=args.profile,
            history_path=args.history,
            platform=args.platform,
            dry_run=args.dry_run,
        )
        if args.as_json:
            print(json.dumps(summary, indent=2))
        else:
            if summary['needs_setup']:
                print(summary['warnings'][0])
            else:
                print(f"Channel sync ({'dry-run' if args.dry_run else 'saved'}): {summary['updated']} updated, {summary['skipped']} skipped.")
                for ch in summary['channels']:
                    print(f"  [{ch['platform']:9}] {ch['handle']:22} status={ch['status']:7} count={ch['count']}  {ch['message']}")
        return 0
    if cmd == 'import':
        n = import_posts(args.platform, args.file_path, args.series_format, profile_path=args.profile)
        print(f"Imported {n} [{args.platform}] post(s) from {args.file_path} into {args.profile}.")
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
