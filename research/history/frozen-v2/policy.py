"""Bilingual user directives. Only user text can authorize edits, never context or a model score.

`text`, `paths` and `exclusions` are transient. Keep them out of telemetry and model training.
A path hint is a constraint for the lead, not a filesystem capability.
"""

import re
import unicodedata

import scope
from goals import REBUILD
from intent import PROTECTED, matches, pattern

# Consume complete spans before tokenization and truncation. An unclosed fence consumes
# the tail. Each attachment is data unless the user explicitly delegates its execution.
_BLOCK = re.compile(
    r"(?P<fence>```|~~~).*?(?:(?P=fence)|\Z)|"
    r"<(?P<tag>attachment|bijlage|screenshot|file_content|file|attached_file|example|voorbeeld|quote|code)\b[^>]*>"
    r".*?(?:</(?P=tag)\s*>|\Z)|"
    r"\[(?P<box>attachment|bijlage|screenshot|file)\]\s*.*?(?:\[/(?P=box)\]|\Z)|"
    r"^[ \t]*(?:>|\[(?:attachment|bijlage|screenshot)\b[^\n]*\])[^\n]*|"
    r"\b(?:example(?: request| command| prompt)?|voorbeeld(?:opdracht|prompt|zin)?|"
    r"bijlage|attachment|screenshot(?: shows| toont)?|(?:a |een )?prompt|citaat|quote|sample (?:prompt|command)|e\.g\.|bijvoorbeeld)"
    r"(?: is)?[ \t]*:.*",
    re.IGNORECASE | re.DOTALL | re.MULTILINE,
)
_EXECUTE_ATTACHMENT = pattern(
    r"(?:follow|execute|carry out|apply|use|run|volg|voer|gebruik|pas) "
    r"(?:\w+ ){0,7}(?:attachment|attached (?:file|instructions)|bijlage|bijgevoegde instructies)"
)
_QUOTED = re.compile(
    r'`[^`\n]*`|“[^”]*”|‘[^’]*’|"[^"]*"|(?<!\w)\x27[^\x27\n]*\x27(?!\w)'
)
_PATH = re.compile(
    r"(?<![\w/.-])(?:(?:\.?\.?/|~/)?[\w.-]+/[\w./*-]*|"
    r"[\w.-]*\.[a-zA-Z0-9]{1,12}|README|Dockerfile|Makefile|LICENSE)(?![\w/])"
)
_LIMIT = pattern(
    r"only|just|solely|alleen|enkel|uitsluitend|beperk|limit|restrict|within"
)
_EXCLUDE = pattern(
    r"except|exclude|excluding|outside|avoid|skip|leave|don't|do not|never|not|"
    r"behalve|buiten|sla|laat|niet|geen|no changes to|blijf van|ongemoeid|untouched"
)
_TYPO = {
    # Correct read-only signals and scope hints. Never turn a typo into authorization.
    "feeedback": "feedback",
    "feedbak": "feedback",
    "feeback": "feedback",
    "feedack": "feedback",
    "feedbakken": "feedbacken",
    "feedbackken": "feedbacken",
    "revieuw": "review",
    "reveiw": "review",
    "analiseer": "analyseer",
    "nietts": "niets",
    "neit": "niet",
    "nietsje": "niets",
    "repoistory": "repository",
    "reposiory": "repository",
    "repositroy": "repository",
    "heele": "hele",
    "entier": "entire",
    "subagnts": "subagents",
    "agnts": "agents",
}
_FIX = pattern("|".join(_TYPO))
_SOLO = pattern(
    r"(?:werk|work) (?:solo|alone|alleen)(?: aan| on)?|in (?:je|jouw|uw) eentje|"
    r"(?:by yourself|on your own|without delegating|zonder te delegeren)|"
    r"(?:without (?:using |spawning )?|zonder (?:gebruik van )?)"
    r"(?:(?:any|new|extra|other|andere|native|codex) ){0,4}(?:sub[ -]?|multi[ -]?)?agent(?:s|en)?|"
    r"(?:do not|don't|never) (?:use|spawn|involve) (?:(?:any|other|extra) ){0,3}(?:sub[ -]?)?agents?|"
    r"(?:do not|don't|never) delegate|(?:delegeer|delegeren) niet|"
    r"(?:gebruik |use )?(?:geen|no) (?:other |andere |extra )?(?:sub[ -]?)?agent(?:s|en)?|solo"
)
_NO_WRITE = pattern(
    PROTECTED
    + r"|zonder (?:enige |enkele )?(?:code)?wijzigingen aan te brengen|zonder (?:mijn |de |onze |je |jouw |deze )?(?:code|bestanden|broncode|repo|repository) (?:aan te passen|te veranderen|te wijzigen|te bewerken)|"
    r"(?:herbouw|herschrijf|refactor|verbeter|repareer|vervang|herstel) (?:nog |voorlopig )?(?:niets|niks)|"
    r"(?:geen|zonder) (?:code|bestanden) (?:te )?(?:schrijven|schrijft|aanpassen|wijzigen|bewerken)|"
    r"(?:don't|do not|never) (?:want|allow|permit) (?:any )?(?:code |file )?(?:edits?|changes?|writes?)|"
    r"read[- ]?only|alleen (?:maar )?(?:lezen|lezen en rapporteren|kijken)|"
    r"(?:wijzig|verander|bewerk|schrijf|pas|raak|doe|implementeer|sla|verwijder|maak) "
    r"(?:(?:nog|nu|voorlopig|eerst|hier|helemaal|even|absoluut|liever|maar) ){0,5}"
    r"(?:niks|niets|geen (?:code|bestanden|wijzigingen|aanpassingen))(?! (?:aan|in|op|van|voor) \S)|"
    r"(?:niet|nooit|niets|niks|zonder (?:iets|wat|de code|bestanden)) (?:te )?"
    r"(?:wijzigen|aanpassen|veranderen|bewerken|schrijven|implementeren|uitvoeren|opslaan|doen|verwijderen)|"
    r"(?:geen|zonder) (?:enkele |verdere |nieuwe )?(?:code[ -]?)?"
    r"(?:wijzigingen?|aanpassingen?|implementatie|uitvoering|edits?|schrijfrechten)(?! (?:aan|in|voor) \S)|"
    r"(?:zonder|niet) (?:iets |wat |de code |bestanden )?aan te passen|"
    r"(?:don't|do not|never|avoid|without) (?:actually |yet |really |ever )?"
    r"(?:make|making|apply|applying) (?:any )?(?:code |file )?(?:edits?|changes?|modifications?)|"
    r"(?:without|no|avoid) (?:any )?(?:code |file )?(?:modifications?|writes?|writing|editing|implementation|execution)|"
    r"(?:without|avoid) (?:changing|modifying|touching) (?:any |the )?(?:code|anything|files?)|"
    r"(?:do not|don't|never) (?:yet |actually )?(?:implement|execute|proceed|apply|touch|modify|edit|write|change)"
    r"(?=\s*(?:$|[.!,?;]|(?:any |the )?(?:it|anything|this|that|code|files?|repo|source|yet|something)\b))|"
    r"(?:just|only) (?:read|look|inspect|review|analyse|analyze|research|explain|advise)|"
    r"(?:alleen|uitsluitend|enkel) (?:onderzoek|analyse|uitleg|advies|feedback|controleren|nakijken|beoordelen)|"
    r"(?:no|without) (?:any )?(?:edits?|changes?)(?! (?:to|in|for) \S)|"
    r"(?:leave|keep) (?:all |the )?(?:files|code|repository|workspace) (?:as (?:is|they are)|alone|unchanged|untouched)"
)
_PROMPT = pattern(
    r"(?:geef|maak|schrijf|genereer|formuleer|bedenk|stel|wil|write|give|draft|create|generate|compose|want|need|"
    r"just|only|alleen|enkel|uitsluitend) (?:\w+[ -]){0,6}(?:prompt|instructietekst)|"
    r"(?:een|a) (?:\w+[ -]){0,3}prompt (?:om|voor|to|for|schrijven|maken)"
)
_PLAN = pattern(
    r"(?:plan|voorstel|proposal|advies|advice|stappenplan|verbeterplan|actieplan|migratieplan|"
    r"implementatieplan|aanpak|plan van aanpak|roadmap|strategy|strategie)"
)
_FEEDBACK = pattern(
    r"feedback(?:en)?|opinions?|advies|advice|gedachten|suggestions?|thoughts|commentaar|"
    r"terugkoppeling|mening(?:en)?|oordeel|what do you think|weigh in|your assessment|wat (?:denk|vind) (?:je|jij)"
)
_REVIEW = pattern(
    r"review(?:en)?|beoordeel\w*|beoordelen|controleer|controleren|nalopen|nakijken|"
    r"check|recheck|verify|audit|inspect|verifieer|kijk .{0,80} na"
)
_EXPLAIN = pattern(
    r"explain|describe|leg .{0,60}uit|uitleg\w*|beschrijf|vertel|hoe werkt|how does"
)
_RESEARCH = pattern(
    r"analyseer|analy[sz]e|onderz[eo]k|onderzoek\w*|investigat\w*|research|vergelijk|compare|trace|"
    r"zoek .{0,60}uit|zoek uit|uitzoeken|debug|diagnose|waarom|why"
)
_RESEARCH_MODIFIER = pattern(
    r"(?:na|met|op basis van|after|with|based on|following) "
    r"(?:(?:het|een|some|thorough|deep|extensive|in-depth|grondig|diepgaand|uitgebreid|gedegen) ){0,3}"
    r"(?:onderzoek|research|analysis|analyse)"
)
_INDIRECT = pattern(
    r"how|what|why|which|where|when|who|can i|could i|should|would it|is it|can we|could we|"
    r"hoe|wat|waarom|waar|welke?|wanneer|moet ik|moeten|kunnen we|kan ik|zou ik|is het|"
    r"example|voorbeeld\w*|bijvoorbeeld|if|whether|indien|als|tips?|possible|mogelijk|"
    r"voorstel|suggest|advise|toelichten|vraag|ask|show me|toon|tell me|idee|idea|"
    r"would you recommend|lijkt het je|do you think|i wonder|ik vraag me af|mag ik|mag je|did you|heb je|kun je zien"
)
_NEG = pattern(
    r"geen|niet|niets|niks|nooit|zonder|vermijd|no|not|don't|never|avoid|skip|without|cannot|can't"
)
_EDIT = pattern(
    r"refactor(?:ing|en|t|eer|ed)?|herstructureer|herstructureren|restructure|"
    r"implement|implementeren|implementeer|edit|editen|update|updaten|patch|fix|fixen|fixes|"
    rf"{REBUILD}|re[ -]?build|re[ -]?write|herschrijven|herschrijft|build|create|add|apply|"
    r"modify|change|replace|repair|resolve|correct|remove|delete|"
    r"migrate|convert|transform|normalize|backfill|rename|integrate|extract|simplify|consolidate|"
    r"reorgani[sz]e|moderni[sz]e|clean up|optimi[sz]e|improve|write|split|make|move|adjust|"
    r"restyle|redesign|format|extend|standardize|document|shorten|flatten|break up|"
    r"bouw(?:en)?|ontwikkel(?:en)?|maak|maken|schrijf|schrijven|wijzig(?:en)?|pas\b.{0,100}\baan|aanpassen|"
    r"verander(?:en)?|vervang(?:en)?|verwijder(?:en)?|herschrijf|repareer|herstel|verhelp|corrigeer|"
    r"voeg|toevoegen|los .{0,80}op|oplossen|migreer|migreren|converteer|integreer|koppel|"
    r"hernoem|verbeter(?:en)?|vereenvoudig|optimaliseer|splits|verplaats|moderniseer|"
    r"opschonen|opruimen|ruim .{0,80}op|breid .{0,80}uit|werk .{0,80}bij|"
    r"voer .{0,80}(?:wijzigingen door|migratie uit)|formatteer|herontwerp|documenteer"
)
_OUTPUT = pattern(
    r"(?:write|give|prepare|make|draft|create|schrijf|maak|geef) (?:\w+ ){0,4}"
    r"(?:summary|list|overview|report|analysis|explanation|example|examples|suggestion|answer|advice|"
    r"samenvatting|lijst|overzicht|rapport|analyse|uitleg|voorbeeld|voorbeelden|antwoord|advies)|"
    r"(?:build|make) a map"
)
_ONLY = pattern(
    r"(?:only|just|alleen|enkel|uitsluitend) (?:\w+ ){0,4}"
    r"(?:\w*plan|\w*voorstel|proposal|opinion|feedback|advies|uitleg|prompt|onderzoek|analysis|analyse|advies|mening)|"
    r"(?:feedback|explanation|plan|research|analysis|review|suggestions|prompt) only"
)
_CONFIRM = re.compile(
    r"(?:(?:ja|yes|ok(?:ay)?|prima|sure|graag|akkoord)[ ,]*)?"
    r"(?:(?:doe|voer|ga|pak) (?:het |dit |dat |deze |daar |er )?(?:maar |dan )?(?:uit|door|verder|mee door|op|maar)?|"
    r"go ahead|do (?:it|that)|proceed|continue|please do|carry on)?[ .!?]*$"
)
_TECH = {"frontend", "backend", "database", "performance", "go", "typescript", "python"}
_SPECIALISTS = _TECH | {
    "scout",
    "analyst",
    "reviewer",
    "researcher",
    "architect",
    "engineer",
    "tester",
    "ui_writer",
    "visual",
}
_NAMES = {"analist": "analyst", "onderzoeker": "researcher", "implementer": "engineer"}
_ROLES = re.compile(
    r"\b(?:use|ask|spawn|start|involve|consult|bring in|gebruik|schakel|vraag|raadpleeg|laat|met|with) "
    r"(?:(?:a|an|the|een|de|only|alleen|native|independent|onafhankelijke|codex|agent|subagent) ){0,5}"
    rf"(?P<roles>(?:{'|'.join(sorted(_SPECIALISTS | _NAMES.keys()))})"
    r"(?:\s*(?:,|and|en|\+)\s*(?:(?:a|an|een|de|the) )?\w+){0,4})\b"
)


def _roles(text: str) -> list[str]:
    agents = []
    for match in _ROLES.finditer(text):
        prefix = re.split(
            r"[.;!?\n]", text[max(0, match.start() - 64) : match.start()]
        )[-1]
        if _NEG.search(prefix) or _INDIRECT.search(prefix) or _EXPLAIN.search(prefix):
            continue
        for role in re.findall(r"\w+", match["roles"]):
            name = _NAMES.get(role, role)
            if name in _TECH and not matches(
                text[match.start() : match.end() + 18],
                r"specialist|agent|expert|engineer",
            ):
                continue
            if name in _SPECIALISTS and name not in agents:
                agents.append(name)
    return agents


def _paths(text: str) -> tuple[list[str], list[str]]:
    """Retain explicit restrictions separately, with case-sensitive paths."""
    allowed, denied = {}, {}
    # Include named single-segment directories in either order (map docs, docs directory).
    text = re.sub(
        r"(?i)\b(?:map|directory|folder|directorynaam) ([\w-]+)(?=\s|[.,;!?]|$)",
        r"\1/",
        text,
    )
    text = re.sub(r"(?i)\b([\w-]+) (?:map|directory|folder)\b", r"\1/", text)
    for clause in re.split(r"[;!?\n]|\.(?=\s|$)", text.replace("’", "'")):
        if not (_LIMIT.search(clause) or _EXCLUDE.search(clause)):
            continue
        cursor, target = 0, None
        for match in _PATH.finditer(clause):
            prefix = clause[cursor : match.start()].casefold()
            suffix = clause[match.end() : match.end() + 24].casefold()
            if _EXCLUDE.search(prefix) or matches(
                suffix, r"^\s*(?:niet|ongemoeid|met rust|unchanged|alone|untouched)"
            ):
                target = denied
            elif _LIMIT.search(prefix) or matches(suffix, r"^\s*only"):
                target = allowed
            cursor = match.end()
            if target is not None:
                target[match[0].rstrip(".")] = None
    return list(allowed), list(denied)


def _action(clause: str) -> str | None:
    edit = _EDIT.search(clause)
    before = clause[: edit.start()] if edit else clause
    # Authorization requires an affirmative action outside questions about that action.
    if (
        edit
        and edit[0]
        in (
            "build",
            "update",
            "fix",
            "change",
            "patch",
            "edit",
            "document",
            "release",
            "rewrite",
            "rebuild",
            "review",
            "format",
        )
        and (
            re.search(
                r"\b(?:this|that|a|an|the|our|my|a new|each|last|latest|previous|current|de|het|deze|dit|een|mijn|onze|vorige|laatste|nieuwe)\s+$",
                before,
            )
            or re.match(r"^(?:would|could|does|can|will|did) (?!you )", clause)
            or matches(
                before,
                r"propose|understand|feedback|describe|explain|suggest|recommend|kijken|bespreek|explanation|uitleg",
            )
        )
    ):
        return "feedback" if _FEEDBACK.search(before) else "question"
    if (
        edit
        and edit[0] == "refactor"
        and matches(
            before,
            r"propose|understand|feedback|describe|explain|suggest|recommend|kijken|bespreek|explanation|uitleg",
        )
    ):
        return "question"
    if _FEEDBACK.search(before):
        return "feedback"
    if _PLAN.search(before) or (
        edit
        and _PLAN.search(clause)
        and edit[0] in {"write", "maak", "schrijf", "create", "make"}
    ):
        return "plan"
    if _OUTPUT.search(clause):
        return "explain"
    for cue, name in (
        (_EXPLAIN, "explain"),
        (_RESEARCH, "research"),
        (_REVIEW, "review"),
    ):
        if cue.search(before):
            return name
    if not edit:
        return "question" if _INDIRECT.search(clause) else None
    if (
        _NEG.search(before)
        or matches(
            before,
            r"locate|find|list|search|scan|zoek|toon|tel|read|lees|count|look for|summarize|translate|vertaal",
        )
        or matches(
            before,
            r"^(?:this|that|our|their|your|my|the|a|an|dit|deze|ons|onze|jouw|mijn|de|het|een) (?:\w+ ){0,3}$",
        )
        and matches(
            clause[edit.end() :],
            r"is|was|fails?|failed|failing|broken|doesn't|crashes|werkt|mislukt|faalt|stuk",
        )
        or matches(
            before,
            r"^(?:before|when|after|until) (?:i|we)|^(?:voordat|nadat|wanneer|zodra) (?:ik|we)|^i (?:did|tried|already|used to)|^we (?:did|tried|already)|^ik heb|^we hebben",
        )
        or matches(before, r"says|said|wrote|schreef|vraagt|zei|zegt|staat er|de tekst")
        or matches(clause, r"^(?:run|execute|draai|start|voer) (?:\w+ ){0,3}build")
        or _INDIRECT.search(before.replace("wat netter", "netter"))
        or matches(clause[edit.start() :], r"niet|nooit|niets|niks")
    ):
        return "question"
    return "implement"


def parse(prompt: str, context: dict | None = None) -> dict:
    """Derive independent, conservative instructions from the complete user-authored text."""
    normalized = unicodedata.normalize("NFKC", prompt).translate(
        str.maketrans("‐‑–—", "----", "\u200b\u200c\u200d\ufeff")
    )
    visible = _BLOCK.sub(" ", normalized)
    paths, exclusions = _paths(
        _QUOTED.sub(
            lambda m: m[0][1:-1] if _PATH.fullmatch(m[0][1:-1]) else " ", visible
        )
    )
    text = _QUOTED.sub(" target ", visible)
    has_data = text != normalized
    text = _FIX.sub(lambda match: _TYPO.get(match[0].casefold(), match[0]), text)
    text = re.sub(r"[ \t]+", " ", text.replace("’", "'")).strip()
    folded = text.casefold().replace("é", "e")
    prompt_only = _PROMPT.search(folded)
    if prompt_only:
        # A prompt is an output artifact. Its embedded instructions are data too.
        folded = folded[: prompt_only.end()]
    attachment = _EXECUTE_ATTACHMENT.search(folded)
    execute_attachment = bool(
        attachment
        and not prompt_only
        and not _NEG.search(folded[: attachment.end()])
        and not _INDIRECT.search(folded[: attachment.start()])
    )
    prefs = scope.preferences(folded)
    blocked = re.findall(
        r"\b(?:do not|don't|never|geen|no|zonder|without|niet) (?:(?:use|ask|involve|spawn|start|gebruik|vraag|a|an|the|een|de|independent|onafhankelijke) ){0,5}(scout|analyst|analist|reviewer|visual|engineer|researcher|architect)\b",
        folded,
    )
    if blocked:
        for extended in re.findall(
            r"\b(?:do not|don't|never|geen|no|zonder|without|niet) [^.;!?\n]{0,135}(?:reviewer|analyst|scout|visual)(?: (?:or|of|en|and) (?:an? |een )?(?:scout|analyst|analist|reviewer|visual))+",
            folded,
        ):
            blocked.extend(
                re.findall(r"\b(?:reviewer|scout|analyst|analist|visual)\b", extended)
            )
    forbidden = sorted({_NAMES.get(k, k) for k in blocked})
    solo = (
        prefs.solo
        or matches(
            folded,
            r"(?:use no|gebruik geen|do not use|do not involve|do not spawn|don't use|never use) (?:any |other |native )?(?:sub[ -]?)?agent(?:s|en)?(?! (?:support|settings|mode|feature|process|service|knop|modus))",
        )
        or matches(folded, r"^(?:solo|alleen jij)(?:[.!?,]|$)|\bsolo[.!?]?$")
    )
    if solo:
        text = re.sub(r" +", " ", _SOLO.sub("", text)).strip()
        text = re.sub(r" ([.!?,;])", r"\1", text)
        folded = re.sub(r" +", " ", _SOLO.sub("", folded)).strip()
    agents = [] if solo else _roles(folded)
    folded = re.sub(r"\b(?:niet alleen|not (?:only|just)) ", "", folded)
    explicit_read = bool(_NO_WRITE.search(folded) or _ONLY.search(folded))
    excluded = {path.rstrip("/") for path in exclusions}
    if excluded:
        from pathlib import PurePosixPath

        conflict = any(
            ".." in path.split("/")
            or len(path) > 1024
            or path.rstrip("/") in excluded
            or any(str(parent) in excluded for parent in PurePosixPath(path).parents)
            for path in paths
        )
    else:
        conflict = any(".." in path.split("/") for path in paths)

    clauses = re.split(
        r"([\n,;!?]+|\.(?!\w)|\b(?:en|and|but|maar|then|daarna|vervolgens)\b)", folded
    )
    goals = []
    governed = False
    for i in range(0, len(clauses), 2):
        clause = clauses[i].strip()
        action = _action(_RESEARCH_MODIFIER.sub(" ", clause))
        # Keep a conjunction under its governor in requests like "explain how to fix
        # and deploy" or "do not refactor and rewrite". A new sentence resets it.
        continuation = i and clauses[i - 1] in (",", "and", "en") and governed
        if continuation and action == "implement":
            action = "question"
        governed = bool(continuation) or (
            action in {"question", "explain", "plan", "feedback"}
            and _EDIT.search(clause) is not None
        )
        if action and action not in goals:
            goals.append(action)
        if _RESEARCH_MODIFIER.search(clause) and "research" not in goals:
            goals.append("research")
    if len(goals) > 1 and "question" in goals:
        goals.remove("question")
    if prompt_only:
        goals = ["prompt"]
        text = "Write a prompt."
    confirm = bool(folded and _CONFIRM.fullmatch(folded))
    followup = confirm or matches(
        folded,
        r"nog (?:eens|een keer) (?:controleren|bekijken|nakijken)|(?:dit|het|dat) opnieuw (?:controleren|bekijken|nakijken)|(?:check|review|verify|look at) (?:this |it |that )?again|recheck|same as before",
    )
    if confirm:
        goals = ["confirm"]
    write = "implement" in goals and not (
        explicit_read or conflict or prefs.feedback_only and len(goals) == 1
    )
    if execute_attachment and not explicit_read and not conflict:
        goals.append("execute_attachment")
    feedback = (
        not write and not prompt_only and ("feedback" in goals or prefs.feedback_only)
    )
    action = (
        "implement"
        if write
        else "feedback"
        if feedback
        else next((g for g in goals if g != "implement"), "question")
    )
    read = (
        explicit_read
        or conflict
        or feedback
        or (goals and not confirm)
        or has_data
        or "?" in text
    )
    prior = context or {}
    return {
        "text": text or "Review supplied data.",
        "action": action,
        "permission": "write" if write else "read" if read else "unknown",
        "solo": solo,
        "requested_helpers": 0 if solo else max(prefs.requested, len(agents)),
        "agents": agents,
        "forbidden_roles": forbidden,
        "goals": goals,
        "paths": paths,
        "exclusions": exclusions,
        "feedback_only": feedback,
        "planning": action in ("plan", "prompt"),
        "followup": followup,
        "prior_category": prior.get("category") if followup else None,
        "has_data": has_data,
        "execute_attachment": execute_attachment and not explicit_read and not conflict,
        "conflict": conflict or (explicit_read and "implement" in goals),
        "restricted": bool(paths or exclusions),
    }
