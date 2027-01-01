"""User social media account storage, OAuth 2.0 + PKCE helpers, and read-only probes."""
import base64
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import http.client
import json
import os
import re
import secrets
import ssl
import threading
import time
from urllib.parse import urlencode, urlsplit

import review_providers
import review_store
from review_store import digest, read_json, write_json

PLATFORMS = ('youtube', 'instagram', 'tiktok')

PLATFORM_HOSTS = {
    'youtube': {
        'auth': 'https://accounts.google.com/o/oauth2/v2/auth',
        'token': 'https://oauth2.googleapis.com/token',
        'api': 'https://www.googleapis.com',
        'upload': 'https://www.googleapis.com',
        'allowed_hosts': ('oauth2.googleapis.com', 'www.googleapis.com'),
        'default_scopes': (
            'https://www.googleapis.com/auth/youtube.upload',
            'https://www.googleapis.com/auth/youtube.readonly',
            'https://www.googleapis.com/auth/youtube.force-ssl',
        ),
    },
    'instagram': {
        'auth': 'https://www.facebook.com/v22.0/dialog/oauth',
        'token': 'https://graph.facebook.com/v22.0/oauth/access_token',
        'api': 'https://graph.facebook.com',
        'upload': 'https://rupload.facebook.com',
        'allowed_hosts': ('graph.facebook.com', 'rupload.facebook.com'),
        'default_scopes': (
            'instagram_basic',
            'instagram_manage_insights',
            'instagram_content_publish',
            'pages_show_list',
        ),
    },
    'tiktok': {
        'auth': 'https://www.tiktok.com/v2/auth/authorize/',
        'token': 'https://open.tiktokapis.com/v2/oauth/token/',
        'api': 'https://open.tiktokapis.com',
        'upload': 'https://open.tiktokapis.com',
        'allowed_hosts': ('open.tiktokapis.com',),
        'default_scopes': (
            'user.info.basic',
            'video.list',
            'video.upload',
            'video.publish',
        ),
    },
}

_PLATFORM_ENV = {
    'youtube': {
        'access_token': 'STUDIO_YT_ACCESS_TOKEN',
        'refresh_token': 'STUDIO_YT_REFRESH_TOKEN',
        'client_secret': 'STUDIO_YT_CLIENT_SECRET',
    },
    'instagram': {
        'access_token': 'STUDIO_IG_ACCESS_TOKEN',
        'refresh_token': 'STUDIO_IG_REFRESH_TOKEN',
        'client_secret': 'STUDIO_IG_CLIENT_SECRET',
    },
    'tiktok': {
        'access_token': 'STUDIO_TT_ACCESS_TOKEN',
        'refresh_token': 'STUDIO_TT_REFRESH_TOKEN',
        'client_secret': 'STUDIO_TT_CLIENT_SECRET',
    },
}

_SECRET_KEYS = ('access_token', 'refresh_token', 'client_secret')
_OAUTH_TTL_S = 300
_STALE = 'Account changed. Refresh Social Accounts and try again.'
_TIMEOUT = 60

_lock = threading.RLock()
_accounts = None
_accounts_root = None
_oauth_states: dict[str, dict] = {}


def _now_iso(offset_s: int = 0) -> str:
    dt = datetime.now(timezone.utc) + timedelta(seconds=offset_s)
    return dt.replace(microsecond=0).isoformat().replace('+00:00', 'Z')


def _token() -> str:
    return secrets.token_hex(16)


def _accounts_file():
    return review_store.ROOT / 'social-accounts.json'


def _field(body: dict, name: str, limit: int = 256) -> str:
    value = body.get(name, '')
    if value is None:
        return ''
    if not isinstance(value, str) or not value.isprintable() or len(value) > limit:
        raise ValueError(f'Check {name} for invalid characters or excessive length.')
    return value.strip()


def _secret_value(raw, name: str) -> str:
    if raw is None or raw == '':
        return ''
    if not isinstance(raw, str) or not re.fullmatch(r'[!-~]{1,4096}', raw):
        raise ValueError(f'Enter {name} without spaces or line breaks.')
    return raw


def _scopes_list(raw, platform: str) -> list[str]:
    if raw is None or raw == '':
        return list(PLATFORM_HOSTS[platform]['default_scopes'])
    if isinstance(raw, str):
        items = [s for s in re.split(r'[\s,]+', raw.strip()) if s]
    elif isinstance(raw, list):
        items = [str(s).strip() for s in raw if str(s).strip()]
    else:
        raise ValueError('Scopes must be a list or space-separated string.')
    for item in items:
        if len(item) > 256 or not re.fullmatch(r'[A-Za-z0-9_.:/-]+', item):
            raise ValueError('Invalid scope value.')
    return items


def _clean_extra(raw) -> dict:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError('Account extra metadata must be an object.')
    out = {}
    for k, v in raw.items():
        if not isinstance(k, str) or k in _SECRET_KEYS or 'secret' in k.lower() or 'token' in k.lower():
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v
        elif isinstance(v, (list, dict)):
            out[k] = v
    return out


@dataclass
class _Account:
    id: str
    platform: str
    name: str
    handle: str = ''
    account_id: str = ''
    client_id: str = ''
    scopes: list[str] = field(default_factory=list)
    token_expires_at: str = ''
    ref: str = ''
    extra: dict = field(default_factory=dict)
    secrets: dict = field(default_factory=lambda: {'access_token': '', 'refresh_token': '', 'client_secret': ''}, repr=False)
    version: str = field(default_factory=_token)
    state: str = 'untested'
    error: str = ''

    def binding(self) -> list[str]:
        return [self.id, self.platform, self.client_id]

    def target(self) -> str:
        return 'MothMan-Cafe/Social/' + digest([self.binding(), self.ref])

    def record(self) -> dict:
        data = {
            'id': self.id,
            'platform': self.platform,
            'name': self.name,
            'handle': self.handle,
            'account_id': self.account_id,
            'client_id': self.client_id,
            'scopes': list(self.scopes),
            'token_expires_at': self.token_expires_at,
            'extra': dict(self.extra),
        }
        if self.ref:
            data['credential'] = self.ref
        return data

    def summary(self) -> dict:
        env_sec = _env_secrets(self.id, self.platform)
        has_access = bool(self.secrets.get('access_token') or self.ref or env_sec.get('access_token'))
        has_refresh = bool(self.secrets.get('refresh_token') or self.ref or env_sec.get('refresh_token'))
        has_client_secret = bool(self.secrets.get('client_secret') or self.ref or env_sec.get('client_secret'))
        return {
            'id': self.id,
            'platform': self.platform,
            'name': self.name,
            'handle': self.handle,
            'account_id': self.account_id,
            'client_id': self.client_id,
            'scopes': list(self.scopes),
            'token_expires_at': self.token_expires_at,
            'extra': dict(self.extra),
            'version': self.version,
            'state': self.state,
            'error': self.error,
            'remembered': bool(self.ref),
            'has_token': has_access,
            'has_refresh_token': has_refresh,
            'has_client_secret': has_client_secret,
            'env_backed': bool(env_sec.get('access_token') and not self.secrets.get('access_token') and not self.ref),
        }


def _env_secrets(account_id: str, platform: str) -> dict[str, str]:
    out = {'access_token': '', 'refresh_token': '', 'client_secret': ''}
    safe_id = re.sub(r'[^A-Za-z0-9]+', '_', account_id).strip('_').upper()
    raw_json = os.environ.get(f'STUDIO_SOCIAL_{safe_id}_JSON', '').strip()
    if raw_json:
        try:
            parsed = json.loads(raw_json)
        except ValueError:
            parsed = {}
        if isinstance(parsed, dict):
            for k in _SECRET_KEYS:
                val = parsed.get(k)
                if isinstance(val, str) and val.strip():
                    out[k] = val.strip()
    for k, env_name in _PLATFORM_ENV.get(platform, {}).items():
        if not out[k]:
            val = os.environ.get(env_name, '').strip()
            if val:
                out[k] = val
    return out


def _read_vault_secrets(acc: _Account) -> dict[str, str]:
    if not acc.ref:
        return {'access_token': '', 'refresh_token': '', 'client_secret': ''}
    raw = review_providers._credential('read', acc.target())
    try:
        parsed = json.loads(raw)
    except ValueError:
        raise ValueError('Stored social credential is corrupted. Forget it and reconnect.') from None
    if not isinstance(parsed, dict):
        raise ValueError('Stored social credential is invalid. Forget it and reconnect.')
    return {k: str(parsed.get(k) or '') for k in _SECRET_KEYS}


def _write_vault_secrets(acc: _Account, bundle: dict[str, str]) -> None:
    payload = json.dumps({k: bundle.get(k, '') for k in _SECRET_KEYS}, ensure_ascii=True, separators=(',', ':'))
    review_providers._credential('write', acc.target(), payload)


def reset_cache() -> None:
    """Clear in-memory caches (for tests and workspace directory switches)."""
    global _accounts, _accounts_root
    with _lock:
        _accounts = None
        _accounts_root = None
        _oauth_states.clear()


def _all() -> dict[str, _Account]:
    global _accounts, _accounts_root
    cur_root = _accounts_file().resolve()
    if _accounts is None or _accounts_root != cur_root:
        records: dict[str, _Account] = {}
        try:
            rows = read_json(_accounts_file(), [])
            if not isinstance(rows, list):
                raise ValueError('Invalid social accounts file.')
            for row in rows:
                platform = _field(row, 'platform', 32).lower()
                if platform not in PLATFORMS:
                    continue
                ident = _field(row, 'id', 128)
                name = _field(row, 'name', 64)
                if not ident or not name:
                    continue
                records[ident] = _Account(
                    id=ident,
                    platform=platform,
                    name=name,
                    handle=_field(row, 'handle', 128),
                    account_id=_field(row, 'account_id', 128),
                    client_id=_field(row, 'client_id', 256),
                    scopes=_scopes_list(row.get('scopes'), platform),
                    token_expires_at=_field(row, 'token_expires_at', 64),
                    ref=_field(row, 'credential', 128),
                    extra=_clean_extra(row.get('extra')),
                )
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            raise ValueError('Cannot load social accounts. Check work/review-workspace/social-accounts.json.') from None
        _accounts = records
        _accounts_root = cur_root
    return _accounts


def _persist(ident: str, acc: _Account | None) -> None:
    global _accounts
    records = _all().copy()
    if acc is None:
        records.pop(ident, None)
    else:
        records[ident] = acc
    try:
        write_json(_accounts_file(), [a.record() for a in records.values()])
    except OSError:
        raise ValueError('Cannot save social accounts. Check workspace permissions and free space.') from None
    _accounts = records


def _get(ident: str, version: str | None = None) -> _Account:
    acc = _all().get(ident) if isinstance(ident, str) else None
    if acc is None or (version is not None and version != acc.version):
        raise ValueError(_STALE)
    return acc


def list_accounts() -> list[dict]:
    with _lock:
        return [acc.summary() for acc in _all().values()]


def get_account(account_id: str) -> dict:
    with _lock:
        acc = _all().get(account_id) if isinstance(account_id, str) else None
        if acc is None:
            raise KeyError(f'Unknown social account: {account_id!r}')
        return acc.summary()


def resolve_secrets(account_id: str) -> dict[str, str]:
    """Return runtime secrets from memory, Windows Credential Manager, or env vars (never written to disk)."""
    with _lock:
        acc = _all().get(account_id) if isinstance(account_id, str) else None
        if acc is None:
            raise KeyError(f'Unknown social account: {account_id!r}')
        resolved = dict(acc.secrets)
        if acc.ref and not any(resolved.values()):
            vault = _read_vault_secrets(acc)
            for k in _SECRET_KEYS:
                if vault.get(k):
                    resolved[k] = vault[k]
        env_sec = _env_secrets(acc.id, acc.platform)
        for k in _SECRET_KEYS:
            if not resolved.get(k) and env_sec.get(k):
                resolved[k] = env_sec[k]
        return resolved


def save_account(body: dict) -> dict:
    with _lock:
        platform = _field(body, 'platform', 32).lower()
        if platform not in PLATFORMS:
            raise ValueError('Select a supported platform: youtube, instagram, or tiktok.')
        name = _field(body, 'name', 64)
        if not name:
            raise ValueError('Enter an account name.')
        ident = _field(body, 'id', 128) or _token()
        old = _get(ident, body.get('version')) if body.get('id') else None
        if any(a.name.casefold() == name.casefold() and a is not old for a in _all().values()):
            raise ValueError('Use a different account name.')

        client_id = _field(body, 'client_id', 256)
        handle = _field(body, 'handle', 128)
        account_id = _field(body, 'account_id', 128)
        scopes = _scopes_list(body.get('scopes'), platform)
        extra = _clean_extra(body.get('extra'))
        if platform == 'instagram' and account_id and not extra.get('ig_user_id'):
            extra['ig_user_id'] = account_id
        if platform == 'tiktok' and account_id and not extra.get('tiktok_open_id'):
            extra['tiktok_open_id'] = account_id

        acc = _Account(
            id=ident,
            platform=platform,
            name=name,
            handle=handle,
            account_id=account_id,
            client_id=client_id,
            scopes=scopes,
            token_expires_at=old.token_expires_at if old else _field(body, 'token_expires_at', 64),
            extra=extra,
        )
        if old and old.binding() == acc.binding():
            acc.secrets = dict(old.secrets)
            acc.ref = old.ref
            if old.ref and not any(acc.secrets.values()):
                acc.secrets = _read_vault_secrets(old)
        elif old and old.ref:
            raise ValueError('Forget remembered credentials before changing platform or client ID.')

        incoming_secret = False
        for k in _SECRET_KEYS:
            val = _secret_value(body.get(k), k)
            if val:
                acc.secrets[k] = val
                incoming_secret = True

        # Prevent accidental secret leakage into persisted non-secret fields.
        non_secret_blob = json.dumps(acc.record(), ensure_ascii=True)
        for k in _SECRET_KEYS:
            sec = acc.secrets.get(k)
            if sec and len(sec) >= 6 and sec in non_secret_blob:
                raise ValueError('Remove tokens or secrets from metadata fields.')

        if acc.ref and body.get('remember') is False:
            raise ValueError('Use Forget credentials to remove remembered tokens first.')
        remember = body.get('remember') is True or bool(acc.ref)
        if remember and (incoming_secret or not acc.ref):
            if not any(acc.secrets.values()):
                raise ValueError('Enter at least one token or secret to remember.')
            acc.ref = acc.ref or _token()
            _write_vault_secrets(acc, acc.secrets)

        try:
            _persist(ident, acc)
        except ValueError:
            if acc.ref and not (old and old.ref):
                review_providers._credential('delete', acc.target())
            raise
        return acc.summary()


def delete_account(ident: str, version: str | None = None) -> dict:
    with _lock:
        acc = _get(ident, version)
        if acc.ref:
            review_providers._credential('delete', acc.target())
        _persist(ident, None)
        return {'deleted': True}


def forget_secrets(ident: str, version: str | None = None) -> dict:
    with _lock:
        acc = _get(ident, version)
        if acc.ref:
            review_providers._credential('delete', acc.target())
        acc.ref = ''
        acc.secrets = {k: '' for k in _SECRET_KEYS}
        acc.token_expires_at = ''
        acc.state, acc.error, acc.version = 'disconnected', '', _token()
        _persist(ident, acc)
        return acc.summary()


def disconnect_account(ident: str, version: str | None = None) -> dict:
    with _lock:
        acc = _get(ident, version)
        acc.state, acc.error, acc.version = 'disconnected', '', _token()
        acc.secrets = {k: '' for k in _SECRET_KEYS}
        return acc.summary()


def _validate_target_url(url: str, platform: str, *, allow_local: bool, extra_host_suffixes: tuple[str, ...] = ()) -> None:
    parsed = urlsplit(url)
    host = (parsed.hostname or '').lower()
    if not host:
        raise ValueError('Invalid API URL.')
    if allow_local:
        if parsed.scheme not in ('http', 'https'):
            raise ValueError('Invalid API scheme.')
        return
    if parsed.scheme != 'https':
        raise ValueError('Official social API requests require HTTPS.')
    allowed = PLATFORM_HOSTS[platform]['allowed_hosts']
    if host in allowed:
        return
    if any(host == s or host.endswith('.' + s) for s in extra_host_suffixes):
        return
    raise ValueError(f'Blocked unexpected host {host!r} for {platform}.')


def api_request(
    method: str,
    url: str,
    platform: str,
    *,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: int = _TIMEOUT,
    allow_local: bool = False,
    extra_host_suffixes: tuple[str, ...] = (),
    cancel=None,
) -> tuple[int, dict[str, str], bytes]:
    """Perform a single stdlib HTTP/HTTPS request with SSRF-checked socket and no redirects."""
    _validate_target_url(url, platform, allow_local=allow_local, extra_host_suffixes=extra_host_suffixes)
    parsed = urlsplit(url)
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    path = parsed.path or '/'
    if parsed.query:
        path = f'{path}?{parsed.query}'
    req_headers = dict(headers or {})
    if body is not None and 'Content-Length' not in req_headers:
        req_headers['Content-Length'] = str(len(body))

    conn = http.client.HTTPConnection(parsed.hostname, port, timeout=timeout)
    conn.auto_open = False
    try:
        if cancel is not None and cancel.is_set():
            raise ValueError('Operation cancelled.')
        sock = review_providers._socket(parsed, local=allow_local)
        sock.settimeout(timeout)
        if parsed.scheme == 'https':
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=parsed.hostname)
            conn.default_port = 443
        conn.sock = sock
        conn.request(method, path, body=body, headers=req_headers)
        with conn.getresponse() as resp:
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}
            chunks = bytearray()
            while True:
                if cancel is not None and cancel.is_set():
                    raise ValueError('Operation cancelled.')
                part = resp.read1(65536)
                if not part:
                    break
                chunks.extend(part)
                if len(chunks) > 8 * 1024 * 1024:
                    raise ValueError('API response exceeded 8 MB limit.')
            return resp.status, resp_headers, bytes(chunks)
    except TimeoutError:
        raise ValueError('Social API request timed out.') from None
    except (OSError, http.client.HTTPException) as exc:
        raise ValueError(f'Social API network error: {exc}') from None
    finally:
        conn.close()


def _parse_json_body(raw: bytes, context: str) -> dict:
    if not raw:
        return {}
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeError):
        raise ValueError(f'{context}: invalid JSON response.') from None
    if not isinstance(data, dict):
        raise ValueError(f'{context}: unexpected JSON payload.')
    return data


def _prune_states() -> None:
    now = time.monotonic()
    expired = [k for k, v in _oauth_states.items() if now - v['created_at'] > _OAUTH_TTL_S]
    for k in expired:
        _oauth_states.pop(k, None)


def start_oauth(account_id: str, *, redirect_uri: str, scopes: list[str] | None = None) -> dict:
    """Create single-use OAuth 2.0 + PKCE (S256) state and authorization URL."""
    with _lock:
        _prune_states()
        acc = _all().get(account_id)
        if acc is None:
            raise KeyError(f'Unknown social account: {account_id!r}')
        if not acc.client_id:
            raise ValueError('Save a Client ID / Client Key on this account before starting OAuth.')
        scope_list = scopes if scopes is not None else (acc.scopes or list(PLATFORM_HOSTS[acc.platform]['default_scopes']))
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(48)
        digest_bytes = hashlib.sha256(verifier.encode('ascii')).digest()
        # TikTok Login Kit for Desktop requires hex-encoded SHA-256 instead of RFC 7636 base64url.
        challenge = digest_bytes.hex() if acc.platform == 'tiktok' else base64.urlsafe_b64encode(digest_bytes).rstrip(b'=').decode('ascii')
        _oauth_states[state] = {
            'account_id': acc.id,
            'platform': acc.platform,
            'code_verifier': verifier,
            'redirect_uri': redirect_uri,
            'created_at': time.monotonic(),
        }
        base_auth = PLATFORM_HOSTS[acc.platform]['auth']
        if acc.platform == 'tiktok':
            params = {
                'client_key': acc.client_id,
                'response_type': 'code',
                'scope': ','.join(scope_list),
                'redirect_uri': redirect_uri,
                'state': state,
                'code_challenge': challenge,
                'code_challenge_method': 'S256',
            }
        elif acc.platform == 'youtube':
            params = {
                'client_id': acc.client_id,
                'response_type': 'code',
                'scope': ' '.join(scope_list),
                'redirect_uri': redirect_uri,
                'state': state,
                'code_challenge': challenge,
                'code_challenge_method': 'S256',
                'access_type': 'offline',
                'prompt': 'consent',
            }
        else:
            params = {
                'client_id': acc.client_id,
                'response_type': 'code',
                'scope': ','.join(scope_list),
                'redirect_uri': redirect_uri,
                'state': state,
                'code_challenge': challenge,
                'code_challenge_method': 'S256',
            }
        return {
            'auth_url': f'{base_auth}?{urlencode(params)}',
            'state': state,
            'platform': acc.platform,
            'expires_in': _OAUTH_TTL_S,
        }


def _apply_token_response(acc: _Account, data: dict) -> None:
    access_token = str(data.get('access_token') or '').strip()
    if not access_token:
        err = str(data.get('error') or '').strip()
        desc = str(data.get('error_description') or '').strip()
        if err or desc:
            detail = f'{err}: {desc}' if (err and desc) else (desc or err)
            raise ValueError(f'OAuth token error ({detail}).')
        raise ValueError('OAuth token response did not include an access_token.')
    if acc.ref and not acc.secrets.get('client_secret'):
        vault = _read_vault_secrets(acc)
        for k in _SECRET_KEYS:
            if not acc.secrets.get(k) and vault.get(k):
                acc.secrets[k] = vault[k]
    acc.secrets['access_token'] = access_token
    refresh = str(data.get('refresh_token') or '').strip()
    if refresh:
        acc.secrets['refresh_token'] = refresh
    expires_in = data.get('expires_in')
    if isinstance(expires_in, (int, float)) and expires_in > 0:
        acc.token_expires_at = _now_iso(int(expires_in))
    open_id = str(data.get('open_id') or '').strip()
    if open_id and acc.platform == 'tiktok':
        acc.extra['tiktok_open_id'] = open_id
        if not acc.account_id:
            acc.account_id = open_id
    if acc.ref:
        _write_vault_secrets(acc, acc.secrets)
    acc.state, acc.error, acc.version = 'connected', '', _token()
    _persist(acc.id, acc)


def finish_oauth(
    platform: str,
    *,
    state: str,
    code: str = '',
    error: str = '',
    endpoints: dict | None = None,
) -> dict:
    """Validate single-use OAuth state and exchange authorization code for tokens."""
    if platform not in PLATFORMS:
        raise ValueError('Unsupported OAuth platform.')
    with _lock:
        _prune_states()
        entry = _oauth_states.pop(state, None) if isinstance(state, str) and state else None
    if entry is None:
        raise ValueError('Invalid, expired, or already used OAuth state.')
    if time.monotonic() - entry['created_at'] > _OAUTH_TTL_S:
        raise ValueError('OAuth state expired. Start the connection again.')
    if entry['platform'] != platform:
        raise ValueError('OAuth platform mismatch.')
    if error:
        raise ValueError(f'OAuth authorization denied ({error}).')
    if not code or not isinstance(code, str):
        raise ValueError('Missing OAuth authorization code.')

    with _lock:
        acc = _all().get(entry['account_id'])
        if acc is None:
            raise ValueError('Target social account was deleted.')
        sec = resolve_secrets(acc.id)
        client_id = acc.client_id
        client_secret = sec.get('client_secret', '')

    allow_local = endpoints is not None
    if platform == 'tiktok' and not client_secret:
        raise ValueError(
            'TikTok requires a Client Secret. Re-enter your Client Secret on this account card, '
            'click Save, then Connect again.'
        )
    token_url = (endpoints or {}).get('token') or PLATFORM_HOSTS[platform]['token']
    if platform == 'tiktok':
        form = {
            'client_key': client_id,
            'code': code,
            'grant_type': 'authorization_code',
            'redirect_uri': entry['redirect_uri'],
            'code_verifier': entry['code_verifier'],
        }
    elif platform == 'youtube':
        form = {
            'client_id': client_id,
            'code': code,
            'grant_type': 'authorization_code',
            'redirect_uri': entry['redirect_uri'],
            'code_verifier': entry['code_verifier'],
        }
    else:
        form = {
            'client_id': client_id,
            'code': code,
            'redirect_uri': entry['redirect_uri'],
            'code_verifier': entry['code_verifier'],
        }
    if client_secret:
        form['client_secret'] = client_secret

    status, _, raw = api_request(
        'POST',
        token_url,
        platform,
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        body=urlencode(form).encode('utf-8'),
        allow_local=allow_local,
    )
    if not 200 <= status < 300:
        raise ValueError(f'OAuth token exchange failed (HTTP {status}).')
    payload = _parse_json_body(raw, 'OAuth token exchange')
    if isinstance(payload.get('data'), dict) and 'access_token' in payload['data']:
        payload = payload['data']
    with _lock:
        acc = _all().get(entry['account_id'])
        if acc is None:
            raise ValueError('Target social account was deleted.')
        _apply_token_response(acc, payload)
        return acc.summary()


def refresh_token(account_id: str, *, endpoints: dict | None = None) -> dict:
    """Refresh OAuth access token for YouTube or TikTok using stored refresh_token."""
    with _lock:
        acc = _all().get(account_id)
        if acc is None:
            raise KeyError(f'Unknown social account: {account_id!r}')
        platform = acc.platform
        if platform not in ('youtube', 'tiktok'):
            raise ValueError('Token refresh is supported for YouTube and TikTok OAuth accounts.')
        sec = resolve_secrets(account_id)
        rt = sec.get('refresh_token', '')
        if not rt:
            raise ValueError('No refresh token available. Reconnect via OAuth.')
        if not acc.client_id:
            raise ValueError('Client ID / Client Key is required to refresh tokens.')
        client_id = acc.client_id
        client_secret = sec.get('client_secret', '')

    allow_local = endpoints is not None
    if platform == 'tiktok' and not client_secret:
        raise ValueError(
            'TikTok requires a Client Secret. Re-enter your Client Secret on this account card, '
            'click Save, then Connect again.'
        )
    token_url = (endpoints or {}).get('token') or PLATFORM_HOSTS[platform]['token']
    if platform == 'tiktok':
        form = {'client_key': client_id, 'grant_type': 'refresh_token', 'refresh_token': rt}
    else:
        form = {'client_id': client_id, 'grant_type': 'refresh_token', 'refresh_token': rt}
    if client_secret:
        form['client_secret'] = client_secret

    status, _, raw = api_request(
        'POST',
        token_url,
        platform,
        headers={'Content-Type': 'application/x-www-form-urlencoded'},
        body=urlencode(form).encode('utf-8'),
        allow_local=allow_local,
    )
    if not 200 <= status < 300:
        raise ValueError(f'Token refresh failed (HTTP {status}).')
    payload = _parse_json_body(raw, 'Token refresh')
    if isinstance(payload.get('data'), dict) and 'access_token' in payload['data']:
        payload = payload['data']
    with _lock:
        acc = _all().get(account_id)
        if acc is None:
            raise KeyError(f'Unknown social account: {account_id!r}')
        _apply_token_response(acc, payload)
        return acc.summary()


def test_account(account_id: str, *, endpoints: dict | None = None) -> dict:
    """Run a read-only zero-publish probe against the official platform API."""
    with _lock:
        acc = _all().get(account_id)
        if acc is None:
            raise KeyError(f'Unknown social account: {account_id!r}')
        platform = acc.platform
        extra = dict(acc.extra)
        acct_id_val = acc.account_id
        existing_handle = acc.handle
        acct_scopes = list(acc.scopes)
        sec = resolve_secrets(account_id)

    token = sec.get('access_token', '')
    if not token:
        raise ValueError('No access token configured. Connect via OAuth or enter an access token.')

    allow_local = endpoints is not None
    api_base = ((endpoints or {}).get('api') or PLATFORM_HOSTS[platform]['api']).rstrip('/')
    probe: dict = {'platform': platform}

    try:
        if platform == 'youtube':
            url = f'{api_base}/youtube/v3/channels?part=snippet&mine=true'
            status, _, raw = api_request(
                'GET', url, platform,
                headers={'Authorization': f'Bearer {token}'},
                allow_local=allow_local,
            )
            if not 200 <= status < 300:
                raise ValueError(f'YouTube channel probe failed (HTTP {status}).')
            data = _parse_json_body(raw, 'YouTube channel probe')
            items = data.get('items') or []
            if not items:
                raise ValueError('No YouTube channel found for this account.')
            item = items[0]
            snippet = item.get('snippet') or {}
            found_id = str(item.get('id') or '')
            handle = str(snippet.get('customUrl') or snippet.get('title') or '')
            probe.update(channel_id=found_id, title=snippet.get('title', ''), handle=handle)
            updates = {'account_id': found_id, 'handle': handle}

        elif platform == 'instagram':
            ig_user_id = str(extra.get('ig_user_id') or acct_id_val or os.environ.get('STUDIO_IG_USER_ID', '')).strip()
            if not ig_user_id or not re.fullmatch(r'[A-Za-z0-9._-]+', ig_user_id):
                raise ValueError('Set ig_user_id (Instagram Business/Creator Account ID) before testing.')
            url = f'{api_base}/v22.0/{ig_user_id}?fields=id,username'
            status, _, raw = api_request(
                'GET', url, platform,
                headers={'Authorization': f'Bearer {token}'},
                allow_local=allow_local,
            )
            if not 200 <= status < 300:
                raise ValueError(f'Instagram account probe failed (HTTP {status}).')
            data = _parse_json_body(raw, 'Instagram account probe')
            found_id = str(data.get('id') or ig_user_id)
            username = str(data.get('username') or '')
            probe.update(ig_user_id=found_id, username=username)
            updates = {'account_id': found_id, 'handle': f'@{username}' if username and not username.startswith('@') else username,
                       'extra': {**extra, 'ig_user_id': found_id}}

        else:
            # `username` requires `user.info.profile`; `open_id,display_name` works with `user.info.basic`.
            info_url = f'{api_base}/v2/user/info/?fields=open_id,display_name'
            if 'user.info.profile' in acct_scopes:
                info_url += ',username'
            status, _, raw = api_request(
                'GET', info_url, platform,
                headers={'Authorization': f'Bearer {token}'},
                allow_local=allow_local,
            )
            if not 200 <= status < 300:
                raise ValueError(f'TikTok user info probe failed (HTTP {status}).')
            info_data = _parse_json_body(raw, 'TikTok user info probe')
            user = (info_data.get('data') or {}).get('user') or {}
            open_id = str(user.get('open_id') or extra.get('tiktok_open_id') or acct_id_val or '')
            raw_username = str(user.get('username') or '').strip()
            display_name = str(user.get('display_name') or '').strip()
            resolved_handle = (
                (f'@{raw_username}' if not raw_username.startswith('@') else raw_username)
                if raw_username else (existing_handle or display_name)
            )

            creator_info: dict = {}
            want_creator_info = (not acct_scopes) or ('video.publish' in acct_scopes)
            if want_creator_info:
                creator_url = f'{api_base}/v2/post/publish/creator_info/query/'
                c_status, _, c_raw = api_request(
                    'POST', creator_url, platform,
                    headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json; charset=UTF-8'},
                    body=b'{}',
                    allow_local=allow_local,
                )
                if 200 <= c_status < 300:
                    creator_payload = _parse_json_body(c_raw, 'TikTok creator_info probe')
                    creator_info = creator_payload.get('data') if isinstance(creator_payload.get('data'), dict) else {}
                elif c_status not in (401, 403) or 'video.publish' in acct_scopes:
                    raise ValueError(f'TikTok creator_info probe failed (HTTP {c_status}).')
            probe.update(open_id=open_id, username=raw_username or display_name, creator_info=creator_info)
            updates = {
                'account_id': open_id,
                'handle': resolved_handle,
                'extra': {**extra, 'tiktok_open_id': open_id, 'creator_info': creator_info},
            }
    except ValueError as exc:
        with _lock:
            acc = _all().get(account_id)
            if acc is not None:
                acc.state, acc.error, acc.version = 'failed', str(exc), _token()
        raise

    with _lock:
        acc = _all().get(account_id)
        if acc is None:
            raise KeyError(f'Unknown social account: {account_id!r}')
        if updates.get('account_id'):
            acc.account_id = updates['account_id']
        if updates.get('handle'):
            acc.handle = updates['handle']
        if 'extra' in updates:
            acc.extra = _clean_extra(updates['extra'])
        acc.state, acc.error, acc.version = 'verified', '', _token()
        _persist(acc.id, acc)
        return {'account': acc.summary(), 'probe': probe}


def _is_token_expiring(expires_at: str, *, leeway_s: int = 300) -> bool:
    if not expires_at:
        return False
    try:
        dt = datetime.fromisoformat(str(expires_at).replace('Z', '+00:00'))
        return dt <= datetime.now(timezone.utc) + timedelta(seconds=leeway_s)
    except ValueError:
        return False


def find_connected_account(platform: str, handle: str = '') -> tuple[dict, dict] | None:
    """Return (account_summary, secrets) for a connected OAuth account on platform, refreshing TikTok if needed."""
    plat = platform.strip().lower()
    if plat not in ('tiktok', 'instagram', 'youtube'):
        return None
    target = handle.strip().lstrip('@').lower()
    with _lock:
        matches = [acc for acc in _all().values() if acc.platform == plat]
    if not matches:
        return None

    def _score(acc: _Account) -> int:
        if not target:
            return 1
        candidates = (
            str(acc.handle or '').lstrip('@').lower(),
            str(acc.name or '').lstrip('@').lower(),
            str(acc.account_id or '').lstrip('@').lower(),
        )
        return 3 if target in candidates else 1

    matches.sort(key=_score, reverse=True)
    for acc in matches:
        sec = resolve_secrets(acc.id)
        if not sec.get('access_token') and not sec.get('refresh_token'):
            continue
        if plat == 'tiktok' and sec.get('refresh_token') and (
            not sec.get('access_token') or _is_token_expiring(acc.token_expires_at)
        ):
            try:
                refresh_token(acc.id)
                sec = resolve_secrets(acc.id)
            except ValueError:
                pass
        if sec.get('access_token'):
            return acc.summary(), sec
    return None
