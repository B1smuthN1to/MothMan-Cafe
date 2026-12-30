"""Approved-only social media packaging, dry-run preview, and upload clients."""
import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
from urllib.parse import quote

import publish
from review_store import digest, read_json, write_json
import social_accounts
import stories

UPLOAD_CHUNK_SIZE = 8 * 1024 * 1024
POLL_INTERVAL_S = 2.0
MAX_POLL_ATTEMPTS = 60
TICKET_TTL_S = 600

_YT_VISIBILITIES = ('private', 'unlisted', 'public')
_TT_MODES = ('inbox_draft', 'direct_post')
_TT_PRIVACIES = ('SELF_ONLY', 'MUTUAL_FOLLOW_FRIENDS', 'FOLLOWER_OF_CREATOR', 'PUBLIC_TO_EVERYONE')
_ISO_UTC_RE = re.compile(r'^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$')

_lock = threading.RLock()
_tickets: dict[str, dict] = {}
_jobs: dict[str, dict] = {}
_job_cancels: dict[str, threading.Event] = {}


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _clean_filename(name: str, label: str) -> str:
    if not isinstance(name, str) or not name.strip():
        return ''
    clean = name.strip()
    if '/' in clean or '\\' in clean or clean in ('.', '..') or '..' in clean:
        raise ValueError(f'Invalid {label} filename.')
    return clean


def _str_list(raw) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [item.strip() for item in raw.split(',') if item.strip()]
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


def _hashtag_list(raw) -> list[str]:
    items = _str_list(raw) if isinstance(raw, list) else [x.strip() for x in re.split(r'[\s,]+', str(raw or '')) if x.strip()]
    out = []
    for tag in items:
        clean = tag if tag.startswith('#') else f'#{tag}'
        if clean not in out:
            out.append(clean)
    return out


def _append_hashtags(text: str, hashtags: list[str]) -> str:
    base = (text or '').strip()
    tags = [t for t in hashtags if t and t.lower() not in base.lower()]
    if not tags:
        return base
    suffix = ' '.join(tags)
    return f'{base}\n\n{suffix}' if base else suffix


def _require_approved_dir(story_id: str) -> tuple[stories.Episode, Path, dict]:
    """Enforce the unbreakable ready-to-publish approval and SHA-256 manifest gate."""
    ep = stories.get_episode(story_id)
    pub_dir = stories.publish_dir(story_id)
    if not pub_dir.is_dir():
        raise ValueError(
            f'Episode {ep.slug} is not in ready-to-publish/. '
            'Approve it in Review App or studio.cmd src/publish.py approve first.'
        )
    manifest = publish._read_manifest(pub_dir)
    ok, errors = publish.verify_manifest_hashes(pub_dir, manifest)
    if not ok:
        raise ValueError('Approved manifest SHA-256 verification failed: ' + '; '.join(errors))
    mp4s = [name for name in manifest.get('files', {}) if name.endswith('.mp4') and (pub_dir / name).is_file()]
    if not mp4s:
        raise ValueError(f'No approved MP4 cut found in {pub_dir}.')
    return ep, pub_dir, manifest


def default_package(ep: stories.Episode, pub_dir: Path) -> dict:
    """Build a default unified upload-package.json for an approved episode folder."""
    has_yt = (pub_dir / 'YouTube.mp4').is_file()
    has_scored = (pub_dir / 'Scored.mp4').is_file()
    has_tiktok = (pub_dir / 'TikTok.mp4').is_file()

    yt_cut = 'YouTube.mp4' if has_yt else ('Scored.mp4' if has_scored else 'TikTok.mp4')
    yt_is_short = yt_cut != 'YouTube.mp4'
    ig_cut = 'Scored.mp4' if has_scored else ('TikTok.mp4' if has_tiktok else yt_cut)
    tt_cut = 'TikTok.mp4' if has_tiktok else ('Scored.mp4' if has_scored else yt_cut)

    hook = ep.script[0][1].strip() if ep.script else ''
    chapters_file = pub_dir / 'youtube-chapters.txt'
    chapters = chapters_file.read_text(encoding='utf-8').strip() if chapters_file.is_file() else ''
    yt_desc = '\n\n'.join(part for part in (hook, chapters) if part)

    yt_thumb = 'thumbnail-youtube.png' if (pub_dir / 'thumbnail-youtube.png').is_file() else (
        'thumbnail.png' if (pub_dir / 'thumbnail.png').is_file() else ''
    )
    ig_thumb = 'thumbnail.png' if (pub_dir / 'thumbnail.png').is_file() else ''

    return {
        'schema_version': 1,
        'story_id': ep.id,
        'slug': ep.slug,
        'youtube': {
            'cut': yt_cut,
            'is_short': yt_is_short,
            'title': ep.title[:100],
            'description': yt_desc[:5000],
            'tags': [],
            'hashtags': ['#shorts'] if yt_is_short else [],
            'visibility': 'private',
            'category_id': '24',
            'made_for_kids': False,
            'thumbnail': yt_thumb,
            'schedule_at': '',
            'pinned_comment': '',
        },
        'instagram': {
            'cut': ig_cut,
            'caption': hook[:2200],
            'hashtags': [],
            'share_to_feed': True,
            'cover_timestamp_ms': 0,
            'thumbnail': ig_thumb,
            'audio_name': '',
            'schedule_at': '',
            'pinned_comment': '',
        },
        'tiktok': {
            'cut': tt_cut,
            'mode': 'inbox_draft',
            'title': (hook or ep.title)[:150],
            'hashtags': [],
            'privacy_level': 'SELF_ONLY',
            'disable_duet': False,
            'disable_stitch': False,
            'disable_comment': False,
            'cover_timestamp_ms': 0,
            'is_aigc': False,
            'sound_search_hint': '',
            'schedule_at': '',
            'pinned_comment': '',
        },
    }


def load_package(folder: Path, ep: stories.Episode | None = None) -> dict:
    """Load upload-package.json from folder, filling missing fields from defaults when ep is provided."""
    path = folder / 'upload-package.json'
    saved = read_json(path, None)
    base = default_package(ep, folder) if ep is not None else {
        'schema_version': 1,
        'youtube': {},
        'instagram': {},
        'tiktok': {},
    }
    if not isinstance(saved, dict):
        return base
    merged = dict(base)
    for k in ('schema_version', 'story_id', 'slug'):
        if k in saved:
            merged[k] = saved[k]
    for platform in social_accounts.PLATFORMS:
        section = dict(base.get(platform, {}))
        if isinstance(saved.get(platform), dict):
            section.update(saved[platform])
        merged[platform] = section
    return merged


def save_package(folder: Path, pkg: dict) -> Path:
    """Persist upload-package.json and refresh its own hash in ready-to-publish manifest if tracked."""
    path = folder / 'upload-package.json'
    write_json(path, pkg)
    manifest_path = folder / 'manifest.json'
    if manifest_path.is_file():
        manifest = publish._read_manifest(folder)
        if manifest and isinstance(manifest.get('files'), dict) and 'upload-package.json' in manifest['files']:
            manifest['files']['upload-package.json'] = {
                'size': path.stat().st_size,
                'sha256': publish._sha256(path),
            }
            manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    return path


def validate_package(pkg: dict, platform: str, pub_dir: Path, *, duration: int | float | None = None) -> dict:
    """Validate platform metadata and approved cut presence inside pub_dir."""
    if platform not in social_accounts.PLATFORMS:
        raise ValueError(f'Unsupported platform: {platform!r}')
    raw_section = pkg.get(platform) if isinstance(pkg, dict) else None
    if not isinstance(raw_section, dict):
        raise ValueError(f'Missing {platform} section in upload-package.json.')

    errors: list[str] = []
    warnings: list[str] = []
    manifest = publish._read_manifest(pub_dir)
    tracked_files = (manifest.get('files') or {}) if manifest else {}

    cut_name = ''
    try:
        cut_name = _clean_filename(raw_section.get('cut', ''), 'cut')
    except ValueError as exc:
        errors.append(str(exc))
    cut_path = pub_dir / cut_name if cut_name else None
    if not cut_name or not cut_name.endswith('.mp4'):
        errors.append('Select an approved .mp4 cut.')
        cut_path = None
    elif not cut_path.is_file():
        errors.append(f'Approved cut {cut_name} not found in {pub_dir.name}/.')
    elif tracked_files and cut_name not in tracked_files:
        errors.append(f'Cut {cut_name} is not recorded in approved manifest.json.')

    if platform == 'youtube':
        is_short = bool(raw_section.get('is_short', cut_name != 'YouTube.mp4'))
        title = str(raw_section.get('title') or '').strip()
        description = str(raw_section.get('description') or '').strip()
        tags = _str_list(raw_section.get('tags'))
        hashtags = _hashtag_list(raw_section.get('hashtags'))
        visibility = str(raw_section.get('visibility') or 'private').strip().lower()
        category_id = str(raw_section.get('category_id') or '24').strip()
        made_for_kids = bool(raw_section.get('made_for_kids', False))
        schedule_at = str(raw_section.get('schedule_at') or '').strip()
        pinned_comment = str(raw_section.get('pinned_comment') or '').strip()
        try:
            thumbnail = _clean_filename(raw_section.get('thumbnail', ''), 'thumbnail')
        except ValueError as exc:
            errors.append(str(exc))
            thumbnail = ''

        if not title:
            errors.append('YouTube title is required.')
        elif len(title) > 100:
            errors.append(f'YouTube title is {len(title)} characters (max 100).')
        elif is_short and len(title) > 60:
            warnings.append(f'YouTube Shorts title is {len(title)} characters (recommended 60 or fewer).')

        full_desc = _append_hashtags(description, hashtags)
        if len(full_desc) > 5000:
            errors.append(f'YouTube description with hashtags is {len(full_desc)} characters (max 5000).')

        tags_len = sum(len(t) for t in tags) + max(0, len(tags) - 1)
        if tags_len > 500:
            errors.append(f'YouTube tags total {tags_len} characters (max 500).')

        if visibility not in _YT_VISIBILITIES:
            errors.append(f'YouTube visibility must be one of: {", ".join(_YT_VISIBILITIES)}.')

        if schedule_at:
            if not _ISO_UTC_RE.match(schedule_at):
                errors.append('YouTube schedule_at must be an ISO-8601 timestamp (e.g. 2026-12-31T18:00:00Z).')
            if visibility != 'private':
                errors.append('YouTube scheduled uploads require visibility="private".')

        if thumbnail:
            if not (pub_dir / thumbnail).is_file():
                errors.append(f'Thumbnail {thumbnail} not found in approved folder.')
            elif is_short:
                warnings.append('YouTube Data API may reject custom thumbnails on Shorts (HTTP 403); upload will still continue.')

        if pinned_comment:
            warnings.append('YouTube Data API can post a top-level comment but cannot pin it automatically.')

        normalized = {
            'cut': cut_name,
            'is_short': is_short,
            'title': title,
            'description': description,
            'full_description': full_desc,
            'tags': tags,
            'hashtags': hashtags,
            'visibility': visibility,
            'category_id': category_id or '24',
            'made_for_kids': made_for_kids,
            'thumbnail': thumbnail,
            'schedule_at': schedule_at,
            'pinned_comment': pinned_comment,
        }

    elif platform == 'instagram':
        caption = str(raw_section.get('caption') or '').strip()
        hashtags = _hashtag_list(raw_section.get('hashtags'))
        full_caption = _append_hashtags(caption, hashtags)
        share_to_feed = bool(raw_section.get('share_to_feed', True))
        cover_ms = raw_section.get('cover_timestamp_ms', 0)
        audio_name = str(raw_section.get('audio_name') or '').strip()
        schedule_at = str(raw_section.get('schedule_at') or '').strip()
        pinned_comment = str(raw_section.get('pinned_comment') or '').strip()
        try:
            thumbnail = _clean_filename(raw_section.get('thumbnail', ''), 'thumbnail')
        except ValueError as exc:
            errors.append(str(exc))
            thumbnail = ''

        if len(full_caption) > 2200:
            errors.append(f'Instagram caption with hashtags is {len(full_caption)} characters (max 2200).')
        if schedule_at:
            errors.append('Instagram Reels API does not support native scheduling. Clear schedule_at before uploading.')
        if not isinstance(cover_ms, int) or isinstance(cover_ms, bool) or cover_ms < 0:
            errors.append('Instagram cover_timestamp_ms must be a non-negative integer.')
        if thumbnail and not (pub_dir / thumbnail).is_file():
            errors.append(f'Thumbnail {thumbnail} not found in approved folder.')
        if pinned_comment:
            warnings.append('Instagram Reels API does not automatically pin comments; post and pin manually after publish.')

        normalized = {
            'cut': cut_name,
            'caption': caption,
            'full_caption': full_caption,
            'hashtags': hashtags,
            'share_to_feed': share_to_feed,
            'cover_timestamp_ms': cover_ms if isinstance(cover_ms, int) and not isinstance(cover_ms, bool) else 0,
            'thumbnail': thumbnail,
            'audio_name': audio_name,
            'schedule_at': schedule_at,
            'pinned_comment': pinned_comment,
        }

    else:
        mode = str(raw_section.get('mode') or 'inbox_draft').strip().lower()
        title = str(raw_section.get('title') or '').strip()
        hashtags = _hashtag_list(raw_section.get('hashtags'))
        full_title = _append_hashtags(title, hashtags)
        privacy_level = str(raw_section.get('privacy_level') or 'SELF_ONLY').strip().upper()
        disable_duet = bool(raw_section.get('disable_duet', False))
        disable_stitch = bool(raw_section.get('disable_stitch', False))
        disable_comment = bool(raw_section.get('disable_comment', False))
        cover_ms = raw_section.get('cover_timestamp_ms', 0)
        is_aigc = bool(raw_section.get('is_aigc', False))
        sound_search_hint = str(raw_section.get('sound_search_hint') or '').strip()
        schedule_at = str(raw_section.get('schedule_at') or '').strip()
        pinned_comment = str(raw_section.get('pinned_comment') or '').strip()

        if mode not in _TT_MODES:
            errors.append(f'TikTok mode must be one of: {", ".join(_TT_MODES)}.')
        if len(full_title) > 2200:
            errors.append(f'TikTok title with hashtags is {len(full_title)} characters (max 2200).')
        elif len(title) > 150:
            warnings.append(f'TikTok title is {len(title)} characters (recommended 150 or fewer for feed clarity).')
        if privacy_level not in _TT_PRIVACIES:
            errors.append(f'TikTok privacy_level must be one of: {", ".join(_TT_PRIVACIES)}.')
        if schedule_at:
            errors.append('TikTok Content Posting API does not support native scheduling. Clear schedule_at or use inbox_draft.')
        if not isinstance(cover_ms, int) or isinstance(cover_ms, bool) or cover_ms < 0:
            errors.append('TikTok cover_timestamp_ms must be a non-negative integer.')
        if duration is not None and duration < 61:
            warnings.append(f'Episode duration is {duration}s (under 61s). TikTok retention and rewards favor 61s+ cuts.')
        if pinned_comment:
            warnings.append('TikTok Content Posting API cannot post or pin comments automatically.')

        normalized = {
            'cut': cut_name,
            'mode': mode,
            'title': title,
            'full_title': full_title,
            'hashtags': hashtags,
            'privacy_level': privacy_level,
            'disable_duet': disable_duet,
            'disable_stitch': disable_stitch,
            'disable_comment': disable_comment,
            'cover_timestamp_ms': cover_ms if isinstance(cover_ms, int) and not isinstance(cover_ms, bool) else 0,
            'is_aigc': is_aigc,
            'sound_search_hint': sound_search_hint,
            'schedule_at': schedule_at,
            'pinned_comment': pinned_comment,
        }

    return {
        'ok': len(errors) == 0,
        'errors': errors,
        'warnings': warnings,
        'cut_path': cut_path,
        'normalized': normalized,
    }


def _report_progress(cb, stage: str, sent: int, total: int) -> None:
    if cb:
        cb(stage, sent, total)


def _upload_youtube(
    account: dict,
    secrets_map: dict,
    cut_path: Path,
    meta: dict,
    *,
    pub_dir: Path,
    endpoints: dict | None = None,
    progress_cb=None,
    cancel=None,
) -> dict:
    token = secrets_map.get('access_token', '')
    if not token:
        raise ValueError('No YouTube access token available.')
    allow_local = endpoints is not None
    api_base = ((endpoints or {}).get('api') or social_accounts.PLATFORM_HOSTS['youtube']['api']).rstrip('/')
    upload_base = ((endpoints or {}).get('upload') or api_base).rstrip('/')

    file_size = cut_path.stat().st_size
    status_obj = {
        'privacyStatus': meta['visibility'],
        'selfDeclaredMadeForKids': meta['made_for_kids'],
    }
    if meta['schedule_at']:
        status_obj['publishAt'] = meta['schedule_at']

    init_body = {
        'snippet': {
            'title': meta['title'],
            'description': meta['full_description'],
            'tags': meta['tags'],
            'categoryId': meta['category_id'],
        },
        'status': status_obj,
    }
    _report_progress(progress_cb, 'init', 0, file_size)
    init_url = f'{upload_base}/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status'
    st, hdrs, raw = social_accounts.api_request(
        'POST',
        init_url,
        'youtube',
        headers={
            'Authorization': f'Bearer {token}',
            'Content-Type': 'application/json; charset=UTF-8',
            'X-Upload-Content-Length': str(file_size),
            'X-Upload-Content-Type': 'video/mp4',
        },
        body=json.dumps(init_body, ensure_ascii=False).encode('utf-8'),
        allow_local=allow_local,
        extra_host_suffixes=('googleapis.com',),
        cancel=cancel,
    )
    if not 200 <= st < 300:
        raise ValueError(f'YouTube upload init failed (HTTP {st}).')
    upload_uri = hdrs.get('location', '').strip()
    if not upload_uri:
        raise ValueError('YouTube resumable upload init did not return a Location header.')

    sent = 0
    final_data = {}
    with cut_path.open('rb') as f:
        while sent < file_size:
            chunk = f.read(UPLOAD_CHUNK_SIZE)
            if not chunk:
                break
            end = sent + len(chunk) - 1
            _report_progress(progress_cb, 'uploading', sent, file_size)
            c_st, _, c_raw = social_accounts.api_request(
                'PUT',
                upload_uri,
                'youtube',
                headers={
                    'Authorization': f'Bearer {token}',
                    'Content-Type': 'video/mp4',
                    'Content-Range': f'bytes {sent}-{end}/{file_size}',
                },
                body=chunk,
                allow_local=allow_local,
                extra_host_suffixes=('googleapis.com',),
                cancel=cancel,
            )
            sent = end + 1
            _report_progress(progress_cb, 'uploading', sent, file_size)
            if c_st == 308:
                continue
            if 200 <= c_st < 300:
                final_data = social_accounts._parse_json_body(c_raw, 'YouTube upload')
                break
            raise ValueError(f'YouTube chunk upload failed (HTTP {c_st}).')

    video_id = str(final_data.get('id') or '').strip()
    if not video_id:
        raise ValueError('YouTube upload completed without returning a video ID.')

    warnings: list[str] = []
    details: dict = {'visibility': meta['visibility'], 'is_short': meta['is_short']}

    if meta['thumbnail']:
        thumb_path = pub_dir / meta['thumbnail']
        if thumb_path.is_file():
            _report_progress(progress_cb, 'thumbnail', file_size, file_size)
            mime = 'image/png' if thumb_path.suffix.lower() == '.png' else 'image/jpeg'
            t_url = f'{upload_base}/upload/youtube/v3/thumbnails/set?videoId={quote(video_id, safe="")}'
            t_st, _, _ = social_accounts.api_request(
                'POST',
                t_url,
                'youtube',
                headers={'Authorization': f'Bearer {token}', 'Content-Type': mime},
                body=thumb_path.read_bytes(),
                allow_local=allow_local,
                extra_host_suffixes=('googleapis.com',),
                cancel=cancel,
            )
            if 200 <= t_st < 300:
                details['thumbnail_uploaded'] = True
            else:
                details['thumbnail_uploaded'] = False
                warnings.append(f'Thumbnail upload returned HTTP {t_st} (non-fatal; Shorts often disallow custom API thumbnails).')

    if meta['pinned_comment']:
        _report_progress(progress_cb, 'comment', file_size, file_size)
        c_url = f'{api_base}/youtube/v3/commentThreads?part=snippet'
        c_body = {
            'snippet': {
                'videoId': video_id,
                'topLevelComment': {'snippet': {'textOriginal': meta['pinned_comment']}},
            }
        }
        cm_st, _, cm_raw = social_accounts.api_request(
            'POST',
            c_url,
            'youtube',
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json; charset=UTF-8'},
            body=json.dumps(c_body, ensure_ascii=False).encode('utf-8'),
            allow_local=allow_local,
            extra_host_suffixes=('googleapis.com',),
            cancel=cancel,
        )
        if 200 <= cm_st < 300:
            cm_data = social_accounts._parse_json_body(cm_raw, 'YouTube comment')
            details['comment_id'] = cm_data.get('id', '')
            warnings.append('Top-level comment posted. Pin it manually in YouTube Studio (API cannot pin comments).')
        else:
            warnings.append(f'Comment post returned HTTP {cm_st} (non-fatal).')

    url = f'https://youtube.com/shorts/{video_id}' if meta['is_short'] else f'https://www.youtube.com/watch?v={video_id}'
    return {
        'platform': 'youtube',
        'status': 'uploaded',
        'video_id': video_id,
        'url': url,
        'cut': cut_path.name,
        'cut_sha256': publish._sha256(cut_path),
        'account_id': account['id'],
        'account_name': account['name'],
        'uploaded_at': _now_iso(),
        'warnings': warnings,
        'details': details,
    }


def _upload_instagram(
    account: dict,
    secrets_map: dict,
    cut_path: Path,
    meta: dict,
    *,
    pub_dir: Path,
    endpoints: dict | None = None,
    progress_cb=None,
    cancel=None,
) -> dict:
    token = secrets_map.get('access_token', '')
    if not token:
        raise ValueError('No Instagram access token available.')
    ig_user_id = str((account.get('extra') or {}).get('ig_user_id') or account.get('account_id') or os.environ.get('STUDIO_IG_USER_ID', '')).strip()
    if not ig_user_id:
        raise ValueError('Instagram account requires ig_user_id before uploading.')

    allow_local = endpoints is not None
    api_base = ((endpoints or {}).get('api') or social_accounts.PLATFORM_HOSTS['instagram']['api']).rstrip('/')
    upload_base = ((endpoints or {}).get('upload') or social_accounts.PLATFORM_HOSTS['instagram']['upload']).rstrip('/')
    file_size = cut_path.stat().st_size

    _report_progress(progress_cb, 'init', 0, file_size)
    container_body = {
        'media_type': 'REELS',
        'upload_type': 'resumable',
        'caption': meta['full_caption'],
        'share_to_feed': meta['share_to_feed'],
        'thumb_offset': meta['cover_timestamp_ms'],
    }
    if meta['audio_name']:
        container_body['audio_name'] = meta['audio_name']
    init_url = f'{api_base}/v22.0/{quote(ig_user_id, safe="")}/media'
    st, _, raw = social_accounts.api_request(
        'POST',
        init_url,
        'instagram',
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
        body=json.dumps(container_body, ensure_ascii=False).encode('utf-8'),
        allow_local=allow_local,
        extra_host_suffixes=('facebook.com',),
        cancel=cancel,
    )
    if not 200 <= st < 300:
        raise ValueError(f'Instagram container create failed (HTTP {st}).')
    init_data = social_accounts._parse_json_body(raw, 'Instagram container create')
    container_id = str(init_data.get('id') or '').strip()
    if not container_id:
        raise ValueError('Instagram container create did not return an id.')
    rupload_uri = str(init_data.get('uri') or f'{upload_base}/rupload_igvideo/{container_id}').strip()

    _report_progress(progress_cb, 'uploading', 0, file_size)
    u_st, _, _ = social_accounts.api_request(
        'POST',
        rupload_uri,
        'instagram',
        headers={
            'Authorization': f'OAuth {token}',
            'offset': '0',
            'file_size': str(file_size),
            'Content-Type': 'application/octet-stream',
        },
        body=cut_path.read_bytes(),
        allow_local=allow_local,
        extra_host_suffixes=('facebook.com',),
        cancel=cancel,
    )
    if not 200 <= u_st < 300:
        raise ValueError(f'Instagram binary upload failed (HTTP {u_st}).')
    _report_progress(progress_cb, 'processing', file_size, file_size)

    poll_url = f'{api_base}/v22.0/{quote(container_id, safe="")}?fields=status_code,status'
    final_status = ''
    for _ in range(MAX_POLL_ATTEMPTS):
        if cancel is not None and cancel.is_set():
            raise ValueError('Operation cancelled.')
        p_st, _, p_raw = social_accounts.api_request(
            'GET',
            poll_url,
            'instagram',
            headers={'Authorization': f'Bearer {token}'},
            allow_local=allow_local,
            extra_host_suffixes=('facebook.com',),
            cancel=cancel,
        )
        if not 200 <= p_st < 300:
            raise ValueError(f'Instagram status poll failed (HTTP {p_st}).')
        p_data = social_accounts._parse_json_body(p_raw, 'Instagram status poll')
        final_status = str(p_data.get('status_code') or '').upper()
        if final_status == 'FINISHED':
            break
        if final_status in ('ERROR', 'EXPIRED'):
            raise ValueError(f'Instagram container processing failed ({final_status}).')
        time.sleep(POLL_INTERVAL_S)
    if final_status != 'FINISHED':
        raise ValueError('Timed out waiting for Instagram container processing.')

    _report_progress(progress_cb, 'publishing', file_size, file_size)
    pub_url = f'{api_base}/v22.0/{quote(ig_user_id, safe="")}/media_publish'
    m_st, _, m_raw = social_accounts.api_request(
        'POST',
        pub_url,
        'instagram',
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json'},
        body=json.dumps({'creation_id': container_id}).encode('utf-8'),
        allow_local=allow_local,
        extra_host_suffixes=('facebook.com',),
        cancel=cancel,
    )
    if not 200 <= m_st < 300:
        raise ValueError(f'Instagram media_publish failed (HTTP {m_st}).')
    m_data = social_accounts._parse_json_body(m_raw, 'Instagram media_publish')
    media_id = str(m_data.get('id') or '').strip()
    if not media_id:
        raise ValueError('Instagram media_publish did not return a media id.')

    permalink = ''
    pl_url = f'{api_base}/v22.0/{quote(media_id, safe="")}?fields=permalink'
    pl_st, _, pl_raw = social_accounts.api_request(
        'GET',
        pl_url,
        'instagram',
        headers={'Authorization': f'Bearer {token}'},
        allow_local=allow_local,
        extra_host_suffixes=('facebook.com',),
        cancel=cancel,
    )
    if 200 <= pl_st < 300:
        permalink = str(social_accounts._parse_json_body(pl_raw, 'Instagram permalink').get('permalink') or '').strip()

    warnings = []
    if meta['pinned_comment']:
        warnings.append('Instagram Reels API does not automatically pin comments.')

    return {
        'platform': 'instagram',
        'status': 'published',
        'video_id': media_id,
        'url': permalink or f'https://www.instagram.com/reel/{media_id}/',
        'cut': cut_path.name,
        'cut_sha256': publish._sha256(cut_path),
        'account_id': account['id'],
        'account_name': account['name'],
        'uploaded_at': _now_iso(),
        'warnings': warnings,
        'details': {'container_id': container_id, 'share_to_feed': meta['share_to_feed']},
    }


def _tiktok_chunk_plan(file_size: int) -> tuple[int, int]:
    """Return TikTok-compliant (chunk_size, total_chunk_count) using floor division."""
    if file_size <= 64 * 1024 * 1024:
        return file_size, 1
    chunk_size = UPLOAD_CHUNK_SIZE
    total_chunks = max(1, file_size // chunk_size)
    return chunk_size, total_chunks


def _tiktok_error_detail(raw: bytes) -> str:
    try:
        err = (json.loads(raw.decode('utf-8')) or {}).get('error') or {}
        code = str(err.get('code') or '').strip()
        msg = str(err.get('message') or '').strip()
        if code or msg:
            return f' ({code}: {msg})' if (code and msg) else f' ({msg or code})'
    except Exception:
        pass
    return ''


def _upload_tiktok(
    account: dict,
    secrets_map: dict,
    cut_path: Path,
    meta: dict,
    *,
    pub_dir: Path,
    endpoints: dict | None = None,
    progress_cb=None,
    cancel=None,
) -> dict:
    token = secrets_map.get('access_token', '')
    if not token:
        raise ValueError('No TikTok access token available.')
    allow_local = endpoints is not None
    api_base = ((endpoints or {}).get('api') or social_accounts.PLATFORM_HOSTS['tiktok']['api']).rstrip('/')

    file_size = cut_path.stat().st_size
    chunk_size, total_chunks = _tiktok_chunk_plan(file_size)
    mode = meta['mode']

    _report_progress(progress_cb, 'init', 0, file_size)
    if mode == 'direct_post':
        c_url = f'{api_base}/v2/post/publish/creator_info/query/'
        c_st, _, c_raw = social_accounts.api_request(
            'POST',
            c_url,
            'tiktok',
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json; charset=UTF-8'},
            body=b'{}',
            allow_local=allow_local,
            extra_host_suffixes=('tiktokapis.com', 'tiktokv.com', 'tiktokapis.us', 'tiktokv.us'),
            cancel=cancel,
        )
        if not 200 <= c_st < 300:
            raise ValueError(f'TikTok creator_info query failed (HTTP {c_st}){_tiktok_error_detail(c_raw)}.')
        c_data = social_accounts._parse_json_body(c_raw, 'TikTok creator_info').get('data') or {}
        allowed_priv = c_data.get('privacy_level_options')
        if isinstance(allowed_priv, list) and allowed_priv and meta['privacy_level'] not in allowed_priv:
            raise ValueError(f'TikTok account does not allow privacy_level {meta["privacy_level"]!r}. Allowed: {", ".join(allowed_priv)}.')

        init_url = f'{api_base}/v2/post/publish/video/init/'
        init_payload = {
            'post_info': {
                'title': meta['full_title'],
                'privacy_level': meta['privacy_level'],
                'disable_duet': meta['disable_duet'],
                'disable_stitch': meta['disable_stitch'],
                'disable_comment': meta['disable_comment'],
                'video_cover_timestamp_ms': meta['cover_timestamp_ms'],
                'is_aigc': meta['is_aigc'],
            },
            'source_info': {
                'source': 'FILE_UPLOAD',
                'video_size': file_size,
                'chunk_size': chunk_size,
                'total_chunk_count': total_chunks,
            },
        }
    else:
        init_url = f'{api_base}/v2/post/publish/inbox/video/init/'
        init_payload = {
            'source_info': {
                'source': 'FILE_UPLOAD',
                'video_size': file_size,
                'chunk_size': chunk_size,
                'total_chunk_count': total_chunks,
            }
        }

    st, _, raw = social_accounts.api_request(
        'POST',
        init_url,
        'tiktok',
        headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json; charset=UTF-8'},
        body=json.dumps(init_payload, ensure_ascii=False).encode('utf-8'),
        allow_local=allow_local,
        extra_host_suffixes=('tiktokapis.com', 'tiktokv.com', 'tiktokapis.us', 'tiktokv.us'),
        cancel=cancel,
    )
    if not 200 <= st < 300:
        raise ValueError(f'TikTok upload init failed (HTTP {st}){_tiktok_error_detail(raw)}.')
    init_resp = social_accounts._parse_json_body(raw, 'TikTok upload init')
    init_data = init_resp.get('data') or {}
    publish_id = str(init_data.get('publish_id') or '').strip()
    upload_url = str(init_data.get('upload_url') or '').strip()
    if not publish_id or not upload_url:
        raise ValueError('TikTok upload init did not return publish_id and upload_url.')

    sent = 0
    with cut_path.open('rb') as f:
        for idx in range(total_chunks):
            read_len = (file_size - sent) if idx == total_chunks - 1 else chunk_size
            chunk = f.read(read_len)
            if not chunk:
                break
            end = sent + len(chunk) - 1
            _report_progress(progress_cb, 'uploading', sent, file_size)
            u_st, _, u_raw = social_accounts.api_request(
                'PUT',
                upload_url,
                'tiktok',
                headers={
                    'Content-Type': 'video/mp4',
                    'Content-Range': f'bytes {sent}-{end}/{file_size}',
                },
                body=chunk,
                allow_local=allow_local,
                extra_host_suffixes=('tiktokapis.com', 'tiktokv.com', 'tiktokapis.us', 'tiktokv.us'),
                cancel=cancel,
            )
            if u_st not in (200, 201, 206):
                raise ValueError(f'TikTok chunk upload failed (HTTP {u_st}){_tiktok_error_detail(u_raw)}.')
            sent = end + 1
            _report_progress(progress_cb, 'uploading', sent, file_size)

    _report_progress(progress_cb, 'processing', file_size, file_size)
    status_url = f'{api_base}/v2/post/publish/status/fetch/'
    final_status = ''
    status_data = {}
    for _ in range(MAX_POLL_ATTEMPTS):
        if cancel is not None and cancel.is_set():
            raise ValueError('Operation cancelled.')
        p_st, _, p_raw = social_accounts.api_request(
            'POST',
            status_url,
            'tiktok',
            headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json; charset=UTF-8'},
            body=json.dumps({'publish_id': publish_id}).encode('utf-8'),
            allow_local=allow_local,
            extra_host_suffixes=('tiktokapis.com', 'tiktokv.com', 'tiktokapis.us', 'tiktokv.us'),
            cancel=cancel,
        )
        if not 200 <= p_st < 300:
            raise ValueError(f'TikTok status fetch failed (HTTP {p_st}).')
        status_data = social_accounts._parse_json_body(p_raw, 'TikTok status fetch').get('data') or {}
        final_status = str(status_data.get('status') or '').upper()
        if final_status in ('SEND_TO_USER_INBOX', 'PUBLISH_COMPLETE'):
            break
        if final_status == 'FAILED':
            reason = status_data.get('fail_reason') or 'unknown error'
            raise ValueError(f'TikTok publish failed: {reason}.')
        time.sleep(POLL_INTERVAL_S)
    if final_status not in ('SEND_TO_USER_INBOX', 'PUBLISH_COMPLETE'):
        raise ValueError('Timed out waiting for TikTok publish status.')

    post_ids = status_data.get('publicaly_available_post_id') or status_data.get('publicly_available_post_id') or []
    post_id = str(post_ids[0]) if isinstance(post_ids, list) and post_ids else ''
    handle = (account.get('handle') or '').lstrip('@')
    url = f'https://www.tiktok.com/@{handle}/video/{post_id}' if (handle and post_id) else ''
    warnings = []
    if mode == 'inbox_draft' and meta['sound_search_hint']:
        warnings.append(f'Open TikTok inbox draft to add sound ({meta["sound_search_hint"]}) before posting.')

    return {
        'platform': 'tiktok',
        'status': 'inbox_draft' if final_status == 'SEND_TO_USER_INBOX' else 'published',
        'video_id': post_id or publish_id,
        'publish_id': publish_id,
        'url': url,
        'cut': cut_path.name,
        'cut_sha256': publish._sha256(cut_path),
        'account_id': account['id'],
        'account_name': account['name'],
        'uploaded_at': _now_iso(),
        'warnings': warnings,
        'details': {'mode': mode, 'tiktok_status': final_status, 'privacy_level': meta['privacy_level']},
    }


_UPLOADERS = {
    'youtube': _upload_youtube,
    'instagram': _upload_instagram,
    'tiktok': _upload_tiktok,
}


def _prune_tickets() -> None:
    now = time.monotonic()
    expired = [k for k, v in _tickets.items() if now - v['created_at'] > TICKET_TTL_S]
    for k in expired:
        _tickets.pop(k, None)


def preview_upload(story_id: str, platform: str, account_id: str, package: dict | None = None) -> dict:
    """Validate approved episode cut and metadata, issuing a single-use upload ticket."""
    ep, pub_dir, _ = _require_approved_dir(story_id)
    account = social_accounts.get_account(account_id)
    if account['platform'] != platform:
        raise ValueError(f'Account {account["name"]!r} is for {account["platform"]}, not {platform}.')
    pkg = package if package is not None else load_package(pub_dir, ep)
    val = validate_package(pkg, platform, pub_dir, duration=ep.duration)

    cut_path = val['cut_path']
    cut_sha = publish._sha256(cut_path) if cut_path and cut_path.is_file() else ''
    cut_size = cut_path.stat().st_size if cut_path and cut_path.is_file() else 0
    meta_digest = digest(val['normalized'])

    ticket = ''
    if val['ok']:
        binding = [story_id, platform, account_id, cut_path.name, cut_sha, meta_digest]
        ticket = secrets.token_urlsafe(24)
        with _lock:
            _prune_tickets()
            _tickets[ticket] = {'binding': binding, 'created_at': time.monotonic()}

    return {
        'ok': val['ok'],
        'dry_run': True,
        'story_id': story_id,
        'slug': ep.slug,
        'platform': platform,
        'account': account,
        'cut': cut_path.name if cut_path else '',
        'cut_size': cut_size,
        'cut_sha256': cut_sha,
        'metadata_digest': meta_digest,
        'payload_summary': val['normalized'],
        'errors': val['errors'],
        'warnings': val['warnings'],
        'ticket': ticket,
    }


def _verify_and_prepare(
    story_id: str,
    platform: str,
    account_id: str,
    *,
    package: dict | None,
    ticket: str | None,
    require_ticket: bool,
) -> tuple[stories.Episode, Path, dict, dict, Path, dict]:
    ep, pub_dir, _ = _require_approved_dir(story_id)
    account = social_accounts.get_account(account_id)
    if account['platform'] != platform:
        raise ValueError(f'Account {account["name"]!r} is for {account["platform"]}, not {platform}.')
    pkg = package if package is not None else load_package(pub_dir, ep)
    val = validate_package(pkg, platform, pub_dir, duration=ep.duration)
    if not val['ok']:
        raise ValueError('Upload validation failed: ' + '; '.join(val['errors']))
    cut_path = val['cut_path']
    cut_sha = publish._sha256(cut_path)
    meta_digest = digest(val['normalized'])
    binding = [story_id, platform, account_id, cut_path.name, cut_sha, meta_digest]

    if require_ticket or ticket is not None:
        with _lock:
            _prune_tickets()
            entry = _tickets.pop(ticket, None) if isinstance(ticket, str) and ticket else None
        if entry is None or time.monotonic() - entry['created_at'] > TICKET_TTL_S or entry['binding'] != binding:
            raise ValueError('Preview ticket is missing, expired, or does not match the approved cut and metadata. Run Preview again.')

    secrets_map = social_accounts.resolve_secrets(account_id)
    if not secrets_map.get('access_token'):
        raise ValueError(f'Account {account["name"]!r} has no access token. Connect it in Settings > Social Accounts.')
    return ep, pub_dir, account, secrets_map, cut_path, val['normalized']


def execute_upload(
    story_id: str,
    platform: str,
    account_id: str,
    *,
    package: dict | None = None,
    dry_run: bool = True,
    ticket: str | None = None,
    require_ticket: bool = False,
    endpoints: dict | None = None,
    progress_cb=None,
    cancel=None,
) -> dict:
    """Dry-run by default; performs network upload and records receipt only when dry_run=False."""
    if dry_run:
        return preview_upload(story_id, platform, account_id, package=package)

    _, pub_dir, account, secrets_map, cut_path, normalized = _verify_and_prepare(
        story_id, platform, account_id, package=package, ticket=ticket, require_ticket=require_ticket
    )
    uploader = _UPLOADERS[platform]
    receipt = uploader(
        account,
        secrets_map,
        cut_path,
        normalized,
        pub_dir=pub_dir,
        endpoints=endpoints,
        progress_cb=progress_cb,
        cancel=cancel,
    )
    publish.record_upload(story_id, platform, receipt)
    return {'ok': True, 'dry_run': False, 'receipt': receipt}


def _start_upload_job(body: dict, *, endpoints: dict | None = None) -> dict:
    if body.get('confirmed') is not True:
        raise ValueError('Confirm the upload preview explicitly before uploading.')
    story_id = str(body.get('episode') or body.get('story_id') or '').strip()
    platform = str(body.get('platform') or '').strip().lower()
    account_id = str(body.get('account_id') or '').strip()
    ticket = body.get('ticket')
    package = body.get('package')

    _, pub_dir, account, secrets_map, cut_path, normalized = _verify_and_prepare(
        story_id, platform, account_id, package=package, ticket=ticket, require_ticket=True
    )
    job_id = secrets.token_hex(12)
    cancel = threading.Event()
    total_bytes = cut_path.stat().st_size
    job = {
        'job_id': job_id,
        'story_id': story_id,
        'platform': platform,
        'account_id': account_id,
        'status': 'running',
        'stage': 'queued',
        'bytes_sent': 0,
        'bytes_total': total_bytes,
        'percent': 0,
        'receipt': None,
        'error': '',
    }
    with _lock:
        _jobs[job_id] = job
        _job_cancels[job_id] = cancel

    def on_progress(stage: str, sent: int, total: int) -> None:
        with _lock:
            cur = _jobs.get(job_id)
            if cur is not None:
                cur['stage'] = stage
                cur['bytes_sent'] = sent
                cur['bytes_total'] = total
                cur['percent'] = round(sent * 100 / total) if total > 0 else 0

    def worker() -> None:
        try:
            receipt = _UPLOADERS[platform](
                account,
                secrets_map,
                cut_path,
                normalized,
                pub_dir=pub_dir,
                endpoints=endpoints,
                progress_cb=on_progress,
                cancel=cancel,
            )
            publish.record_upload(story_id, platform, receipt)
            with _lock:
                cur = _jobs[job_id]
                cur['status'] = 'done'
                cur['stage'] = 'done'
                cur['bytes_sent'] = total_bytes
                cur['percent'] = 100
                cur['receipt'] = receipt
        except Exception as exc:
            with _lock:
                cur = _jobs[job_id]
                cur['status'] = 'cancelled' if cancel.is_set() else 'failed'
                cur['error'] = str(exc)

    threading.Thread(target=worker, daemon=True).start()
    return {'ok': True, 'job': dict(job)}


def dispatch(action: str, body: dict, *, redirect_base: str = '', endpoints: dict | None = None) -> dict:
    """Handle /api/social/<action> requests from the local Review App."""
    if action == 'accounts-list':
        return {'accounts': social_accounts.list_accounts(), 'can_remember': os.name == 'nt'}
    if action == 'accounts-save':
        return {'account': social_accounts.save_account(body)}
    if action == 'accounts-delete':
        return social_accounts.delete_account(body.get('id'), body.get('version'))
    if action == 'accounts-forget':
        return {'account': social_accounts.forget_secrets(body.get('id'), body.get('version'))}
    if action == 'accounts-disconnect':
        return {'account': social_accounts.disconnect_account(body.get('id'), body.get('version'))}
    if action == 'accounts-test':
        return social_accounts.test_account(body.get('id'), endpoints=endpoints)
    if action == 'oauth-start':
        acc = social_accounts.get_account(body.get('id'))
        base = redirect_base.rstrip('/')
        if not base:
            raise ValueError('Local OAuth redirect base URL is unavailable.')
        redirect_uri = f'{base}/oauth/callback/{acc["platform"]}'
        return social_accounts.start_oauth(acc['id'], redirect_uri=redirect_uri)
    if action == 'package-get':
        story_id = str(body.get('episode') or body.get('story_id') or '').strip()
        ep, pub_dir, manifest = _require_approved_dir(story_id)
        pkg = load_package(pub_dir, ep)
        cuts = sorted(name for name in manifest.get('files', {}) if name.endswith('.mp4') and (pub_dir / name).is_file())
        thumbs = sorted(name for name in ('thumbnail.png', 'thumbnail-youtube.png') if (pub_dir / name).is_file())
        return {
            'package': pkg,
            'cuts': cuts,
            'thumbnails': thumbs,
            'publications': manifest.get('publications') or {},
        }
    if action == 'package-save':
        story_id = str(body.get('episode') or body.get('story_id') or '').strip()
        ep, pub_dir, _ = _require_approved_dir(story_id)
        incoming = body.get('package')
        if not isinstance(incoming, dict):
            raise ValueError('Expected a package object.')
        merged = load_package(pub_dir, ep)
        for platform in social_accounts.PLATFORMS:
            if isinstance(incoming.get(platform), dict):
                merged[platform].update(incoming[platform])
        save_package(pub_dir, merged)
        return {'ok': True, 'package': merged}
    if action == 'preview':
        story_id = str(body.get('episode') or body.get('story_id') or '').strip()
        platform = str(body.get('platform') or '').strip().lower()
        account_id = str(body.get('account_id') or '').strip()
        return preview_upload(story_id, platform, account_id, package=body.get('package'))
    if action == 'upload':
        return _start_upload_job(body, endpoints=endpoints)
    if action == 'progress':
        job_id = str(body.get('job_id') or '').strip()
        with _lock:
            job = _jobs.get(job_id)
            if job is None:
                raise ValueError('Unknown upload job.')
            return {'job': dict(job)}
    if action == 'cancel':
        job_id = str(body.get('job_id') or '').strip()
        with _lock:
            cancel = _job_cancels.get(job_id)
            job = _jobs.get(job_id)
            if cancel is None or job is None:
                raise ValueError('Unknown upload job.')
            cancel.set()
            return {'job': dict(job)}
    raise ValueError('Unknown social action.')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)

    acc_p = sub.add_parser('accounts', help='List or verify configured social accounts')
    acc_sub = acc_p.add_subparsers(dest='acc_cmd', required=True)
    acc_sub.add_parser('list', help='List configured social accounts')
    test_p = acc_sub.add_parser('test', help='Run a read-only zero-publish verification probe')
    test_p.add_argument('account_id', help='Social account ID')

    init_p = sub.add_parser('init-package', help='Initialize upload-package.json in ready-to-publish/<slug>/')
    init_p.add_argument('story_id', help='Registered story ID')

    up_p = sub.add_parser('upload', help='Preview (default dry-run) or upload an approved episode')
    up_p.add_argument('story_id', help='Registered story ID')
    up_p.add_argument('--platform', choices=social_accounts.PLATFORMS, required=True)
    up_p.add_argument('--account', required=True, help='Configured social account ID')
    up_p.add_argument('--cut', default='', help='Optional approved cut override (e.g. TikTok.mp4, Scored.mp4, YouTube.mp4)')
    up_p.add_argument('--execute', action='store_true', help='Perform live network upload (omit for dry-run preview)')

    args = parser.parse_args()
    try:
        if args.cmd == 'accounts':
            if args.acc_cmd == 'list':
                rows = social_accounts.list_accounts()
                if not rows:
                    print('No social accounts configured. Add them in Review App > Settings > Social Accounts.')
                for r in rows:
                    print(f"{r['id']:16s} | {r['platform']:10s} | {r['name']:22s} | {r['handle'] or '-':18s} | {r['state']}")
            elif args.acc_cmd == 'test':
                res = social_accounts.test_account(args.account_id)
                print(json.dumps(res, indent=2))
        elif args.cmd == 'init-package':
            ep, pub_dir, _ = _require_approved_dir(args.story_id)
            pkg = load_package(pub_dir, ep)
            out_path = save_package(pub_dir, pkg)
            print(f'Wrote {out_path}')
        elif args.cmd == 'upload':
            ep, pub_dir, _ = _require_approved_dir(args.story_id)
            pkg = load_package(pub_dir, ep)
            if args.cut:
                pkg[args.platform]['cut'] = args.cut
            result = execute_upload(
                args.story_id,
                args.platform,
                args.account,
                package=pkg,
                dry_run=not args.execute,
            )
            print(json.dumps(result, indent=2))
            if not result.get('ok'):
                return 1
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
