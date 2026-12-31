---
name: daily-autonomous-loop
description: Run an opt-in daily viral-experiment production loop that pulls private channel metrics, enforces model and animation QA gates, and delivers a finished cut to review/ without auto-publishing.
---
# Daily Autonomous Viral-Experiment Loop

Use this skill only when the creator invokes the automated daily loop or runs a scheduled production cycle. Standard interactive sessions keep all manual approval gates in `AGENTS.md`.

## Privacy and safety rules

- Store every user's channels only in the local private `work/channels.json` via `studio.cmd src/channel_sync.py setup` or the **Channels & Agents** tab in `Open-Review-App.cmd`. Never commit handles, channel URLs, cookies, or performance logs to Git.
- Report live harness status with `studio.cmd src/review_studio.py heartbeat --harness <name> --stage <stage> --status <running|waiting|blocked|done> --episode <ID>` at stage boundaries so the Review App shows what each harness is doing.
- Never bypass CAPTCHAs, login walls, or anti-bot challenges. If TikTok or Instagram gates a public pull, report the warning and continue using cached metrics plus `channel_sync.py import`.
- Stop strictly at `review/<slug>/` with `manifest.json` and `loop-qa.json`. Never call `publish.py approve` or publish automatically.
- **Fix your own critique:** Never list concrete flaws you spotted and ask the creator whether to fix them. Implement fixes yourself within the 2-pass budget and re-verify before stopping at `review/<slug>/`.
- Unused skills (such as `roblox-studio-engine` or `roblox-rigging`) can be toggled off in one click from the Review App **Skills** rail without editing bundled Markdown files.

## Loop procedure

1. **Pull stats and build today's brief**
   - Run `studio.cmd src/daily_loop.py prepare`.
   - If `work/channels.json` is empty on a new machine, prompt the user to run `studio.cmd src/channel_sync.py setup`.
   - Read the generated `work/daily-loop/brief-YYYY-MM-DD.md` and `STATUS.md`.
   - **Hits vs. Flops Post-Mortem:** When `scroll-judge-playbook.md` has `REAL HITS` / `REAL FLOPS` without a fresh `POSTMORTEM` block (or new videos were pulled), spawn a fresh-context lightweight analyst (`studio.cmd src/daily_loop.py postmortem`) to diagnose *why* hits won and flops died across hook, Frame-1 thumbnail, premise, runtime, and series momentum, then persist the rules with `studio.cmd src/daily_loop.py save-postmortem --file work/daily-loop/postmortem.md`.
2. **Pick one viral-experiment concept**
   - Check the brief's `directive.mode` (`streak_plus_viral_experiment` or `viral_experiment`), top performers, and active `review/` folders so you do not duplicate an existing cut.
   - **Every-run Viral Radar (`10k+` up-and-coming creators):** On every run, do a lightweight sweep for **up-and-coming channels with `10k+` followers** (`10k-500k` sweet spot, active in the last 30 days, recent `>=3x` breakout hits) across TikTok, Instagram Reels, and YouTube Shorts. Cache 1-3 channels and 2-4 breakout videos (hook shape, view tier, TikTok song/sound, `--story-engine`, `--comment-bait`, URL) into `work/viral-radar.json` via `studio.cmd src/review_studio.py add-radar-channel` and `add-radar-idea`. Reuse `studio/Roblox Studio/research/viral-benchmarks.md` if `<= 14` days old for deep benchmarks instead of writing duplicate `<slug>-research.md` files (never copy plot or characters).
   - Pick one original `61s+` concept that tests a clear hook or visual twist. Never repeat the previous published post's opening 2-3 words or recurring creature back-to-back.
3. **Pre-Render Funnel (8 Scripts -> Screenplay Judge Top 3 -> Prose & Hook Doctor Top 3 -> 3 Storyboards -> Brain Rotter 81+)**
   - Read `studio/Roblox Studio/research/scroll-judge-playbook.md` first (auto-synced with real channel hits `>=3x` and flops `<0.5x`). Run `studio.cmd src/test_pipeline.py init --slug <slug>` to draft 8 distinct text-only script angles (A through H), varying both tone (including at least one tonal contrast angle matched to the channel genre) and voice casting (`voice_plan`) across variants, and map every 5-second window to flag any `DROP-OFF RISK` stretch.
   - Run the **text-only Screenplay Judge** in a **fresh context** (`studio.cmd src/test_pipeline.py prompt-script-judge --slug <slug>`) to cut the weakest 5, give tight line edits, and approve ONLY the **Top 3 screenplays** (`approve-scripts --variants ...`). This auto-checkpoints `scripts_top3` in `work/daily-loop/state-<slug>.json`.
   - Run the heavy-tier **Prose & Hook Doctor** pass (`studio.cmd src/test_pipeline.py prompt-prose-doctor --slug <slug>`) on those approved **Top 3 scripts** (~540 words total, reading `prose-craft.md` + `POSTMORTEM` hits) to sharpen each opening 10 words, spoken rhythm, subtext, and cold ending, and save each via `test_pipeline.py update` **before** building their storyboards.
   - Build lightweight `frame1-hook.png` + `storyboard.jpg` previews for ONLY those polished Top 3. Score them in a **fresh context** with `.agents/skills/tiktok-scroll-judge/SKILL.md` (`studio.cmd src/test_pipeline.py score ...`), iterate surgical fix notes back to the Script Writer if none clear 80, approve and promote ONLY a winner scoring strictly above 80 (`>= 81/100`), and append 1-2 `WIN`/`SWIPE` lessons to `scroll-judge-playbook.md`.
   - Use a **fresh-context Cold Reader** (narration text only) to verify the winning script reads clearly in one pass before synthesis.
4. **Script, validate, and mix audio (winner only)**
   - Choose the best-fit voice and delivery for the winning variant instead of repeating the same default (`classic`) on every video: pick from local Kokoro profiles (`classic`, `adam`, `mom`, `girl`, `deep`, `gruff`, `soft`), multi-character `Episode.cast` dialogue, `voice_fx` (radio/VHS/phone/clean), or ElevenLabs (`voice='auto'` when configured). When `voice=auto` on Kokoro, run a quick **3-voice `0-5s` hook audition cascade** (`studio.cmd src/audio.py --audition work/auditions/<slug>-hook.txt --voices <v1> <v2> <v3> --opening free`) and pick the voice with the sharpest scroll-stop pacing/WPM before full TTS synthesis.
   - Register the episode in private `src/productions/catalog.py` and `src/productions/scores.py` (`opening_policy='free'` unless rule-horror).
   - Run `studio.cmd src/check.py ID --strict-prose` to verify `61s+` duration, caption lengths, hook brevity, `10-15s` beat resets, and zero AI-prose slop warnings.
   - Run `studio.cmd src/audio.py ID` and `studio.cmd src/check.py ID --audio`.
5. **Hard Model Gate (before animating)**
   - Follow the brief's `Assets` preset. `auto` (default): build a new rigged creature for each new episode (new silhouette, body plan, and real rig), reusing an approved asset from `studio.cmd src/monsters.py list` only when its own series returns. `reuse_vault`: use approved assets from `studio.cmd src/monsters.py list` or vetted rigged `.glb`/Blender models. `new_rigged`: make a new creature with `creature-foundry`. `human_cast`: no creature. Never build hero creatures from primitive sticks. Per `Welcome.md`, register each new monster and mark it `--status approved` automatically once its 3-angle silhouette and motion gates pass (episode cuts still require owner approval).
   - Verify rig capability (Blender armature/shape-key check, or `Rig.inspect` only when `roblox-rigging` is enabled) and inspect a 3-angle model turnaround (front, 3/4, dark silhouette) via `studio.cmd src/motion_qa.py --silhouette <png>` (or `daily_loop.py gate --model-still <png>`) before blocking animation.
6. **Hard Animation Gate (before full render)**
   - Block poses using `animation-craft`, `creature-animation`, and `animation-library`.
   - Render short `2-5s` motion previews for key actions, climbs, and reactions.
   - Run `studio.cmd src/motion_qa.py` on telemetry and preview frames, and visually inspect the contact strip.
   - If defects appear (foot sliding, floating contacts, pose snaps, rigid sliding, clipping, frozen stretches), run at most **2 targeted retakes** on only the affected beats. If the circuit breaker triggers (`circuit_breaker: true` in `loop-qa.json`), read `work/daily-loop/escalation-<slug>.md`, stop cleanly, and flag the cut for human review instead of looping.
7. **Render and Final Cut Gate**
   - Render clean `1080x1920` native Blender EEVEE via `studio.cmd src/render.py <ID> --resume` (use `--range START END` for targeted retakes; `blender_slot` enforces max 2 concurrent Blender processes, 1 for heavy EEVEE/MPFB). Apply the fast VHS budget (`540x960` or `960x540`, `taa_render_samples=5-8`, `use_motion_blur=False`, `volumetric_tile_size='4'`, `volumetric_samples=96`, `use_persistent_data=True`, PNG `compression=1`) + `src/vhs_pass.py` **ONLY** for in-world recordings or first-person POV (camcorder, CCTV, dashcam, bodycam); keep third-person / omniscient stories clean. Reuse approved `motion-tests/` frames.
   - Inspect rendered contact sheets and stills and fix at least **3 concrete visual or pacing flaws** within the 2-pass budget before stopping at `review/<slug>/`.
   - Check `studio.cmd src/daily_loop.py resume --slug <slug>` if resuming after an interruption, and skip already-passed stages.
   - Run `studio.cmd src/daily_loop.py gate --episode ID --video review/<slug>/TikTok.mp4 --require-release` (add `--monster <slug>` when using an approved Monster Vault asset).
   - Run the **fresh-context Post-Render Video Critic** (`video_review.py` contact sheets + burned-in captions) paired with Phase 2 of `.agents/skills/tiktok-scroll-judge/SKILL.md` (`studio.cmd src/test_pipeline.py prompt-post-judge --slug <slug> --video review/<slug>/TikTok.mp4`), log timestamped `editor-note` fixes back to the Video Editor, and apply at most **2 targeted polish passes**.
   - Generate `thumbnail.png`, `thumbnail-grid-check.png`, captions, `tiktok-upload.txt`, and `upload-package.json`. Keep a bright, high-contrast foreground face/subject on Frame 1 and `thumbnail.png` (no pitch-black empty-landscape shots), include **3-4 core niche hashtags** in the caption, and add a 1-line posting reminder (`Space uploads 18-24h apart`). Pick **1 primary + 1 backup TikTok song/sound** matched to this episode's theme from the `>= 10`-track mood-tagged pool in `work/viral-radar.json` (`sounds` / `ideas`) and `viral-benchmarks.md` (reusing a track is fine when it fits the theme; expand the pool with 5-8 fresh researched tracks if `< 10` exist for the niche). Save the primary search phrase in `upload-package.json` under `tiktok.sound_search_hint`, and include song title/artist, exact search phrase, theme match, and `8-15%` in-app volume slider in `tiktok-upload.txt`.
   - Record `manifest.json` (`publish.py`), update the episode note in `studio/Roblox Studio/episodes/`, and stop for owner review in `review/<slug>/`.
