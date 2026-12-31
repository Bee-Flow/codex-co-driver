"""Bounded local evidence from policy's normalized, unquoted user request."""

import re

import request7
import scope
from lexical6 import tokens

# Keep vetoes and investigation scope independent of experimental write proposals.
ENABLED = True
PROMOTE = False

# These also veto legacy positive matches. A request to explain or propose a
# change can contain the very same imperative as an instruction to perform it.
_WAIT = re.compile(
    r"\b(?:(?:wait|wacht(?:en)?)(?=$|[,;.!?]| (?:with|on|for|until|a minute|a moment|met|op|tot|even|nog)\b)|"
    r"await|defer|postpone|hold off|stand by|pause|stel uit|pauzeer|"
    r"not yet|nog niet|voorlopig niet|pas (?:na|als|wanneer|zodra)|"
    r"(?:ask|check with me|vraag|overleg) .{0,35}(?:first|before|eerst|voordat)|"
    r"(?:after|before|until|once|when|unless|if|pending|voor|na|tot|zodra|als|mits|voordat)"
    r"\b[^.!?;\n]{0,80}\b(?:approval|authori[sz]ation|consent|confirmation|permission|go-ahead|clearance|sign[- ]off|green light|"
    r"i (?:approve|confirm|agree|accept|enable|allow|authori[sz]e|say|give the word)|"
    r"ik (?:bevestig|instem|goedkeur|toesta|vrijgeef|ja zeg)|"
    r"akkoord|toestemming|goedkeuring|bevestiging|groen licht|vrijgave)|"
    r"(?:first|eerst) (?:bespreken|overleggen|overleg|bespreek|discuss|ask|vragen|confirm))\b"
)
_CHAT = re.compile(
    r"\b(?:(?:in|via|into) (?:the |this |de |deze )?(?:chat|reply|response|antwoord|gesprek)"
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


def veto(text):
    if _WAIT.search(text):
        return "deferred"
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
_OPERATIONS = (
    (
        "performance",
        r"speed up|accelerate|halve|halveer|verkort|versnel|verlaag|reduce|cut",
        r"latency|performance|speed|memory|runtime|lookup|load time|opstarttijd|laadtijd|geheugengebruik|doorlooptijd|wachttijd",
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
    for name, verb, obj in _OPERATIONS
)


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
            r"of|van|link|reply|issue|bug|error|probleem|fout|mentioned|described|describes|beschreven)\b",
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
        _WIDE.search(c) and not scope._NEGATIVE.search(c) for c in scope._clauses(text)
    )
