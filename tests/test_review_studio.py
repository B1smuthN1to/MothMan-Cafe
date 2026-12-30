"""Isolated tests for the Review App Channels & Agents control center and audio-check caching."""
from __future__ import annotations

import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest import mock

import review_app
import review_studio
import stories


class ReviewStudioTests(unittest.TestCase):
    def test_channels_radar_harnesses_routing_and_prompts(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            kw = dict(
                channels_path=root / 'channels.json',
                profile_path=root / 'profile.json',
                history_path=root / 'history.jsonl',
                loop_dir=root / 'loop',
                radar_path=root / 'radar.json',
                activity_path=root / 'activity.json',
                routing_path=root / 'routing.json',
                handoff_path=root / 'handoff.json',
            )

            st = review_studio.dispatch('channel_add', {
                'platform': 'youtube',
                'url': '@HorrorDemo',
                'niche': 'horror',
                'series_format': 'analog-kaiju',
            }, **kw)
            self.assertEqual(len(st['channels']), 1)
            self.assertEqual(st['channels'][0]['niche'], 'horror')

            st = review_studio.dispatch('channel_add', {
                'platform': 'tiktok',
                'url': '@ComedyDemo',
                'niche': 'comedy',
                'series_format': 'skit',
            }, **kw)
            self.assertIn('horror', st['niches'])
            self.assertIn('comedy', st['niches'])

            st = review_studio.dispatch('radar_add_channel', {
                'platform': 'tiktok',
                'handle': '@RefHorror',
                'url': 'https://www.tiktok.com/@RefHorror',
                'niche': 'horror',
                'why_viral': 'Fast 1.2s muted hook',
            }, **kw)
            rc_id = st['radar']['channels'][0]['id']
            self.assertEqual(st['radar']['channels'][0]['niche'], 'horror')

            st = review_studio.dispatch('radar_add_idea', {
                'platform': 'youtube',
                'niche': 'comedy',
                'title': 'Office Printer Union',
                'hook_pattern': 'Printer jams on payday',
                'views_note': '1.4M in 2d',
            }, **kw)
            idea_id = st['radar']['ideas'][0]['id']
            self.assertEqual(st['radar']['ideas'][0]['status'], 'watch')

            st = review_studio.dispatch('radar_update_idea', {'id': idea_id, 'status': 'queued'}, **kw)
            self.assertEqual(st['radar']['ideas'][0]['status'], 'queued')

            prompt = review_studio.dispatch('stage_prompt', {
                'stage': 'script',
                'niche': 'comedy',
                'episode_id': 'printer-1',
                'idea_id': idea_id,
            }, **kw)
            self.assertIn('Office Printer Union', prompt['text'])
            self.assertIn('heartbeat', prompt['text'])
            self.assertIn('comedy', prompt['text'])

            radar_prompt = review_studio.dispatch('stage_prompt', {'stage': 'radar_research', 'niche': 'comedy'}, **kw)
            self.assertIn('comedy', radar_prompt['text'])

            st = review_studio.dispatch('harness_update', {
                'harness': 'Freehand',
                'stage': 'model_rig',
                'status': 'running',
                'episode': 'ep-01',
                'tier': 'balanced',
                'note': 'Testing rig',
            }, **kw)
            freehand = next(h for h in st['harnesses'] if h['harness'] == 'Freehand')
            self.assertEqual(freehand['status'], 'running')
            self.assertEqual(freehand['episode'], 'ep-01')

            st = review_studio.dispatch('harness_clear', {'harness': 'Freehand'}, **kw)
            freehand = next(h for h in st['harnesses'] if h['harness'] == 'Freehand')
            self.assertEqual(freehand['status'], 'idle')

            routing = {s: {'harness': 'Claude', 'tier': 'lightweight', 'goal': 'Keep lean'} for s in st['stage_order']}
            routing['script']['harness'] = 'Antigravity'
            st = review_studio.dispatch('routing_save', {'routing': routing, 'sync_handoff': True}, **kw)
            self.assertEqual(st['routing']['script']['harness'], 'Antigravity')
            self.assertEqual(st['handoff'], {'producer': 'Claude', 'writer': 'Antigravity'})

            st = review_studio.dispatch('radar_remove_idea', {'id': idea_id}, **kw)
            st = review_studio.dispatch('radar_remove_channel', {'id': rc_id}, **kw)
            st = review_studio.dispatch('channel_remove', {'platform': 'tiktok', 'url': '@ComedyDemo'}, **kw)
            self.assertEqual(len(st['radar']['ideas']), 0)
            self.assertEqual(len(st['radar']['channels']), 0)
            self.assertEqual(len(st['channels']), 1)

    def test_episode_payload_caches_audio_check(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            aud = root / 'audio'
            aud.mkdir()
            for name in ('captions.json', 'narration.wav', 'clean.wav', 'mix.wav'):
                (aud / name).write_bytes(b'x')
            ep = stories.Episode(
                id='cache-test-ep',
                title='Cache-Test',
                part=None,
                duration=65,
                script=[(0, 'Signal started at midnight.')],
                scene_module='scene.py',
                sound_key='cache-test-ep',
                style='analog',
                require_town_hook=False,
            )
            review_app._AUDIO_CHECK_CACHE.pop(ep.id, None)
            with (
                mock.patch.object(stories, 'audio_dir', return_value=aud),
                mock.patch.object(stories, 'review_dir', return_value=root / 'rev'),
                mock.patch.object(stories, 'publish_dir', return_value=root / 'pub'),
                mock.patch.object(stories, 'published_dir', return_value=root / 'done'),
                mock.patch.object(review_app, '_read_vault_frontmatter', return_value={}),
                mock.patch.object(review_app.check, 'check_script', return_value=(['SIGNAL'], 4)),
                mock.patch.object(review_app.check, 'check_audio', return_value=(0.0, 0.0)) as mock_audio,
            ):
                p1 = review_app._episode_payload(ep)
                p2 = review_app._episode_payload(ep)
                self.assertTrue(p1['audio_ok'])
                self.assertTrue(p2['audio_ok'])
                self.assertEqual(mock_audio.call_count, 1)
                (aud / 'mix.wav').write_bytes(b'changed-payload')
                review_app._episode_payload(ep)
                self.assertEqual(mock_audio.call_count, 2)
            review_app._AUDIO_CHECK_CACHE.pop(ep.id, None)

    def test_http_serves_studio_ui_and_state_endpoint(self):
        server = review_app.serve(port=0, open_browser=False)
        self.assertIsNotNone(server)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            conn.request('GET', '/ui/studio.js')
            resp = conn.getresponse()
            js = resp.read().decode('utf-8')
            self.assertEqual(resp.status, 200)
            self.assertIn('StudioHub', js)
            conn.close()

            conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
            conn.request('POST', '/api/studio/state', body=b'{}', headers={
                'Content-Type': 'application/json',
                'X-Review-Token': review_app._LOCAL_TOKEN,
            })
            resp = conn.getresponse()
            data = json.loads(resp.read().decode('utf-8'))
            self.assertEqual(resp.status, 200)
            self.assertIn('harnesses', data)
            self.assertIn('routing', data)
            self.assertIn('radar', data)
            conn.close()
        finally:
            server.shutdown()
            server.server_close()


if __name__ == '__main__':
    unittest.main()
