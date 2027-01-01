"""Isolated unit tests for the 8-variant test pipeline and TikTok Brain Rotter judge."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import daily_loop
import review_studio
import test_pipeline


class TestPipelineTests(unittest.TestCase):
    def test_create_update_score_rank_and_promote(self):
        with TemporaryDirectory() as tmp:
            pdir = Path(tmp) / 'test-pipeline'
            run = test_pipeline.create_run('pier-test', niche='horror', concept='Foghorn answers back', pipeline_dir=pdir)
            self.assertEqual([v['id'] for v in run['variants']], ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'])
            self.assertEqual(run['pass_score'], 81)
            self.assertIn('Deadpan / Tonal Contrast', run['variants'][7]['lens'])
            self.assertEqual(run['status'], 'drafting')

            for vid in ('A', 'B', 'C', 'D', 'E', 'F', 'G', 'H'):
                test_pipeline.update_variant(
                    'pier-test', vid,
                    hook=f'Hook for variant {vid}.',
                    voice_plan='deep + radio FX' if vid == 'C' else 'adam',
                    storyboard_path=f'work/test-pipeline/pier-test/{vid}-board.jpg',
                    frame1_path=f'work/test-pipeline/pier-test/{vid}-f1.png',
                    pipeline_dir=pdir,
                )

            loaded = test_pipeline.load_run('pier-test', pipeline_dir=pdir)
            self.assertEqual(loaded['status'], 'awaiting_judge')

            # Variant A: SWIPE_PAST (45/100) -> blocked
            test_pipeline.score_variant(
                'pier-test', 'A',
                scroll_stop=9, hook_punch=9, pacing_resets=9, phone_clarity=9, payoff_rewatch=9,
                verdict_note='Too dark on Frame 1.',
                pipeline_dir=pdir,
            )
            with self.assertRaises(ValueError):
                test_pipeline.promote_winner('pier-test', 'A', pipeline_dir=pdir)

            # Variant B: exactly 80/100 -> REVISE, NOT approved (must be strictly above 80, i.e. 81+)
            at_80 = test_pipeline.score_variant(
                'pier-test', 'B',
                scroll_stop=16, hook_punch=16, pacing_resets=16, phone_clarity=16, payoff_rewatch=16,
                verdict_note='Close, needs stronger Frame 1.',
                pipeline_dir=pdir,
            )
            self.assertFalse(at_80['ready_to_promote'])
            self.assertEqual(next(v for v in at_80['variants'] if v['id'] == 'B')['review']['verdict'], 'REVISE')
            with self.assertRaisesRegex(ValueError, 'above 80'):
                test_pipeline.promote_winner('pier-test', 'B', pipeline_dir=pdir)

            # Score remaining variants D-H at 70 and Variant C at 87/100 (VIRAL_CANDIDATE)
            for vid in ('D', 'E', 'F', 'G', 'H'):
                test_pipeline.score_variant(
                    'pier-test', vid,
                    scroll_stop=14, hook_punch=14, pacing_resets=14, phone_clarity=14, payoff_rewatch=14,
                    verdict_note='Solid draft.',
                    pipeline_dir=pdir,
                )
            judged = test_pipeline.score_variant(
                'pier-test', 'C',
                scroll_stop=18, hook_punch=18, pacing_resets=17, phone_clarity=17, payoff_rewatch=17,
                verdict_note='Instant stop and rewatch loop.',
                pipeline_dir=pdir,
            )
            self.assertEqual(judged['status'], 'judged')
            self.assertEqual(judged['leader_id'], 'C')
            self.assertEqual(judged['leader_score'], 87)
            self.assertTrue(judged['ready_to_promote'])

            # Invalid score range rejected
            with self.assertRaises(ValueError):
                test_pipeline.score_variant(
                    'pier-test', 'C',
                    scroll_stop=25, hook_punch=10, pacing_resets=10, phone_clarity=10, payoff_rewatch=10,
                    pipeline_dir=pdir,
                )

            v_prompt = test_pipeline.build_variants_prompt('pier-test', pipeline_dir=pdir)
            self.assertIn('Variant A', v_prompt)
            self.assertIn('pier-test', v_prompt)
            self.assertIn('prompt-script-judge', v_prompt)
            self.assertIn('prose-craft.md', v_prompt)
            self.assertIn('story_engine', v_prompt)
            self.assertIn('comment_bait', v_prompt)
            self.assertIn('opening 2-3 words', v_prompt)

            sj_prompt = test_pipeline.build_script_judge_prompt('pier-test', pipeline_dir=pdir)
            self.assertIn('Screenplay Judge', sj_prompt)
            self.assertIn('95+', sj_prompt)
            self.assertIn('score-script', sj_prompt)
            self.assertIn('scrap-idea', sj_prompt)
            self.assertIn('approve-scripts', sj_prompt)
            self.assertIn('filter verbs', sj_prompt)
            self.assertIn("wasn't X, it was Y", sj_prompt)
            self.assertNotIn('Kill-Switch', sj_prompt)
            self.assertIn('5 fresh contexts', sj_prompt)
            for vid in 'BCH':
                test_pipeline.record_rule_check('pier-test', vid, 'pass', pipeline_dir=pdir)

            shortlisted = test_pipeline.approve_scripts(
                'pier-test', ['B', 'C', 'H'], note='Sharpest stakes and twists.', pipeline_dir=pdir,
            )
            self.assertEqual(shortlisted['script_shortlist'], ['B', 'C', 'H'])
            self.assertEqual(sum(1 for v in shortlisted['variants'] if v['script_approved']), 3)

            j_prompt = test_pipeline.build_brain_rotter_prompt('pier-test', pipeline_dir=pdir)
            self.assertIn('tiktok-scroll-judge', j_prompt)
            self.assertIn('Top 3 Screenplay-Judge-approved', j_prompt)
            self.assertIn('C-board.jpg', j_prompt)
            self.assertNotIn('A-board.jpg', j_prompt)
            self.assertIn('voice=deep + radio FX', j_prompt)

            promoted = test_pipeline.promote_winner('pier-test', pipeline_dir=pdir)
            self.assertEqual(promoted['run']['winner_id'], 'C')
            self.assertEqual(promoted['run']['status'], 'promoted')
            winner_file = pdir / 'pier-test' / 'winner.json'
            self.assertTrue(winner_file.is_file())
            self.assertEqual(json.loads(winner_file.read_text(encoding='utf-8'))['variant']['id'], 'C')

            self.assertIn('scroll-judge-playbook.md', v_prompt)
            self.assertIn('5-second drop-off risk map', v_prompt)
            self.assertIn('scroll-judge-playbook.md', j_prompt)
            self.assertIn('Live Channel Outcomes', j_prompt)
            self.assertIn('DROP-OFF RISK', j_prompt)
            self.assertIn('empty-landscape', j_prompt)
            post_prompt = test_pipeline.build_post_render_judge_prompt('pier-test', pipeline_dir=pdir)
            self.assertIn('editor-note', post_prompt)
            self.assertIn('scroll-judge-playbook.md', post_prompt)

            doctor_prompt = test_pipeline.build_prose_doctor_prompt('pier-test', pipeline_dir=pdir)
            self.assertIn('Prose & Hook Doctor', doctor_prompt)
            self.assertIn('prose-craft.md', doctor_prompt)
            self.assertIn('POSTMORTEM', doctor_prompt)
            self.assertIn('Top 3 approved scripts', doctor_prompt)
            self.assertIn('Variant B', doctor_prompt)
            self.assertIn('Variant C', doctor_prompt)
            self.assertIn('Variant H', doctor_prompt)
            self.assertNotIn('Variant A', doctor_prompt)
            self.assertIn('TikTok Brain Rotter', doctor_prompt)
            self.assertIn('--strict-prose', doctor_prompt)

            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = test_pipeline.main(['--dir', str(pdir), 'prompt-prose-doctor', '--slug', 'pier-test'])
            self.assertEqual(rc, 0)
            self.assertIn('Prose & Hook Doctor', buf.getvalue())

            with_note = test_pipeline.add_editor_note(
                'pier-test',
                '0.0-2.1s',
                'Opening holds empty dock too long.',
                'Start directly on the sonar ping close-up and flash the silhouette at 0.4s.',
                pipeline_dir=pdir,
            )
            self.assertEqual(len(with_note['editor_notes']), 1)
            self.assertEqual(with_note['editor_notes'][0]['timestamp'], '0.0-2.1s')
            self.assertFalse(with_note['editor_notes'][0]['resolved'])

    def test_review_studio_pipeline_dispatch(self):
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
                pipeline_dir=root / 'test-pipeline',
            )
            st = review_studio.dispatch('pipeline_create', {
                'slug': 'office-ghost',
                'niche': 'comedy',
                'concept': 'Haunted printer refuses overtime',
            }, **kw)
            self.assertEqual(len(st['pipeline_runs']), 1)
            self.assertIn('comedy', st['niches'])

            st = review_studio.dispatch('pipeline_update', {
                'slug': 'office-ghost',
                'variant': 'B',
                'hook': 'Our office printer unionized.',
                'voice_plan': 'gruff + office mic',
                'storyboard_path': 'board-b.jpg',
            }, **kw)
            self.assertEqual(next(v for v in st['pipeline_runs'][0]['variants'] if v['id'] == 'B')['voice_plan'], 'gruff + office mic')
            st = review_studio.dispatch('pipeline_score', {
                'slug': 'office-ghost',
                'variant': 'B',
                'scroll_stop': 17,
                'hook_punch': 18,
                'pacing_resets': 16,
                'phone_clarity': 17,
                'payoff_rewatch': 16,
                'verdict_note': 'Funny Frame 1.',
            }, **kw)
            self.assertEqual(st['pipeline_runs'][0]['leader_id'], 'B')
            self.assertEqual(st['pipeline_runs'][0]['leader_score'], 84)

            itp = review_studio.dispatch('pipeline_prompt', {'slug': 'office-ghost', 'kind': 'idea_test'}, **kw)
            self.assertIn('8-Idea Concept Tournament', itp['text'])
            self.assertEqual(itp['tier'], 'balanced')
            ijp = review_studio.dispatch('pipeline_prompt', {'slug': 'office-ghost', 'kind': 'idea_judge'}, **kw)
            self.assertIn('Blind Concept Judge', ijp['text'])
            self.assertEqual(ijp['tier'], 'lightweight')
            jp = review_studio.dispatch('pipeline_prompt', {'slug': 'office-ghost', 'kind': 'judge'}, **kw)
            self.assertIn('TikTok Brain Rotter', jp['text'])
            self.assertEqual(jp['tier'], 'balanced')
            vp = review_studio.dispatch('pipeline_prompt', {'slug': 'office-ghost', 'kind': 'variants'}, **kw)
            self.assertIn('8-Variant Script & Storyboard Builder', vp['text'])
            sjp = review_studio.dispatch('pipeline_prompt', {'slug': 'office-ghost', 'kind': 'script_judge'}, **kw)
            self.assertIn('Screenplay Judge', sjp['text'])
            self.assertEqual(sjp['tier'], 'lightweight')
            pdp = review_studio.dispatch('pipeline_prompt', {'slug': 'office-ghost', 'kind': 'prose_doctor'}, **kw)
            self.assertIn('Prose & Hook Doctor', pdp['text'])
            self.assertEqual(pdp['tier'], 'heavy')
            pjp = review_studio.dispatch('pipeline_prompt', {'slug': 'office-ghost', 'kind': 'post_judge'}, **kw)
            self.assertIn('Post-Render TikTok Brain Rotter', pjp['text'])
            self.assertEqual(pjp['tier'], 'balanced')
            self.assertEqual(len(st['pipeline_runs'][0]['variants']), 8)

            res = review_studio.dispatch('pipeline_promote', {'slug': 'office-ghost'}, **kw)
            self.assertEqual(res['winner']['variant']['id'], 'B')
            self.assertEqual(res['state']['pipeline_runs'][0]['status'], 'promoted')


    def test_default_runs_report_each_step_and_checkpoint_only_finished_stages(self):
        with TemporaryDirectory() as tmp, \
                patch.object(test_pipeline, 'DEFAULT_PIPELINE_DIR', Path(tmp)), \
                patch.object(daily_loop, 'update_pipeline_stage') as stage, \
                patch.object(review_studio, 'emit_heartbeat') as beat:
            kw = {'pipeline_dir': Path(tmp)}
            test_pipeline.create_run('pier-test', niche='horror', concept='Foghorn answers back', **kw)
            test_pipeline.update_variant('pier-test', 'A', hook='The horn said my name.', **kw)
            test_pipeline.score_variant('pier-test', 'A', scroll_stop=18, hook_punch=18, pacing_resets=17, phone_clarity=17, payoff_rewatch=17, **kw)
            test_pipeline.add_editor_note('pier-test', '4.0s', 'Too dark', 'Lift the key', **kw)
            stage.assert_not_called()
            self.assertEqual([c.args[1:3] for c in beat.call_args_list], [('script', 'running'), ('storyboard_judge', 'done'), ('render_critic', 'running')])
            self.assertIn('87/100', beat.call_args_list[1].kwargs['note'])

            for vid in 'ABC':
                test_pipeline.record_rule_check('pier-test', vid, 'pass', **kw)
            test_pipeline.approve_scripts('pier-test', 'A,B,C', **kw)
            test_pipeline.promote_winner('pier-test', 'A', **kw)
            self.assertEqual([c.args[1:3] for c in stage.call_args_list], [('scripts_top3', 'done'), ('winner_81', 'done')])

    def test_logic_check_precedes_blind_judging(self):
        with TemporaryDirectory() as tmp:
            kw = {'pipeline_dir': Path(tmp)}
            test_pipeline.create_run('logic', **kw)
            for build in (test_pipeline.build_idea_test_prompt, test_pipeline.build_variants_prompt,
                          test_pipeline.build_prose_doctor_prompt):
                self.assertIn('simplest safe alternative', build('logic', **kw))
            judge = test_pipeline.build_idea_judge_prompt('logic', **kw)
            self.assertIn('Do not cap or deduct points for logic holes', judge)
            self.assertIn('Select only ideas that passed the rule check', judge)
            draft = test_pipeline.build_idea_test_prompt('logic', **kw)
            self.assertIn('Keep passing ideas unchanged', draft)
            self.assertIn('competent decision', draft)
            self.assertIn('on one rule', draft)
            self.assertNotIn('1-2 lines', draft)
            self.assertNotIn('competent decision', judge)
            self.assertNotIn('simplest safe alternative', judge)

    def test_scripts_keep_full_narration_and_rule_check_precedes_judge(self):
        with TemporaryDirectory() as tmp:
            kw = {'pipeline_dir': Path(tmp)}
            test_pipeline.create_run('shape', **kw)
            test_pipeline.record_ideas('shape', [{'title': 'T', 'premise': 'P', 'twist': 'E'}], **kw)
            self.assertIn('P | outcome=E', test_pipeline.build_rule_check_prompt('shape', **kw))
            self.assertIn('prompt-rule-check', test_pipeline.build_idea_test_prompt('shape', **kw))
            for build in (test_pipeline.build_variants_prompt, test_pipeline.build_prose_doctor_prompt):
                self.assertIn('full narration', build('shape', **kw))
            narration = 'word ' * 200 + 'end'
            test_pipeline.update_variant('shape', 'A', script_summary=narration, **kw)
            self.assertIn(narration, test_pipeline.build_script_judge_prompt('shape', **kw))
            self.assertIn(narration, test_pipeline.build_rule_check_prompt('shape', scripts=True, **kw))
            for build in (test_pipeline.build_variants_prompt, test_pipeline.build_prose_doctor_prompt):
                self.assertIn('--scripts', build('shape', **kw))

    def test_full_idea_survives_judging_and_script_handoff(self):
        with TemporaryDirectory() as tmp:
            kw = {'pipeline_dir': Path(tmp)}
            test_pipeline.create_run('long-idea', **kw)
            idea = {field: 'detail ' * 90 + field + ' ending.'
                    for field in ('title', 'premise', 'twist', 'frame1_hook')}
            test_pipeline.record_ideas('long-idea', [idea], **kw)
            packet = test_pipeline.build_idea_judge_prompt('long-idea', **kw)
            for value in idea.values():
                self.assertIn(value, packet)
            test_pipeline.record_rule_check('long-idea', 'I1', 'pass', **kw)
            test_pipeline.select_idea('long-idea', 'I1', **kw)
            script = test_pipeline.build_variants_prompt('long-idea', **kw)
            self.assertIn(idea['premise'], script)
            self.assertIn(idea['twist'], script)

    def test_idea_tournament_and_script_95_scrap_loop(self):
        with TemporaryDirectory() as tmp:
            pdir = Path(tmp) / 'test-pipeline'
            test_pipeline.create_run('concept-loop', niche='horror', concept='An explicit relationship', pipeline_dir=pdir)
            ideas = [
                {'title': f'Idea {i}', 'premise': f'Premise {i}', 'twist': f'Twist {i}', 'frame1_hook': f'Hook image {i}'}
                for i in range(1, 9)
            ]
            rec = test_pipeline.record_ideas('concept-loop', ideas, pipeline_dir=pdir)
            self.assertEqual(rec['status'], 'awaiting_idea_judge')
            self.assertEqual(len(rec['ideas']), 8)

            it_prompt = test_pipeline.build_idea_test_prompt('concept-loop', pipeline_dir=pdir)
            self.assertIn('8-Idea Concept Tournament', it_prompt)
            ij_prompt = test_pipeline.build_idea_judge_prompt('concept-loop', pipeline_dir=pdir)
            self.assertIn('Idea 3', ij_prompt)
            self.assertIn('select-idea', ij_prompt)
            self.assertNotIn('Kill-Switch', ij_prompt)

            with self.assertRaises(ValueError):
                test_pipeline.select_idea('concept-loop', 'I3', pipeline_dir=pdir)
            test_pipeline.record_rule_check('concept-loop', 'I3', 'pass', pipeline_dir=pdir)
            picked = test_pipeline.select_idea('concept-loop', 'I3', score=91, note='Strongest twist.', pipeline_dir=pdir)
            self.assertEqual(picked['selected_idea']['id'], 'I3')
            self.assertIn('Idea 3', picked['concept'])
            self.assertEqual(picked['script_edit_round'], 0)

            with self.assertRaises(ValueError):
                test_pipeline.score_script('concept-loop', 'A', score=96, pipeline_dir=pdir)
            test_pipeline.record_rule_check('concept-loop', 'A', 'pass', pipeline_dir=pdir)

            # Edits 1 and 2 below 95 -> edit_script
            r1 = test_pipeline.score_script('concept-loop', 'A', score=[50, 90, 80, 79, 81], note='Flat ending.', advance_round=True, pipeline_dir=pdir)
            self.assertEqual(r1['decision']['action'], 'edit_script')
            self.assertEqual(r1['decision']['edits_remaining'], 2)
            r2 = test_pipeline.score_script('concept-loop', 'A', score=89, note='Better hook, weak mid.', advance_round=True, pipeline_dir=pdir)
            self.assertEqual(r2['decision']['action'], 'edit_script')
            self.assertEqual(r2['decision']['edits_remaining'], 1)
            # Edit 3 still below 95 -> scrap_idea
            r3 = test_pipeline.score_script('concept-loop', 'A', score=84, note='Under the floor.', advance_round=True, pipeline_dir=pdir)
            self.assertEqual(r3['decision']['action'], 'scrap_idea')
            self.assertEqual(r3['decision']['edits_remaining'], 0)

            # Scrap archives Idea 3 and resets cleanly for cycle 2
            scr = test_pipeline.scrap_idea('concept-loop', reason='Stalled at 89 after 3 edits', pipeline_dir=pdir)
            self.assertFalse(scr['cycle_cap_reached'])
            self.assertEqual(scr['run']['idea_cycle'], 2)
            self.assertEqual(scr['run']['status'], 'awaiting_idea_test')
            self.assertEqual(len(scr['run']['scrapped_ideas']), 1)
            self.assertEqual(scr['run']['scrapped_ideas'][0]['best_script_score'], 84)
            self.assertEqual(scr['run']['script_edit_round'], 0)
            it_prompt_c2 = test_pipeline.build_idea_test_prompt('concept-loop', pipeline_dir=pdir)
            self.assertIn('Creator seed / direction: An explicit relationship', it_prompt_c2)
            self.assertIn('Judge scores are predictions', it_prompt_c2)
            self.assertIn('Give no bonus', ij_prompt)
            self.assertNotIn('domestic betrayal', it_prompt_c2)
            self.assertIn('Idea 3', it_prompt_c2)
            self.assertIn('DO NOT REPEAT', it_prompt_c2)

            # Cycle 2 hits 96 -> advances to storyboards
            test_pipeline.record_ideas('concept-loop', ideas, pipeline_dir=pdir)
            test_pipeline.record_rule_check('concept-loop', 'I5', 'pass', pipeline_dir=pdir)
            test_pipeline.select_idea('concept-loop', 'I5', score=94, pipeline_dir=pdir)
            test_pipeline.record_rule_check('concept-loop', 'B', 'pass', pipeline_dir=pdir)
            r_pass = test_pipeline.score_script('concept-loop', 'B', score=96, note='Blue elite!', advance_round=True, pipeline_dir=pdir)
            self.assertEqual(r_pass['decision']['action'], 'advance_to_storyboards')
            self.assertTrue(r_pass['run']['script_gate_passed'])

            # A rewrite clears the check; the floor applies only after the last edit
            test_pipeline.update_variant('concept-loop', 'B', script_summary='rewritten', pipeline_dir=pdir)
            with self.assertRaises(ValueError):
                test_pipeline.approve_scripts('concept-loop', 'B', pipeline_dir=pdir)
            test_pipeline.record_rule_check('concept-loop', 'B', 'pass', pipeline_dir=pdir)
            floor = test_pipeline.score_script('concept-loop', 'B', score=85, advance_round=True, pipeline_dir=pdir)
            self.assertEqual(floor['decision']['action'], 'edit_script')
            for _ in range(2):
                floor = test_pipeline.score_script('concept-loop', 'B', score=85, advance_round=True, pipeline_dir=pdir)
            self.assertEqual(floor['decision']['action'], 'advance_to_storyboards')

            # Cycle cap prevents infinite loop after MAX_IDEA_CYCLES
            test_pipeline.scrap_idea('concept-loop', reason='test cycle 2', pipeline_dir=pdir)
            cap = test_pipeline.scrap_idea('concept-loop', reason='test cycle 3', pipeline_dir=pdir)
            self.assertTrue(cap['cycle_cap_reached'])
            self.assertEqual(cap['run']['status'], 'idea_cycle_cap')


if __name__ == '__main__':
    unittest.main()
