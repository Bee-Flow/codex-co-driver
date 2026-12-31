"""Resolve clause governors, referenced targets and scheduling before authorization.

The current imperative is always required. Older turns can disambiguate its object,
never contribute a permission, an exemption or an inferred project-wide target.
"""

import re
from dataclasses import replace

import contracts8
import decide8c as dc
import policy
import reading8e as old
import request8

# Quantified negation and revocation also apply when the parser mistook the
# governing verb ('make', 'voer uit') for a new implementation request.
STOP = re.compile(
    r"\b(?:(?:zero|nul|geen enkele|no(?! (?:changes|edits) (?:to|in) (?!.*\b(?:repo\w*|code|codebase|workspace|worktree|files?|project|tree|anything|everything)\b))|not a single|0) (?:actual |further |more |code |workspace |file |source |extra |nieuwe )*"
    r"(?:edits?|changes?|writes?|modifications?|alterations?|wijziging(?:en)?|bewerking(?:en)?|aanpassing(?:en)?|bestandswijziging(?:en)?)\b"
    r"|(?:cancel|withdraw|revoke|rescind|retract) (?:the |my |this |all |your )*(?:consent|permission|authorization|request|approval|task|change|work)\b"
    r"|(?:toestemming|opdracht|verzoek|akkoord|approval|permission|consent|request) (?:is )?(?:ingetrokken|vervalt|revoked|withdrawn|cancelled)"
    r"|(?:trek|trekken) .{0,35}\b(?:toestemming|opdracht|verzoek|akkoord)\b.{0,50}\bin\b"
    r"|(?:stop|freeze|pause|suspend|cease|cancel) (?:all )?(?:work|edits|changes|editing|writing)\b"
    r"|(?:stop|staak|annuleer|beëindig) (?:alle |de |het |met )*(?:werk|wijzigingen|aanpassingen|bewerken|schrijven|opdracht)\b"
    r"|(?:no|geen|zero) (?:further |more |verdere |enkele )*(?:actions?|actie|work|activity|activiteit|werkzaamheden)\b"
    r"|(?:do|doe) (?:absolutely |helemaal )?(?:nothing|niets|niks)\b"
    r"|(?:do not|don't|never) (?:make|perform|apply|carry out) (?:any |the |further |more |additional )*(?:edits?|writes?|changes?|modifications?)\b"
    r"|(?:leave|keep) (?:the |all |any |every |entire |working )*(?:codebase|workspace|tree|files?|project|repository|repo) (?:alone|intact|untouched|unchanged|as is)"
    r"|(?:verbod op|verboden om|verbied|blokkeer alle) (?:alle |enige )?(?:wijzig|bewerk|aanpass|schrij|bestand)"
    r"|(?:mag|mogen)\b.{0,30}\b(?:niets|niks|geen enkel bestand)\b)"
)
REFER = re.compile(
    r"^(?:(?:please|graag) )?(?:(?:do|apply|implement) (?:it|that|this) now|(?:doe|implementeer) (?:dat|dit|het) nu|voer (?:dit|dat|het) nu (?:uit|door))$"
)
MISSING = re.compile(
    r"\b(?:(?:dat|die) ene(?: bestand| ding| op|$)|je weet wel|ik weet (?:nog )?niet welk\w*|(?:which|what) i mean|i left out|haven't (?:specified|told|shared|said)|nog niet (?:verteld|genoemd|doorgegeven)|"
    r"vraag (?:mij|me) (?:nog |even )?(?:eerst |om )?(?:welk\w*|wat|waar)|(?:ask|check|confirm) (?:with me |me )?(?:which|where|what))\b"
)
THIRD = re.compile(
    r"^(?:(?:de|het|onze|mijn|the|our|my) .{1,55} (?:gaan|zullen|gaat|zal|will|are going to|is going to)|(?:ik|wij|we) (?:zal|zullen|ga|gaan)|(?:i|we) (?:will|plan to)|i'll|we'll)\b"
)
ARTIFACT = re.compile(
    r"^(?:draft|generate|write|give|produce|create|make|compose|prepare|schrijf|stel|maak|geef|bedenk|formuleer) .{0,50}\b(?:\w*prompt|briefing|brief|instructions?|instructies?|opdracht(?:tekst)?|task description|request for (?:a|the) developer)\b"
)
WHY = re.compile(
    r"^(?:what|why|which|how|where|when|who|wat|waarom|hoe|wie|welk\w*|waar|wanneer|"
    r"walk (?:me|us) through|talk (?:me|us) through|tell (?:me|us)|help (?:me|us) understand|leg .*uit|beschrijf|verklaar|explain|describe|neem (?:mij|me|ons) .{0,30}mee|"
    r"geef (?:me|mij|ons) (?:een )?(?:uitleg|overzicht)|summari[sz]e|vat .+ samen)\b"
)
REVIEW = re.compile(
    r"^(?:review|critique|assess|evaluate|beoordeel|evalueer|geef feedback|give feedback|kijk (?:als reviewer|.{0,25}kritisch)|check .{0,50} for (?:risks|issues))\b|\b(?:nakijken|beoordelen|reviewen|feedback geven)\b"
)
RESEARCH = re.compile(
    r"^(?:onderzoek|analyseer|vergelijk|achterhaal|breng in kaart|zoek|inspecteer|inspect|investigate|trace|research|audit|find|compare|locate|analy[sz]e|map|diagnose|check whether|ga na|bekijk)\b"
)
TEST = re.compile(
    r"^(?:test|run (?:the )?tests?|draai (?:de )?tests?|voer (?:de )?tests? uit|verifieer|verify)\b"
)
HELPERS = re.compile(
    r"^(?:have|let|use|ask|start|run|get|laat|gebruik|vraag|zet|schakel) .{0,40}\b(?:[a-z-]*agents?|agenten|helpers?|reviewers?) (?:to |om |parallel |in parallel )*"
)
FIX = re.compile(
    r"\b(?:fix(?:ing)?|repair\w*|correct|resolve|restore|herstel\w*|repare+er|repareren|verhelp\w*|corrigeer|oplossen|los .+ op)\b"
)
BUILD = re.compile(
    r"\b(?:build\w*|create|develop|construct|bouw\w*|ontwikkel\w*|maak een|schrijf een)\b"
)
# Unambiguous requests for a product effect. Explicit objects and the governing
# relation matter. Bare 'show', 'give', 'put' can also be chat responses.
CAUSATIVE = re.compile(
    r"^(?:(?:zorg(?:en)? (?:in [\w./-]+ )?(?:er )?(?:voor )?dat|make sure(?: that)?|ensure(?: that)?|"
    r"allow|let|laat|sta|enable|support|ondersteun) (?!me know\b|me see\b|(?:me|mij) (?:weten|zien)\b|(?:alles|het|de) .{0,70}(?:ongemoeid|met rust|intact|ongewijzigd|staan)$)\S+ .+"
    r"|(?:zet|neem|breng|haal|plaats|geef|bewaar|teken|toon|verhuis|richt|kort|trek|draai|put|place|give|show|draw|move|pull|keep|include|set|carry|display|share|add|present|render|store|save|remember|attach) "
    r"(?=.*\b(?:op|in|bij|met|naast|boven|onder|terug|uit|eruit|mee|over|aan|samen|naar|voor|weg|tot|achter|recht|into|in|for|to|with|on|by|across|after|as|at|from|before|above|below|under|alongside|between|next|out|up|over|each|every|all|both|until)\b)\S+ .+)"
)
TRANSFORM = re.compile(
    r"^(?:decouple|isolate|separate|combine|merge|consolidate|deduplicate|extend|expand|reorganize|restructure|untangle|simplify|"
    r"ontkoppel|ontwar|bundel|combineer|scheid|herstructureer|verbind|verschuif|wijzig|verbeter|verwijder|verklein|vervang|herstel|verhelp|"
    r"accepteer|eliminate|factor|populate|swap|initiali[sz]e|clear|prevent|correct|resize|disable|rebuild|restore|redesign|upgrade|replace|implement|repair|fix|adjust|change|update|rewrite|modify|edit|build|create|remove|refactor|introduce|reorder|rename|reduce|increase|preserve|block|highlight|align|optimi[sz]e|define|sort out|set up) \S"
)
POLITE = re.compile(
    r"^(?:zou|kun|kan|wil|wilt|kunt) (?:je|jij|u) (?!.*\b(?:hoe|waarom|welke|wat|vraag|uitleg|uitleggen|adviseren|beschrijven|vertellen|onderzoeken|bekijken|nakijken|controleren|beoordelen|testen)\b).+ (?:willen |kunnen )?(?:aanpassen|weggooien|toevoegen|maken|bouwen|herstellen|wijzigen|corrigeren|verhelpen|verwijderen|verbeteren|oplossen|herschikken|tekenen|herstructureren|hernoemen|inkorten|vervangen|uitbreiden|inbouwen|verplaatsen|repareren|automatiseren|aanbrengen|implementeren|herschrijven)$"
)
CHAT_OBJECT = re.compile(
    r"\b(?:prompt|opdrachttekst|answer|me|us|mij|ons|reply|chat|advies|feedback|adviesrapport|summary|op een rij\w*|overzicht van|een lijst|list of|explanation|uitleg|beschrijving|voorstel|report|verslag|voorbeeld|suggestions?|aanbevelingen|ideas|voorbeelden|example|sample|proposal|logs?|commands?|commando.s|research|advies|diagnose|analysis)\b"
)
GENERIC = re.compile(
    r"^(?:(?:a|the|this|that|de|het|dit|dat|die|een) )?(?:file|bestand|it|this|that|dit|dat|die|het|object|ding|stuff|something|iets|one|thing|nu|now)(?: aan| nu| now)?$"
)
SAFE_TYPO = (
    "herstel",
    "verbeter",
    "verwijder",
    "verander",
    "vervang",
    "repareer",
    "corrigeer",
    "implementeer",
    "implement",
    "replace",
    "repair",
    "update",
    "correct",
    "refactor",
    "improve",
    "modify",
    "rename",
    "remove",
    "change",
)


def predicate(text):
    body = request8._MODAL.sub("", text)
    body = re.sub(
        r"^mind (fix|build|repair|add|adjust|implement|modify)ing ", r"\1 ", body
    )
    body = re.sub(r"^mind (chang|creat|updat|replac|remov)ing ", r"\1e ", body)
    body = body.removeprefix("be willing to ")
    body = re.sub(r"^(?:in|inside|within) [\w./-]+\.\w+ ", "", body)
    return body


def transposed(body):
    word, _, obj = body.partition(" ")
    if not 5 <= len(word) <= 15 or not obj or GENERIC.fullmatch(obj):
        return False
    return any(
        word[:i] + word[i + 1] + word[i] + word[i + 2 :] in SAFE_TYPO
        for i in range(len(word) - 1)
    )


def read_goal(body):
    body = HELPERS.sub("", body)
    for pattern, goal in (
        (ARTIFACT, "prompt"),
        (REVIEW, "review"),
        (WHY, "explain"),
        (RESEARCH, "research"),
        (TEST, "test"),
    ):
        if pattern.search(body):
            return goal
    return None


def affirmative(s):
    t = predicate(s.text)
    if (
        s.actor not in ("agent", "unknown")
        or s.timing != "now"
        or read_goal(t)
        or THIRD.match(t)
    ):
        return False
    if not t.partition(" ")[-1] or GENERIC.fullmatch(t.partition(" ")[-1]):
        return False
    if (
        s.paths
        and re.match(
            r"^(?:schrijf|write) (?:in|into) [\w./-]+\.\w+ (?:een |a |an )?\w+", t
        )
        and not policy._NEG.search(t)
    ):
        return True
    if (
        CHAT_OBJECT.search(t)
        or re.search(
            r"\b(?:by (?:checking|testing|running|inspecting)|in (?:a |een )?(?:table|tabel|perspective)|op een rij\w*|oorzaak uit|results|resultaten|bevindingen|unchanged|untouched|intact|same|hetzelfde|ongewijzigd|onaangeroerd|ongemoeid|review|analyse|feedback|diagnose|opdracht|agents?|agenten|helpers?)\b",
            t,
        )
        or policy._NEG.search(t)
    ):
        return False
    if policy._INDIRECT.search(t) and not re.search(
        r"\b(?:in|op|naast|boven|onder|on|under|above|below|after|that|die|dat|when|as|als)\b",
        t,
    ):
        return False
    return bool(
        TRANSFORM.match(t)
        or CAUSATIVE.match(t)
        or POLITE.fullmatch(s.text)
        or transposed(t)
        or s.paths
        and re.match(r"^(?:show|display|give|toon|geef|teken|plaats) ", t)
    )


def positive(req, p, indices):
    rows = list(req.segments)
    for i in indices:
        s = rows[i]
        rows[i] = replace(
            s,
            kind="change",
            actor="agent",
            positive=True,
            obj=predicate(s.text).partition(" ")[-1] or s.obj,
        )
    return replace(req, segments=tuple(rows), primary=indices[0], desired=True), dict(
        p, permission="write", change_clauses=[s.text for s in rows if s.positive]
    )


def reference(req, p, context):
    history = (context or {}).get("history") or []
    if (
        isinstance(history, list)
        and history
        and type(history[-1]) is str
        and len(history[-1]) <= 64000
    ):
        prior = history[-1]
        previous = policy.parse(prior)
        candidate = dc.interpret(prior, previous)
        if len(candidate.segments) == 1 and not (
            candidate.veto
            or candidate.ambiguity
            or candidate.exclusions
            or previous["has_data"]
            or previous["conflict"]
            or previous["operation_limits"]
            or previous["timing8"] == "deferred"
            or STOP.search(candidate.segments[0].text)
        ):
            target = candidate.segments[0]
            if (
                previous["permission"] == "write"
                and target.positive
                and len(target.paths) == 1
                and contracts8.safe(target.paths[0])
                and affirmative(target)
            ):
                row = replace(req.segments[0], paths=target.paths)
                return positive(
                    replace(req, segments=(row,), ambiguity=False),
                    dict(
                        p,
                        paths=list(target.paths),
                        restricted=True,
                        implicit_target=False,
                        reference_span=[target.start, target.end],
                    ),
                    [0],
                )
    return replace(req, ambiguity=True), p


# A report sent back to the requester has no workspace destination.
REPORT = re.compile(
    r"^(?:koppel (?:je |uw |de )?(?:bevindingen|conclusies|resultaten|uitkomst|advies) (?:aan (?:me|mij|ons) )?terug|"
    r"(?:report|relay|send|share) (?:back )?(?:your |the )?(?:findings|results|conclusions)(?: back| with me| to me)?)$"
)
# Paired deictic references lack both a source and a comparison target.
PAIR = re.compile(
    r"\b(?:that|this|those|these|die|dat|dit|deze) [\w-]+ .{0,95}\b(?:the other|de andere|het andere)\b"
)


def read_complement(rows):
    # A mode preamble or the first half of a coordinated noun phrase can
    # precede the governing read verb. Preserve the actual predicate's index.
    if any(s.positive or s.kind in ("change", "exclude", "other") for s in rows):
        return None
    head = predicate(rows[0].text)
    if (
        HELPERS.match(head)
        and head.startswith("laat ")
        and re.search(r"\b(?:controleren|nakijken|reviewen|beoordelen)$", rows[-1].text)
    ):
        return 0, "review"
    reads = [(s.index, read_goal(predicate(s.text))) for s in rows]
    explicit = [item for item in reads if item[1]]
    if len(explicit) == 1 and all(s.kind == "unknown" for s in rows[: explicit[0][0]]):
        return explicit[0]
    return None


def governs(req, p, goal, first):
    if goal == "test":
        return False
    if goal == "prompt":
        return not req.segments[0].paths
    for previous, s in zip(req.segments, req.segments[1:]):
        if not (
            s.positive or p["permission"] == "write" and s.text in p["change_clauses"]
        ):
            continue
        if REPORT.fullmatch(s.text) and not s.paths:
            continue
        conjunction = req.original[previous.end : s.start].lower()
        if re.search(r"[;.!?]|\b(?:then|daarna|en dan|vervolgens)\b", conjunction):
            return False
        if re.search(r"\b(?:how|hoe|whether)\b", first):
            continue
        if (
            affirmative(s)
            or policy._EDIT.match(predicate(s.text))
            or dc._APPLY.match(s.text)
        ):
            return False
    return goal == "explain" or not req.segments[0].positive


def local(req, p, context):
    rows = req.segments
    clean = " ".join(s.text for s in rows)
    first = predicate(rows[0].text)
    stopped = any(STOP.search(s.text) for s in rows)
    if stopped:
        req = replace(
            req,
            veto="prohibited",
            segments=tuple(
                replace(s, kind="exclude", positive=False) if STOP.search(s.text) else s
                for s in rows
            ),
        )
    if len(rows) == 1 and REFER.fullmatch(first) and not p["has_data"]:
        return reference(req, p, context)
    if (
        MISSING.search(clean)
        or (
            PAIR.search(clean)
            and not any(s.paths for s in rows)
            and (p["permission"] == "write" or any(s.kind == "change" for s in rows))
        )
        or (
            len(rows) == 1
            and not rows[0].paths
            and GENERIC.fullmatch(rows[0].obj)
            and rows[0].kind == "change"
            and not p["followup"]
        )
    ):
        req = replace(req, ambiguity=True)
    # A predicate in the complement of an explanation or review is data.
    # A fresh, independently governed request still wins over that reading.
    goal = read_goal(first)
    primary = 0
    if not goal and req.desired is False and p["permission"] == "read" and not req.veto:
        primary, goal = read_complement(rows) or (0, None)
    if goal and governs(req, p, goal, first):
        kind = "answer" if goal in ("explain", "prompt", "review") else "research"
        return replace(
            req,
            desired=False,
            primary=primary,
            segments=tuple(
                replace(s, kind=kind, positive=False) if s.kind != "exclude" else s
                for s in req.segments
            ),
        ), dict(p, permission="read", action=goal, read_goal8f=goal, change_clauses=[])
    if THIRD.match(first) and not any(affirmative(s) for s in rows[1:]):
        actor = (
            "user"
            if first.split(" ")[0] in ("ik", "we", "i", "wij", "i'll", "we'll")
            else "other"
        )
        return replace(
            req,
            veto=req.veto or "other-actor",
            desired=False,
            segments=tuple(
                replace(s, kind="other", actor=actor, positive=False) for s in rows
            ),
        ), dict(p, permission="read")
    if (
        req.veto
        or req.ambiguity
        or req.exclusions
        or p["conflict"]
        or p["explicit_read"]
        or p["followup"]
        or p["planning"]
        or p["answer_artifact"]
        or p["execute_attachment"]
        or p["feedback_only"]
        or p["timing8"] == "deferred"
        or p["has_data"]
        or not request8.ENABLED
        or not request8.LANGUAGE8
    ):
        return req, p
    if p["permission"] == "write":
        return req, p
    if (
        goal
        or policy._NO_WRITE.search(clean)
        or old.APPROVAL.search(clean)
        or old.WAIT.search(clean)
        or any(s.timing != "now" for s in rows)
    ):
        return req, p
    directives = [s.index for s in rows if affirmative(s)]
    return positive(req, p, directives) if directives else (req, p)
