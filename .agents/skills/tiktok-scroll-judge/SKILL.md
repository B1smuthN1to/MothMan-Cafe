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
- Judge all 8 variants (A-H) side-by-side so scores reflect real contrast, not grade inflation.

## 100-Point Rubric (0-20 per axis)

1. **`scroll_stop` (0-20):** Does Frame 1 (`0.0s`) stop the thumb with the sound OFF? Strong focal silhouette, obvious danger/curiosity/joke, zero dead space.
2. **`hook_punch` (0-20):** Do the first 3 seconds promise a clear stake, rule, or payoff worth waiting for? Reward sharp deadpan humor, absurd mundane rules, or ironic understatement that lowers the viewer's guard before the scare, not just grim dread. Also check that each variant's `voice_plan` matches its tone instead of repeating the same default voice on every variant.
3. **`pacing_resets` (0-20):** Does the storyboard visibly shift shot size, lighting, prop state, or tension every 10-15 seconds? No identical 3-second dead holds.
4. **`phone_clarity` (0-20):** Readable on a tiny vertical screen? Bright enough contrast, clear faces/creatures, no text/UI overlap, no primitive stick-figure slop.
5. **`payoff_rewatch` (0-20):** Does the ending pay off an early planted clue and trigger comments, shares, or a rewatch loop? Dark irony or a sharp deadpan twist that makes viewers comment counts as strong payoff.

## Verdicts and Gate

- **`81-100` (`VIRAL_CANDIDATE`, strictly `> 80`):** Strong scroll-stop and payoff. Eligible to approve and promote to full production.
- **`60-80` (`REVISE`):** Not strong enough to render yet. Blocked from promotion; revise the top 2 variants until one clears `> 80` (`81+`).
- **`0-59` (`SWIPE_PAST`):** Dead on arrival. Block promotion and rebuild.

Record every variant score with `studio.cmd src/test_pipeline.py score ...`. Only promote a variant scoring strictly above 80 (`>= 81/100`), and never approve or publish a final video cut. Promoting a winner only authorizes full production into `review/<slug>/`.
