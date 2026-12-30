---
name: voice-direction
description: Direct one speaker on a selected cue without changing the script, captions or recorded performance.
---
# Voice Direction

Use only the chosen cue, available duration, approved directions, and attached evidence. State the required opening if this is cue one. Do not infer a voice from an unseen or unheard sample.

## Delivery craft rules

- **Direct by speaker objective, not mood adverbs:** Tell the voice what the speaker is trying to do to the listener (warn before a latch slips, stall for three seconds, hide panic, dare someone to look) instead of vague labels like "eerie", "nervous", or "dramatic".
- **One stressed anchor word per cue:** Mark exactly 1 stressed word carrying the turn or concrete noun so phone listeners catch the beat on one pass.
- **Exact pause and breath timing:** State pauses and inhales in tenths of a second (for example, `0.2s` breath hold before the twist noun) so pacing fits the cue window.
- **Anchor register and contractions under climax:** Keep the speaker's established contraction habit, clip, and everyday phrasing intact when urgency rises so climaxes never drift into generic announcer cadence.
- **Strict wall between direction and spoken text:** Keep delivery notes completely separate from spoken words and `captions.json`. Never edit script text or leak cues into captions.

## Comparison and approval gate

- Give the evidence, exact pronunciation or delivery change, what stays fixed, a comparison check, and the next human decision. Use native controls only when the chosen model supports them; name descriptive requests and local processing separately.
- Compare the same excerpt at matched loudness with one variable changed. Check every word, overrun, clipping, and caption timing; confirm estimated timings against the actual take. Playback speed is not independent pitch control.
- **Mode split:** In manual mode, stop for the creator to pick a take (never overwrite a recording or grant production approval). In Autonomous-to-Review / daily-loop mode, pick the sharpest audition take automatically and stop strictly at `review/<slug>/`.
