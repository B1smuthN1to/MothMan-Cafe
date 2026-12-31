"""Pre-production 8-variant test pipeline with TikTok Brain Rotter storyboard scoring."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from statistics import median

import creative_guidance
from review_store import read_json, write_json

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PIPELINE_DIR = ROOT / 'work' / 'test-pipeline'
VIRAL_PASS_SCORE = 81
STANDOUT_TARGET_SCORE = 90
BLUE_ELITE_SCORE = 95
SCRIPT_BLUE_TARGET = BLUE_ELITE_SCORE
SCRIPT_FLOOR = 85
JUDGE_READERS = 5
TIE_MARGIN = 4
MAX_SCRIPT_EDITS = 3
MAX_IDEA_CYCLES = 3
IDEA_COUNT = 8
SWIPE_CUTOFF = 60
DEFAULT_VARIANT_COUNT = 8
RUBRIC_KEYS = ('scroll_stop', 'hook_punch', 'pacing_resets', 'phone_clarity', 'payoff_rewatch')
DEFAULT_LENSES = {
    'A': 'Shock / Visual Threat Frame-1',
    'B': 'Rule / Curiosity Gap Hook',
    'C': 'POV Immersion / Twist Payoff',
    'D': 'Contrarian / Reverse Reveal',
    'E': 'Audio-First Cold Open',
    'F': 'Ticking-Clock Countdown Stake',
    'G': 'Uncanny Detail Close-Up',
    'H': 'Deadpan / Tonal Contrast (Unexpected Flip)',
    'I': 'Found-Footage / Tape Evidence',
    'J': 'Social Dilemma / Comment Debate',
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def _validate_slug(slug: str) -> str:
    clean = str(slug or '').strip().lower()
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{0,79}', clean):
        raise ValueError(f'Invalid slug {slug!r}: use lowercase letters, digits, and hyphens (1-80 chars).')
    return clean


def _validate_variant_id(variant_id: str) -> str:
    clean = str(variant_id or '').strip().upper()
    if not re.fullmatch(r'[A-J]', clean):
        raise ValueError(f'Invalid variant ID {variant_id!r}: expected one of A through J.')
    return clean


def _clean_niche(raw: str | None) -> str:
    val = re.sub(r'[^a-z0-9_-]+', '-', str(raw or 'horror').strip().lower()).strip('-')
    return val or 'horror'


def _clean_text(raw: str | None, limit: int | None = 360) -> str:
    return ' '.join(str(raw or '').split())[:limit]


def _run_path(slug: str, pipeline_dir: Path) -> Path:
    return pipeline_dir / _validate_slug(slug) / 'run.json'


def _verdict(score: int) -> str:
    if score >= VIRAL_PASS_SCORE:
        return 'VIRAL_CANDIDATE'
    if score >= SWIPE_CUTOFF:
        return 'REVISE'
    return 'SWIPE_PAST'


def _tier_color(score: int) -> str:
    if score >= BLUE_ELITE_SCORE:
        return 'blue'
    if score >= STANDOUT_TARGET_SCORE:
        return 'green'
    if score >= VIRAL_PASS_SCORE:
        return 'amber'
    return 'red'


def _score_band(score: int) -> str:
    if score >= BLUE_ELITE_SCORE:
        return 'BLUE_ELITE'
    if score >= STANDOUT_TARGET_SCORE:
        return 'GREEN_STRONG'
    if score >= VIRAL_PASS_SCORE:
        return 'AMBER_FLOOR'
    if score >= SWIPE_CUTOFF:
        return 'REVISE'
    return 'SWIPE_PAST'


def _recompute_ranking(run: dict) -> dict:
    scored = [v for v in run.get('variants') or [] if isinstance(v.get('review'), dict)]
    scored.sort(key=lambda v: (int(v['review'].get('total_score', 0)), v['id']), reverse=True)
    if scored:
        leader = scored[0]
        score = int(leader['review']['total_score'])
        run['leader_id'] = leader['id']
        run['leader_score'] = score
        run['ready_to_promote'] = score >= VIRAL_PASS_SCORE
    else:
        run['leader_id'] = ''
        run['leader_score'] = None
        run['ready_to_promote'] = False
    return run


def _report(slug: str, activity: str, status: str, note: str, *, tier: str = '', checkpoint: tuple[str, str] | None = None) -> None:
    """Show progress in the Review App. A (stage, note) checkpoint marks a finished daily-loop stage."""
    import daily_loop
    import review_studio
    if checkpoint:
        try:
            daily_loop.update_pipeline_stage(slug, checkpoint[0], 'done', checkpoint[1])
        except OSError as exc:
            print(f'Warning: could not save the {checkpoint[0]} checkpoint: {exc}')
    review_studio.emit_heartbeat('OMP', activity, status, episode=slug, tier=tier, note=note)


def load_run(slug: str, *, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> dict:
    path = _run_path(slug, pipeline_dir)
    data = read_json(path, None)
    if not isinstance(data, dict):
        raise FileNotFoundError(f'Test pipeline run not found: {slug}')
    return data


def list_runs(*, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> list[dict]:
    if not pipeline_dir.is_dir():
        return []
    runs = []
    for child in pipeline_dir.iterdir():
        if not child.is_dir():
            continue
        data = read_json(child / 'run.json', None)
        if isinstance(data, dict):
            runs.append(data)
    runs.sort(key=lambda r: str(r.get('updated_at') or r.get('created_at') or ''), reverse=True)
    return runs


def create_run(
    slug: str,
    *,
    niche: str = 'horror',
    concept: str = '',
    count: int = DEFAULT_VARIANT_COUNT,
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Create a private multi-variant test run (default 8 distinct script + storyboard variants A-H)."""
    clean_slug = _validate_slug(slug)
    n = int(count)
    if not 2 <= n <= 10:
        raise ValueError('Variant count must be between 2 and 10.')
    ids = list(DEFAULT_LENSES.keys())[:n]
    now = _now_iso()
    run = {
        'slug': clean_slug,
        'niche': _clean_niche(niche),
        'creator_seed': _clean_text(concept, 1200),
        'concept': _clean_text(concept, 1200),
        'status': 'drafting',
        'pass_score': VIRAL_PASS_SCORE,
        'idea_cycle': 1,
        'ideas': [],
        'selected_idea': None,
        'scrapped_ideas': [],
        'script_edit_round': 0,
        'script_gate_passed': False,
        'created_at': now,
        'updated_at': now,
        'leader_id': '',
        'leader_score': None,
        'ready_to_promote': False,
        'winner_id': '',
        'script_shortlist': [],
        'editor_notes': [],
        'variants': [
            {
                'id': vid,
                'lens': DEFAULT_LENSES[vid],
                'hook': '',
                'script_summary': '',
                'storyboard_path': '',
                'frame1_path': '',
                'pacing_notes': '',
                'voice_plan': '',
                'creative_bet': '',
                'script_score': None,
                'script_band': '',
                'script_tier_color': '',
                'script_approved': False,
                'script_note': '',
                'review': None,
                'updated_at': now,
            }
            for vid in ids
        ],
    }
    write_json(_run_path(clean_slug, pipeline_dir), run)
    return run


def _find_variant(run: dict, variant_id: str) -> dict:
    vid = _validate_variant_id(variant_id)
    match = next((v for v in run.get('variants') or [] if v.get('id') == vid), None)
    if not match:
        raise KeyError(f"Variant {vid!r} not found in run {run['slug']!r}.")
    return match


def update_variant(
    slug: str,
    variant_id: str,
    *,
    hook: str | None = None,
    script_summary: str | None = None,
    storyboard_path: str | None = None,
    frame1_path: str | None = None,
    pacing_notes: str | None = None,
    voice_plan: str | None = None,
    creative_bet: str | None = None,
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    run = load_run(slug, pipeline_dir=pipeline_dir)
    var = _find_variant(run, variant_id)
    if hook is not None:
        var['hook'] = _clean_text(hook, 260)
    if script_summary is not None:
        text = _clean_text(script_summary, None)
        if text != var.get('script_summary'):
            var.update(rule_check='', script_score=None, script_band='', script_tier_color='')
        var['script_summary'] = text
    if storyboard_path is not None:
        var['storyboard_path'] = _clean_text(storyboard_path, 300)
    if frame1_path is not None:
        var['frame1_path'] = _clean_text(frame1_path, 300)
    if pacing_notes is not None:
        var['pacing_notes'] = _clean_text(pacing_notes, 300)
    if voice_plan is not None:
        var['voice_plan'] = _clean_text(voice_plan, 220)
    if creative_bet is not None:
        var['creative_bet'] = _clean_text(creative_bet, 240)
    now = _now_iso()
    var['updated_at'] = now
    run['updated_at'] = now
    if run.get('status') == 'drafting' and all(v.get('storyboard_path') or v.get('hook') for v in run['variants']):
        run['status'] = 'awaiting_judge'
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        _report(run['slug'], 'script', 'running', f"Variant {var['id']} updated")
    return run


def score_variant(
    slug: str,
    variant_id: str,
    *,
    scroll_stop: int,
    hook_punch: int,
    pacing_resets: int,
    phone_clarity: int,
    payoff_rewatch: int,
    verdict_note: str = '',
    reviewer: str = 'TikTok Brain Rotter',
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Record a 5-axis (0-20 each, 0-100 total) Brain Rotter storyboard review."""
    scores = {
        'scroll_stop': int(scroll_stop),
        'hook_punch': int(hook_punch),
        'pacing_resets': int(pacing_resets),
        'phone_clarity': int(phone_clarity),
        'payoff_rewatch': int(payoff_rewatch),
    }
    for key, val in scores.items():
        if not 0 <= val <= 20:
            raise ValueError(f'{key} must be between 0 and 20, got {val}.')
    total = sum(scores.values())
    run = load_run(slug, pipeline_dir=pipeline_dir)
    var = _find_variant(run, variant_id)
    now = _now_iso()
    var['review'] = {
        'reviewer': _clean_text(reviewer, 60) or 'TikTok Brain Rotter',
        'scores': scores,
        'total_score': total,
        'verdict': _verdict(total),
        'band': _score_band(total),
        'tier_color': _tier_color(total),
        'note': _clean_text(verdict_note, 400),
        'reviewed_at': now,
    }
    var['updated_at'] = now
    run['updated_at'] = now
    _recompute_ranking(run)
    if run.get('status') != 'promoted':
        run['status'] = 'judged' if all(isinstance(v.get('review'), dict) for v in run['variants']) else 'awaiting_judge'
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        _report(run['slug'], 'storyboard_judge', 'done', f"Variant {var['id']}: {total}/100 {_verdict(total)}")
    return run


def promote_winner(
    slug: str,
    variant_id: str = '',
    *,
    force: bool = False,
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Promote the winning variant into winner.json to authorize full production to review/."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    _recompute_ranking(run)
    target_id = variant_id.strip().upper() if variant_id else str(run.get('leader_id') or '')
    if not target_id:
        raise ValueError('No variant has been scored yet. Run the TikTok Brain Rotter judge first.')
    var = _find_variant(run, target_id)
    review = var.get('review')
    if not isinstance(review, dict):
        raise ValueError(f'Variant {target_id} has not been scored yet.')
    if int(review['total_score']) < VIRAL_PASS_SCORE and not force:
        raise ValueError(
            f"Variant {target_id} scored {review['total_score']}/100 ({review['verdict']}). "
            f'Score must be above 80 ({VIRAL_PASS_SCORE}+) to approve for full production (pass force=True to override).'
        )
    now = _now_iso()
    run['winner_id'] = target_id
    run['status'] = 'promoted'
    run['updated_at'] = now
    score = int(review['total_score'])
    band = _score_band(score)
    winner = {
        'slug': run['slug'],
        'niche': run['niche'],
        'concept': run['concept'],
        'promoted_at': now,
        'forced': bool(force and score < VIRAL_PASS_SCORE),
        'band': band,
        'tier_color': _tier_color(score),
        'blue_elite': score >= BLUE_ELITE_SCORE,
        'standout_target': score >= STANDOUT_TARGET_SCORE,
        'creative_bet': str(var.get('creative_bet') or ''),
        'variant': var,
        'next_step': 'Full production to review/<slug>/ only (never auto-approve or auto-publish).',
    }
    write_json(_run_path(run['slug'], pipeline_dir), run)
    write_json(pipeline_dir / run['slug'] / 'winner.json', winner)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        summary = f"{target_id} ({review['total_score']}/100)"
        _report(run['slug'], 'test_pipeline', 'done', f'Promoted {summary}', checkpoint=('winner_81', f'Variant {summary}'))
    return {'run': run, 'winner': winner}


def record_rule_check(
    slug: str,
    item_id: str,
    result: str,
    *,
    note: str = '',
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Record the pass/fail logic result for an idea (I1-I8) or a script variant (A-J)."""
    verdict = str(result).strip().lower()
    if verdict not in ('pass', 'fail'):
        raise ValueError(f"Rule check result must be 'pass' or 'fail', got {result!r}.")
    run = load_run(slug, pipeline_dir=pipeline_dir)
    target = str(item_id).strip().upper()
    item = next((i for i in run.get('ideas') or [] if str(i.get('id') or '').upper() == target), None)
    if item is None:
        item = _find_variant(run, target)
    item['rule_check'] = verdict
    item['rule_note'] = _clean_text(note, None)
    run['updated_at'] = _now_iso()
    write_json(_run_path(run['slug'], pipeline_dir), run)
    return run


def _require_rule_pass(item: dict) -> None:
    if item.get('rule_check') != 'pass':
        raise ValueError(f"{item.get('id')} has no passing rule check. Run prompt-rule-check, then record-rule-check.")


def approve_scripts(
    slug: str,
    variant_ids: list[str] | str,
    *,
    note: str = '',
    reviewer: str = 'Screenplay Judge',
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Shortlist the top approved screenplays (recommended Top 3) before visual storyboard rendering."""
    raw_items = variant_ids.split(',') if isinstance(variant_ids, str) else list(variant_ids)
    selected: list[str] = []
    for item in raw_items:
        vid = _validate_variant_id(item)
        if vid not in selected:
            selected.append(vid)
    if not 1 <= len(selected) <= 4:
        raise ValueError(f'Approve between 1 and 4 screenplays (recommended Top 3); got {len(selected)}.')
    run = load_run(slug, pipeline_dir=pipeline_dir)
    valid_ids = {v['id'] for v in run.get('variants') or []}
    missing = [vid for vid in selected if vid not in valid_ids]
    if missing:
        raise KeyError(f"Variant(s) not found in run {run['slug']!r}: {', '.join(missing)}")
    for v in run.get('variants') or []:
        if v['id'] in selected:
            _require_rule_pass(v)
    clean_note = _clean_text(note, 320)
    clean_reviewer = _clean_text(reviewer, 60) or 'Screenplay Judge'
    now = _now_iso()
    for v in run.get('variants') or []:
        approved = v['id'] in selected
        v['script_approved'] = approved
        if approved and clean_note:
            v['script_note'] = f'{clean_reviewer}: {clean_note}'
        v['updated_at'] = now
    run['script_shortlist'] = selected
    if run.get('status') not in ('judged', 'promoted'):
        run['status'] = 'scripts_approved'
    run['updated_at'] = now
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        _report(run['slug'], 'screenplay_judge', 'done', f"Top {len(selected)}: {','.join(selected)}", tier='lightweight', checkpoint=('scripts_top3', ','.join(selected)))
    return run


def add_editor_note(
    slug: str,
    timestamp: str,
    issue: str,
    fix: str,
    *,
    reviewer: str = 'TikTok Brain Rotter',
    resolved: bool = False,
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Attach a timestamped post-render Brain Rotter edit note for the Video Editor agent."""
    clean_issue = _clean_text(issue, 300)
    clean_fix = _clean_text(fix, 300)
    if not clean_issue or not clean_fix:
        raise ValueError('Both issue and fix are required for an editor note.')
    run = load_run(slug, pipeline_dir=pipeline_dir)
    notes = list(run.get('editor_notes') or [])
    notes.append({
        'timestamp': _clean_text(timestamp, 40) or '0.0s',
        'issue': clean_issue,
        'fix': clean_fix,
        'reviewer': _clean_text(reviewer, 60) or 'TikTok Brain Rotter',
        'resolved': bool(resolved),
        'created_at': _now_iso(),
    })
    run['editor_notes'] = notes
    run['updated_at'] = _now_iso()
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        _report(run['slug'], 'render_critic', 'done' if resolved else 'running', f"Editor note {notes[-1]['timestamp']}: {clean_issue}")
    return run


def record_ideas(
    slug: str,
    ideas: list[dict],
    *,
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Store up to 8 distinct story ideas (I1-I8) for blind Concept Tournament judging."""
    if not isinstance(ideas, list) or not 1 <= len(ideas) <= 12:
        raise ValueError('Provide a list of 1 to 12 distinct ideas (target 8).')
    run = load_run(slug, pipeline_dir=pipeline_dir)
    normalized = []
    for idx, raw in enumerate(ideas[:12], start=1):
        if not isinstance(raw, dict):
            raise ValueError(f'Idea #{idx} must be a JSON object.')
        title = _clean_text(raw.get('title', ''), None)
        premise = _clean_text(raw.get('premise', ''), None)
        if not title and not premise:
            raise ValueError(f'Idea #{idx} needs at least a title or premise.')
        raw_score = raw.get('score')
        score_val = None
        if raw_score is not None and raw_score != '':
            score_val = int(raw_score)
            if not 0 <= score_val <= 100:
                raise ValueError(f'Idea #{idx} score must be 0-100, got {score_val}.')
        normalized.append({
            'id': _clean_text(raw.get('id') or f'I{idx}', 8).upper(),
            'title': title or premise[:60],
            'premise': premise,
            'twist': _clean_text(raw.get('twist', ''), None),
            'frame1_hook': _clean_text(raw.get('frame1_hook', ''), None),
            'score': score_val,
            'note': _clean_text(raw.get('note', ''), 240),
            'selected': False,
        })
    run['ideas'] = normalized
    run['selected_idea'] = None
    run['status'] = 'awaiting_idea_judge'
    run['updated_at'] = _now_iso()
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        _report(run['slug'], 'idea_test', 'running', f"Logged {len(normalized)} ideas (cycle {run.get('idea_cycle', 1)})")
    return run


def select_idea(
    slug: str,
    idea_id: str,
    *,
    score: int | None = None,
    note: str = '',
    reviewer: str = 'Idea Judge',
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Lock the winning idea from the 8-Idea Concept Tournament and reset script edit tracking."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    target = str(idea_id or '').strip().upper()
    ideas = list(run.get('ideas') or [])
    match = next((i for i in ideas if str(i.get('id') or '').upper() == target), None)
    if not match:
        raise KeyError(f"Idea {target!r} not found in run {run['slug']!r}.")
    if score is not None:
        sval = int(score)
        if not 0 <= sval <= 100:
            raise ValueError(f'Idea score must be 0-100, got {sval}.')
        match['score'] = sval
    clean_note = _clean_text(note, 280)
    if clean_note:
        match['note'] = f'{_clean_text(reviewer, 60) or "Idea Judge"}: {clean_note}'
    for i in ideas:
        i['selected'] = (i is match)
    run['ideas'] = ideas
    _require_rule_pass(match)
    run['selected_idea'] = dict(match)
    run['concept'] = ': '.join(filter(None, (match['title'], match.get('premise'))))
    if match.get('twist'):
        run['concept'] += f" | Outcome: {match['twist']}"
    run['script_edit_round'] = 0
    run['script_gate_passed'] = False
    run['script_shortlist'] = []
    run['status'] = 'drafting'
    run['updated_at'] = _now_iso()
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        _report(run['slug'], 'idea_judge', 'done', f"Picked {match['id']}: {match['title']}", tier='lightweight', checkpoint=('idea_pick', f"{match['id']}: {match['title'][:60]}"))
    return run


def score_script(
    slug: str,
    variant_id: str,
    *,
    score: int,
    note: str = '',
    advance_round: bool = False,
    reviewer: str = 'Screenplay Judge',
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Grade one script version: goal 95+, floor 85 once edits run out. Pass five scores to use the median."""
    val = int(median(score)) if isinstance(score, (list, tuple)) else int(score)
    if not 0 <= val <= 100:
        raise ValueError(f'Script score must be between 0 and 100, got {val}.')
    run = load_run(slug, pipeline_dir=pipeline_dir)
    var = _find_variant(run, variant_id)
    _require_rule_pass(var)
    now = _now_iso()
    var['script_score'] = val
    var['script_band'] = _score_band(val)
    var['script_tier_color'] = _tier_color(val)
    clean_note = _clean_text(note, 320)
    if clean_note:
        var['script_note'] = f'{_clean_text(reviewer, 60) or "Screenplay Judge"}: {clean_note}'
    var['updated_at'] = now
    if advance_round:
        run['script_edit_round'] = int(run.get('script_edit_round', 0)) + 1

    scores = [int(v['script_score']) for v in (run.get('variants') or []) if v.get('script_score') is not None and v.get('rule_check') == 'pass']
    best = max(scores) if scores else val
    rounds = int(run.get('script_edit_round', 0))
    cycle = int(run.get('idea_cycle', 1))
    if best >= SCRIPT_BLUE_TARGET or (rounds >= MAX_SCRIPT_EDITS and best >= SCRIPT_FLOOR):
        run['script_gate_passed'] = True
        decision = {
            'action': 'advance_to_storyboards',
            'best_score': best,
            'target_score': SCRIPT_BLUE_TARGET,
            'edit_round': rounds,
            'edits_remaining': max(0, MAX_SCRIPT_EDITS - rounds),
            'idea_cycle': cycle,
        }
    elif rounds >= MAX_SCRIPT_EDITS:
        run['script_gate_passed'] = False
        action = 'scrap_idea' if cycle < MAX_IDEA_CYCLES else 'escalate_or_best_green'
        decision = {
            'action': action,
            'best_score': best,
            'target_score': SCRIPT_BLUE_TARGET,
            'edit_round': rounds,
            'edits_remaining': 0,
            'idea_cycle': cycle,
        }
    else:
        run['script_gate_passed'] = False
        decision = {
            'action': 'edit_script',
            'best_score': best,
            'target_score': SCRIPT_BLUE_TARGET,
            'edit_round': rounds,
            'edits_remaining': MAX_SCRIPT_EDITS - rounds,
            'idea_cycle': cycle,
        }
    run['updated_at'] = now
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        if decision['action'] == 'advance_to_storyboards':
            _report(run['slug'], 'script_95', 'done', f"Script cleared {best}/100 (goal {SCRIPT_BLUE_TARGET}, floor {SCRIPT_FLOOR})", tier='balanced', checkpoint=('script_95', f"{var['id']} ({best}/100)"))
        else:
            _report(run['slug'], 'screenplay_judge', 'running', f"Script {var['id']}: {val}/100 (edit {rounds}/{MAX_SCRIPT_EDITS} -> {decision['action']})")
    return {'run': run, 'decision': decision}


def scrap_idea(
    slug: str,
    *,
    reason: str = '',
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> dict:
    """Archive a failed idea after 3 edits below 95 and reset back to the 8-Idea Concept Tournament."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    now = _now_iso()
    scores = [int(v['script_score']) for v in (run.get('variants') or []) if v.get('script_score') is not None and v.get('rule_check') == 'pass']
    best = max(scores) if scores else None
    sel = run.get('selected_idea') if isinstance(run.get('selected_idea'), dict) else {}
    scrapped = list(run.get('scrapped_ideas') or [])
    scrapped.append({
        'cycle': int(run.get('idea_cycle', 1)),
        'title': sel.get('title') or run.get('concept') or '(untitled idea)',
        'premise': sel.get('premise') or '',
        'best_script_score': best,
        'edit_rounds': int(run.get('script_edit_round', 0)),
        'reason': _clean_text(reason, 280) or f'No passing script reached {SCRIPT_FLOOR} within {MAX_SCRIPT_EDITS} script edits.',
        'scrapped_at': now,
    })
    run['scrapped_ideas'] = scrapped
    next_cycle = int(run.get('idea_cycle', 1)) + 1
    cap_reached = next_cycle > MAX_IDEA_CYCLES
    run['idea_cycle'] = next_cycle
    run['ideas'] = []
    run['selected_idea'] = None
    run['concept'] = run.get('creator_seed', '')
    run['script_shortlist'] = []
    run['script_edit_round'] = 0
    run['script_gate_passed'] = False
    run['leader_id'] = ''
    run['leader_score'] = None
    run['ready_to_promote'] = False
    for v in run.get('variants') or []:
        v['hook'] = ''
        v['script_summary'] = ''
        v['storyboard_path'] = ''
        v['frame1_path'] = ''
        v['pacing_notes'] = ''
        v['voice_plan'] = ''
        v['creative_bet'] = ''
        v['script_score'] = None
        v['script_band'] = ''
        v['script_tier_color'] = ''
        v['script_approved'] = False
        v['script_note'] = ''
        v['review'] = None
        v['updated_at'] = now
    run['status'] = 'idea_cycle_cap' if cap_reached else 'awaiting_idea_test'
    run['updated_at'] = now
    write_json(_run_path(run['slug'], pipeline_dir), run)
    if pipeline_dir == DEFAULT_PIPELINE_DIR:
        _report(run['slug'], 'idea_test', 'blocked' if cap_reached else 'running', f"Scrapped idea; starting cycle {next_cycle}")
    return {'run': run, 'cycle_cap_reached': cap_reached}


def build_idea_test_prompt(slug: str, *, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> str:
    """Build Stage 0 prompt: generate 8 genuinely distinct story ideas grounded in raw outcomes."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    cycle = int(run.get('idea_cycle', 1))
    scrapped = list(run.get('scrapped_ideas') or [])
    lines = [
        f"# Stage 0: 8-Idea Concept Tournament ({run['slug']} | niche: {run['niche']} | cycle {cycle}/{MAX_IDEA_CYCLES})",
        'Generate **8 genuinely distinct story IDEAS** (`I1` through `I8`), NOT 8 hooks for the same premise.',
        creative_guidance.IDEATION,
        'Start from raw evidence first: `studio/Roblox Studio/research/scroll-judge-playbook.md` (`POSTMORTEM`, `REAL HITS`, `REAL FLOPS`) and cached `work/viral-radar.json` (`story_engine` + `comment_bait`).',
    ]
    if run.get('concept'):
        lines.append(f"Creator seed / direction: {run['concept']}")
    if scrapped:
        lines.extend(['', '## Scrapped Ideas (DO NOT REPEAT or recycle their core gimmick)'])
        for s in scrapped:
            best_txt = f"{s['best_script_score']}/100" if s.get('best_script_score') is not None else 'unscored'
            lines.append(f"- [Cycle {s.get('cycle', '?')}] **{s.get('title', '')}** (best script {best_txt} after {s.get('edit_rounds', 0)} edits): {s.get('reason', '')}")
    lines.extend([
        '',
        '## Requirements for each of the 8 ideas (I1-I8)',
        '- **Title + Premise:** Give the lead a goal, show the constraint in action and establish the resource or fact that matters later. Use enough short sentences to make the setup self-contained.',
        '- **Outcome (JSON field `twist`):** Show the decisive action, its immediate result and a final image. Keep the causal links in premise and twist even when the spoken hook or cast list is omitted. A reversal is optional.',
        '- **Frame-1 Muted Hook:** One bright, high-contrast visual image at `0.0s` that stops a doomscroller with sound OFF.',
        '- Compare the causal sequence across pitches. Replace duplicates even if props, cast or location differ.',
        '',
        'Save all 8 ideas to a JSON file and register them with:',
        f'`studio.cmd src/test_pipeline.py record-ideas --slug {run["slug"]} --file work/test-pipeline/{run["slug"]}/ideas-c{cycle}.json`',
        f'Before judging, run `studio.cmd src/test_pipeline.py prompt-rule-check --slug {run["slug"]}` in a fresh context on a different model. Repair or replace every failed idea, then run `record-ideas` again.',
        creative_guidance.IDEA_REPAIR,
        f'Then run the blind Concept Judge: `studio.cmd src/test_pipeline.py prompt-idea-judge --slug {run["slug"]}`',
    ])
    lines.extend(['', creative_guidance.EVIDENCE])
    return '\n'.join(lines)


def build_rule_check_prompt(slug: str, *, scripts: bool = False, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> str:
    """Build the fresh-context logic check for raw ideas, or for scripts before each script judging."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    lines = [f"# Rule Check ({run['slug']})", creative_guidance.RULE_CHECK, '', '## Stories']
    if scripts:
        shortlist = run.get('script_shortlist') or []
        for v in run.get('variants') or []:
            if v.get('script_summary') and (not shortlist or v['id'] in shortlist):
                lines.append(f"- **{v['id']}**: {v['script_summary']}")
    else:
        for i in run.get('ideas') or []:
            lines.append(f"- **{i['id']} - {i['title']}**: {i.get('premise', '')} | outcome={i.get('twist', '')}")
    lines.extend([
        '',
        'Return one line per story: ID, PASS or FAIL, and for a FAIL the exact hole and the smallest repair.',
        f'Producer: record each result with `studio.cmd src/test_pipeline.py record-rule-check --slug {run["slug"]} --id <ID> --result pass|fail --note "<hole>"`. A script gets two repairs; drop it after the second failed recheck.',
    ])
    return '\n'.join(lines)


def build_idea_judge_prompt(slug: str, *, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> str:
    """Build blind fresh-context Concept Judge prompt picking the #1 idea from the 8 candidates."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    ideas = list(run.get('ideas') or [])
    lines = [
        f"# Blind Concept Judge - 8-Idea Tournament ({run['slug']} | niche: {run['niche']})",
        creative_guidance.JUDGING,
        '**Isolation rule:** Run in a **fresh context** seeing only the raw ideas and playbook below (no writer pitch or rationale).',
        'Score all candidates ruthlessly on 4 criteria (25 pts each, total 0-100):',
        '1. **Curiosity / Stake Gap (0-25):** Does the premise force "wait, what happens?" in one sentence?',
        '2. **Frame-1 Visual Hook (0-25):** Can `0.0s` read brightly and unmistakably on a muted phone screen?',
        '3. **Payoff Strength (0-25):** Earned outcome that makes viewers comment, argue, or rewatch?',
        '4. **Originality & Anti-Fatigue (0-25):** Distinct from recent channel posts and every scrapped idea?',
        '',
        'Logic is decided separately by the rule check as pass or fail. Do not cap or deduct points for logic holes.',
        '',
        '## Ideas to Judge',
    ]
    if ideas:
        for i in ideas:
            lines.append(
                f"- **{i['id']} - {i['title']}**: {i.get('premise', '')} | "
                f"outcome={i.get('twist', '')} | frame1={i.get('frame1_hook', '')}"
            )
    else:
        lines.append('- (No ideas recorded yet. Run `test_pipeline.py record-ideas` first.)')
    lines.extend([
        '',
        f'Producer: run this prompt in {JUDGE_READERS} fresh contexts and use each idea\'s middle score. Treat gaps under {TIE_MARGIN} points as a tie. Select only ideas that passed the rule check.',
        'Pick ONLY the #1 winning idea and lock it with:',
        f'`studio.cmd src/test_pipeline.py select-idea --slug {run["slug"]} --idea <I1..I8> --score <N> --note "<why #1 beat the other 7>"`',
        f'Next, write multiple script/screenplay versions of ONLY that winning idea via `studio.cmd src/test_pipeline.py prompt-variants --slug {run["slug"]}` and grade them aiming for **`95+` BLUE (`BLUE_ELITE`)** with a floor of {SCRIPT_FLOOR} after {MAX_SCRIPT_EDITS} edits.',
    ])
    return '\n'.join(lines)


def build_variants_prompt(slug: str, *, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> str:
    run = load_run(slug, pipeline_dir=pipeline_dir)
    n = len(run['variants'])
    vid_list = '|'.join(v['id'] for v in run['variants'])
    lines = [
        f"# {n}-Variant Script & Storyboard Builder ({run['slug']} | niche: {run['niche']})",
        f"Concept: {run['concept'] or '(fill from daily brief)'}",
        '',
        'Read `.agents/skills/media-researcher/references/prose-craft.md` first for spoken-word voice, active verbs, and cadence.',
        'Read `studio/Roblox Studio/research/scroll-judge-playbook.md` (`POSTMORTEM`, `REAL HITS`, `REAL FLOPS`, and `WIN`/`SWIPE`) and cached `work/viral-radar.json` (`story_engine` and `comment_bait` entries) before drafting to identify hook mechanics worth testing.',
        '',
        '**Stage 1 (text-only, NO visual storyboards or renders yet):** Draft distinct script hooks, full narrations, and a compact **5-second drop-off risk map** (`0-5s`, `5-10s`, ... visual/tension reset per window) for each variant:',
    ]
    for v in run['variants']:
        lines.append(
            f"- **Variant {v['id']} ({v['lens']}):** distinct opening shot, hook line, **story engine** "
            '(what changes, who acts and what the choice costs - '
            'never recycle a generic "creature knocks on door" setup), and earned payoff.'
        )
    lines.extend([
        '',
        'Assign a deliberate, story-matched `--voice-plan` across variants instead of reusing `classic` on every one '
        '(vary Kokoro `classic`/`adam`/`mom`/`girl`/`deep`/`gruff`/`soft`, multi-character `Episode.cast`, `voice_fx`, or ElevenLabs).',
        '',
        creative_guidance.SCRIPT_SHAPE,
        'Put the whole narration in `--summary`.',
        '',
        'Register each text draft with:',
        f'`studio.cmd src/test_pipeline.py update --slug {run["slug"]} --variant <{vid_list}> --hook "..." --summary "..." --voice-plan "..."`',
        '',
        f'First run `studio.cmd src/test_pipeline.py prompt-rule-check --slug {run["slug"]} --scripts` in a fresh context on a different model. Repair every failed script and update it before judging.',
        '',
        f'Then run the **text-only Screenplay Judge** (`studio.cmd src/test_pipeline.py prompt-script-judge --slug {run["slug"]}`) to approve ONLY the **Top 3 screenplays** (`approve-scripts`), run the heavy-tier **Prose & Hook Doctor** (`studio.cmd src/test_pipeline.py prompt-prose-doctor --slug {run["slug"]}`) on those Top 3 **before** storyboarding, and build lightweight `frame1-hook.png` + `storyboard.jpg` previews ONLY for those polished Top 3 for the Brain Rotter.',
        '',
        'Creative & token rules: keep each variant materially different (not paraphrases), never repeat the previous published post\'s opening 2-3 words or recurring creature back-to-back, avoid graphic gore trigger phrases (e.g. "took off his face") in the 0-5s hook that stall TikTok review queues (imply dread clinically instead), preserve the selected threat across all variants and keep creature-free stories creature-free, and stop before full audio/rendering.',
    ])
    lines.extend(['', creative_guidance.LOGIC_CHECK, creative_guidance.EVIDENCE])
    return '\n'.join(lines)


def build_script_judge_prompt(slug: str, *, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> str:
    """Build the Stage 1 text-only Screenplay Judge prompt aiming for 95+ BLUE (max 3 edits -> scrap idea)."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    rounds = int(run.get('script_edit_round', 0))
    cycle = int(run.get('idea_cycle', 1))
    lines = [
        f"# Screenplay Judge - Stage 1 Text Gate ({run['slug']} | niche: {run['niche']} | idea cycle {cycle}/{MAX_IDEA_CYCLES} | edit {rounds}/{MAX_SCRIPT_EDITS})",
        creative_guidance.JUDGING,
        '**Isolation rule:** Run in a **fresh context** with zero writer reasoning or prior draft chat. Judge only the text below.',
        f'**Target:** Grade every script version 0-100 aiming for **`{SCRIPT_BLUE_TARGET}+` BLUE (`BLUE_ELITE`)**. Keep editing while edits remain. After {MAX_SCRIPT_EDITS} edits, {SCRIPT_FLOOR} is the lowest score that may move to storyboards.',
        f'**Auto-Scrap Rule (no permission prompts):** While edits remain and the best script is `< {SCRIPT_BLUE_TARGET}`, apply Prose & Hook Doctor + surgical edits, rerun the rule check and re-score (`--advance-round`). After **{MAX_SCRIPT_EDITS} edits**, advance the best passing script if it scores `{SCRIPT_FLOOR}+`. Otherwise run `scrap-idea` and return to a fresh **8-Idea Concept Tournament**.',
        '',
        '## Scripts to Evaluate',
    ]
    for v in run['variants']:
        sc_txt = f" | script_score={v['script_score']}/100 ({v.get('script_band', '')})" if v.get('script_score') is not None else ''
        lines.append(
            f"- **Variant {v['id']} ({v['lens']}):** hook={v['hook'] or '(missing)'} | "
            f"voice={v.get('voice_plan') or '(default)'}{sc_txt} | summary={v.get('script_summary') or '(missing)'}"
        )
    lines.extend([
        '',
        '## Check each script on 3 gates',
        '1. **5-second clarity:** Can a first-time viewer repeat the rule or stake in one plain breath?',
        '2. **5-second drop-off risk map:** Flag any flat 5-second stretch with no tension or visual reset.',
        '3. **Spoken prose hygiene (Rule 8 + AI-slop gate):** Natural human speech, straight quotes, zero AI-slop filter verbs (`noticed`, `realized`, `seemed`, `suddenly`), zero `"wasn\'t X, it was Y"` binary contrasts, zero flat monotone sentence cadence, zero summary moral endings, and reject cliche monster-knock premises before storyboarding.',
        '',
        'Logic is decided separately by the rule check as pass or fail. Do not cap or deduct points for logic holes.',
        '',
        f'Producer: run this prompt in {JUDGE_READERS} fresh contexts. Record all five scores per script and the code takes the middle one. Treat gaps under {TIE_MARGIN} points as a tie. Pass `--advance-round` on the final script of each edit pass:',
        f'`studio.cmd src/test_pipeline.py score-script --slug {run["slug"]} --variant <ID> --score <n1> <n2> <n3> <n4> <n5> --note "<tight critique>" --advance-round`',
        '',
        f'- **If `{SCRIPT_BLUE_TARGET}+`, or `{SCRIPT_FLOOR}+` once edits run out:** Approve the **Top 3** screenplays with `studio.cmd src/test_pipeline.py approve-scripts --slug {run["slug"]} --variants A,C,H --note "<why these 3 won>"`, then run `studio.cmd src/test_pipeline.py prompt-prose-doctor --slug {run["slug"]}` and move to storyboards + Brain Rotter.',
        f'- **If `< {SCRIPT_BLUE_TARGET}` and edits `< {MAX_SCRIPT_EDITS}`:** Run Prose & Hook Doctor (`prompt-prose-doctor`) to push up the weak beats and re-score.',
        f'- **If `< {SCRIPT_FLOOR}` after `{MAX_SCRIPT_EDITS}` edits:** Run `studio.cmd src/test_pipeline.py scrap-idea --slug {run["slug"]} --reason "<why it stalled>"` and return to `prompt-idea-test`.',
    ])
    return '\n'.join(lines)


def build_brain_rotter_prompt(slug: str, *, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> str:
    run = load_run(slug, pipeline_dir=pipeline_dir)
    shortlist = list(run.get('script_shortlist') or [])
    pool = [v for v in run['variants'] if not shortlist or v['id'] in shortlist]
    vid_list = '|'.join(v['id'] for v in pool)
    stage_note = (
        f"Evaluating the **Top {len(pool)} Screenplay-Judge-approved variants** ({', '.join(v['id'] for v in pool)})."
        if shortlist else
        'Evaluating all variants side-by-side (run `approve-scripts` first on future runs to save storyboard renders).'
    )
    lines = [
        f"# TikTok Brain Rotter Storyboard Judge ({run['slug']} | niche: {run['niche']})",
        creative_guidance.JUDGING,
        '**Isolation rule:** Run in a **fresh context** seeing only the images, hooks, and playbook below (never the writer\'s intent or rationale).',
        stage_note,
        'Follow `.agents/skills/tiktok-scroll-judge/SKILL.md`.',
        'Act like an impatient doomscrolling viewer with a 0.8-second attention span. Swipe immediately at slow intros, dark/muddy frames, or generic setups.',
        'Read `studio/Roblox Studio/research/scroll-judge-playbook.md` first (including auto-synced `Live Channel Outcomes`) to calibrate scores against real viewer hits and flops.',
        'Inspect the actual `frame1-hook.png` and `storyboard.jpg` images for EVERY variant before scoring. Mark missing images unavailable and penalize them. Heavily penalize pitch-black or empty-landscape Frame 1s with no bright, high-contrast foreground face or focal subject (TikTok\'s automated quality filter suppresses dark/static frames). Flag any 5-second window with no visual or stake reset as `DROP-OFF RISK`.',
        '',
        '## Variants to Compare Side-by-Side',
    ]
    for v in pool:
        lines.append(
            f"- **Variant {v['id']} ({v['lens']}):** hook={v['hook'] or '(missing)'} | "
            f"voice={v.get('voice_plan') or '(default)'} | "
            f"frame1=`{v['frame1_path'] or 'unavailable'}` | storyboard=`{v['storyboard_path'] or 'unavailable'}`"
        )
    lines.extend([
        '',
        '## Score each variant (0-20 per axis, total 0-100)',
        'Axes: `scroll_stop`, `hook_punch`, `pacing_resets`, `phone_clarity`, `payoff_rewatch`.',
        f'Bands: `95-100 BLUE_ELITE (BLUE - Best of the Best, ALWAYS THE GOAL)` | `90-94 GREEN_STRONG (GREEN - strong)` | `{VIRAL_PASS_SCORE}-89 AMBER_FLOOR (AMBER - bare minimum floor, must polish)` | `60-80 REVISE (RED)` | `<60 SWIPE_PAST (RED)`.',
        'Record every variant using:',
        f'`studio.cmd src/test_pipeline.py score --slug {run["slug"]} --variant <{vid_list}> --scroll-stop N --hook-punch N --pacing-resets N --phone-clarity N --payoff-rewatch N --verdict "<brutal 1-line take>"`',
        '',
        f'Approve and promote a winner ONLY if its score is strictly above 80 (`>= {VIRAL_PASS_SCORE}/100`). **The goal is ALWAYS BLUE (`95+`).** `90-94` is GREEN (strong; push toward Blue 95+ if polish headroom exists). `81-89` is AMBER (minimum survival floor only, NEVER an acceptable stopping point on a first cut): if the top variant lands in AMBER, send one tight punch-up pass with concrete upgrades before promoting. If none score above 80, send surgical fix notes back to the Script Writer on the top 2 variants and re-score until one clears `81+`.',
        'After scoring, append 1-2 concrete `WIN` / `SWIPE` lessons (no generic advice) to `studio/Roblox Studio/research/scroll-judge-playbook.md` so the Script Writer improves on future runs.',
    ])
    return '\n'.join(lines)


def build_post_render_judge_prompt(
    slug: str,
    video_path: str = '',
    *,
    pipeline_dir: Path = DEFAULT_PIPELINE_DIR,
) -> str:
    """Build the post-render Brain Rotter prompt that sends timestamped notes back to the Video Editor."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    target = video_path or f'review/{run["slug"]}/TikTok.mp4'
    lines = [
        f"# Post-Render TikTok Brain Rotter -> Video Editor Notes ({run['slug']} | niche: {run['niche']})",
        creative_guidance.JUDGING,
        '**Isolation rule:** Run in a **fresh context** inspecting only the decoded MP4 frames, contact sheets, and burned-in captions.',
        'Follow Phase 2 of `.agents/skills/tiktok-scroll-judge/SKILL.md` alongside `.agents/skills/video-critic/SKILL.md`.',
        f'Inspect the actual rendered cut `{target}` (especially `0.0s`, `1.0s`, `3.0s`, `video_review.py` contact sheets, burned-in captions, pacing, and audio climax timing).',
        '',
        '## Check',
        '- **Score tiers:** `95-100` BLUE (`BLUE_ELITE` - Best of the Best, ALWAYS THE GOAL) | `90-94` GREEN (`GREEN_STRONG`) | `81-89` AMBER (`AMBER_FLOOR` - bare minimum floor, NEVER stop here on a first cut) | `<81` RED (blocked).',
        '- Would an impatient viewer scroll right past the opening 0-3s without a second glance?',
        '- Are there slow pauses, flat camera holds, muddy dark frames, late reveals, or mismatched captions?',
        '- **Mandatory polish if AMBER (`81-89`):** NEVER treat an `81-89` first cut as done and hand it to the creator. Log at least 3 concrete timestamped visual, framing, or pacing upgrades and run the polish retake pass(es) (up to 2 passes) aiming for **BLUE (`95+`)** (at minimum GREEN `90-94`).',
        '- Send concrete, timestamped edit notes back to the Video Editor agent (max 2 polish passes):',
        f'  `studio.cmd src/test_pipeline.py editor-note --slug {run["slug"]} --time "0.0-2.5s" --issue "..." --fix "..."`',
        '- Append 1-2 durable `WIN` / `SWIPE` lessons comparing this rendered cut to `studio/Roblox Studio/research/scroll-judge-playbook.md`.',
        '- After the Video Editor applies the fixes and re-checks with `daily_loop.py gate`, stop strictly at `review/<slug>/`. Never auto-approve or auto-publish.',
    ]
    return '\n'.join(lines)


def build_prose_doctor_prompt(slug: str, *, pipeline_dir: Path = DEFAULT_PIPELINE_DIR) -> str:
    """Build the heavy-tier Prose & Hook Doctor punch-up prompt for the approved Top 3 scripts (before storyboards & Brain Rotter)."""
    run = load_run(slug, pipeline_dir=pipeline_dir)
    shortlist = [str(v).strip().upper() for v in (run.get('script_shortlist') or []) if str(v).strip()]
    if shortlist:
        targets = [v for v in run.get('variants') or [] if v.get('id') in shortlist]
        target_label = f"Top {len(targets)} approved scripts ({', '.join(v['id'] for v in targets)})"
    else:
        fallback_id = str(run.get('winner_id') or run.get('leader_id') or '').strip().upper()
        match = next((v for v in run.get('variants') or [] if v.get('id') == fallback_id), None)
        if match:
            targets = [match]
            target_label = f"Variant {match['id']} ({match['lens']})"
        else:
            targets = []
            target_label = '(Top 3 pending: run Screenplay Judge approve-scripts first)'

    lines = [
        f"# Prose & Hook Doctor - Top 3 Spoken Punch-Up ({run['slug']} | niche: {run['niche']})",
        f"**Tier:** Heavy-tier pass (active heavy-tier model / `high` effort on the Screenplay-Judge-approved Top 3 scripts, ~540 words total). Target: **{target_label}**.",
        'Run right after `approve-scripts` and **before** building the 3 storyboards and sending them to the TikTok Brain Rotter.',
        '',
        '## Read First',
        '- `.agents/skills/media-researcher/references/prose-craft.md`',
        '- `studio/Roblox Studio/research/scroll-judge-playbook.md` (`POSTMORTEM` + `REAL HITS`)',
    ]
    if targets:
        lines.extend(['', '## Shortlisted Scripts to Punch Up'])
        for t in targets:
            lines.append(
                f"- **Variant {t['id']} ({t['lens']}):** hook={t.get('hook') or '(missing)'} | "
                f"voice={t.get('voice_plan') or '(default)'} | summary={t.get('script_summary') or '(missing)'}"
            )
    else:
        lines.extend([
            '',
            'No shortlisted Top 3 scripts are recorded yet. Run the Screenplay Judge and `approve-scripts` via `test_pipeline.py` first.',
        ])
    lines.extend([
        '',
        creative_guidance.SCRIPT_SHAPE,
        '',
        '## 5-Point Spoken-Word Punch-Up Checklist (apply to each shortlisted script)',
        '1. **Opening 10 words:** Cut throat-clearing; hook immediately in plain spoken voice.',
        '2. **Kill AI tells:** Remove filter verbs (`noticed`, `realized`, `seemed`, `suddenly`), `"wasn\'t X, it was Y"` crutches, and summary morals.',
        '3. **Human voice & subtext:** Give the narrator a distinct attitude and plant 1 grounded or darkly ironic human detail in the first 15s.',
        '4. **Spoken breath & cadence:** Contrast short 3-5 word punches against longer tension beats; break up any monotone runs.',
        '5. **Cold gut-punch ending:** End on an image, twist, or Part 2 cliffhanger (never a lesson or moral).',
        '',
        '## Save & Hand Off to Storyboards + Brain Rotter',
        'Update each punched-up script before building the 3 storyboards:',
        f'`studio.cmd src/test_pipeline.py update --slug {run["slug"]} --variant <ID> --hook "..." --summary "..."`',
        f'Then run `studio.cmd src/test_pipeline.py prompt-rule-check --slug {run["slug"]} --scripts` in a fresh context on a different model. A polish pass can add a contradiction, so repair and recheck every failure first.',
        f'Then build the 3 lightweight storyboards and run `studio.cmd src/test_pipeline.py prompt-judge --slug {run["slug"]}` for the TikTok Brain Rotter (`81+`).',
        'Once the winning script is registered as an episode, verify with `studio.cmd src/check.py <ID> --strict-prose` (zero Rule 8 errors and zero prose warnings) before `studio.cmd src/audio.py <ID>`.',
    ])
    lines.extend(['', creative_guidance.LOGIC_CHECK, creative_guidance.EVIDENCE])
    return '\n'.join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dir', type=Path, default=DEFAULT_PIPELINE_DIR, help='Override work/test-pipeline dir')
    sub = parser.add_subparsers(dest='command')

    p_init = sub.add_parser('init', help='Create a new 8-variant test pipeline run')
    p_init.add_argument('--slug', required=True)
    p_init.add_argument('--niche', default='horror')
    p_init.add_argument('--concept', default='')
    p_init.add_argument('--count', type=int, default=DEFAULT_VARIANT_COUNT)

    sub.add_parser('list', help='List all test pipeline runs')

    p_show = sub.add_parser('show', help='Show details for one run')
    p_show.add_argument('--slug', required=True)

    p_upd = sub.add_parser('update', help='Attach hook and storyboard paths to a variant')
    p_upd.add_argument('--slug', required=True)
    p_upd.add_argument('--variant', required=True)
    p_upd.add_argument('--hook', default=None)
    p_upd.add_argument('--summary', default=None)
    p_upd.add_argument('--storyboard', default=None)
    p_upd.add_argument('--frame1', default=None)
    p_upd.add_argument('--notes', default=None)
    p_upd.add_argument('--voice-plan', default=None)
    p_upd.add_argument('--creative-bet', default=None)

    p_sc = sub.add_parser('score', help='Record a TikTok Brain Rotter scorecard for a variant')
    p_sc.add_argument('--slug', required=True)
    p_sc.add_argument('--variant', required=True)
    p_sc.add_argument('--scroll-stop', required=True, type=int)
    p_sc.add_argument('--hook-punch', required=True, type=int)
    p_sc.add_argument('--pacing-resets', required=True, type=int)
    p_sc.add_argument('--phone-clarity', required=True, type=int)
    p_sc.add_argument('--payoff-rewatch', required=True, type=int)
    p_sc.add_argument('--verdict', default='')
    p_sc.add_argument('--reviewer', default='TikTok Brain Rotter')

    p_pro = sub.add_parser('promote', help='Promote the winning variant to full production')
    p_pro.add_argument('--slug', required=True)
    p_pro.add_argument('--variant', default='')
    p_pro.add_argument('--force', action='store_true')

    p_pv = sub.add_parser('prompt-variants', help='Print the 8-variant script and storyboard builder prompt')
    p_pv.add_argument('--slug', required=True)

    p_pj = sub.add_parser('prompt-judge', help='Print the TikTok Brain Rotter judge prompt')
    p_pj.add_argument('--slug', required=True)

    p_as = sub.add_parser('approve-scripts', help='Approve Top 3 screenplays before visual storyboard rendering')
    p_as.add_argument('--slug', required=True)
    p_as.add_argument('--variants', required=True, help='Comma-separated variant IDs (e.g. A,C,H)')
    p_as.add_argument('--note', default='')
    p_as.add_argument('--reviewer', default='Screenplay Judge')

    p_psj = sub.add_parser('prompt-script-judge', help='Print the Stage 1 text-only Screenplay Judge prompt')
    p_psj.add_argument('--slug', required=True)

    p_en = sub.add_parser('editor-note', help='Record a timestamped post-render Brain Rotter edit note for the Video Editor')
    p_en.add_argument('--slug', required=True)
    p_en.add_argument('--time', required=True)
    p_en.add_argument('--issue', required=True)
    p_en.add_argument('--fix', required=True)
    p_en.add_argument('--reviewer', default='TikTok Brain Rotter')
    p_en.add_argument('--resolved', action='store_true')

    p_ppj = sub.add_parser('prompt-post-judge', help='Print the post-render Brain Rotter -> Video Editor prompt')
    p_ppj.add_argument('--slug', required=True)
    p_ppj.add_argument('--video', default='')

    p_ppd = sub.add_parser('prompt-prose-doctor', help='Print the heavy-tier winner-only Prose & Hook Doctor prompt')
    p_ppd.add_argument('--slug', required=True)

    p_ri = sub.add_parser('record-ideas', help='Store 8 distinct story ideas from a JSON file for Stage 0 Concept Tournament')
    p_ri.add_argument('--slug', required=True)
    p_ri.add_argument('--file', required=True, type=Path, help='JSON list of idea objects (title, premise, twist, frame1_hook)')

    p_si = sub.add_parser('select-idea', help='Lock the winning idea from the 8-Idea Concept Tournament')
    p_si.add_argument('--slug', required=True)
    p_si.add_argument('--idea', required=True, help='Winning idea ID (e.g. I3)')
    p_si.add_argument('--score', type=int, default=None)
    p_si.add_argument('--note', default='')
    p_si.add_argument('--reviewer', default='Idea Judge')

    p_ss = sub.add_parser('score-script', help='Grade a script version on 0-100 aiming for 95+ BLUE (floor 85 after 3 edits)')
    p_ss.add_argument('--slug', required=True)
    p_ss.add_argument('--variant', required=True)
    p_ss.add_argument('--score', required=True, type=int, nargs=JUDGE_READERS, help='One score from each of the five readers')
    p_ss.add_argument('--note', default='')
    p_ss.add_argument('--advance-round', action='store_true')
    p_ss.add_argument('--reviewer', default='Screenplay Judge')

    p_rrc = sub.add_parser('record-rule-check', help='Record a pass/fail logic result for an idea or script')
    p_rrc.add_argument('--slug', required=True)
    p_rrc.add_argument('--id', required=True, help='Idea (I1-I8) or variant (A-J)')
    p_rrc.add_argument('--result', required=True, choices=('pass', 'fail'))
    p_rrc.add_argument('--note', default='')

    p_scr = sub.add_parser('scrap-idea', help='Archive a stalled idea and loop back to the 8-Idea Concept Tournament')
    p_scr.add_argument('--slug', required=True)
    p_scr.add_argument('--reason', default='')

    p_pit = sub.add_parser('prompt-idea-test', help='Print the Stage 0 8-Idea Concept Tournament prompt')
    p_pit.add_argument('--slug', required=True)

    p_prc = sub.add_parser('prompt-rule-check', help='Print the fresh-context rule check for raw ideas')
    p_prc.add_argument('--slug', required=True)
    p_prc.add_argument('--scripts', action='store_true', help='Check script narrations in place of ideas')
    p_pij = sub.add_parser('prompt-idea-judge', help='Print the blind fresh-context Concept Judge prompt')
    p_pij.add_argument('--slug', required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    cmd = args.command or 'list'
    if cmd == 'init':
        run = create_run(args.slug, niche=args.niche, concept=args.concept, count=args.count, pipeline_dir=args.dir)
        print(f"Created run '{run['slug']}' with {len(run['variants'])} variants ({', '.join(v['id'] for v in run['variants'])}).")
        return 0
    if cmd == 'list':
        runs = list_runs(pipeline_dir=args.dir)
        if not runs:
            print('No test pipeline runs yet. Start one with: studio.cmd src/test_pipeline.py init --slug my-idea')
            return 0
        for r in runs:
            leader = f"{r['leader_id']} ({r['leader_score']}/100)" if r.get('leader_id') else 'unscored'
            print(f"  {r['slug']:24} niche={r['niche']:10} status={r['status']:15} leader={leader}")
        return 0
    if cmd == 'show':
        print(json.dumps(load_run(args.slug, pipeline_dir=args.dir), indent=2))
        return 0
    if cmd == 'update':
        update_variant(
            args.slug,
            args.variant,
            hook=args.hook,
            script_summary=args.summary,
            storyboard_path=args.storyboard,
            frame1_path=args.frame1,
            pacing_notes=args.notes,
            voice_plan=args.voice_plan,
            creative_bet=args.creative_bet,
            pipeline_dir=args.dir,
        )
        print(f"Updated variant {args.variant.upper()} on '{args.slug}'.")
        return 0
    if cmd == 'score':
        run = score_variant(
            args.slug,
            args.variant,
            scroll_stop=args.scroll_stop,
            hook_punch=args.hook_punch,
            pacing_resets=args.pacing_resets,
            phone_clarity=args.phone_clarity,
            payoff_rewatch=args.payoff_rewatch,
            verdict_note=args.verdict,
            reviewer=args.reviewer,
            pipeline_dir=args.dir,
        )
        var = _find_variant(run, args.variant)
        rev = var['review']
        print(f"Scored {run['slug']} [{var['id']}]: {rev['total_score']}/100 -> {rev['verdict']} (leader: {run['leader_id']} {run['leader_score']}/100)")
        return 0
    if cmd == 'promote':
        res = promote_winner(args.slug, args.variant, force=args.force, pipeline_dir=args.dir)
        print(f"Promoted {res['run']['slug']} winner: Variant {res['run']['winner_id']} -> winner.json")
        if not res['winner']['blue_elite']:
            score = res['winner']['variant']['review']['total_score']
            tier = res['winner']['tier_color'].upper()
            print(f"NOTE: Winner scored {score}/100 ({tier} - {res['winner']['band']}; goal is 95+ BLUE / BLUE_ELITE).")
        return 0
    if cmd == 'prompt-variants':
        print(build_variants_prompt(args.slug, pipeline_dir=args.dir))
        return 0
    if cmd == 'prompt-judge':
        print(build_brain_rotter_prompt(args.slug, pipeline_dir=args.dir))
        return 0
    if cmd == 'approve-scripts':
        run = approve_scripts(args.slug, args.variants, note=args.note, reviewer=args.reviewer, pipeline_dir=args.dir)
        print(f"Approved scripts on '{run['slug']}': {', '.join(run['script_shortlist'])} -> status={run['status']}")
        return 0
    if cmd == 'prompt-script-judge':
        print(build_script_judge_prompt(args.slug, pipeline_dir=args.dir))
        return 0
    if cmd == 'editor-note':
        run = add_editor_note(
            args.slug,
            args.time,
            args.issue,
            args.fix,
            reviewer=args.reviewer,
            resolved=args.resolved,
            pipeline_dir=args.dir,
        )
        print(f"Added editor note #{len(run['editor_notes'])} on '{run['slug']}' ({args.time}).")
        return 0
    if cmd == 'prompt-post-judge':
        print(build_post_render_judge_prompt(args.slug, args.video, pipeline_dir=args.dir))
        return 0
    if cmd == 'prompt-prose-doctor':
        print(build_prose_doctor_prompt(args.slug, pipeline_dir=args.dir))
        return 0
    if cmd == 'record-ideas':
        payload = json.loads(args.file.read_text(encoding='utf-8'))
        ideas_list = payload.get('ideas', payload) if isinstance(payload, dict) else payload
        run = record_ideas(args.slug, ideas_list, pipeline_dir=args.dir)
        print(f"Recorded {len(run['ideas'])} ideas on '{run['slug']}' (cycle {run['idea_cycle']}).")
        return 0
    if cmd == 'select-idea':
        run = select_idea(args.slug, args.idea, score=args.score, note=args.note, reviewer=args.reviewer, pipeline_dir=args.dir)
        print(f"Selected idea {args.idea.upper()} on '{run['slug']}': {run['concept']}")
        return 0
    if cmd == 'score-script':
        res = score_script(
            args.slug, args.variant, score=args.score, note=args.note,
            advance_round=args.advance_round, reviewer=args.reviewer, pipeline_dir=args.dir,
        )
        print(json.dumps(res['decision']))
        return 0
    if cmd == 'scrap-idea':
        res = scrap_idea(args.slug, reason=args.reason, pipeline_dir=args.dir)
        tag = ' (MAX_IDEA_CYCLES reached)' if res['cycle_cap_reached'] else ''
        print(f"Scrapped idea on '{res['run']['slug']}'; now cycle {res['run']['idea_cycle']} status={res['run']['status']}{tag}")
        return 0
    if cmd == 'record-rule-check':
        record_rule_check(args.slug, args.id, args.result, note=args.note, pipeline_dir=args.dir)
        print(f"Rule check {args.id.upper()}: {args.result}")
        return 0
    if cmd == 'prompt-rule-check':
        print(build_rule_check_prompt(args.slug, scripts=args.scripts, pipeline_dir=args.dir))
        return 0
    if cmd == 'prompt-idea-test':
        print(build_idea_test_prompt(args.slug, pipeline_dir=args.dir))
        return 0
    if cmd == 'prompt-idea-judge':
        print(build_idea_judge_prompt(args.slug, pipeline_dir=args.dir))
        return 0
    return 1


if __name__ == '__main__':
    raise SystemExit(main())
