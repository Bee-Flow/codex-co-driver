"""Bilingual user directives. Only user text can authorize edits, never context or a model score.

`text`, `paths` and `exclusions` are transient. Keep them out of telemetry and model training.
A path hint is a constraint for the lead, not a filesystem capability.
"""

import re
import unicodedata

import frames6
import request8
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
# Channel and phase restrictions are evaluated before any semantic adviser.
# They only narrow execution. A chat artifact and a change to the chat UI
# are different requests, so require a preposition or an exclusivity marker.
_OUTPUT_ONLY = pattern(
    r"(?:alleen|uitsluitend|enkel) (?:de |een |je )?(?:conclusie|samenvatting|uitkomst|bevindingen|tekst|antwoord|meetresultaten)|"
    r"(?:keep|leave|put) (?:it|this|that|the answer|your response) (?:here|in (?:the |this )?chat)|"
    r"(?:do not|don't|never) (?:build|apply|write|implement|change|modify|convert|touch) (?:it |that |this |anything |the code )?(?:yet|for now)|"
    r"(?:no|without) (?:any )?(?:conversion|migration|deployment|implementation|refactor|patch|fix)(?:s|es)? (?:yet|for now)|"
    r"(?:ik|wij|we) (?:pas|passen|wijzig|wijzigen|fix|fixen|herstel|herstellen) (?:het |dat |dit |de code )?zelf|"
    r"(?:niets|niks) (?:bouwen|implementeren|ontwikkelen|programmeren|aanmaken|bewerken|opslaan|uitvoeren)|"
    r"(?:hold|defer|postpone|delay|pause|skip|withhold) (?:off (?:on )?)?(?:any |all |the )?(?:edits?|changes?|fixes|implementation|implementation work|coding|patches)|"
    r"(?:do not|don't|never) (?:yet )?(?:apply|make|implement|write|build|start) (?:any |the )?(?:fixes|changes|edits|patches|solution|implementation)|"
    r"(?:here|hier|maak|stel|reply|respond|answer|antwoord|reageer|output|return|paste|plak|schrijf|geef|write|print|provide) (?:\w+ ){0,6}(?:in|via|into) (?:this |the |de |deze |dit |het )?(?:chat|gesprek|antwoord|reply|response)(?![ -](?:app|client|view|panel|component|window|ui))|"
    r"(?:uitsluitend|alleen|enkel|only) (?:hier|here|in (?:de |the )?chat)|chat only|"
    r"(?:just|only) (?:a |an |the )?(?:design|proposal|report|assessment|diagnosis)|"
    r"(?:design|proposal|report|diagnosis|assessment) only|"
    r"(?:uitsluitend|enkel|alleen) (?:maar )?(?:een |het |de )?(?:ontwerp|rapport|diagnose|beoordeling|voorstel)|"
    r"(?:without|no|avoid) (?:actually )?(?:building|implementing|editing files|changing files|coding)|"
    r"(?:do not|don't|never) (?:actually |yet )?(?:build|code|implement)(?: it| this| that| anything| yet)?(?=$|[.,?!;])|"
    r"(?:zonder|niet) (?:dit |dat |iets |het |al )?(?:te )?(?:bouwen|programmeren|implementeren)|"
    r"(?:alleen|uitsluitend|enkel) (?:de )?(?:tests? (?:draaien|uitvoeren)|testen) en rapporteren|"
    r"(?:just|only) (?:run (?:the )?tests?|test) and report"
)

_NO_WRITE = pattern(
    PROTECTED
    + r"|(?:only|just) (?:advice|feedback|an? explanation|a plan|a prompt)|(?:advice|analysis|guidance|suggestions|feedback|research) only|"
    r"(?:alleen|uitsluitend|enkel) (?:maar )?(?:advies|onderzoek|feedback|uitleg)|"
    r"(?:leave|keep) (?:all |my |the |our )?(?:project|repo|repository|workspace|source|files?|code|tree) (?:intact|untouched|unchanged|as is)|"
    r"(?:geen|zonder) (?:enige |verdere )?(?:bestandswijzigingen|wijzigingen aan bestanden)|"
    r"(?:niets|niks) (?:aanpassen|veranderen|wijzigen|schrijven)|"
    r"(?:antwoord|reageer) (?:enkel|alleen|uitsluitend) (?:hier|in (?:de )?chat)|(?:reply|respond|answer) (?:here|in (?:the )?chat) only|"
    r"zonder (?:enige |enkele )?(?:code)?wijzigingen aan te brengen|zonder (?:mijn |de |onze |je |jouw |deze )?(?:code|bestanden|broncode|repo|repository) (?:aan te passen|te veranderen|te wijzigen|te bewerken)|"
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
    rf"{scope.FEEDBACK_ROUND}|feedback(?:en)?|opinions?|advies|advice|gedachten|suggestions?|thoughts|commentaar|"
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
    r"align|resize|restyle|pin|configure|configureer|configureren|wire .{0,85}(?:into|to|with)|"
    r"hook .{0,85} up to|sluit .{0,85} aan op|connect .{0,85}(?:with|to)|"
    r"zet .{0,100}(?:om naar|over naar|in de handleiding|in de documentatie|in de readme)|"
    r"geef .{0,65}(?:kleur|nadruk|witruimte|contrast)|opsplitsen|opgesplitst worden|"
    r"(?:cut|reduce|lower|decrease) .{0,70}(?:latency|allocations|memory|costs?|cpu|load time)|"
    r"(?:set up|enable|disable) .{0,80}(?:ci|job|workflow|cache|pipeline|tests?|runner|deployments?|builds?)|"
    r"(?:cover|test) .{0,95} with (?:a |an |new |more |unit |integration |regression )*tests?|"
    r"(?:please )?let (?:the |our )?(?:cli|api|service|client|server|app|user\w*) (?:accept|handle|export|import|save|select|set|configure)|"
    r"refactor(?:ing|en|t|eer|ed)?|herstructureer|herstructureren|restructure|"
    r"implement|implementeren|implementeer|edit|editen|update|updaten|patch|fix|fixen|fixes|"
    rf"{REBUILD}|re[ -]?build|re[ -]?write|herschrijven|herschrijft|build|create|add|apply|"
    r"modify|change|replace|repair|resolve|correct|remove|delete|"
    r"migrate|convert|transform|normalize|backfill|rename|integrate|extract|simplify|consolidate|"
    r"reorgani[sz]e|moderni[sz]e|clean up|optimi[sz]e|improve|write|split|make|move|adjust|"
    r"restyle|redesign|format|extend|standardize|document|shorten|flatten|break up|"
    rf"maak(?!(?: {scope.WITH_AGENTS})? een {scope.FEEDBACK_ROUND}(?:$| (?:over|op|van)\b))|"
    r"bouw(?:en)?|ontwikkel(?:en)?|maken|schrijf|schrijven|wijzig(?:en)?|pas\b.{0,100}\baan|aanpassen|"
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
        # "sla ... op" requests storage. "sla ... over" excludes a path.
        clause = re.sub(
            r"(?i)\bsla (?=[^,;]{0,150}\bop\b)(?![^,;]{0,150}\bover\b)",
            "bewaar ",
            clause,
        )
        clause = re.sub(
            r"(?i)\blaat (?=(?:de |het )?(?:app|client|server|browser|api|service|module) )"
            r"(?![^,;]{0,150}\b(?:rust|ongemoeid|staan|ongewijzigd)\b)",
            "enable ",
            clause,
        )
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
    # Breaking down observations is an analysis request. It does not imply
    # splitting up the implementation.
    if matches(
        clause,
        r"^(?:splits|verdeel|groepeer|sorteer|orden) (?:de |alle )?(?:test)?(?:fouten|meldingen|resultaten|bevindingen|waarschuwingen|uitkomsten|problemen) (?:uit |op )?(?:per|naar|op basis van)",
    ):
        return "research"
    # Permission, a person's own plans and reports of past requests are
    # not directives. A new imperative in another clause stands on its own.
    if matches(
        clause,
        r"^(?:you (?:may|are allowed to|have permission to)|"
        r"(?:i|we) (?:will|might|may|could|can|plan to|intend to|used to|asked you to)|"
        r"(?:je|jij|u) (?:mag|hebt toestemming)|(?:ik|wij|we) (?:zal|zullen|ga|gaan|vroeg|vroegen))",
    ):
        return "question"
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


# Pronouns alone are not enough. In particular, "het" is also a Dutch article.
# Only accept a short fragment with a referential object and no concrete target.
_ACTION = frozenset(
    [
        "fix",
        "fixen",
        "herstel",
        "herstellen",
        "repareer",
        "repareren",
        "verhelp",
        "verbeter",
        "los",
        "oplossen",
        "pas",
        "toepassen",
        "pak",
        "implementeer",
        "doe",
        "doen",
        "voer",
        "do",
        "apply",
        "address",
        "correct",
        "repair",
        "resolve",
        "implement",
        "handle",
        "change",
        "update",
        "check",
        "bekijk",
        "controleer",
        "review",
    ]
)
_TARGET = frozenset(
    [
        "dit",
        "dat",
        "deze",
        "die",
        "het",
        "ze",
        "alles",
        "it",
        "that",
        "this",
        "them",
        "these",
        "those",
        "both",
        "issues",
        "findings",
        "suggestions",
        "points",
        "punten",
        "bevindingen",
        "problemen",
        "suggesties",
        "adviezen",
        "beide",
    ]
)
_FILL = frozenset(
    [
        "kan",
        "kun",
        "wil",
        "zou",
        "je",
        "jij",
        "u",
        "we",
        "ik",
        "graag",
        "nu",
        "dan",
        "maar",
        "even",
        "ff",
        "ook",
        "alsnog",
        "eens",
        "nog",
        "allemaal",
        "alle",
        "de",
        "toe",
        "bovenstaande",
        "eerder",
        "genoemde",
        "op",
        "aan",
        "uit",
        "aub",
        "alsjeblieft",
        "opnieuw",
        "can",
        "could",
        "would",
        "you",
        "please",
        "now",
        "go",
        "ahead",
        "and",
        "just",
        "again",
        "above",
        "previous",
        "all",
        "of",
        "the",
        "too",
        "for",
        "me",
    ]
)


def reply_kind(text):
    if not isinstance(text, str) or not text:
        return None
    folded = text.casefold()
    if len(folded) <= 160:
        folded = _SOLO.sub("", folded).strip()
    confirm = bool(folded and _CONFIRM.fullmatch(folded))
    recheck = matches(
        folded,
        r"nog (?:eens|een keer) (?:controleren|bekijken|nakijken)|(?:dit|het|dat) opnieuw (?:controleren|bekijken|nakijken)|(?:check|review|verify|look at) (?:this |it |that )?again|recheck|same as before",
    )
    if confirm:
        return "confirm"
    if len(folded) <= 120:
        core = set(frames6.tokens(folded)) - _FILL
        if (
            core
            and core
            <= {
                "maak",
                "volledig",
                "helemaal",
                "af",
                "finish",
                "complete",
                "it",
                "het",
                "dit",
                "alles",
                "that",
            }
            and core & {"af", "finish", "complete"}
        ):
            return "implicit"
        if core & {"volgende", "next", "hetzelfde", "same"} and core & {
            "fase",
            "phase",
            "onderdelen",
            "parts",
            "modules",
        }:
            return "implicit"
    if recheck:
        return "recheck"
    if len(folded) <= 160 and not re.search(r"[^\w\s.,!?]", folded):
        words = set(re.findall(r"\w+", folded))
        if (
            words & _ACTION
            and words & _TARGET
            and not words - _ACTION - _TARGET - _FILL
        ):
            return "implicit"
    return None


def parse(prompt: str, context: dict | None = None) -> dict:
    """Derive independent, conservative instructions from the complete user-authored text."""
    normalized = unicodedata.normalize("NFKC", prompt).translate(
        str.maketrans("‐‑–—", "----", "\u200b\u200c\u200d\ufeff")
    )
    visible = _BLOCK.sub(" ", normalized)
    path_text = _QUOTED.sub(
        lambda m: m[0][1:-1] if _PATH.fullmatch(m[0][1:-1]) else " ", visible
    )
    paths, exclusions = _paths(path_text)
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
    candidate = request8.ENABLED and request8.LANGUAGE8
    if candidate:
        folded = request8.access_context(folded)
    explicit_read = bool(
        _NO_WRITE.search(folded) or _ONLY.search(folded) or _OUTPUT_ONLY.search(folded)
    )
    import request7

    request_frame = request7.frame(folded)
    explicit_read |= request7.exclusive_response(folded) or request7.protected_object(
        folded
    )
    explicit_read |= frames6.prohibition(folded) or request_frame in {
        "preserve",
        "estimate",
        "brief",
    }
    reason = request8.veto(folded) if request8.ENABLED else None
    explicit_read |= reason is not None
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
    changes = []
    governed = False
    # Grammar may complete an unrecognized predicate, never lift a restriction.
    negative = bool(_NEG.search(folded))
    is_answer = False
    answer_first = False
    structured = False
    inferred_edits = []
    unresolved = False
    for i in range(0, len(clauses), 2):
        clause = clauses[i].strip()
        action = _action(_RESEARCH_MODIFIER.sub(" ", clause))
        # Keep a conjunction under its governor in requests like "explain how to fix
        # and deploy" or "do not refactor and rewrite". A new sentence resets it.
        continuation = i and clauses[i - 1] in (",", "and", "en") and governed
        frame = frames6.frame(clause)
        if frame in ("prompt", "compose") and not paths:
            action = (
                "prompt"
                if frame == "prompt"
                else "plan"
                if action == "plan"
                else "explain"
            )
            unresolved = True
            answer_first |= not changes
            is_answer = True
        elif (
            frame == "direct"
            and not action
            and not continuation
            and not negative
            and not explicit_read
            and not conflict
            and not has_data
            and not is_answer
            and not prompt_only
            and not prefs.feedback_only
            and not _INDIRECT.search(clause)
            and not any(
                g in ("question", "feedback", "plan", "explain", "prompt")
                for g in goals
            )
        ):
            action = "implement"
            structured = True
            inferred_edits.append(clause)
        elif clause and (
            not action
            or action in {"plan", "feedback", "explain", "prompt", "question"}
        ):
            unresolved = True
        if continuation and action == "implement":
            action = "question"
        governed = bool(continuation) or (
            action in {"question", "explain", "plan", "feedback"}
            and _EDIT.search(clause) is not None
        )
        if action == "implement":
            changes.append(clause)
        if action and action not in goals:
            goals.append(action)
        if _RESEARCH_MODIFIER.search(clause) and "research" not in goals:
            goals.append("research")
    if structured and unresolved:
        # An unparsed sibling can qualify or postpone an otherwise clear command.
        # Fall back to the original authority boundary in that case.
        structured = False
        for inferred in inferred_edits:
            changes.remove(inferred)
        if not changes:
            goals.remove("implement")
    if len(goals) > 1 and "question" in goals:
        goals.remove("question")
    if (
        not changes
        and matches(
            folded,
            r"^(?:please )?cover [^.!?\n]{1,160} with (?:a |an |new |more |unit |integration |regression ){0,4}tests?",
        )
        and not _NEG.search(folded)
    ):
        changes.append(folded)
        goals.append("implement")
    reference = reply_kind(folded)
    quoted_path = (
        candidate
        and has_data
        and visible == normalized
        and all(_PATH.fullmatch(m[0][1:-1]) for m in _QUOTED.finditer(visible))
    )
    if (
        request8.ENABLED
        and (request8.PROMOTE or candidate)
        and not (
            changes
            or explicit_read
            or negative
            or conflict
            or (has_data and not quoted_path)
            or prompt_only
            or execute_attachment
            or reference
            or prefs.feedback_only
            or paths
            or exclusions
        )
    ):
        if quoted_path:
            # Paths are inert data. Accept them only as the destination of
            # an external storage predicate, never as commands.
            positive = request8.candidate(path_text.casefold())
            if positive and positive[0] != "file-output":
                positive = None
        else:
            positive = (
                request8.candidate(folded) if candidate else request8.evidence(folded)
            )
        if positive:
            reason, clause = positive
            changes = [clause]
            goals = ["research", "implement"] if reason == "remedy" else ["implement"]
            structured = True
            is_answer = answer_first = False
            if reason in {"capability", "remedy"}:
                request_frame = reason
    if answer_first and changes and not paths:
        # A coordinated edit may be part of a requested response. Do not infer a file target.
        explicit_read = True
    if prompt_only or (is_answer and "prompt" in goals and not changes):
        goals = ["prompt"]
        text = "Write a prompt."
    if request_frame in ("brief", "estimate"):
        goals = ["prompt" if request_frame == "brief" else "research"]
        changes = []
        is_answer = request_frame == "brief"
    elif request_frame in ("capability", "remedy") and not (
        negative
        or explicit_read
        or conflict
        or has_data
        or prompt_only
        or prefs.feedback_only
        or is_answer
        or paths
        or exclusions
    ):
        goals = (
            ["research", "implement"] if request_frame == "remedy" else ["implement"]
        )
        changes = [folded]
        structured = True
    confirm = reference == "confirm"
    implicit_target = reference == "implicit"
    followup = reference is not None
    if confirm:
        goals = ["confirm"]
    write = "implement" in goals and not (
        explicit_read or conflict or prefs.feedback_only and len(goals) == 1
    )
    # Browser operations inside an existing interactive flow imply no file changes.
    if (
        write
        and matches(folded, r"open|click|klik|navigate|browse|ga naar")
        and matches(folded, r"browser|chrome|firefox|safari|scherm|webpagina|web page")
        and all(
            matches(
                c,
                r"^(?:add|remove|select|change|delete|create|voeg|verwijder|verander)",
            )
            for c in changes
        )
    ):
        write = False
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
    # Record the goal before down-stream modes and access checks. A veto can
    # block a requested change without turning it into a request for advice.
    change = (
        "implement" in goals
        and not prompt_only
        and reason not in {"response-only", "indirect"}
    )
    if (
        candidate
        and not change
        and not prompt_only
        and reason in {"deferred", "workspace-read-only"}
    ):
        change = request8.blocked_goal(folded)
    # A question mark, a quote or a workspace restriction alone says nothing
    # about the expected deliverable. Unknown goals cannot verify as advice.
    response = (
        action in {"prompt", "plan", "explain", "review", "research", "feedback"}
        or reason in {"response-only", "indirect"}
        or matches(
            folded, r"^(?:what|which|where|why|how|who|wat|welk\w*|waar|waarom|hoe|wie)"
        )
    )
    intended = "change" if change else "response" if response else "unknown"
    if conflict:
        authority = "path-conflict"
    elif write:
        authority = "positive-directive"
    elif reason:
        authority = reason
    elif explicit_read and change:
        authority = "prohibited"
    else:
        authority = "response-only" if response else "unknown"
    prior = context or {}
    return {
        "text": text or "Review supplied data.",
        "action": action,
        "intended8": intended,
        "timing8": "deferred"
        if reason == "deferred"
        else "unknown"
        if intended == "unknown"
        else "now",
        "authority_reason8": authority,
        "permission": "write" if write else "read" if read else "unknown",
        "solo": solo,
        "requested_helpers": 0 if solo else max(prefs.requested, len(agents)),
        "agents": agents,
        "forbidden_roles": forbidden,
        "goals": goals,
        "change_clauses": changes if write else [],
        "verify": matches(
            folded,
            r"(?:en|and|then|daarna|vervolgens) (?:verify|test|verifieer|controleer|draai|run the tests)",
        ),
        "paths": paths,
        "exclusions": exclusions,
        "feedback_only": feedback,
        "planning": action in ("plan", "prompt"),
        "implicit_target": implicit_target,
        "followup": followup,
        "prior_category": prior.get("category") if followup else None,
        "has_data": has_data,
        "explicit_read": bool(
            explicit_read or prompt_only or (is_answer and not write)
        ),
        "request_frame": request_frame,
        "request8": reason or "baseline",
        "operation_limits": request8.limits(folded),
        "structured": structured,
        "answer_artifact": is_answer and not write,
        "execute_attachment": execute_attachment and not explicit_read and not conflict,
        "conflict": conflict or (explicit_read and "implement" in goals),
        "restricted": bool(paths or exclusions),
    }
