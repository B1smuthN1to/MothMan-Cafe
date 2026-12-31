---
name: directing-craft
description: Vertical 9:16 directing, camera framing, staging by mood, blocky-character acting, and pre-render visual QA. Use when planning shots, building scenes, or inspecting storyboards in Blender EEVEE, Three.js or Roblox Studio.
---

# Directing Craft for Vertical Story Shorts

Distilled from frame-by-frame measurements of viral "In this town, ..." Roblox shorts and classic film grammar (`laSenu/roblox-in-this-town`, MIT). Apply these rules on every episode regardless of renderer.

## 1. Retention and scroll-stop baseline (measured tendencies)

For each scoped review, report what reads at 0 and 1 second muted, the visible change every 10-15 seconds and the space reserved for the actual caption groups. Keep the approved opening, dialogue and other creator locks. Label unseen frames or unheard tracks unavailable. Never infer a pass from metadata.

- **Frame-1 (`0.0s`) Muted Hook Gate:** Viewers decide to keep watching in under 1 second with sound muted. Frame 1 (`review/<slug>/frame1-hook.png`) MUST show something immediately readable, tense, or unusual (character reacting, glowing eyes under a bed, ominous rule sign, dark hallway contrast), NEVER a static figure standing in an empty room. Inspect `frame1-hook.png` and the top hook strip on `storyboard.jpg` before rendering full MP4s.
- **10-15s beat-reset rule:** Long flat stretches stall around 20K-50K views. Introduce a visible camera shift, lighting/prop turn, or story beat every `10-15s` (monitored by `src/check.py` pacing checks), and target a median shot length of `1.4-2.6s`. Never hold an identical dead frame longer than `3s` unless deliberate horror stillness is the scare.
- **Places, not random backgrounds:** Keep 49-83% of cuts inside 2-4 core locations revisited from new angles rather than spawning a fresh location every sentence.
- **Give every location life, a landmark, and Beat State Ledger continuity:** Give rooms a recognizable anchor (window lock, porch fixture, bedside lamp, counter) and drive every room-state mutation directly from the episode's Private Beat State Ledger (`cue | place | light/prop state | who knows what`) so returning shots keep exact prop, door, and lighting continuity.
- **Anti-Wallpaper Staging:** Every foreground prop, light flicker, or room sound must do at least one job: establish a spatial landmark, advance the plot rule, or plant a later payoff. Cut decorative background noise that carries zero story weight.

## 2. Shot sizes and dual-aspect (`9:16` + `16:9`) framing

Keep important faces, props, and object inserts centered inside the vertical mobile safe box (`x: 120-900 px`, `y: 240-1260 px` at `1080x1920`), clear of bottom captions and right-edge UI buttons. When an episode will also render in native `16:9` (`1920x1080`) for YouTube Long-Form compilations (`studio.cmd src/render.py ID --aspect 16:9`), dress the left and right edges of every room/street so wider widescreen frames show real environment depth instead of empty void edges.

| Shot size | Use when | Target share |
| --- | --- | --- |
| **Wide / Full** | Establishing a new place within 2s, full-body action, comedy | 45-55% |
| **Medium** | Default storytelling, two-shots (2+ characters when scene allows) | 30-40% |
| **Medium Close / Close-Up** | Key emotion, realization, shock, twist punchline (hold `<= 1.5s`, avoid two CUs in a row) | 10-15% |
| **Object Insert** | Any prop or decisive physical action named in narration (gavel bang, thrown rock, phone text, sign, lock, monitor, clock); never stay on a bystander face while a tiny dark prop acts | 5-10% |

- **Avoid narrow-lens monotony:** Do not frame an entire video as single-character eye-level close-ups. Use raised "player camera" wide angles looking slightly down for room geography, then save tight close-ups for real turns.
- **3/4 staging for flat 2D faces:** Pure 90-degree profiles hide flat facial decals. Turn speakers/reactors roughly 35-45 degrees toward the lens so both eyes read.
- **Two-shots and groups:** Put two facing characters roughly 2.5-3 units apart at a readable three-quarter angle. Keep groups open toward the lens in a U-shape, never backs to the camera.

## 3. Cuts, eyelines, and camera moves

- **30-degree / 1.5x rule:** Two consecutive shots of the same subject must differ by at least 30 degrees or change scale by at least 1.5x (`1.6x+` for same-axis punch-ins) so cuts never feel like accidental jumps.
- **Cut on action and spoken words:** Land new pictures 0-3 frames early on the naming noun or stressed verb. Cut during a turn or door swing, not before it starts.
- **Respect punchline holds:** After a major horror twist or punchline, hold at least `0.8-1.5s` (`>= 24-30 frames`) so viewers absorb the visual before cutting away.
- **Smooth eased motion only:** Ease camera moves in and out (`smoothstep`), never linear keyframes. Avoid mid-speed pure rotations that strobe without motion blur; prefer translating toward/past the subject or cutting cleanly.
- **Interior line-of-sight & camera safety discipline (3D Roblox / Blender):**
  - Never place the camera behind a wall, tree crown, door leaf, or shoulder, and never clip inside a character mesh. Keep minimum clearance from heads (`>= 2.5` units) and props.
  - **Follow moving and turning actors:** When a character walks or turns, track their path and swing with their turn so they never walk past the lens leaving only the back of their head.
  - **Floor-clamp low-angle shots:** Strictly clamp camera vertical height above `floor_y + clearance` so low-angle shots never dip below the floor into a solid black frame.
  - **Never aim VFX at the camera:** Film fireballs, explosions, muzzle flashes, or bright bursts from a side or 3/4 angle. Aiming an effect directly into the lens whites out the entire frame.
  - **Outward normals on volumetric/smoke meshes:** Recalculate normals outward on procedural smoke or effect geometry; inside-out meshes render invisible in Blender with zero error.

## 4. Directing toolbox by mood

Never add unscripted plot events, dialogue, or characters. Put creativity into **how each sentence reads visually**:

- **Horror / Dread:**
  - Sudden stillness (everyone freezes at once), drop room tone, hold slightly longer on purpose.
  - Show only part of the threat first (eyes under bed frame, silhouette behind cracked door, pink slippers down a dark hall, shadow before the face).
  - Uncanny repetition (identical doubles, unblinking wide stares, motionless smiles stretched too wide).
  - One practical light source (porch bulb, bedside lamp, phone glow) carving contrast out of night.
- **Mysterious:** Show bystanders reacting before showing the object; place a single wrong detail in an otherwise normal room; use pull-back reveals to expose what was above/behind the hero.
- **Exciting:** Motivated push-ins (20-35% tighter over 2-4s) into decisions, visible countdowns/clocks, brief decaying camera impact shake (`0.3-0.6s`).
- **Impact beats & slow-motion hits:** For kinetic thriller, action, or comedy-horror turns, briefly slow an impact beat and pair it with a crisp radial force ripple or hit-stop frame before snapping back to full speed.
- **Warm:** Golden practical lighting, slower eased moves, small physical gestures (shoulder hand, wave, shared table).

## 5. Block-character acting and phone legibility

- **Readable silhouettes:** Lift solid block arms away from torsos so limbs never melt into the shirt block in front view. Lean torsos `5-15 deg` along intent (forward = focus/threat, back = shock) and tilt heads `10-20 deg`. Keep moving holds (`1-3 deg` drift) instead of frozen statues on tense beats.
- **Value separation:** Contrast character luminance against the wall behind them (`>= 1.3:1` difference). Use cool moonlight/rim separation on dark coats and dark fur so coal-black silhouettes stay sharp on phone screens.
- **Hero-vs-background hue separation:** Keep the hero's primary clothing/silhouette hue distinct from dominant hazard or room colors (never put an orange hoodie against orange lava/fire or a black coat against an unlit black wall).
- **Grade for small phones, not bright desktop monitors (3D Roblox / Blender lighting):** Keep night interiors readable (`mean luma >= 0.15`, key faces `>= 0.35`) with calibrated practical lamps and soft shadows. Never over-drive scene light until character skin washes out into flat gray, and watch compositor glare/color-filter thresholds so bright highlights do not cast a blue glow halo onto characters.
- **3D look-dev & realism checklist:** When lighting, shading, or dressing native Blender EEVEE sets (wet roads, 2-3% edge bevels, warm/cold split, eye catchlights, kaiju scale, `cell_fracture` destruction), load [references/lookdev-realism-20.md](references/lookdev-realism-20.md).
- **Keep the most emotional frame unobstructed:** Never cover a character's face, chin, or climax reveal frame with emojis, stickers, badges, or caption bars.
- **Proof-sheet gate, background render, and style persistence:** Before rendering full video, inspect the storyboard/proof sheet for empty frames, wall obstructions, hidden faces, washed-out skin, dark/black frames, floating actors, overlapping caption bars, and solid-block pose intersections. Run full Blender renders as resumable background processes so interrupted renders pick up from the last completed frame. When the creator gives a repeatable visual fix ("warmer light", "less glare"), save it once to `studio/Roblox Studio/Welcome.md` (`Creative direction`) so future 3D Roblox shorts inherit it.
- **Consistent VHS / analog EEVEE render budget:** When native Blender EEVEE frames feed `src/vhs_pass.py`, match the fast VHS budget across episodes: `540x960` (portrait) or `960x540` (wide), `taa_render_samples = 5-8` (save `32-48` for high-res design stills), `use_motion_blur = False`, `volumetric_tile_size = '4'`, `volumetric_samples = 96`, `ray_tracing_options.resolution_scale = '2'` (or raytracing off), `use_persistent_data = True`, and PNG `compression = 1`. Reuse approved frames from `motion-tests/` instead of re-rendering them, and pipeline chunked VHS encoding while later frames render.
- **Multi-variation spatial foley & occlusion:** Generate 2-3 variations of recurring foley (footsteps, knocks, creaks) so loops never sound robotic, and apply FFmpeg stereo pan, room reverb, and low-pass occlusion for off-screen or behind-wall threats.

## 6. Performance direction and motion continuity

Never use camera moves as a substitute for stiff or frozen character acting. Direct physical performance on every beat alongside `.agents/skills/animation-craft/SKILL.md` and `.agents/skills/creature-animation/SKILL.md`:

- **Defined physical action & intention:** Every spoken beat needs a clear character intention plus distinct starting and ending poses (never statue-talking during narration).
- **Character-specific movement style:** Contrast actors physically (hesitant teen steps vs rigid looming threat vs asymmetric crawling creature).
- **Emotional progression:** Escalate body posture across the arc (upright open -> braced guard -> compressed recoil -> frozen stillness).
- **Motion continuity & cutting on action:** Carry screen direction, velocity, and eyelines cleanly across cuts; cut mid-swing or mid-turn (`cut on action`) rather than cutting from dead stop to dead stop.
- **Phone-size readability & motivated stillness:** Keep limb arcs clear of the silhouette so movement reads even at tiny phone widths; freeze ONLY on deliberate horror beats (`hold=True` in `.agents/skills/animation-qa/SKILL.md`).
- **Two-stage visual gate:** **Storyboard approval is not animation approval.** Run short `2-5s` motion previews and `src/motion_qa.py` checks on key actions/climbs/reactions and obtain motion approval before running full captures.

## 7. Blocky R6 Cast Contrast, Kinetic Comedy & Emotional Storytelling Grammar

- **Stylized recurring cast vs. grotesque changing monsters:** When a studio configures a recurring stylized blocky Roblox R6 human cast (beveled limbs, cylindrical head, block hands with zero fingers, swappable 2D expressive faces), reuse those rigs across episodes for instant brand recognition and fast EEVEE renders. Reserve fresh, uncanny, skeletal, or grotesque 3D sculpting strictly for the **monster of the week** so the contrast between toy-like characters and terrifying monsters hits harder.
- **Bright, readable, color-coded sets:** Prefer crisp, well-lit, recognizable rooms and landmarks (signs, posters, props) over dark muddy corridors. For night horror, use deep indigo skies, oversized moons, and motivated warm amber/sodium practicals so silhouettes read immediately on mute.
- **Kinetic horror-comedy grammar:** Use aggressive smash-cuts, sudden face zoom-ins, swappable 2D cartoon/anime faces (deadpan slits, wide panic eyes, anime anger veins), and diegetic POV inserts (smartphone feeds, CCTV `REC` monitors, full-screen countdown text). Pair lethal threats with dry straight-man or cheerfully oblivious reactions.
- **Emotional short grammar (optional lane, NOT default):** Only when an episode specifically calls for emotional or horror-emotional storytelling, open mid-crisis with a ticking bottom-left serif progression counter (`1 mile to go`, `impact 0:40`, `Looked back: 0x`), play innocence-vs-doom dramatic irony, drop to black-and-white with a **single selective-color prop** (e.g. a red beanie, lanyard, or scarf) at the climax, and close on a quiet time-skip callback line repeating the exact opening phrase. Keep standard horror and horror-comedy episodes in the primary kinetic lane above.
