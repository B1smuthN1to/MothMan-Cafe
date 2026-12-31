"""Unit and loopback integration tests for social accounts, packaging, and uploads."""
import base64
from contextlib import contextmanager
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import publish
import review_app as app
from review_fixture import studio
import review_prompts
import social_accounts
import social_upload
import stories


@contextmanager
def mock_http_server(handler_cls):
    server = ThreadingHTTPServer(('127.0.0.1', 0), handler_cls)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f'http://127.0.0.1:{port}', server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def _create_fake_cut(folder: Path, name: str = 'TikTok.mp4', size: int = 4096) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / name
    p.write_bytes(b'ftypmp42' + bytes(i % 251 for i in range(size - 8)))
    return p


class SocialUploadTests(unittest.TestCase):
    def setUp(self):
        social_accounts.reset_cache()
        social_upload._tickets.clear()
        social_upload._jobs.clear()
        social_upload._job_cancels.clear()

    def tearDown(self):
        social_accounts.reset_cache()

    def _approve_fixture(self, ep, *, cuts=('TikTok.mp4', 'Scored.mp4', 'YouTube.mp4'), cut_arg='all'):
        rev = stories.review_dir(ep.id)
        for name in cuts:
            _create_fake_cut(rev, name, size=3000)
        (rev / 'thumbnail.png').write_bytes(b'\x89PNG\r\n\x1a\nTHUMB')
        (rev / 'thumbnail-youtube.png').write_bytes(b'\x89PNG\r\n\x1a\nYTTHUMB')
        (rev / 'youtube-chapters.txt').write_text('00:00 Intro\n00:30 Reveal\n', encoding='utf-8')
        publish.record_render(ep.id)
        publish.approve(ep.id, cut=cut_arg, copy_mode=True, force=True)
        return stories.publish_dir(ep.id)

    def test_approval_gate_blocks_review_only_and_tampered_hashes(self):
        with studio(cut=False) as ep:
            rev = stories.review_dir(ep.id)
            _create_fake_cut(rev, 'TikTok.mp4', size=2048)
            publish.record_render(ep.id)

            acc = social_accounts.save_account({
                'platform': 'youtube', 'name': 'Main YT', 'access_token': 'tok-123',
            })
            # Episode only in review/ MUST fail
            with self.assertRaisesRegex(ValueError, 'ready-to-publish'):
                social_upload.preview_upload(ep.id, 'youtube', acc['id'])
            with self.assertRaisesRegex(ValueError, 'ready-to-publish'):
                social_upload.execute_upload(ep.id, 'youtube', acc['id'], dry_run=False)

            # Approve into ready-to-publish/, then tamper with the approved MP4
            pub = self._approve_fixture(ep, cuts=('TikTok.mp4',), cut_arg='tiktok')
            (pub / 'TikTok.mp4').write_bytes(b'tampered-video-bytes')
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                social_upload.preview_upload(ep.id, 'youtube', acc['id'])
            with self.assertRaisesRegex(ValueError, 'SHA-256'):
                social_upload.execute_upload(ep.id, 'youtube', acc['id'], dry_run=False)

    def test_platform_validation_rules(self):
        with studio(cut=False) as ep:
            pub = self._approve_fixture(ep)

            # YouTube rules
            yt_pkg = social_upload.load_package(pub, ep)
            yt_pkg['youtube'].update({
                'cut': 'TikTok.mp4',
                'is_short': True,
                'title': 'A' * 101,
                'description': 'D' * 5001,
                'tags': ['tag' + str(i) for i in range(150)],
                'visibility': 'public',
                'schedule_at': '2026-12-31T18:00:00Z',
                'thumbnail': 'thumbnail.png',
                'pinned_comment': 'First comment!',
            })
            res = social_upload.validate_package(yt_pkg, 'youtube', pub, duration=ep.duration)
            self.assertFalse(res['ok'])
            joined = ' '.join(res['errors'])
            self.assertIn('max 100', joined)
            self.assertIn('max 5000', joined)
            self.assertIn('max 500', joined)
            self.assertIn('visibility="private"', joined)
            self.assertTrue(any('403' in w for w in res['warnings']))
            self.assertTrue(any('pin' in w.lower() for w in res['warnings']))

            # Valid YouTube Short with >60 char title produces warning only
            yt_pkg['youtube'].update({
                'title': 'A' * 75,
                'description': 'Short description',
                'tags': ['horror', 'shorts'],
                'visibility': 'private',
                'schedule_at': '2026-12-31T18:00:00Z',
            })
            res_ok = social_upload.validate_package(yt_pkg, 'youtube', pub, duration=ep.duration)
            self.assertTrue(res_ok['ok'])
            self.assertTrue(any('60' in w for w in res_ok['warnings']))

            # Instagram rules: caption >2200 and schedule_at rejected
            ig_pkg = social_upload.load_package(pub, ep)
            ig_pkg['instagram'].update({
                'caption': 'C' * 2205,
                'schedule_at': '2026-12-31T18:00:00Z',
                'cover_timestamp_ms': -5,
            })
            ig_res = social_upload.validate_package(ig_pkg, 'instagram', pub, duration=ep.duration)
            self.assertFalse(ig_res['ok'])
            ig_err = ' '.join(ig_res['errors'])
            self.assertIn('max 2200', ig_err)
            self.assertIn('native scheduling', ig_err)
            self.assertIn('non-negative', ig_err)

            # TikTok rules: title >2200, >150 warning, schedule_at rejected, duration <61s warning
            tt_pkg = social_upload.load_package(pub, ep)
            tt_pkg['tiktok'].update({
                'title': 'T' * 170,
                'schedule_at': '2026-12-31T18:00:00Z',
            })
            tt_res = social_upload.validate_package(tt_pkg, 'tiktok', pub, duration=45)
            self.assertFalse(tt_res['ok'])
            self.assertTrue(any('native scheduling' in e for e in tt_res['errors']))
            self.assertTrue(any('150' in w for w in tt_res['warnings']))
            self.assertTrue(any('61s' in w for w in tt_res['warnings']))

            tt_pkg['tiktok']['schedule_at'] = ''
            tt_pkg['tiktok']['title'] = 'T' * 2205
            tt_res2 = social_upload.validate_package(tt_pkg, 'tiktok', pub, duration=65)
            self.assertFalse(tt_res2['ok'])
            self.assertTrue(any('max 2200' in e for e in tt_res2['errors']))

            # TikTok chunk planning: single chunk <= 64 MiB, floor division above 64 MiB
            self.assertEqual(social_upload._tiktok_chunk_plan(30 * 1024 * 1024), (30 * 1024 * 1024, 1))
            self.assertEqual(social_upload._tiktok_chunk_plan(90 * 1024 * 1024), (8 * 1024 * 1024, 11))

    def test_account_storage_secrets_oauth_pkce_refresh_and_probes(self):
        captured = {'token_forms': [], 'probes': []}

        class OAuthAndProbeHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def do_GET(self):
                captured['probes'].append(('GET', self.path, self.headers.get('Authorization', '')))
                if self.path.startswith('/youtube/v3/channels'):
                    body = {'items': [{'id': 'UC_TEST_1', 'snippet': {'title': 'Mothman YT', 'customUrl': '@mothman'}}]}
                elif self.path.startswith('/v22.0/17841400001'):
                    body = {'id': '17841400001', 'username': 'mothman_reels'}
                elif self.path.startswith('/v2/user/info/'):
                    body = {'data': {'user': {'open_id': 'tt_open_99', 'username': 'mothman_tt', 'display_name': 'Mothman'}}}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                raw = json.dumps(body).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                length = int(self.headers.get('Content-Length', '0'))
                raw_body = self.rfile.read(length)
                if self.path in ('/token', '/v2/oauth/token/'):
                    form = {k: v[0] for k, v in parse_qs(raw_body.decode('utf-8')).items()}
                    captured['token_forms'].append((self.path, form))
                    resp = {
                        'access_token': 'oauth-access-' + form.get('grant_type', ''),
                        'refresh_token': 'oauth-refresh-new',
                        'expires_in': 3600,
                    }
                    if self.path == '/v2/oauth/token/':
                        resp['open_id'] = 'tt_open_99'
                elif self.path == '/v2/post/publish/creator_info/query/':
                    captured['probes'].append(('POST', self.path, self.headers.get('Authorization', '')))
                    resp = {'data': {'privacy_level_options': ['SELF_ONLY', 'PUBLIC_TO_EVERYONE'], 'max_video_post_duration_sec': 600}}
                else:
                    self.send_response(404)
                    self.end_headers()
                    return
                out = json.dumps(resp).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        with studio(cut=False), mock_http_server(OAuthAndProbeHandler) as (base_url, _):
            yt = social_accounts.save_account({
                'platform': 'youtube',
                'name': 'YT Primary',
                'client_id': 'yt-client-id',
                'access_token': 'secret-yt-access',
                'refresh_token': 'secret-yt-refresh',
                'client_secret': 'secret-yt-client',
            })
            # Disk JSON MUST NEVER contain secrets
            disk_text = (Path('work/review-workspace/social-accounts.json')).read_text(encoding='utf-8')
            for secret in ('secret-yt-access', 'secret-yt-refresh', 'secret-yt-client'):
                self.assertNotIn(secret, disk_text)

            # Env-var fallback test (runtime only, never written to disk)
            ig = social_accounts.save_account({
                'platform': 'instagram',
                'name': 'IG Primary',
                'account_id': '17841400001',
            })
            with patch.dict(os.environ, {'STUDIO_IG_ACCESS_TOKEN': 'env-ig-token'}, clear=False):
                sec = social_accounts.resolve_secrets(ig['id'])
                self.assertEqual(sec['access_token'], 'env-ig-token')
                ig_probe = social_accounts.test_account(ig['id'], endpoints={'api': base_url})
                self.assertEqual(ig_probe['account']['handle'], '@mothman_reels')
                self.assertEqual(ig_probe['account']['state'], 'verified')
            self.assertNotIn('env-ig-token', Path('work/review-workspace/social-accounts.json').read_text(encoding='utf-8'))

            # OAuth 2.0 + PKCE start, finish, verifier check, and replay rejection
            oauth = social_accounts.start_oauth(yt['id'], redirect_uri='http://127.0.0.1:8765/oauth/callback/youtube')
            parsed = urlsplit(oauth['auth_url'])
            qs = parse_qs(parsed.query)
            self.assertEqual(qs['code_challenge_method'][0], 'S256')
            self.assertEqual(qs['state'][0], oauth['state'])
            finished = social_accounts.finish_oauth(
                'youtube',
                state=oauth['state'],
                code='auth-code-42',
                endpoints={'token': f'{base_url}/token'},
            )
            self.assertEqual(finished['state'], 'connected')
            self.assertTrue(finished['token_expires_at'])
            # Verify PKCE challenge matched sent code_verifier
            sent_verifier = captured['token_forms'][0][1]['code_verifier']
            expected_chal = base64.urlsafe_b64encode(hashlib.sha256(sent_verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
            self.assertEqual(qs['code_challenge'][0], expected_chal)

            # Replaying same OAuth state MUST fail
            with self.assertRaisesRegex(ValueError, 'Invalid, expired, or already used'):
                social_accounts.finish_oauth('youtube', state=oauth['state'], code='auth-code-42', endpoints={'token': f'{base_url}/token'})

            # Token refresh
            refreshed = social_accounts.refresh_token(yt['id'], endpoints={'token': f'{base_url}/token'})
            self.assertEqual(refreshed['state'], 'connected')
            self.assertEqual(social_accounts.resolve_secrets(yt['id'])['access_token'], 'oauth-access-refresh_token')

            # YouTube & TikTok read-only probes
            yt_probe = social_accounts.test_account(yt['id'], endpoints={'api': base_url})
            self.assertEqual(yt_probe['account']['account_id'], 'UC_TEST_1')
            self.assertEqual(yt_probe['account']['handle'], '@mothman')

            tt = social_accounts.save_account({
                'platform': 'tiktok', 'name': 'TT Primary', 'client_id': 'tt-key', 'access_token': 'tt-tok',
            })
            tt_oauth = social_accounts.start_oauth(tt['id'], redirect_uri='http://127.0.0.1:8765/oauth/callback/tiktok')
            tt_qs = parse_qs(urlsplit(tt_oauth['auth_url']).query)
            tt_chal = tt_qs['code_challenge'][0]
            self.assertEqual(len(tt_chal), 64)
            self.assertTrue(all(ch in '0123456789abcdef' for ch in tt_chal))
            with self.assertRaisesRegex(ValueError, 'invalid_grant: bad verifier'):
                social_accounts._apply_token_response(
                    social_accounts._all()[tt['id']],
                    {'error': 'invalid_grant', 'error_description': 'bad verifier'},
                )
            tt_probe = social_accounts.test_account(tt['id'], endpoints={'api': base_url})
            self.assertEqual(tt_probe['account']['account_id'], 'tt_open_99')
            self.assertEqual(tt_probe['account']['handle'], '@mothman_tt')
            found = social_accounts.find_connected_account('tiktok', '@mothman_tt')
            self.assertIsNotNone(found)
            self.assertEqual(found[0]['id'], tt['id'])
            self.assertEqual(found[1]['access_token'], 'tt-tok')
            self.assertTrue(social_accounts._is_token_expiring('2020-01-01T00:00:00Z'))
            self.assertFalse(social_accounts._is_token_expiring('2099-01-01T00:00:00Z'))
            self.assertFalse(social_accounts._is_token_expiring(''))
            tt_ref = social_accounts.save_account({
                'platform': 'tiktok', 'name': 'TT Refresh', 'client_id': 'tt-key',
                'access_token': 'tt-tok-2', 'refresh_token': 'tt-ref-2',
            })
            found_ref = social_accounts.find_connected_account('tiktok', 'TT Refresh')
            self.assertIsNotNone(found_ref)
            self.assertEqual(found_ref[0]['id'], tt_ref['id'])
            self.assertIn('SELF_ONLY', tt_probe['account']['extra']['creator_info']['privacy_level_options'])

            # Regression: remembered TikTok client_secret survives restart + OAuth + metadata edit
            tt_vault = social_accounts.save_account({
                'platform': 'tiktok',
                'name': 'TT Vault',
                'client_id': 'tt-vault-key',
                'client_secret': 'tt-vault-secret',
                'remember': True,
            })
            # Simulate server restart (clears in-memory secrets, leaves vault ref on disk)
            social_accounts._accounts[tt_vault['id']].secrets = {'access_token': '', 'refresh_token': '', 'client_secret': ''}
            tv_oauth = social_accounts.start_oauth(tt_vault['id'], redirect_uri='http://127.0.0.1:8765/oauth/callback/tiktok')
            social_accounts.finish_oauth(
                'tiktok',
                state=tv_oauth['state'],
                code='auth-code-tt',
                endpoints={'token': f'{base_url}/v2/oauth/token/'},
            )
            self.assertEqual(social_accounts.resolve_secrets(tt_vault['id'])['client_secret'], 'tt-vault-secret')
            # Simulate restart + metadata-only edit
            social_accounts._accounts[tt_vault['id']].secrets = {'access_token': '', 'refresh_token': '', 'client_secret': ''}
            social_accounts.save_account({
                'id': tt_vault['id'],
                'version': social_accounts.get_account(tt_vault['id'])['version'],
                'platform': 'tiktok',
                'name': 'TT Vault',
                'handle': '@mothman_tt',
                'client_id': 'tt-vault-key',
                'remember': True,
            })
            sec_after = social_accounts.resolve_secrets(tt_vault['id'])
            self.assertEqual(sec_after['client_secret'], 'tt-vault-secret')
            self.assertEqual(sec_after['access_token'], 'oauth-access-authorization_code')

            # Missing client_secret gives clear actionable message before hitting TikTok
            tt_nosec = social_accounts.save_account({
                'platform': 'tiktok', 'name': 'TT NoSecret', 'client_id': 'tt-key-2',
            })
            ns_oauth = social_accounts.start_oauth(tt_nosec['id'], redirect_uri='http://127.0.0.1:8765/oauth/callback/tiktok')
            with self.assertRaisesRegex(ValueError, 'TikTok requires a Client Secret'):
                social_accounts.finish_oauth(
                    'tiktok',
                    state=ns_oauth['state'],
                    code='code-missing-secret',
                    endpoints={'token': f'{base_url}/v2/oauth/token/'},
                )

    def test_end_to_end_mocked_uploads_and_ticket_binding(self):
        events = []
        ig_polls = {'n': 0}
        tt_polls = {'n': 0}
        yt_thumb_status = {'code': 403}

        class MockPlatformHandler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                return

            def _send(self, code, payload=None, headers=None):
                raw = json.dumps(payload).encode('utf-8') if payload is not None else b''
                self.send_response(code)
                if payload is not None:
                    self.send_header('Content-Type', 'application/json')
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                if raw:
                    self.wfile.write(raw)

            def do_GET(self):
                if self.path.startswith('/v22.0/ig_cont_1?fields=status_code'):
                    ig_polls['n'] += 1
                    status = 'IN_PROGRESS' if ig_polls['n'] == 1 else 'FINISHED'
                    self._send(200, {'status_code': status, 'status': status})
                elif self.path.startswith('/v22.0/ig_media_77?fields=permalink'):
                    self._send(200, {'permalink': 'https://www.instagram.com/reel/MOCK77/'})
                else:
                    self._send(404, {'error': 'not found'})

            def do_POST(self):
                length = int(self.headers.get('Content-Length', '0'))
                body = self.rfile.read(length)
                events.append(('POST', self.path, len(body)))
                base = f'http://127.0.0.1:{self.server.server_address[1]}'

                if self.path.startswith('/upload/youtube/v3/videos?uploadType=resumable'):
                    self._send(200, {}, {'Location': f'{base}/yt-resumable/sess1'})
                elif self.path.startswith('/upload/youtube/v3/thumbnails/set'):
                    self._send(yt_thumb_status['code'], {'items': []})
                elif self.path.startswith('/youtube/v3/commentThreads'):
                    self._send(200, {'id': 'yt_comment_1'})
                elif self.path == '/v22.0/17841400001/media':
                    self._send(200, {'id': 'ig_cont_1', 'uri': f'{base}/rupload_igvideo/ig_cont_1'})
                elif self.path == '/rupload_igvideo/ig_cont_1':
                    assert self.headers.get('Authorization', '').startswith('OAuth ')
                    assert self.headers.get('offset') == '0'
                    assert int(self.headers.get('file_size', '0')) == len(body)
                    self._send(200, {'success': True})
                elif self.path == '/v22.0/17841400001/media_publish':
                    self._send(200, {'id': 'ig_media_77'})
                elif self.path == '/v2/post/publish/creator_info/query/':
                    self._send(200, {'data': {'privacy_level_options': ['SELF_ONLY', 'PUBLIC_TO_EVERYONE']}})
                elif self.path == '/v2/post/publish/inbox/video/init/':
                    self._send(200, {'data': {'publish_id': 'tt_pub_inbox', 'upload_url': f'{base}/tt-upload/inbox'}})
                elif self.path == '/v2/post/publish/video/init/':
                    parsed = json.loads(body.decode('utf-8'))
                    assert parsed['post_info']['privacy_level'] == 'SELF_ONLY'
                    self._send(200, {'data': {'publish_id': 'tt_pub_direct', 'upload_url': f'{base}/tt-upload/direct'}})
                elif self.path == '/v2/post/publish/status/fetch/':
                    parsed = json.loads(body.decode('utf-8'))
                    pid = parsed['publish_id']
                    tt_polls['n'] += 1
                    if pid == 'tt_pub_inbox':
                        self._send(200, {'data': {'status': 'SEND_TO_USER_INBOX'}})
                    else:
                        self._send(200, {'data': {'status': 'PUBLISH_COMPLETE', 'publicaly_available_post_id': ['777123456']}})
                else:
                    self._send(404, {'error': self.path})

            def do_PUT(self):
                length = int(self.headers.get('Content-Length', '0'))
                body = self.rfile.read(length)
                cr = self.headers.get('Content-Range', '')
                events.append(('PUT', self.path, len(body), cr))
                # Parse bytes start-end/total
                rng, total = cr.replace('bytes ', '').split('/')
                _, end = (int(x) for x in rng.split('-'))
                total = int(total)
                if self.path.startswith('/yt-resumable/'):
                    if end + 1 < total:
                        self._send(308)
                    else:
                        self._send(200, {'id': 'yt_vid_999'})
                elif self.path.startswith('/tt-upload/'):
                    self._send(206 if end + 1 < total else 200)
                else:
                    self._send(404)

        with studio(cut=False) as ep, mock_http_server(MockPlatformHandler) as (base_url, _), \
                patch.object(social_upload, 'UPLOAD_CHUNK_SIZE', 1024), \
                patch.object(social_upload, 'POLL_INTERVAL_S', 0.01):
            pub = self._approve_fixture(ep)
            yt = social_accounts.save_account({'platform': 'youtube', 'name': 'YT', 'access_token': 'yt-tok'})
            ig = social_accounts.save_account({'platform': 'instagram', 'name': 'IG', 'account_id': '17841400001', 'access_token': 'ig-tok'})
            tt = social_accounts.save_account({'platform': 'tiktok', 'name': 'TT', 'handle': '@mothman', 'access_token': 'tt-tok'})

            # 1. Dry-run makes ZERO network calls
            pkg = social_upload.load_package(pub, ep)
            pkg['youtube'].update({'cut': 'TikTok.mp4', 'is_short': True, 'thumbnail': 'thumbnail.png', 'pinned_comment': 'Watch part 2!'})
            social_upload.save_package(pub, pkg)
            dry = social_upload.execute_upload(ep.id, 'youtube', yt['id'], dry_run=True)
            self.assertTrue(dry['ok'])
            self.assertTrue(dry['dry_run'])
            self.assertEqual(len(events), 0)

            # 2. Ticket binding mismatch rejects altered metadata
            ticket = dry['ticket']
            tampered_pkg = json.loads(json.dumps(pkg))
            tampered_pkg['youtube']['title'] = 'Changed after preview'
            with self.assertRaisesRegex(ValueError, 'Preview ticket'):
                social_upload.execute_upload(
                    ep.id, 'youtube', yt['id'],
                    package=tampered_pkg, dry_run=False, ticket=ticket, require_ticket=True,
                    endpoints={'api': base_url, 'upload': base_url},
                )
            # Re-preview and execute YouTube (multi-chunk 308 -> 200, non-fatal 403 thumb, comment posted)
            prev_yt = social_upload.preview_upload(ep.id, 'youtube', yt['id'])
            yt_res = social_upload.execute_upload(
                ep.id, 'youtube', yt['id'],
                dry_run=False, ticket=prev_yt['ticket'], require_ticket=True,
                endpoints={'api': base_url, 'upload': base_url},
            )
            self.assertEqual(yt_res['receipt']['video_id'], 'yt_vid_999')
            self.assertEqual(yt_res['receipt']['url'], 'https://youtube.com/shorts/yt_vid_999')
            self.assertEqual(yt_res['receipt']['details']['comment_id'], 'yt_comment_1')
            self.assertFalse(yt_res['receipt']['details']['thumbnail_uploaded'])
            self.assertTrue(any('403' in w for w in yt_res['receipt']['warnings']))
            # Replaying the consumed ticket MUST fail
            with self.assertRaisesRegex(ValueError, 'Preview ticket'):
                social_upload.execute_upload(
                    ep.id, 'youtube', yt['id'],
                    dry_run=False, ticket=prev_yt['ticket'], require_ticket=True,
                    endpoints={'api': base_url, 'upload': base_url},
                )

            # 3. Instagram Reels container -> rupload -> poll -> media_publish -> permalink
            ig_res = social_upload.execute_upload(
                ep.id, 'instagram', ig['id'],
                dry_run=False, endpoints={'api': base_url, 'upload': base_url},
            )
            self.assertEqual(ig_res['receipt']['video_id'], 'ig_media_77')
            self.assertEqual(ig_res['receipt']['url'], 'https://www.instagram.com/reel/MOCK77/')

            # 4. TikTok inbox_draft chunked upload + status poll
            tt_inbox = social_upload.execute_upload(
                ep.id, 'tiktok', tt['id'],
                dry_run=False, endpoints={'api': base_url},
            )
            self.assertEqual(tt_inbox['receipt']['status'], 'inbox_draft')
            self.assertEqual(tt_inbox['receipt']['publish_id'], 'tt_pub_inbox')

            # 5. TikTok direct_post creator_info -> video/init -> chunked PUT -> PUBLISH_COMPLETE
            pkg = social_upload.load_package(pub, ep)
            pkg['tiktok']['mode'] = 'direct_post'
            social_upload.save_package(pub, pkg)
            tt_direct = social_upload.execute_upload(
                ep.id, 'tiktok', tt['id'],
                dry_run=False, endpoints={'api': base_url},
            )
            self.assertEqual(tt_direct['receipt']['status'], 'published')
            self.assertEqual(tt_direct['receipt']['url'], 'https://www.tiktok.com/@mothman/video/777123456')

            # 6. Verify receipts in ready-to-publish manifest and propagation through mark_published
            pub_m = publish._read_manifest(pub)
            self.assertIn('youtube', pub_m['publications'])
            self.assertIn('instagram', pub_m['publications'])
            self.assertIn('tiktok', pub_m['publications'])
            self.assertEqual(pub_m['tiktok_url'], 'https://www.tiktok.com/@mothman/video/777123456')

            done = publish.mark_published(ep.id)
            done_m = publish._read_manifest(done)
            self.assertEqual(done_m['publications']['youtube']['url'], 'https://youtube.com/shorts/yt_vid_999')
            self.assertEqual(done_m['publications']['instagram']['url'], 'https://www.instagram.com/reel/MOCK77/')
            self.assertEqual(done_m['tiktok_url'], 'https://www.tiktok.com/@mothman/video/777123456')
            fm, _ = publish._parse_frontmatter(publish._note_path_for_slug(ep.slug).read_text(encoding='utf-8'))
            self.assertEqual(fm.get('youtube_url'), 'https://youtube.com/shorts/yt_vid_999')
            self.assertEqual(fm.get('instagram_url'), 'https://www.instagram.com/reel/MOCK77/')
            self.assertEqual(fm.get('tiktok_url'), 'https://www.tiktok.com/@mothman/video/777123456')

    def test_review_app_social_routes_and_oauth_callback(self):
        with studio(cut=False) as ep, mock_http_server(app.ReviewHandler) as (base_url, _):
            self._approve_fixture(ep)
            port = urlsplit(base_url).port
            headers = {
                'Host': f'127.0.0.1:{port}',
                'Origin': base_url,
                'Content-Type': 'application/json',
                'X-Review-Token': app._LOCAL_TOKEN,
            }

            def req(method, path, body=None, hdrs=None):
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                try:
                    raw = json.dumps(body).encode('utf-8') if body is not None else None
                    conn.request(method, path, body=raw, headers=hdrs or headers)
                    resp = conn.getresponse()
                    return resp.status, resp.read()
                finally:
                    conn.close()

            # Missing CSRF token MUST be rejected
            st, _ = req('POST', '/api/social/accounts-list', {}, {'Host': f'127.0.0.1:{port}', 'Content-Type': 'application/json'})
            self.assertEqual(st, 403)

            # Save account + list accounts
            st, raw = req('POST', '/api/social/accounts-save', {
                'platform': 'youtube', 'name': 'UI YT', 'client_id': 'cid-1', 'access_token': 'tok-1',
            })
            self.assertEqual(st, 200)
            acc = json.loads(raw)['account']
            self.assertTrue(acc['has_token'])

            st, raw = req('POST', '/api/social/accounts-list', {})
            self.assertEqual(st, 200)
            self.assertEqual(len(json.loads(raw)['accounts']), 1)

            # Package get + save + preview
            st, raw = req('POST', '/api/social/package-get', {'episode': ep.id})
            self.assertEqual(st, 200)
            pkg_data = json.loads(raw)
            self.assertIn('YouTube.mp4', pkg_data['cuts'])

            pkg_data['package']['youtube']['title'] = 'Updated Title'
            st, _ = req('POST', '/api/social/package-save', {'episode': ep.id, 'package': pkg_data['package']})
            self.assertEqual(st, 200)

            st, raw = req('POST', '/api/social/preview', {
                'episode': ep.id, 'platform': 'youtube', 'account_id': acc['id'],
            })
            self.assertEqual(st, 200)
            prev = json.loads(raw)
            self.assertTrue(prev['ok'])
            self.assertTrue(prev['ticket'])

            # Upload without explicit confirmed=True MUST fail
            st, _ = req('POST', '/api/social/upload', {
                'episode': ep.id, 'platform': 'youtube', 'account_id': acc['id'], 'ticket': prev['ticket'],
            })
            self.assertEqual(st, 400)

            # OAuth start + scoped cross-site GET /oauth/callback/youtube
            st, raw = req('POST', '/api/social/oauth-start', {'id': acc['id']})
            self.assertEqual(st, 200)
            oauth_res = json.loads(raw)
            self.assertTrue(parse_qs(urlsplit(oauth_res['auth_url']).query)['redirect_uri'][0].endswith('/oauth/callback/youtube'))

            # Cross-site redirect with invalid state returns 400 static HTML (not blocked by Sec-Fetch-Site)
            st, raw = req(
                'GET',
                '/oauth/callback/youtube?state=bogus&code=123',
                hdrs={'Host': f'127.0.0.1:{port}', 'Sec-Fetch-Site': 'cross-site'},
            )
            self.assertEqual(st, 400)
            self.assertIn(b'social-oauth-done', raw)

            # Cross-site GET to other routes MUST still be blocked by _local()
            st, _ = req(
                'GET',
                '/api/episodes',
                hdrs={'Host': f'127.0.0.1:{port}', 'Sec-Fetch-Site': 'cross-site'},
            )
            self.assertEqual(st, 403)

            # Ensure social.js is served cleanly and GATES prompt remains intact
            st, raw = req('GET', '/ui/social.js', hdrs={'Host': f'127.0.0.1:{port}'})
            self.assertEqual(st, 200)
            self.assertIn(b'window.Social', raw)
            self.assertIn('Never approve, publish', review_prompts.GATES)

    def test_approve_preserves_tiktok_upload_sheet_and_no_temporex_default(self):
        ep = stories.Episode(
            id='upload-sheet-test',
            title='Upload-Sheet-Test',
            part=None,
            duration=65,
            script=[(0, 'The siren rang twice.')],
            scene_module='scene.py',
            sound_key='upload-sheet-test',
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            rev = root / 'review' / ep.slug
            pub = root / 'ready-to-publish' / ep.slug
            rev.mkdir(parents=True)
            (rev / 'TikTok.mp4').write_bytes(b'fake-mp4-data')
            mp4 = rev / 'TikTok.mp4'
            (rev / 'manifest.json').write_text(json.dumps({
                'id': ep.id,
                'slug': ep.slug,
                'status': 'review',
                'files': {'TikTok.mp4': {'size': mp4.stat().st_size, 'sha256': publish._sha256(mp4)}},
            }), encoding='utf-8')
            custom_sheet = 'Primary TikTok sound: Quiet Signal by Demo Artist\nSearch: quiet signal slowed\n'
            (rev / 'tiktok-upload.txt').write_text(custom_sheet, encoding='utf-8')
            (rev / 'upload-package.json').write_text(json.dumps({
                'schema_version': 1,
                'story_id': ep.id,
                'slug': ep.slug,
                'tiktok': {'sound_search_hint': 'quiet signal slowed'},
            }), encoding='utf-8')

            with (
                patch.object(publish, 'get_episode', return_value=ep),
                patch.object(publish, 'review_dir', return_value=rev),
                patch.object(publish, 'publish_dir', return_value=pub),
                patch.object(publish, '_update_note_frontmatter'),
                patch.object(publish, 'sync_vault'),
            ):
                publish.approve(ep.id, cut='tiktok', copy_mode=True, force=True)
                self.assertEqual((pub / 'tiktok-upload.txt').read_text(encoding='utf-8'), custom_sheet)
                self.assertNotIn('TEMPOREX', (pub / 'tiktok-upload.txt').read_text(encoding='utf-8'))

                # When tiktok-upload.txt is absent, fallback uses upload-package.json hint (never TEMPOREX)
                (rev / 'tiktok-upload.txt').unlink()
                (pub / 'tiktok-upload.txt').unlink()
                publish.approve(ep.id, cut='tiktok', copy_mode=True, force=True)
                fallback = (pub / 'tiktok-upload.txt').read_text(encoding='utf-8')
                self.assertIn('quiet signal slowed', fallback)
                self.assertNotIn('TEMPOREX', fallback)

                pkg = social_upload.default_package(ep, pub)
                self.assertEqual(pkg['tiktok']['sound_search_hint'], '')


if __name__ == '__main__':
    unittest.main()
