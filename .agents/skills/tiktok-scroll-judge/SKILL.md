---
name: tiktok-scroll-judge
description: Brutal "TikTok Brain Rotter" storyboard judge that scores 8 video variants (A-H) on scroll-stop power, hook punch, pacing resets, phone clarity, and payoff, approving only winners strictly above 80/100 (81+) before full rendering.
---
# TikTok Brain Rotter Storyboard Judge

Use this skill during the 8-variant test pipeline (`src/test_pipeline.py`) before spending time on TTS audio or full renders.

## Mindset

Judge like a bored, fast-thumb viewer doomscrolling TikTok, Instagram Reels, and YouTube Shorts with the sound muted at first. You owe the creator zero politeness: if the first second is a slow empty room, a dark smudge, or a generic setup, you swipe past immediately.

## Evidence rule

- Actually open and inspect each variant's `frame1-hook.png` and `storyboard.jpg`.
- Never infer visual quality from text descriptions alone. If an image is missing, mark it unavailable and penalize `scroll_stop` and `phone_clarity`.
- Judge the **Top 3 Screenplay-Judge-approved variants** side-by-side (after `test_pipeline.py approve-scripts` trims the 8 text scripts `A-H` down to Top 3) so storyboard renders stay focused and scores reflect real contrast, not grade inflation.

## 100-Point Rubric (0-20 per axis)

1. **`scroll_stop` (0-20):** Does Frame 1 (`0.0s`) stop the thumb with the sound OFF? Strong focal silhouette, bright high-contrast foreground face or subject, obvious danger/curiosity/joke, zero dead space. Heavily penalize pitch-black or empty-landscape Frame 1s (TikTok's quality filter suppresses dark/static frames).
2. **`hook_punch` (0-20):** Do the first 3 seconds promise a clear stake, rule, or payoff worth waiting for? Reward sharp deadpan humor, absurd mundane rules, or ironic understatement that lowers the viewer's guard before the scare, not just grim dread. Penalize duplicate back-to-back opening phrases and graphic gore words that trigger slow review queues. Also check that each variant's `voice_plan` matches its tone instead of repeating the same default voice on every variant.
3. **`pacing_resets` (0-20):** Does the storyboard visibly shift shot size, lighting, prop state, or tension every 10-15 seconds? Flag any 5-second window with no visual or stake change as `DROP-OFF RISK`. No identical 3-second dead holds.
4. **`phone_clarity` (0-20):** Readable on a tiny vertical screen? Bright enough contrast, clear foreground faces/creatures (no pitch-black empty-landscape shots), no text/UI overlap, no primitive stick-figure slop.
5. **`payoff_rewatch` (0-20):** Does the ending pay off an early planted clue and trigger comments, shares, or a rewatch loop? Dark irony or a sharp deadpan twist that makes viewers comment counts as strong payoff.

## Phase 1: Pre-Render Self-Iteration (Script Writer <-> Brain Rotter)

1. Read `studio/Roblox Studio/research/scroll-judge-playbook.md` first (if present) alongside recent channel stats. That file auto-syncs real channel hits (`>=3x` median) and flops (`<0.5x` median) inside `<!-- OUTCOMES_START --> ... <!-- OUTCOMES_END -->` so scores calibrate against actual viewer behavior, not opinions alone.
2. Score the **Top 3 Screenplay-Judge-approved variants** side-by-side in a fresh context using the 100-point rubric above (`studio.cmd src/test_pipeline.py score ...`).
3. **Verdicts and Gate:**
   - **`95-100` BLUE (`BLUE_ELITE`, Best of the Best):** ALWAYS the goal. Unmistakable muted Frame-1 hook, bold visual bet, tight pacing resets, and rewatchable payoff. Promote immediately.
   - **`90-94` GREEN (`GREEN_STRONG`):** Strong cut. Promote if polish headroom is exhausted, or take one crisp punch-up pass to hit Blue (`95+`).
   - **`81-89` AMBER (`AMBER_FLOOR`, strictly `> 80`):** Bare minimum survival floor ONLY, never an acceptable stopping point on a first cut. Do not stop at 81-89 and hand it to the creator: run targeted punch-up / retake passes (up to 2 passes) to push toward **Blue (`95+`)** (at minimum Green `90-94`).
   - **`60-80` RED (`REVISE`):** Not strong enough to render yet. Blocked from promotion; send concrete surgical fix notes back to the Script Writer on the top 2 variants (exact weak opening line, dead middle beat, or flat ending) and re-score until one clears `> 80` (`81+`).
   - **`0-59` RED (`SWIPE_PAST`):** Dead on arrival. Block promotion and rebuild.
4. After each round, append 1-2 durable, concrete `WIN` / `SWIPE` lessons (no generic platitudes) to `studio/Roblox Studio/research/scroll-judge-playbook.md` so both the Script Writer and Judge sharpen over time.

## Phase 2: Post-Render Review -> Video Editor Notes

Once the `81+` winner is rendered to `review/<slug>/TikTok.mp4`, **do not walk away**. Act as the retention editor:
1. Run `studio.cmd src/test_pipeline.py prompt-post-judge --slug <slug> --video review/<slug>/TikTok.mp4` alongside `studio.cmd src/video_review.py`.
2. Inspect the actual rendered `0.0s`, `1.0s`, `3.0s` frames, timeline contact sheets, burned-in captions, pacing, and climax audio timing. Ask bluntly: *would a doomscroller swipe right past the first 2 seconds without a second glance?* **NEVER stop on an `81-89` AMBER first cut and NEVER ask permission to polish:** log the 3 highest-leverage visual, framing, or pacing upgrades and execute up to **3 autonomous targeted polish retake passes** (`--range START END` on affected shots only) to push toward **BLUE (`95+`)** (at minimum GREEN `90-94`).
3. Log every concrete timestamped edit note back to the Video Editor agent:
   `studio.cmd src/test_pipeline.py editor-note --slug <slug> --time "0.0-2.5s" --issue "<what loses attention>" --fix "<exact cut/camera/caption/audio change>"`
4. Let the Video Editor apply those fixes (max **2 polish passes**) and re-verify before stopping strictly at `review/<slug>/`. Never approve or publish a final video cut.
