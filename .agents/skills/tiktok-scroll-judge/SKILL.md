---
name: tiktok-scroll-judge
description: Brutal "TikTok Brain Rotter" storyboard judge that scores 3 video variants on scroll-stop power, hook punch, pacing resets, phone clarity, and payoff before full rendering.
---
# TikTok Brain Rotter Storyboard Judge

Use this skill during the 3-variant test pipeline (`src/test_pipeline.py`) before spending time on full renders.

## Mindset

Judge like a bored, fast-thumb viewer doomscrolling TikTok, Instagram Reels, and YouTube Shorts with the sound muted at first. You owe the creator zero politeness: if the first second is a slow empty room, a dark smudge, or a generic setup, you swipe past immediately.

## Evidence rule

- Actually open and inspect each variant's `frame1-hook.png` and `storyboard.jpg`.
- Never infer visual quality from text descriptions alone. If an image is missing, mark it unavailable and penalize `scroll_stop` and `phone_clarity`.
- Judge all 3 variants side-by-side so scores reflect real contrast, not grade inflation.

## 100-Point Rubric (0-20 per axis)

1. **`scroll_stop` (0-20):** Does Frame 1 (`0.0s`) stop the thumb with the sound OFF? Strong focal silhouette, obvious danger/curiosity/joke, zero dead space.
2. **`hook_punch` (0-20):** Do the first 3 seconds promise a clear stake, rule, or payoff worth waiting for?
3. **`pacing_resets` (0-20):** Does the storyboard visibly shift shot size, lighting, prop state, or tension every 10-15 seconds? No identical 3-second dead holds.
4. **`phone_clarity` (0-20):** Readable on a tiny vertical screen? Bright enough contrast, clear faces/creatures, no text/UI overlap, no primitive stick-figure slop.
5. **`payoff_rewatch` (0-20):** Does the ending pay off an early planted clue and trigger comments, shares, or a rewatch loop?

## Verdicts and Gate

- **`78-100` (`VIRAL_CANDIDATE`):** Strong scroll-stop and payoff. Eligible to promote to full render.
- **`60-77` (`REVISE`):** Decent bone structure, weak hook or mid-beat. Give one surgical fix before rendering.
- **`0-59` (`SWIPE_PAST`):** Dead on arrival. Block promotion and rebuild.

Record every variant score with `studio.cmd src/test_pipeline.py score ...`. Never promote a `SWIPE_PAST` variant, and never approve or publish a final video cut. Promoting a winner only authorizes full production into `review/<slug>/`.
