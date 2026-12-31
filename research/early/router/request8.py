"""Bounded local evidence from policy's normalized, unquoted user request."""

import re

import request7
import scope
from lexical6 import tokens

# Keep vetoes and investigation scope independent of experimental write proposals.
ENABLED = True
PROMOTE = False
# Offline candidate. Keep the broader 8A proposal switch separate.
LANGUAGE8 = True

# These also veto legacy positive matches. A request to explain or propose a
# change can contain the very same imperative as an instruction to perform it.
_WAIT = re.compile(
    r"\b(?:(?:wait|wacht(?:en)?)(?=$|[,;.!?]| (?:with|on|for|until|a minute|a moment|met|op|tot|even|nog)\b)|"
    r"await|defer|postpone|hold off|stand by|pause|stel uit|pauzeer|"
    r"not yet|nog niet|voorlopig niet|pas (?:na|als|wanneer|zodra|vanaf|tot)|"
    r"later(?=$|[.,;!?\n]| (?:aan|toe|bij|op|this|today|deze|vandaag)\b)|"
    r"begin (?:nog )?niet met (?:wijzigen|aanpassen|schrijven|bewerken)|"
    r"(?:(?:mag|mogen|begin|start|schrijf|implementeer|wijzig|bewerk) (?:je |u |jij )?pas [a-z]+)|"
    r"not (?:now|before|until)|niet (?:nu|voor|eerder dan)|(?:wijzigingen|aanpassen|schrijven|beginnen) (?:mag |mogen )?pas later|"
    r"voorlopig geen (?:wijzigingen|aanpassingen)|(?:edits?|changes?) (?:only )?later|"
    r"(?:ask|check with me|vraag|overleg) .{0,35}(?:first|before|eerst|voordat|vooraf|approval|permission|toestemming|akkoord)|"
    r"(?:after|before|until|once|when|unless|if|pending|voor|na|nadat|tot|zodra|als|mits|voordat)"
    r"\b[^.!?;\n]{0,80}\b(?:approval|authori[sz]ation|consent|confirmation|permission|go-ahead|clearance|sign[- ]off|green light|"
    r"(?:i|we) (?:approve|confirm|agree|accept|enable|allow|authori[sz]e|say|give|signal|sign off|tell|respond|reply|decide)|"
    r"(?:ik|wij|we) (?:bevestig\w*|instem\w*|goedkeur\w*|toesta\w*|vrijgeef|zeg\w*|aangeef|geef|beslis\w*|bepaal|laat weten)|"
    r"sein|signaal|signal|go ahead|go-ahead|mag beginnen|mag starten|"
    r"akkoord|toestemming|goedkeuring|bevestiging|groen licht|vrijgave)|"
    r"(?:first|eerst) (?:bespreken|overleggen|overleg|bespreek|discuss|ask|vragen|confirm))\b"
)
_CHAT = re.compile(
    r"\b(?:(?:in|via|into) (?:the |this |de |het |deze )?(?:chat|reply|response|antwoord|gesprek)"
    r"(?=$|[.,;!?\n])|(?:alleen|uitsluitend|enkel|only|just|solely) "
    r"(?:(?:a|an|the|een|je|your|de) ){0,2}(?:recommendations?|suggestions?|explanation|"
    r"outline|diagnosis|instructions?|ideas?|feedback|advies|suggesties|aanbevelingen|"
    r"bevindingen|idee[eë]n|toelichting|beschrijving|analyse|uitleg)|"
    r"(?:don't|do not|never) (?:actually |yet )?(?:fix|repair|rewrite|modify|refactor|patch|implement)\b"
    r"(?=\s*(?:$|[.,;!?]|it\b|this\b|anything\b)))"
)
_FRAME = re.compile(
    r"^(?:please |graag )?(?:explain|describe|discuss|suggest|advise|outline|propose|"
    r"(?:i|we) (?:might|may|could|plan to|want to)|should (?:i|we|you)|"
    r"(?:ik|wij|we) (?:overweeg|overwegen|zou|zouden)|"
    r"leg uit|beschrijf|bespreek|adviseer|stel voor|kijk of|ga na of|"
    r"how (?:to|can|would|could|should)|hoe (?:kan|zou|moet)|what if|wat als)\b"
)
_TRANSITION = re.compile(r"\b(?:and then|then|daarna|vervolgens|en dan)\b|[.!?;\n]")
_MODAL = re.compile(
    r"^(?:(?:can|could|would|will) you |(?:kun|kan|wil|zou|kunt|wilt) (?:je|jij|u) |"
    r"(?:ik wil|wij willen) dat (?:je|jij|u) |i (?:want|need) you to )?(?:please |graag |even )*"
)


# Classify each access phrase only once, before running older prohibition
# checks. Unknown referents remain restrictive. Lifting a restriction is not
# itself a directive, and never lifts a second, independent restriction.
_ACCESS = re.compile(
    r"\b(?:(?:uitsluitend|enkel|al{1,2}e+n)[\s\u00ad\u2010-\u2015\u2212-]*lezen?|"
    r"read[\s\u00ad\u2010-\u2015\u2212-]*on(?:ly|yl))\b"
)
_LIFTED = re.compile(
    r"\b(?:niet langer|niet meer|no longer|used to be|formerly) " + _ACCESS.pattern
)
_ATTRIBUTE = re.compile(
    r"\b(?:add|make|build|create|implement|develop|introduce|design|provide|enable|support|"
    r"bouw|maak|ontwikkel|voeg|implementeer|ondersteun|introduceer|geef|zorg)\b"
)
_FEATURE = (
    r"(?:\w*(?:weergave|scherm|veld|overzicht|pagina|modus|paneel|formulier|venster|"
    r"view|screen|field|page|panel|form)|mode|toggle|switch|filter|tab|role|rol|dashboard|editor|ui)"
)
_PRODUCT_NOUN = re.compile(rf"^[ -]{_FEATURE}\b")
_PRODUCT_SUBJECT = re.compile(
    rf"\b{_FEATURE} (?:is |wordt |blijft |becomes? |should be |moet )?$"
)
_WORKSPACE = re.compile(
    r"\b(?:repo(?:sitory)?|workspace|worktree|project|folder|directory|files?|codebase|"
    r"\w*map|bestand(?:en)?|werkruimte|schijf|toegang|access|sandbox)\b"
)
_UNWRITABLE = re.compile(
    r"\b(?:(?:niet|nooit|not|isn't|isnt|aren't) (?:meer |langer |currently )?(?:(?:be)?schrijfbaar|write?able)|"
    r"(?:geen|zonder|no|without|don't have|do not have|lack) (?:schrijfrecht(?:en)?|schrijftoegang|write (?:access|permission\w*)|"
    r"permission to (?:edit|write|change|modify)|toestemming (?:voor|om) (?:\w+ ){0,3}(?:wijzigingen|wijzigen|schrijven|aanpassen|bewerken))|"
    r"(?:alleen|enkel|uitsluitend) (?:leesbaar|leesrechten?|leestoegang|(?:de |het |deze )?(?:bestand(?:en)?|code|broncode|map|repo) lezen)|"
    r"(?:only|just|solely) (?:(?:permitted|allowed|authori[zs]ed) to )?read(?:ing)?|"
    r"(?:permitted|allowed|authori[zs]ed) to read (?:\w+ ){0,4}only|"
    r"(?:limited|restricted) to read(?:ing)?|(?:only|just) (?:have )?read (?:access|permission\w*)|"
    r"(?:write[- ](?:access|privileges?|permissions?)|writing|writes?|edits?|editing|changes?|modifications?|"
    r"schrijfrecht(?:en)?|schrijftoegang|schrijven|wijzigingen|bewerken)"
    r"\b[^.!?,;\n]{0,40}\b(?:blocked|disabled|denied|revoked|forbidden|unavailable|missing|"
    r"not (?:allowed|permitted|available|enabled|granted)|uitgeschakeld|ontbre\w*|verboden|"
    r"geblokkeerd|ingetrokken|geweigerd|niet (?:toegestaan|mogelijk|beschikbaar))|"
    r"(?:locked|protected) (?:workspace|repository|worktree)|"
    + _WORKSPACE.pattern
    + r"[^.!?,;\n]{0,30}\b(?:locked|write[- ]protected|vergrendeld|op slot|schrijfbeveiligd)|"
    r"(?:je|jij|u) (?:mag|kunt|kan) (?:nu |hier |nog )*(?:niet|nooit) (?:bewerken|schrijven|aanpassen)|"
    r"(?:cannot|can't|may not|not allowed to|not permitted to|must not) "
    r"(?:write|edit|modify|change|be (?:written|edited|modified|changed)))\b"
)
_FUTURE = re.compile(
    r"(?<!for )(?<!voor )\b(?:pas |vanaf |until |before |starting |only )?"
    r"(?:overmorgen|morgen|morgne|morge|morgn|mrogen|tom{1,2}or{1,2}ow|vanavond|tonight|straks|"
    r"volgende? (?:week|weekend|maand|jaar)|next (?:week|weekend|month|year)|"
    r"(?:in|over) (?:\d+|an?|one|two|three|four|five|six|seven|eight|nine|ten|a few|"
    r"een|twee|drie|vier|vijf|zes|zeven|acht|negen|tien|een paar|enkele) "
    r"(?:minutes?|hours?|days?|weeks?|months?|years?|minu(?:ut|ten)|uur|uren|dag(?:en)?|weken|maand(?:en)?|jaar)|"
    r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|(?:maan|dins|woens|donder|vrij|zater|zon)dag)\b"
)


# Restrictive modes describing how work is to be carried out are not UI
# attributes. Require a direct object or an explicit product subject.
_FEATURE_OBJECT = re.compile(
    r"\b(?:a|an|the|een|de|het|new|nieuwe|add|make|build|create|implement|develop|"
    r"introduce|design|provide|enable|support|bouw|maak|ontwikkel|voeg|implementeer) $"
)
_MODE_OF_WORK = re.compile(
    r"\b(?:in|under|within|using|met|onder|binnen) (?:\w+ ){0,2}$"
)


def access_context(text):
    """Return policy text with unambiguous product attributes disambiguated."""
    # Consume only the negation tied to a lifted access predicate so a
    # later instruction about code cannot inherit it across the full stop.
    text = _LIFTED.sub("accessible", text)

    def classify(match):
        prefix = text[max(0, match.start() - 96) : match.start()]
        clause = re.split(r"[.;!?,\n]", prefix)[-1]
        suffix = text[match.end() : match.end() + 64]
        if (
            _ATTRIBUTE.search(clause)
            and (
                _PRODUCT_SUBJECT.search(clause)
                or (
                    _PRODUCT_NOUN.match(suffix)
                    and _FEATURE_OBJECT.search(clause)
                    and not _MODE_OF_WORK.search(clause)
                )
            )
            and not _WORKSPACE.search(clause)
        ):
            return "restricted-view"
        return match[0]

    return _ACCESS.sub(classify, text)


# A speculative future topic can coexist with a separate directive for
# today. Require a statement of possibility, no restriction or second
# predicate, and a distinct present-time sentence. Do not mask other gates.
_FUTURE_TOPIC = re.compile(
    r"^(?:we|i) (?:can|could|might) (?:\w+ ){1,12}later(?=[.!] (?:for today|today|for now|now)\b)"
)


def veto(text):
    topic = _FUTURE_TOPIC.match(text)
    wait_text = text
    if (
        topic
        and _WIDE.search(topic[0])
        and not re.search(
            r"\b(?:only|just|after|until|before|not|never|unless|permission|allowed|and|but)\b",
            topic[0],
        )
    ):
        wait_text = text[: topic.end() - len("later")] + text[topic.end() :]
    if _WAIT.search(wait_text) or (LANGUAGE8 and _FUTURE.search(text)):
        return "deferred"
    if _ACCESS.search(text) or (LANGUAGE8 and _UNWRITABLE.search(text)):
        return "workspace-read-only"
    if _CHAT.search(text):
        return "response-only"
    if _FRAME.match(_MODAL.sub("", text)) and not _TRANSITION.search(
        text.rstrip(".!?")
    ):
        return "indirect"
    return None


# A destination must belong to a delivery predicate. A file mentioned as a
# subject, input, or example is insufficient.
_DELIVER = re.compile(
    r"^(?:put(?: together)?|save|store|record|write|draft|create|append|produce|turn|"
    r"schrijf|zet|plaats|bewaar|noteer|vermeld|maak|leg|sla)\b"
)
_DEST = re.compile(
    r"\b(?P<prep>to|into|as|naar|als|in) (?:the |a |het |een )?(?:file |bestand )?"
    r"(?P<path>(?:[\w-]+/)*[\w-]+(?:\.[a-z][\w-]{0,10})+|[\w-]+/|readme|makefile|dockerfile)"
    r"(?=$|[ .,;!?])"
)
_UNCERTAIN = re.compile(
    r"\b(?:only|just|solely|alleen|uitsluitend|enkel|except|excluding|behalve|buiten|"
    r"maybe|possibly|might|perhaps|could we|should|whether|if|unless|indien|mits|tenzij|"
    r"eventueel|misschien|later|straks|voorbeeld\w*|example\w*|chat|prompt|suggest\w*|"
    r"propose|proposal|voorstel|advies|recommend\w*|instruction\w*|explain|how to|hoe|"
    r"approval|authori[sz]ation|consent|permission|clearance|toestemming|akkoord|bevestiging|"
    r"confirm|ask|vraag|eventually|pending|after i|after we|once i|once we|op voorwaarde|"
    r"review first|first review|eerst bespreken|before|voordat|zodra|when|once|until|after|na|"
    r"discuss first|in (?:a table|een tabel)|op een rij(?:tje)?|by (?:checking|inspecting|verifying))\b"
)
_DIAGNOSIS = re.compile(
    r"^(?:trace|diagnose|investigate|inspect|analyse|analyze|debug|onderzoek|analyseer|uitzoeken|nagaan|"
    r"achterhaal|bekijk|zoek uit|controleer)\b"
)
_REMEDY = re.compile(
    r"^(?:fix|repair|resolve|correct|patch|remedy|address|herstel|verhelp|repareer|corrigeer|"
    r"los .{1,80}\bop)\b|\b(?:herstellen|repareren|verhelpen|corrigeren|oplossen|"
    r"herstelt|verhelpt|oplost)(?: graag)?$"
)
# Imperatives that describe an observable change, grouped by object class.
_OPERATION_PATTERNS = (
    (
        "performance",
        r"speed up|accelerate|halve|halveer|verkort|versnel|verlaag|verklein|verminder|reduce|cut",
        (
            r"latency|performance|speed|memory|runtime|lookup|(?:load|launch|startup|response) time|"
            r"bundle size|\w*(?:grootte|opstarttijd|laadtijd|geheugengebruik|doorlooptijd|wachttijd|responstijd)"
        ),
    ),
    (
        "migration",
        r"upgrade|shift|port|hevel|zet",
        r"from .+ to|over (?:naar|op)|om naar|to (?:the |a |strict )?(?:new|latest|typescript|ts|v\d+)",
    ),
    (
        "integration",
        r"bind|pair|connect|verbind|embed|stream",
        r"service|api|client|server|cms|\w*(?:dienst|controller|widget|connector)|endpoint",
    ),
    (
        "infrastructure",
        r"automate|automatiseer|set up|set|zet|enable|schakel",
        r"runner|build|pipeline|timeout|deploy\w*|ci|cache|compressie|workflow|versienummer",
    ),
    (
        "refactor",
        r"eliminate|separate|consolidate|isolate|deduplicate|ontdubbel|scheid|bundel",
        r"\w*(?:method|function|state|class|formatting|functie|klasse|logica|methode|helper|code|modules?)",
    ),
    (
        "visual",
        r"centre|center|redo|restyle|centreer|verfijn|herteken",
        r"\w*(?:badge|icon|layout|view|screen|screens|scherm|knop|menu|pagina|icoon)",
    ),
    (
        "documentation",
        r"revise|actualiseer|reviseer|vernieuw|author",
        r"\w*(?:template|docs|page|pagina|handleiding|readme|runbook|guide)",
    ),
    (
        "implementation",
        r"roll out|enable|support|introduce|implementeer|activeer|ondersteun",
        r"app|platform|product|service|command|cli|extension|plugin|api|feature|functie|module",
    ),
)
_OPERATIONS = tuple(
    (name, re.compile(rf"^(?:{verb}) "), re.compile(rf"\b(?:{obj})\b"))
    for name, verb, obj in _OPERATION_PATTERNS
)


# Conditions on product behaviour belong to the requested feature. Only
# consume them after a concrete subject and operation. Approval gates,
# uncertainty and response-only restrictions apply to the entire text.
_BEHAVIOUR = re.compile(
    r"^(?:laat|zorg (?:ervoor )?dat|let|make sure|ensure(?: that)?) "
    r"(?:(?:de|het|the|our|onze|mijn) )?"
    r"(?:\w*(?:app|applicatie|client|server|service|module|formulier|browser|parser|editor|export|"
    r"import|pagina|page)|api|cli|interface|platform|dashboard|tool|website|systeem|system) "
    r"[^?;!\n]{0,100}?\b(?:tonen|toont|zien|weergeven|weergeeft|opslaan|opslaat|melden|meldt|"
    r"verwerken|verwerkt|ondersteunen|ondersteunt|valideren|valideert|accepteren|accepteert|"
    r"sluiten|sluit|openen|opent|show|display|return|support|handle|accept|save|validate|send|render)s?\b"
)
_CONDITION = re.compile(r"\b(?:if|when|als|wanneer) (?!i |we |you |ik |wij |je |jij )")
_INSPECTION = re.compile(
    r"\b(?:by|via|through|door|middels)\b[^.;!?\n]{0,70}\b(?:inspect\w*|check\w*|review\w*|read\w*|"
    r"consult\w*|verif\w*|running|testen|bekijken|lezen|control\w*|na te lopen|uit te voeren)\b"
)


def blocked_goal(text):
    """Recognize a postponed goal without ever granting permission to run it."""
    for part in re.split(r"\.(?=\s)|[;!\n,]", text):
        clause = re.split(
            r"\b(?:when|after|until|once|pas na|zodra|als|if|wanneer)\b",
            _FUTURE.sub("", part),
        )[0]
        if candidate(clause.strip()) and not re.search(
            r"\b(?:not|geen|niet|no)\b", clause
        ):
            return True
    return False


def candidate(text):
    """Require a bounded local directive. Do not promote unknown siblings."""
    if len(text) > 1200 or re.search(
        r"[;!\n]|[.!?] +\w|[:<>\[\]~\x60\x22]|\.\./", text
    ):
        return None
    body = _MODAL.sub("", text).strip(" .!?")
    if body == text.strip(" .!?") and "?" in text:
        return None
    if _INSPECTION.search(body):
        return None
    head = _BEHAVIOUR.match(body)
    if head and not _UNCERTAIN.search(
        body[: head.end()] + _CONDITION.sub(" ", body[head.end() :])
    ):
        return "capability", body
    # In a storage command the final separable verb is not another destination.
    text = re.sub(
        r" (?:en sla (?:het|dat|dit) op|and save (?:it|that|this))\.?$", "", text
    )
    if re.match(r"^sla ", text):
        text = re.sub(r" op\.?$", "", text)
    result = evidence(text)
    # A domain noun alone is insufficient ("put the logs in a table").
    if (
        result
        and result[0] == "infrastructure"
        and re.match(r"^(?:set|zet) ", body)
        and not re.search(r"\b(?:set up|op (?:\d+|aan|uit)|in op|to \d+)\b", body)
    ):
        return None
    return result


def evidence(text):
    """Return a reason and positive clause, or abstain on uncertain provenance."""
    if (
        len(text) > 1200
        or _UNCERTAIN.search(text)
        or re.search(r"[:<>\[\]~`\"]|\.\./", text)
    ):
        return None
    body = _MODAL.sub("", text).strip(" .!?")
    if not body or _FRAME.match(body) or (body == text.strip(" .!?") and "?" in text):
        return None
    parts = re.split(
        r"\s*(?:[;!?,\n]|\.(?=\s)|\b(?:and then|then|daarna|vervolgens|en dan)\b)\s*",
        body,
    )
    head = parts[0]
    if _DIAGNOSIS.match(head):
        # The remedy must be a separate directive, never the object of "how".
        pair = re.split(r"\b(?:and|en)\b", head, maxsplit=1)
        tail = (
            pair[1] if len(pair) == 2 else next((p for p in parts[1:] if p), "")
        ).strip()
        if re.search(
            r"\b(?:whether|of|how|can|could|would|may|kan|kun|moet|mag|om|te)\b",
            head + " " + tail,
        ):
            return None
        if tail and _REMEDY.search(tail) and len(tokens(tail)) >= 2:
            return "remedy", tail
        return None
    directed = body != text.strip(" .!?")
    if _DELIVER.match(head) or (
        directed
        and re.search(r"\b(?:zetten|opslaan|schrijven|plaatsen|vastleggen)$", head)
    ):
        target = _DEST.search(head)
        if target:
            # "in" often introduces an input location. Demand a close destination
            # or a dedicated storage predicate and reject a second location.
            pre, post = head[: target.start()], head[target.end() :]
            storage = re.search(
                r"\b(?:save|store|append|bewaar|sla|opslaan|vastleggen)\b", pre
            )
            if re.search(r"\b(?:into|as|to|in|op|naar|als)\b", post):
                return None
            if target["prep"] == "in" and not storage:
                if re.search(
                    r"\b(?:of|van|uit|over|from|for|voor|in|met|with|on|about|that|die|which)\b",
                    pre,
                ):
                    return None
                if (
                    len(tokens(pre)) > 1
                    and not re.search(
                        r"\b(?:report|reports|notes|results|summary|glossary|plan|roadmap|findings|tutorial|"
                        r"advies|resultaten|bevindingen|rapport|uitkomst|notities|kritiek|verslag|overzicht|samenvatting)\b",
                        pre,
                    )
                    and not directed
                ):
                    return None
        if target and not re.search(
            r"\b(?:from|about|over|uit|using|volgens|based on|vanuit|involving|regarding|concerning|"
            r"of|on|van|link|reply|issue|bug|error|probleem|fout|mentioned|described|describes|beschreven)\b",
            head[: target.start()],
        ):
            return "file-output", head
        if re.match(
            r"^(?:produce|create|maak|write|schrijf) (?:a|the|een|het) (?:file|bestand) (?:with|met) ",
            head,
        ):
            return "file-output", head
    if set(tokens(head)) & (
        request7.RESPONSES
        | {"plan", "report", "rapport", "onderzoek", "estimate", "feedback", "review"}
    ):
        return None
    for name, verb, obj in _OPERATIONS:
        if verb.match(head) and obj.search(head):
            return name, head
    words = tokens(head)
    if len(words) >= 3 and set(words) & (
        request7.OBJECTS | {"script", "cli", "server", "client"}
    ):
        if (
            re.match(r"^(?:zorg (?:ervoor )?dat|laat|let|make sure|ensure) ", head)
            and not re.search(
                r"\b(?:me|mij|weten|zien|begrijp|weet|understand|know|verify|check|whether|of)\b",
                head,
            )
            and re.search(
                r"\b(?:opslaat|toont|reageert|sluit|\w*klapt|openen|afsluiten|aanroepen|opleveren|"
                r"exporteren|importeren|accepts?|displays?|returns?|supports?|launch|handle|export|import)\b",
                head,
            )
        ):
            return "capability", head
        if (
            directed
            and re.search(
                r"\b(?:herstelt?|herstellen|verhelpen|repareren|oplost|oplossen|omzetten|bijwerkt|bijwerken|"
                r"aanpast|aanpassen|toevoegt|toevoegen|corrigeren|wijzigt|optimaliseren|migreren)$",
                head,
            )
            and not re.search(
                r"\b(?:waarom|why|of|wat|kan|zou|wil|mag|om|te|weet|ziet|kijken|checken)\b",
                head,
            )
        ):
            return "directed", head
    return None


_WIDE = re.compile(
    rf"\b(?:{scope._WHOLE} (?:\w+[ -]){{0,2}}(?:{scope._PROJECT}|\w*(?:platform|system|systeem|app|applicatie|"
    r"application|stack|suite(?! (?:for|voor|of|van) )|cluster|pakket|product|productlijn|simulator|vloot))|"
    r"(?:all|alle|each|every|elk|elke) (?:workspace |de |the |our |onze )?"
    r"(?:repos?|packages?|pakketten|modules?|apps?|services?|platforms?|frontend|omgevingen|afdelingen|onderdelen)|"
    r"(?:system|application|platform|company|organisatie|systeem)[ -]?(?:wide|breed))\b"
)


def breadth(text):
    """Observation only. Never feeds role selection, paths or helper assignment."""
    return any(
        _WIDE.search(c)
        and not scope._NEGATIVE.search(c)
        and not _WAIT.search(c)
        and not _FUTURE.search(c)
        for c in scope._clauses(text)
    )


# Record verification restrictions even when the implementation itself may
# proceed. Permission to edit does not imply consent to a forbidden check.
_BROWSER = r"(?:browser\w*|playwright|chromium)"
_VERIFICATION_LIMITS = {
    "no_browser": re.compile(
        rf"\b(?:(?:do not|don't|never|avoid|without|no) (?:using |opening |launching |use |open |launch |run |running )?(?:a |the |any )?{_BROWSER}|"
        rf"{_BROWSER} (?:\w+ ){{0,5}}niet (?:openen|starten|gebruiken)|"
        rf"(?:gebruik|open|start|draai) (?:de |een )?{_BROWSER} niet|"
        rf"(?:gebruik|open|start|draai) geen (?:\w+ ){{0,2}}{_BROWSER}|geen {_BROWSER}|zonder (?:een |de )?{_BROWSER})\b"
    ),
    "no_tests": re.compile(
        r"\b(?:(?:do not|don't|never|avoid|without|skip) (?:run |running |execute |executing )?(?:the |any |automated |unit )*tests?|"
        r"no tests?|geen (?:automatische )?tests?|tests? niet (?:draaien|uitvoeren)|zonder (?:de )?tests?)\b"
    ),
    "no_execution": re.compile(
        r"\b(?:(?:do not|don't|never) (?:run|execute) (?:code|anything|commands|any commands)|no execution|"
        r"(?:run|execute) no (?:code|commands)|"
        r"(?:voer|draai) (?:niets|niks|geen (?:code|commando's|opdrachten))|"
        r"(?:niets|niks|geen (?:code|commando's|opdrachten)) uitvoeren)\b"
    ),
}


def limits(text):
    return sorted(
        set(request7.limits(text))
        | {key for key, check in _VERIFICATION_LIMITS.items() if check.search(text)}
    )
