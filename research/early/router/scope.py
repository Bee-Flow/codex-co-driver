"""Explicit project scope and delegation preferences in Dutch and English."""

import re
from itertools import pairwise
from typing import NamedTuple

_QUOTED = re.compile(
    r"```.*?(?:```|$)|`[^`\n]*`|“[^”\n]*”|‘[^’\n]*’|\"[^\"\n]*\"|(?<!\w)'[^'\n]*'(?!\w)",
    re.DOTALL,
)


def instructions(text: str) -> str:
    """Keep quoted targets as objects without treating examples as instructions."""
    return _QUOTED.sub(" target ", text)


def _clauses(text: str):
    text = instructions(text).casefold().translate(str.maketrans("’‐‑–—é", "'----e"))
    for part in re.split(
        r"[,;!?\n]|\.(?!\w)|(?<!ook )\b(?:maar|but)\b|\b(?:en|and) (?=(?:vraag|ask|laat|have|consult|gebruik|use|spawn|schakel|"
        r"get|involve|zet|bring|deel|delegate|start|werk|work|voer|doe|perform|refactor\w*|herstructur\w*)\b)",
        text,
    ):
        if clause := " ".join(part.split()):
            yield clause


# Match the object of the request, not the location of some smaller object.
_PROJECT = r"(?:repo(?:sitory)?|monorepo|project|code[ -]?base|codebasis|broncode|source tree|workspace)"
_ARTICLE = r"(?:(?:de|het|deze|dit|ons|onze|mijn|the|this|our|my) )?"
_WHOLE = (
    r"(?:heel|hele|geheel|gehele|volledige?|compleet|complete|ganse?|entire|whole|full)"
)
_TARGET = rf"{_ARTICLE}(?:{_PROJECT}|{_WHOLE} (?:{_PROJECT}|app|application|applicatie|platform|code))"
_REFACTOR = r"(?:refactor(?:ing|en|eer|eert|t)?|herstructureer[t]?|herstructureren|herstructurering|restructure)"
_DO = r"(?:doen|doet|doe|uitvoeren|uitvoert|uitvoer|uit)"
_ACTION = (
    rf"(?:{_REFACTOR}|"
    r"clean[ -]?up|opschonen|opruimen|moderni[sz]e|moderniseer|moderniseren|"
    r"rewrite|herschrijf|herschrijven|vereenvoudig|simplify|migrate|migreer|migreren|"
    r"improve|verbeter|verbeteren|revamp|overhaul|reorgani[sz]e|reorganiseer|reorganiseren|"
    r"convert|converteer|standardize|standaardi[sz]eer|op de schop nemen|onder handen nemen|"
    r"(?:code[ -]?)?review(?:en)?|audit(?:en)?|beoordeel|beoordelen|doorlichten|nalopen|nakijken|controleren|"
    r"onder de loep nemen|analyseren|analy[sz]e|onderzoeken|onderzoek|analyse|sneller maken)"
)
_END = (
    r"(?=$| (?:en|and|terwijl|while|zonder|without|met|with|voor|for|op|om|to|naar|so|zodat|over|into|pass|"
    rf"please|graag|aub|{_DO}|grondig|thoroughly|volledig|completely|geven|around|by|into|from|end.to.end|van begin tot eind)\b)"
)
_DIRECT = re.compile(
    rf"\b(?:{_ACTION}(?: {_DO})?(?: (?:daarna|vervolgens|dan|then))?(?: (?:van|of|op|on|voor))? {_TARGET}|"
    rf"(?P<reverse>{_TARGET} (?:(?:eens|even|goed|grondige?|grote|kleine|helemaal|flink|volledig|kunnen|willen|te|een|an?|end.to.end) ){{0,4}}{_ACTION})|"
    rf"(?:de code|alle code|the code|all code) (?:in|van|of|from) {_TARGET} (?:eens |even )?{_ACTION}|"
    rf"(?:alles|everything) (?:in|van|of|from) {_TARGET} (?:eens |even )?{_ACTION}|"
    rf"{_ACTION} (?:(?:de |the |all |alle )?code|alles|everything) (?:in|van|of|from) {_TARGET}|"
    rf"(?:maak|make) {_TARGET} (?:sneller|faster|effici[eë]nter|more efficient|beter|better)|"
    rf"(?:ruim|schoon|licht|loop|neem) {_TARGET} (?:(?:even|eens|grondig|van voor tot achter) ){{0,3}}(?:op|door|na|onder de loep|op de schop|onder handen)){_END}"
)
# An explicitly distributed change can have a named object, e.g. replacing
# a deprecated API across every package. Builds, tests and lookups do not count.
_DISTRIBUTED = re.compile(
    rf"\b(?:{_PROJECT}[ -]?(?:wide|breed|brede)|"
    rf"(?:across|throughout) {_TARGET}|(?:in|door|over) {_ARTICLE}{_WHOLE} {_PROJECT}|"
    r"(?:all|alle) (?:the |de )?(?:(?:go|rust|python|typescript|javascript|ts|js)[ -])?"
    r"(?:packages|pakketten|modules|services|files|bestanden|onderdelen)|"
    r"(?:every|elk|elke) (?:package|pakket|module|service|file|bestand))\b"
)
_CHANGE = re.compile(
    rf"\b(?:{_ACTION}|replace|vervang|remove|verwijder|rename|hernoem|"
    r"fix|update|wijzig|verander|introduce|implementeer|implement|bring|port|maak|standardize|voeg|add|optimaliseer|optimi[sz]e)\b"
)
_INDIRECT = re.compile(
    r"\b(?:how|what|where|why|which|should|could we|can we|explain|describe|"
    r"hoe|wat|waar|waarom|welke?|moeten we|kunnen we|leg uit|uitleg\w*|beschrijf|"
    r"plan|tips|advies|advice|whether|voorbeeld|example|npm|pnpm|yarn|cargo|git|"
    r"list|find|show|toon|zoek|do (?:we|i) need|zou het|moet ik|kan ik|can i|is het|is it)\b"
)
_NEGATIVE = re.compile(
    r"\b(?:no|not|never|don't|avoid|skip|geen|niet|nooit|vermijd|zonder|without)\b"
    r"(?! (?:delegati\w*|(?:sub[ -]?|multi[ -]?)?agent\w*)\b)"
)


def project_wide(text: str) -> bool:
    """Recognize requests to change or review the project as a whole."""
    for clause in _clauses(text):
        match = _DIRECT.search(clause)
        if match:
            # Dutch verb-final order, e.g. "de parser in de repo refactoren".
            if match["reverse"] and re.search(
                r"\b(?:in|van|of|uit|from) $", clause[: match.start()]
            ):
                continue
            end = match.end()
        else:
            breadth = _DISTRIBUTED.search(clause)
            if not breadth or not (match := _CHANGE.search(clause)):
                continue
            end = max(match.end(), breadth.end())
        if _INDIRECT.search(clause, 0, match.start()) or _NEGATIVE.search(
            clause, 0, end
        ):
            continue
        return True
    return False


_EXTENT = re.compile(
    rf"\b(?:{_WHOLE} {_PROJECT}|{_PROJECT}[ -]?(?:wide|breed|brede)|"
    rf"(?:throughout|across) {_ARTICLE}{_PROJECT}|"
    rf"overal (?:in|uit) {_TARGET}|"
    rf"alle (?:bijgehouden |gevolgde )?(?:\w+[ -])?bestanden (?:van|in) {_TARGET}|"
    r"(?:each|every|elk|elke) (?:component|onderdeel|deployable|app|library|bibliotheek)|"
    r"(?:all|alle) (?:the |de )?(?:packages|pakketten|modules|services)|"
    r"(?:every|each|elk|alle) (?:tracked |gevolgd )?(?:files?|bestand\w*))\b"
)
_COVER = re.compile(
    r"\b(?:run|execute|draai|voer|format|formatteer|count|tel|zoek|doorzoek|search|"
    r"inspect|controleer|check|scan|analyseer|analy[sz]e|onderzoek|map|breng|identify|assess|list|inventory|enumerate|inventariseer|"
    r"haal .{1,100} uit|hoeveel|how many|total number of)\b"
)
_WHOLE_OBJECT = re.compile(
    rf"\b(?:all code|alle code|everything|alles|(?:all|alle|every|elk|elke) (?:\w+[ -])?(?:packages?|pakketten|modules?|onderdelen|services?|files?|bestanden)) (?:in|of|van|across) {_TARGET}\b"
)


def covers_project(text: str) -> bool:
    """Whole-project operations can also be one cheap test, command or search."""
    clauses = list(_clauses(text))
    # A clarification can follow the action or precede a reference like "refactor them".
    for left, right in pairwise(clauses):
        if _NEGATIVE.search(left) or _NEGATIVE.search(right):
            continue
        if re.search(rf"\b{_REFACTOR}$", left) and _WHOLE_OBJECT.search(right):
            return True
        if _WHOLE_OBJECT.search(left) and re.search(
            rf"^{_REFACTOR} (?:ze|die|them|each|allemaal)\b", right
        ):
            return True
    for clause in clauses:
        extent = _EXTENT.search(clause)
        action = _COVER.search(clause)
        if not (extent and action):
            continue
        if _NEGATIVE.search(clause, 0, extent.end()) or _INDIRECT.search(
            clause, 0, action.start()
        ):
            continue
        if not re.search(
            r"\b(?:only|alleen|just) (?:this|the|one|de|deze|het|een) \w+",
            clause[: extent.start()],
        ):
            return True
    return False


_OPEN_REFACTOR = re.compile(
    rf"\b{_REFACTOR}(?: {_DO})?(?: (?:dit|het|it|this|that|hier|here|the code|de code|mijn code|my code|"
    rf"something(?: useful| worthwhile)?|iets(?: nuttigs)?|op|in {_TARGET}))?"
    rf"(?: {_DO})?(?=$| (?:en|and|graag|please|aub|nu|eens|even|grondig|zonder|without|maar|"
    r"met|with|in the current checkout|waar nodig|as needed|where needed|alsjeblieft|uiteraard|voor me|for me|zodat|while|keeping|"
    r"before|after|today|tomorrow|now|first|vandaag|morgen|eerst|hierna|in je eentje|by yourself|yourself|zelf|on your own|solo|"
    r"waar mogelijk|op eigen inzicht|naar eigen inzicht|zelfstandig|autonoom|autonomously)\b)"
)
_NAMED_BEFORE = re.compile(
    r"\b(?:de|het|deze|dit|mijn|onze|the|this|our) "
    r"(?!(?:een|kleine?|grote?|goede?|grondige?|flinke?|volledige?|nieuw[e]?|nette?|mooie?|"
    r"small|big|full|quick|proper|clean|thorough|code|refactor\w*)$)\S+(?: (?:eens|even|te|laten|kunnen|willen)){0,3}$"
)


def unspecified_refactor(text: str) -> bool:
    """A missing object calls for discovery. A named object before a Dutch verb is a target."""
    for clause in _clauses(text):
        match = _OPEN_REFACTOR.search(clause)
        if not match:
            continue
        prefix = clause[: match.start()].strip()
        if re.search(
            r"\b(?:on|over|op|van) (?:the|my|this|de|het|mijn|deze) .{1,100}\b(?:and|en|then|dan|daarna)$",
            prefix,
        ):
            continue
        if (
            _INDIRECT.search(prefix)
            or _NEGATIVE.search(prefix)
            or _NAMED_BEFORE.search(prefix)
        ):
            continue
        if re.search(
            r"(?:[./\\]\w+|\btarget|\b\w+(?:parser|functie|module|pakket|klasse))$",
            prefix,
        ):
            continue
        return True
    return False


# A request to use a helper is usually about writing a function.
_AGENTS = r"(?:(?:sub[ -]?|multi[ -]?)?agent(?:s|en)?|assist[ae]nt(?:s|en)?)"
_END_DIRECTIVE = (
    r"(?=$| (?:please|graag|aub|gebruiken|inzetten|inschakelen|starten|toegestaan|allowed|"
    r"voor|for|and|en|only|this time|deze keer|to|naar)\b)"
)
# Require a directive or a clear modifier. Product descriptions can also
# mention a single agent, a service that can work alone or no active agents.
_DIRECTIVE = re.compile(
    r"(?:^|\b(?:and|en|please|graag|gebruik|start|zet|wil je|can you|kun je) )"
    rf"(?:(?:geen|no|avoid) (?:extra |andere |other |parallelle )?{_AGENTS}(?: in)?|"
    r"no (?:agent )?delegation|geen delegatie|work (?:alone|solo|by yourself)|"
    r"werk (?:alleen|solo|in je eentje)|doe (?:dit|het|alles) (?:zelf|alleen|in je eentje)|"
    r"(?:do|handle|work on|complete) (?:this|it|everything) (?:yourself|alone|solo|on your own)|"
    r"(?:(?:use|gebruik|met|with) (?:only |just |alleen )?)?(?:a single|single|one|1|een)[ -]agent)"
    + _END_DIRECTIVE
)
_PROHIBITION = re.compile(
    r"^(?:please )?(?:work (?:alone|solo) on|werk solo aan)\b|"
    rf"^(?:(?:please|graag|liever) )?(?:geen|no|avoid) (?:(?:other|extra|andere|additional) )?{_AGENTS}\b|"
    rf"\b(?:(?:vraag|laat|betrek|raadpleeg) geen (?:andere |extra )?{_AGENTS}|"
    rf"zonder dat je (?:\w+ ){{0,6}}{_AGENTS} (?:gebruikt|inschakelt|inzet|vraagt|start)|"
    rf"(?:ik wil|zorg) (?:liever )?niet dat je (?:\w+ ){{0,4}}{_AGENTS}|"
    rf"(?:don't|do not|never) (?:ask|consult) (?:any |other |additional ){{0,2}}{_AGENTS}|"
    rf"(?:vraag|laat) (?:de |andere )?{_AGENTS} niet|(?:werk|doe (?:het|dit)) (?:geheel )?in je eentje)\b|"
    r"\b(?:(?:gebruik|werk met) (?:alleen|enkel|uitsluitend) (?:de )?(?:hoofdagent|hoofd-agent|lead)|"
    rf"(?:geen hulp van|no help from) (?:andere |other |extra )?{_AGENTS}|"
    rf"skip (?:all |any )?{_AGENTS}|(?:do not|don't|never|avoid|refrain from|not to) (?:delegate|delegating)|"
    r"(?:do not|don't|never|avoid|not to) (?:use|spawn|start|call|involve|using|spawning|launch|delegate to) "
    rf"(?:(?:any|other|additional|extra|new|multiple|more|parallel|further|native|codex) ){{0,4}}{_AGENTS}|"
    r"(?:gebruik|schakel|zet|start|graag|liever|deze keer|hierbij|ditmaal|voor deze taak|absoluut) "
    rf"(?:(?:hier|nu|ditmaal|hiervoor|bij deze taak|deze keer|liever) ){{0,3}}geen (?:(?:extra|andere|nieuwe|verdere|parallelle|native|codex) ){{0,3}}{_AGENTS}|"
    rf"(?:schakel|zet) (?:de )?{_AGENTS} uit|"
    rf"{_AGENTS} (?:niet (?:gebruiken|inzetten|starten|inschakelen)|zijn (?:verboden|niet toegestaan))|"
    r"(?:delegeer|besteed) (?:(?:dit|het|deze taak) )?(?:niet|niets|niks)|(?:niet|niets|niks|zonder te) delegeren|"
    rf"geen (?:(?:andere|extra|nieuwe) )?{_AGENTS} (?:bij|erbij|inschakelen|vragen|starten|raadplegen)|"
    r"(?:vraag|raadpleeg|betrek|laat) niemand (?:anders|meekijken)|(?:ask|involve|consult) (?:nobody|no one) else)\b"
)
_WITHOUT = re.compile(
    r"\b(?:(?:on your own|all by yourself)"
    + _END_DIRECTIVE
    + r"|(?:helemaal |geheel )?in (?:je|jouw|uw) eentje|zonder (?:enige |verdere )?hulp(?: van anderen)?|without (?:any )?(?:help|assistance)(?: from others)?|"
    r"without delegating|(?:without (?:(?:using|spawning|launching|asking|consulting|involving|calling|starting|help from) )?|zonder (?:gebruik van |hulp van )?|niet met )"
    rf"(?:(?:any|other|additional|new|extra|andere|nieuwe|native|codex) ){{0,4}}{_AGENTS})\b"
)
_PRODUCT = re.compile(
    r"\b(?:works|(?:can|should|must|to|mode) work|werken|werkt|running|runs?|projects|projecten|"
    r"users|gebruikers|mode|modus|operate|operating|function|functioneren|support|ondersteuning) $"
)
_PERSONAL = re.compile(
    r"^(?:(?:graag|doe|wil je|kun je|kan je|please|can you|could you|ik wil dat je|i want you to|you should) ){0,2}"
    r"(?:(?:dit|het|alles|deze taak) (?:helemaal |volledig )?(?:alleen|zelf|solo) (?:doet|doen|uitvoert|afhandelt)\b|"
    r"werk (?:hier |daar |dit |eraan |hieraan |aan deze taak )?(?:helemaal|volledig|geheel) alleen\b|"
    r"(?:work|handle|do|complete|review|refactor) (?:it |this |this task |this one )?(?:alone|solo|by yourself)\b|"
    r"(?:doe|regel|voer|handel|pak) (?:dit|het|deze taak) (?:(?:helemaal|volledig) )?(?:zelf|alleen|solo)\b)"
)
_SOLO_SUFFIX = re.compile(
    rf"\b(?:{_REFACTOR}|review|do|handle|tackle|complete|finish|implement|maak|voer|pak|doe)\b.{{0,100}} (?:solo|in je eentje|by yourself)$"
)


def _alone(clause):
    if any(
        regex.search(clause)
        for regex in (_DIRECTIVE, _PROHIBITION, _PERSONAL, _SOLO_SUFFIX)
    ):
        return True
    return any(
        not _PRODUCT.search(clause, 0, m.start()) for m in _WITHOUT.finditer(clause)
    )


def opt_out(text: str) -> bool:
    """Honor explicit requests to work alone, not mentions of agent features."""
    return any(_alone(c) for c in _clauses(text))


_PREFIX = (
    r"^(?:(?:can you|could you|would you|please|then|also|and|first|just|only|wil je|kun jij|kun je|kan je|"
    r"kan jij|zou je|wil dat je|ik wil dat je|graag|eerst|daarna|vervolgens|en|ook|hierbij|voor deze taak|for this task) ){0,4}"
)
_MODIFIERS = (
    r"(?:(?:one|two|three|four|an?|een|twee|drie|vier|[1-4]|several|multiple|meert?dere|parallel\w*|"
    r"independent|onafhankelijke|extra|additional|more|native|codex|read.only|verschillende|specialized|scout|research|onderzoekende|onderzoeks|"
    r"andere|other|nog|ook|dan|nu|eerst|daarna|vervolgens|de|the|another|ander|independently|second|tweede|helper) ){0,5}"
)
_REQUEST = re.compile(
    _PREFIX
    + r"(?:use|spawn|start|run|delegate to|involve|launch|employ|work with|gebruik|schakel|zet|laat|"
    r"werk met|verdeel .{0,140}over|pair (?:up )?with|vraag|ask|consult|raadpleeg|have|bring in|(?:start|begin) by (?:asking|consulting|using)|"
    r"get(?= .{1,65}\b(?:to|feedback|opinion|review)\b)|(?:get|ask for|seek|request) (?:feedback|input|opinions?|advice) from|"
    r"vraag (?:om )?(?:feedback|advies|input) (?:aan|van)) "
    + _MODIFIERS
    + rf"{_AGENTS}\b"
    r"(?![./_-]\w| (?:functions?|methods?|classes?|variables?|utilities|scripts?|functies?|tests?|uit|support|settings|config\w*|button|mode|feature|modus|ondersteuning|knop|process|service)\b)"
)
FEEDBACK_ROUND = r"(?:feedback|(?:code[ -]?)?review)[ -]?ronde[ns]?"
WITH_AGENTS = rf"met {_MODIFIERS}{_AGENTS}"
_TEAM_REVIEW = re.compile(
    rf"^(?:(?:kan|kun|wil|zou) (?:je|jij)|doe|voer|maak) {WITH_AGENTS} "
    rf"(?:een )?(?:{FEEDBACK_ROUND}|feedback|(?:code[ -]?)?review)\b"
)
_FEEDBACK = re.compile(
    rf"\b(?:{FEEDBACK_ROUND}|feedback(?:en)?|review(?:s|en)?|beoordeel\w*|beoordel\w*|second opinion|advies|advice|"
    r"terugkoppeling|mening(?:en)?|oordeel|input|opinions?|critique|comment|assess|nakijken|meekijken|controleren|"
    r"(?:wat|hoe) .{0,80}(?:vinden|denken|beoordelen)|(?:what|which|whether|how) .{0,80}(?:best|better|think|prefer)|"
    r"votes?|verdict|suggestions?|aanbevelingen?)\b"
)
_INVERTED = re.compile(
    r"^(?:kun je|kan je|wil je|zou je|kun jij|kan jij|zou jij|ik wil dat je) "
    rf"{_MODIFIERS}{_AGENTS} (?:gebruiken|inzetten|inschakelen|starten|"
    r"[^.!?]{0,100}\b(?:vragen|laten|inschakelen|raadplegen|laten beoordelen|vraagt))\b"
)
_CONDITIONAL = re.compile(
    r"\b(?:if|when|where(?! to )|as needed|as appropriate|as useful|as necessary|als|indien|waar(?! te )|wanneer|"
    r"zo nodig|eventueel|mits|desgewenst|optionally|only if|naar behoefte)\b"
)
_PROMPT_EDIT = re.compile(
    _PREFIX
    + rf"(?:(?:een |a )?{_REFACTOR}\b|(?:doe|do|perform|voer|maak|run|carry out) (?:\w+ ){{0,3}}{_REFACTOR}\b|"
    r"(?:fix|repair|repareer|herstel|bouw|build|implementeer|implement|wijzig|verander|update|edit|"
    r"modify|apply|rewrite|herschrijf|pas .{1,100} aan|migreer|migrate|add|voeg|remove|verwijder|verbeter|improve)\b)"
)


# A request for an opinion is a read operation even when no helper is named.
_OPINION = re.compile(
    _PREFIX
    + r"(?:(?:geef|give|provide|share|return|offer|ik (?:wil|zoek|vraag)|i (?:want|need|would like)) "
    r"(?:(?:me|mij|je|jouw|your|their|hun|alleen|uitsluitend|enkel|only|just|independent|honest|eigen|own|eerlijk[ea]?|graag|some|"
    r"zonder hulp(?: van anderen)?|without help) ){0,6}(?:feedback|opinions?|advies|mening|oordeel|terugkoppeling)\b|"
    r"(?:would you (?:recommend|keep|prefer|choose)|wat (?:vind|denk) (?:je|jij)|what (?:do you think|is your opinion)|"
    r"lijkt (?:het|dit|dat) (?:je|jou) (?:slim|verstandig|goed|zinvol)|"
    r"(?:any|some|heb je|jouw|your) (?:feedback|suggestions|advies|thoughts)|"
    r"review (?:this|the (?:diff|changes|patch)|my|our)|kijk (?:je |jij )?.{1,110} na)\b)"
)
_PLURAL = re.compile(
    rf"\b(?:twee|drie|vier|meert?dere|two|three|four|multiple|several|[2-9]) {_MODIFIERS}{_AGENTS}\b"
)
_WITH_TEAM = re.compile(
    _PREFIX
    + rf"(?:{_ACTION}|onderzoek|vergelijk|analyseer|investigate|compare|test|implement|implementeer)\b"
    rf".{{0,160}}\b(?:met|door|with|with help from|met hulp van) {_MODIFIERS}{_AGENTS}\b"
)
_PAIR = re.compile(rf"\b(?:a pair of|een (?:paar|tweetal)) (?={_MODIFIERS}{_AGENTS}\b)")
_THEN_EDIT = re.compile(
    rf"\b(?:en|and|then|vervolgens|daarna) (?:implementeer|(?:(?:pak|voer|doe|do|perform|then|dan|een|a|\w+e) ){{0,5}}{_REFACTOR})\b"
)


class Preferences(NamedTuple):
    solo: bool
    requested: int
    feedback: bool
    feedback_only: bool


def preferences(text: str) -> Preferences:
    """Parse permission, requested help and write intent independently. Opt-out always wins."""
    solo = asked = editing = conditional = False
    count = 0
    for clause in _clauses(text):
        solo |= _alone(clause)
        clause = _PAIR.sub("two ", clause)
        direct = bool(
            _REQUEST.match(clause)
            or _TEAM_REVIEW.match(clause)
            or _INVERTED.match(clause)
            or _WITH_TEAM.match(clause)
        )
        opinion = bool(_OPINION.match(clause) or (direct and _FEEDBACK.search(clause)))
        asked |= opinion
        if (
            _PROMPT_EDIT.search(clause)
            or _THEN_EDIT.search(clause)
            or (
                _OPEN_REFACTOR.search(clause)
                and not (
                    opinion
                    or _NEGATIVE.search(clause)
                    or _INDIRECT.search(clause)
                    or _FEEDBACK.search(clause)
                )
            )
        ):
            editing = True
        previous, conditional = conditional, bool(_CONDITIONAL.match(clause))
        if solo or previous or _CONDITIONAL.search(clause):
            continue
        plural = _PLURAL.search(clause)
        if direct:
            independent = plural or (
                opinion and re.search(r"\b(?:sub[ -]?)?agent(?:s|en)\b", clause)
            )
            count = max(count, 2 if independent else 1)
    return Preferences(solo, 0 if solo else count, asked, asked and not editing)


def requested(text: str) -> bool:
    return preferences(text).requested > 0
