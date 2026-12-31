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
    "Build each first draft on one rule. Sentence one states a single rule, condition or event "
    "that a child could repeat, with a picture in it. Then show people living with it in two or "
    "three short, concrete examples that a camera can film. Give the lead one personal want or one "
    "person to protect, and keep that competent decision easy to read. Escalate by pressing the "
    "same rule harder. The turning action uses the rule from sentence one in a way the examples "
    "already made possible, with no new rule, tool, procedure or measurement. The ending changes "
    "what the first line means, costs or applies to. If blocking the obvious fix takes more than "
    "one sentence, choose a simpler premise. Alarms, codes, controllers and step-by-step repairs "
    "are signs the premise is carrying too much machinery. Narrate in first person or close third, "
    "in short spoken sentences. Aim for 120 to 180 words across premise and outcome. "
    "Before submitting, apply the rule to every person and object in the final scene and check that "
    "each gets the same result it did in the examples. Let the danger reach the lead where they already "
    "are or need to be; never have them visit a threat they know about without showing why they must. "
    "Vary whether the lead wins, pays, is betrayed or makes it worse."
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
    "Before selection, have a fresh blind judge identify each logic cap by ID and the exact missing link "
    "or simpler action. Save the original batch and scores separately. For capped ideas only, repair the "
    "setup or consequence, or replace the premise if the conflict cannot survive a sensible choice. "
    "Keep passing ideas unchanged. Save a new JSON file, run record-ideas again and send only the revised "
    "batch to a fresh blind judge. Allow up to two repair rounds. Exclude remaining capped ideas from "
    "selection. If all fail, start a fresh tournament."
)

JUDGING = (
    "Score observable execution against the rubric. Give no bonus for a creature, a familiar cast, relationship, "
    "genre, tone or resemblance to a previous winner. Write WIN/SWIPE notes as testable hypotheses "
    "with a timestamp, observable effect and transferable mechanism."
)
