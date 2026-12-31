"""Shared guidance for production prompts and independent judges."""

EVIDENCE = (
    "Treat STATUS, radar examples, past scripts and WIN/SWIPE notes as context. Judge scores are predictions. "
    "Favor a hook or format only with repeated comparable audience results. Cite platform, links or post IDs, "
    "views and channel baseline. Count sequels as one series. Check independent creators for external patterns. Label missing data, "
    "single hits and proposed experiments as hypotheses. Transfer the timing or reveal, never assume "
    "the cast, relationship, setting or theme caused a hit."
)

LOGIC_CHECK = (
    "Before submitting each draft, test the ending against the setup. "
    "Show the danger's cause or observable rule, what the lead knows, why they act and what changes. "
    "Try the simplest safe alternative. If it works, let them take it or establish a credible obstacle "
    "before the choice. Track time, counts, access, ownership and physical constraints through the final beat. "
    "A lock, injury or lost resource persists until an action changes it. For a hidden reveal, put a specific "
    "visible clue in the opening or premise before the reveal. Check that frame one and the spoken hook agree "
    "with the timeline. Read only the submitted fields. Repair missing links in the story itself, "
    "or replace an idea that still needs an explanation. Omit the checklist and scoring commentary."
)

FIRST_DRAFT = (
    "Build each first draft around a competent decision. Give the lead one personal want or one "
    "person to protect. Split the batch in half by story shape. "
    "Rule shape, half the ideas: build each on one rule. Sentence one states it in words a child "
    "could repeat, with a picture in it. Two or three short, filmable examples show people living "
    "with it. The turning action uses that same rule in a way the examples made possible, and the "
    "ending changes what the first line means, costs or applies to. "
    "Open shape, the other half: no magic or town rule. Start inside an event already happening, "
    "such as a race, conflicting accounts, a negotiation, a sacrifice, a failed escape or a social "
    "standoff. Show the problem through actions, and let an early detail or action decide the turn. "
    "Both shapes: no new rule, tool, procedure or measurement at the turn. If blocking the obvious "
    "fix takes more than one sentence, choose a simpler premise. Alarms, codes, controllers and "
    "step-by-step repairs are signs of too much machinery. Narrate in first person or close third, "
    "in short spoken sentences. Aim for 120 to 180 words across premise and outcome. "
    "Let the danger reach the lead where they already are or need to be. "
    "Vary whether the lead wins, pays, is betrayed or makes it worse."
)

SCRIPT_SHAPE = (
    "Write the full narration for each script, 150 to 190 words for a 61 to 75 second cut at the "
    "studio narrator's usual pace. Line one is the rule, or the event already happening, in plain "
    "words with a picture in it. Within the next three sentences, show it through concrete actions "
    "a camera can film. Press the same problem harder at each beat. The turn reuses the rule, "
    "detail or action set up early, and the last line changes how the first one reads. "
    "Spend no words on procedure or equipment."
)

RULE_CHECK = (
    "Act as a skeptical viewer hunting for holes. For each story, write its rule or central "
    "constraint in one sentence. Apply it to every person and object in every scene, including the "
    "ending, and report any that gets a different result without a shown cause. Then name the "
    "cheapest safe action the lead could take, and say whether the story blocks it. Check what each "
    "character knows and why they are standing where the danger is. Fail a story only for a concrete "
    "contradiction, an easier way out, an ending that does not follow from the setup, or a character "
    "acting against basic sense. Do not score style."
)

IDEATION = (
    FIRST_DRAFT + " Start with the conflict before casting. Respect explicit creator constraints. Use a parent-child premise "
    "only when the creator requests it. Cast roles imply no kinship or fixed pairs. Compare the ideas "
    "with each other and the last two episodes. Replace repeats of the same relationship, core mechanism "
    "or payoff unless locked by the creator. For eight ideas, sketch the opening, turning action and outcome without names. "
    "Use at least five distinct ways of building tension and at least four kinds of resolution. "
    "Try escalation, a race, conflicting accounts, a negotiation, a sacrifice or a failed escape. "
    "Count by what drives the action, even when the setting changes. Include direct consequences "
    "and endings where viewers know the danger before the lead. Limit hidden-clue reversals to two. "
    "In automatic asset mode, at least six of eight pitches must work without a creature. "
    "Zero creature pitches is fine. Count ghosts, unseen predators, possessed objects and sentient hazards "
    "as creatures even if they appear only in the final shot. Test different sources of fear such as "
    "human choices, isolation, physical hazards, social pressure and impersonal anomalies. "
    "Keep a creature only when its behavior drives the conflict. Explicit creator and asset locks take priority. "
    "Preserve the selected premise across script variants. " + LOGIC_CHECK
)

IDEA_REPAIR = (
    "Before selection, have a fresh reader rule-check every idea and record pass or fail. Save the "
    "original batch separately. For failed ideas only, repair the setup or consequence, or replace the "
    "premise if the conflict cannot survive a sensible choice. Keep passing ideas unchanged. Save a new "
    "JSON file, run record-ideas again and rule-check the revised batch. Allow up to two repair rounds. "
    "Exclude remaining failures from judging and selection. If all fail, start a fresh tournament."
)

JUDGING = (
    "Score observable execution against the rubric. Give no bonus for a creature, a familiar cast, relationship, "
    "genre, tone or resemblance to a previous winner. Write WIN/SWIPE notes as testable hypotheses "
    "with a timestamp, observable effect and transferable mechanism."
)
