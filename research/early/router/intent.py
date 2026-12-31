"""Resolve the action being requested when several engineering topics are mentioned."""

import re
from functools import lru_cache


@lru_cache(maxsize=256)
def pattern(expression):
    return re.compile(r"(?<!\w)(?:" + expression + r")(?!\w)", re.IGNORECASE)


def matches(text, expression):
    return bool(pattern(expression).search(text))


# These cues distinguish an operation on a file, an investigation of it, and an edit to its docs.
LOOKUP = (
    r"which (?:workflow|job|binary|service|package|version|config|setting|variable)|what version (?:of|is)|"
    r"hoe heet|welke versie|(?:just|only) (?:give|send|show) me (?:the )?(?:path|names?|files?)|"
    r"(?:eerste|laatste|first|last|recent) .{0,55}(?:foutregel\w*|warnings?|meldingen|regels|errors?|lines?).{0,45}(?:logs?|logboek|logfile)|"
    r"which (?:file|command|module|script|path|folder|class|function)s?|point me to|"
    r"what (?:port|path|file|folder|command)|where (?:do|did|can|is|are)|"
    r"waar (?:staat|staan|vind|vinden|zit|zitten|liggen|ligt)|welk(?:e)? (?:bestand|commando|map|script|module|poort|functie)\w*|"
    r"find (?:all|the|which)|show (?:me )?(?:all|the) (?:places|files|logs)|"
    r"alleen (?:een |de )?(?:lijst\w*|bestandsnaam|locatie|pad)|only (?:need|want) (?:the )?(?:file\w*|path|list)"
)
ANALYSIS = (
    r"trace (?:how|the (?:flow|path))|can (?:our|the) (?:existing |current )?.{0,40}(?:handle|support)|"
    r"what (?:does|do|happens|is the difference)|see whether|find out|need to know|"
    r"wat (?:doen|doet|gebeurt|is het verschil)|wil (?:graag )?(?:snappen|begrijpen|weten)|"
    r"voor-? en nadelen|voordelen en nadelen|pros and cons|zoek .{0,14}(?:uit|na)|"
    r"check (?:the )?(?:docs|release notes|version history)|uitzoeken|versiegeschiedenis|hoe werkt|hoe (?:weet|bepaalt|kiest|herkent|beslist|berekent)|walk me through|how (?:does|do|can) (?:our|the|this)"
)
DOC = (
    r"[\w-]+\.mdx?|snelstartgids|installatiegids|man ?page|cli help|help page|helptekst|gebruikersgids|"
    r"docstrings?|quick ?start|usage (?:notes|examples?)|(?:developer|onboarding|setup|installation|getting started|troubleshooting|contributor) guide|"
    r"example in (?:the )?(?:manual|guide|tutorial)|paragraph|tutorial|plain (?:english|language)|"
    r"help(?:tekst|text| message)|uitleg (?:van|over|bij)|voorbeeldcode|omschrijf|beschrijf|"
    r"beschrijving|toelichting|readme|handboek|handleiding"
)
SPEC = r"specs?|specification\w*|specificatie\w*|acceptance criteria|acceptatiecriteria|requirements"
REVIEW = (
    r"(?:fresh (?:eyes|look)|frisse blik|alleen bevindingen|findings only|peer review)|"
    r"second pair of eyes|another pair of eyes|kritisch .{0,35}(?:diff|code|pr)|kijk .{0,35}(?:diff|pull request) na|code.?review|"
    r"(?:check|inspect|verify|examine|controleer|beoordeel|bekijk) .{0,35}(?:diff|patch|pull request|wijzigingen)|"
    r"(?:wijziging\w*|patch|code|diff|aanpassing\w*) .{0,64}(?:nalopen|nakijken|doorlichten|controleren)|"
    r"(?:findings|bevindingen) (?:with|met|per|bij)"
)
RESTRUCTURE = (
    r"(?:into|naar|in) (?:a|een) (?:single|separate|aparte|losse|kleine) (?:helper|function|methode|functie)|"
    r"hulpfunctie\w*|(?:better|betere|duidelijke\w*) (?:variable names|namen|variabelenamen)|"
    r"(?:clean up|ruim) .{0,55}(?:functie|module|klasse|method|function|routine)|"
    r"early returns?|vroege returns?|guard clauses?|(?:code|functie|methode|class|function) .{0,58}(?:leesbaarder|more readable)|"
    r"(?:split|break|collapse|extract|move|consolidate|pull|factor) .{0,85}(?:into|out of|helper|smaller|shared|method)|"
    r"shared (?:module|library)|gedeelde (?:bibliotheek|module)|dezelfde (?:logica|code)|"
    r"(?:duplica\w*|geneste|herhaling|duplicatie) .{0,75}(?:wegwerken|opruimen|verwijderen|weghalen)|"
    r"(?:trek|breng|haal|verplaats) .{0,70}(?:priv[ée]|onder in|losse|naar een|functie)|vereenvoudig|simplify"
)
ARCH = (
    r"(?:bepaal|beslis|adviseer) (?:of|waar) .{0,120}(?: of |thuishoort|hoort te)|"
    r"design for|choose between|trade[- ]?offs?|should we .{0,140} or |"
    r"bepaal .{0,85}(?:architectuur|verantwoordelijkheid|afweging|aanpak|eigenaarschap)|"
    r"coordinate .{0,95}(?:across|multiple)|verdeel .{0,100}(?:teams|contract)|"
    r"system boundaries|system design|ownership model|(?:design|sketch|propose|outline) (?:a |the )?(?:protocol|topology|data model|interface|architecture)|"
    r"should .{0,80}(?:live in|belong to|sit in|be owned by) .{0,70} or|(?:welke|wat is de) .{0,55}architectuur"
)
DATA_CONVERSION = (
    r"(?:turn|convert|normalize|split|break|expand) .{0,75}(?:into|to) (?:a|one|separate|multiple) (?:rows?|records?|tables?)|"
    r"(?:change|replace|convert|recalculate|update) .{0,32}(?:all|each|every) (?:saved|historical|stored|existing|archived) \w+|"
    r"(?:splits|zet|vervang|herbereken|reken|converteer|verdeel) .{0,40}(?:opgeslagen|bestaande|bewaarde|gearchiveerde) .{0,68}(?:op in|om naar|om en|door de|omzetten|omrekenen|naar \w+)|"
    r"(?:alle|elk\w*) (?:al )?(?:bewaarde|opgeslagen|historische) .{0,65}(?:om|door|overschrijven|herberekenen|omzetten)|"
    r"one (?:row|entry|record) (?:per|for each)|een (?:rij|record) per|koppeltabel\w*"
)
SCHEMA = (
    DATA_CONVERSION
    + "|"
    + (
        r"(?:convert|move|split|rewrite|transform|normalize|rekey) .{0,55}(?:existing|stored|old|legacy|historical) .{0,68}(?:rows?|records?|tables?|timestamps?|data|keys?|values?|columns?|database|sqlite|postgres\w*)|"
        r"(?:zet|verplaats|converteer|verdeel|normaliseer|splits|schrijf) .{0,60}(?:bestaande|opgeslagen|oude|historische) .{0,60}(?:om naar|rijen|records|tijdstempels?|velden|waardes?|waarden|tabellen?|kolom\w*|database|sqlite|postgres\w*|gegevens)|"
        r"(?:old|existing|legacy|stored|bestaande|oude|opgeslagen) .{0,60}(?:records|keys|data|gegevens|rijen|rows|tabellen|columns|kolommen|waarden).{0,70}(?:omzetten|convert\w*|verplaatsen|overzetten|herberekenen|backfill)|"
        r"(?:existing|bestaande) (?:rows|rijen|records).{0,50}(?:batch\w*|migr\w*|conver\w*|overzet\w*)|"
        r"(?:split\w*|samenvoeg\w*|combine\w*|add|voeg|remove|drop) .{0,60}(?:columns?|kolom(?:men)?|tabellen?|foreign key)"
    )
)
FAILURE = (
    r"slaat .{0,70} over|skips? (?:a|the|every|all)|komt .{0,45} dubbel|incorrect\w*|"
    r"deadlock\w*|exception\w*|traceback|stack trace\w*|stacktrace\w*|crash\w*|flaky|"
    r"unexpected(?:ly)?|fails?|failing|failure|misluk(?:t|ken)|intermittent(?:ly)?|repro|bleef hangen|blijft .{0,30}hangen|"
    r"soms .{0,50}(?:fout|vast|kwijt|dubbel)|ineens|ten onrechte|onterecht|verkeerd\w*|"
    r"duplicated|double[- ]count\w*|twice|dubbel|only happens|exception|stuk gegaan|loopt vast|klopt niet|"
    r"loses? .{0,26}(?:changes|data|updates)|out of sync|andere resultaten|lopen .{0,70} vast|"
    r"twee keer (?:opgeslagen|ingediend|verstuurd|verwerkt)|werkt (?:ineens |nog |soms )?niet|(?:doesn't|does not|won't) (?:work|start|load|open)|"
    r"onverwacht\w*|regression|regressie|reproduce(?:er|ren|d|s)?"
)
HARD = (
    r"intermittent\w*|occasionally|sometimes|under load|onder belasting|sporadisch|"
    r"eens in de|niet reproduceerbaar|race condition|deadlock\w*|tegelijk\w*|concurrent\w*|"
    r"multiple consumers|multiple workers|stack corruption|inconsistent state|"
    r"overlappende (?:taken|processen|jobs)|vastlopende (?:workers|processen|taken)|"
    r"concurren(?:t|cy)|gelijktijdige? (?:updates|taken|processen)|herstel na (?:een )?(?:crash|herstart)|"
    r"verschillende (?:totalen|resultaten|versies)|out.of.order|duplicate (?:events|deliveries)|lost updates?|"
    r"failover|out of sync|mixed.version|rolling upgrade|gemengde uitrol|backward compatibility|stale (?:files|updates)"
)
ROUTINE = (
    r"(?:run|execute|draai|voer) (?:just |alleen )?(?:(?:the|de|het|all|alle|existing|bestaande) ){0,3}"
    r"(?:\w+[ -]){0,3}(?:test(?:s|en|suite)?|lint(?:er)?|formatter|typecheck|checks?|go vet|eslint|pytest|vitest)|"
    r"(?:format|formatteer) (?:the |de |het )?(?:whole |entire |hele |volledige )?(?:project|repo\w*|codebase|code)|"
    r"(?:count|tel|zoek|find) .{0,58}(?:occurrences?|aantal|letterlijke tekst|exact string)|"
    r"(?:total number of|tel hoeveel|count) .{0,48}(?:files|lines|regels|bestanden)|"
    r"(?:hoeveel|how many) (?:bestanden|files)|trailing (?:spaces|whitespace)|spell check|"
    r"(?:translate|vertaal) (?:the |de |het )?(?:title|heading|sentence|word|label|titel|kop|zin|woord)|"
    r"(?:dry[ -]run|droge run) .{0,20}(?:existing|bestaande)"
)
TYPO = r"typos?|tikfout\w*|spelling|spelfout\w*|misspell\w*|gramma(?:r|tica)"
MULTI_VIEW = (
    r"mobile and desktop|desktop and mobile|mobiel en desktop|desktop en mobiel|"
    r"phones? and tablets?|telefoons? en tablets?|multiple (?:screens|pages|breakpoints)|"
    r"meerdere (?:pagina.s|schermen|breakpoints)|(?:redesign|herontwerp|restyle|bouw|rebuild|rework) .{0,100}"
    r"(?:screens|pages|schermen|pagina.s|flow|applicatie|app|website|opnieuw|proces|touch devices)"
)
INFRA = (
    r"(?:docker[ -])?compose (?:profile|service|stack|config\w*|bestand)|"
    r"cutover|draining|runbook|draaiboek|rollout|deployment|infrastructure|"
    r"(?:ci|build|pipeline)[ -](?:job|runner|artifacts?|cache)|github actions|dockerfile"
)
VISUAL_CUES = (
    r"(?:place|move|position|align|resize|restyle) .{0,45}(?:buttons?|banners?|icons?|tooltips?)|"
    r"(?:round\w*|square|softer|sharp|curved) .{0,35}(?:corners?|edges?|border\w*)|"
    r"(?:rounded|curved|dashed|dotted|solid) (?:borders?|outline|lines?|stroke|edges?)|"
    r"stippellijn\w*|streepjeslijn\w*|gestippeld\w*|lijndikte|randje\w*|(?:boven|onder|zij|scheur)rand\w*|"
    r"opvallen\w*|meer nadruk|meer contrast|stand out|prominent\w*|(?:accent|tekst|achtergrond)kleur\w*|"
    r"(?:grafiek|foto|illustratie|titel|chart|image|photo|heading|title) .{0,55}(?:fel|subtiel\w*|zacht\w*|rust\w*|faded|bold\w*|brighter|lighter|softer)|"
    r"print preview|afdrukvoorbeeld|afdrukweergave|drukproef|proefdruk|proof sheet|gutters?|column gap|grid gap|"
    r"kolomafstand|regelafstand|line height|grid layout|paginaverdeling|bijschriften?|beeldverhouding|"
    r"visual polish|art direction|brand identity|mock.?up|icon set|texture|borderradius|border radius|"
    r"kaartontwerp|kleurencontrast|esthetiek|aesthetic|typeface|design tokens?|page composition|"
    r"(?:nieuwe?|bouw|ontwerp|teken|herwerk|restyle|maak|ontwikkel|design|create|build|rebuild|new) .{0,52}(?:pagina|page|scherm|screen|landing|homepage|view|modal|dialog|checkout form|website|webapp|kaartweergave|formulier|web app)|"
    r"uitstraling|oogt|voelt .{0,34}(?:kaal|druk|rommelig|onrustig)|rustiger|"
    r"cluttered|crowded|legibility|whitespace|white space|visual weight|"
    r"brand(?:ing)?|polish (?:the )?(?:screen|dialog|header|form)|spacing|"
    r"rounded corners|afgeronde hoeken|schaduw|schermindeling|horizontaal|verticaal|"
    r"kleiner (?:op|maken)|donker(?:der)?|lichte modus|donkere modus|"
    r"responsive|breakpoints?|typograf\w*|overlaps? (?:the |on )?(?:screen|header|footer|title|text)|"
    r"visueel aantrekkelijk|lettergrootte|uitlijning|witruimte|marges?|margins?|favicon|cursor style"
)
FUNCTIONAL = (
    r"playwright|axe(?:-core)?|browser(?:test|tests)?|e2e|firefox|chrome|chromium|webkit|safari|end.to.end|"
    r"web (?:\w+ ){0,2}form|tabbladen|browser tabs?|form submission|"
    r"(?:click|klik|herlaad|reload) .{0,75}(?:page|tab|link|filter|webapp|pagina|dialog|tabblad)"
)
BROWSER_CHECK = r"verify|check|confirm|try|prober\w*|probeer|controle\w*|test\w*|doorloop|assert|run through|simulate|click|klik|herlaad|reload|play back|kijk of|ga na|open\w*|see whether"
ACTION = r"implement\w*|bouw|maak|wijzig|verander|repareer|patch|fix|apply|rewrite|modify|edit|repair|add|voeg|los .* op"
PROTECTED = (
    r"read.only|alleen lezen|alleen advies|zonder bestanden te wijzigen|"
    r"(?:geen (?:bestands|code)?wijzigingen|zonder wijzigingen|(?:wijzig|verander) niets)(?! (?:aan|in|op|voor|van) )|"
    r"(?:pas (?:nog )?niets aan|(?:nog )?niets (?:wijzigen|veranderen))(?! (?:aan|in|voor) )|"
    r"(?:no (?:code |file )?(?:edits|changes))(?! (?:to|in|for) )|"
    r"(?:do not|don['’]t) (?:edit|change|modify|write)(?=\s*(?:$|[.!,?]|(?:any |the )?(?:anything|files?|code|repository|workspace|sources?)\b))|"
    r"laat (?:alle |de )?(?:bestanden|broncode|code) (?:ongemoeid|ongewijzigd|staan|met rust)|"
    r"(?:no changes|niets aanpassen|geen aanpassingen)(?=\s*(?:$|[.!,?]))"
)
FOLLOW_ON_EDIT = (
    r"(?:and|en|ook|then|daarna|vervolgens|also) (?:ook |then )?(?:fix|correct|repareer|herstel|wijzig|"
    r"verander|edit|patch|pas|apply|migreer|migrate|implement\w*|modify|refactor\w*|update|add|voeg|bouw|"
    r"verbeter|improve|(?:write|maak|schrijf) (?!a summary|a report|a plan|een (?:samenvatting|rapport|overzicht|voorstel|\w*plan))\w+)"
)
PLAN_ONLY = (
    r"(?:only|just) (?:a )?(?:plan|proposal|advice|analysis)|(?:alleen|enkel) (?:een )?(?:plan|voorstel|analyse)|"
    r"(?:maak|schrijf|geef) (?:eerst )?een (?:(?:verbeter|actie|stappen)plan|(?:plan|voorstel|advies) (?:voor|om))|"
    r"(?:write|prepare|give me) (?:a )?(?:proposal|plan) (?:for|to)|"
    r"how (?:would|should|could|can) (?:i|we|you) refactor|hoe (?:zou|kan|kun) (?:ik|je|jij|we) .{0,80}refactor\w*"
)


def primary_refactor(text):
    """Keep the original action when later clauses describe required checks or reporting."""
    action = pattern(
        r"refactor\w*|herstructur\w*|restructure|reorgani[sz]\w*|op de schop"
    ).search(text)
    if not action:
        return False
    before = text[: action.start()]
    return not matches(
        before,
        r"no|not|never|don't|geen|niet|avoid|zonder|without|review\w*|audit|analyseer|onderzoek|explain|"
        r"wat|why|what|how|hoe|waar|where|which|welke|plan|voorstel|advice|proposal|document\w*|voorbeeld|example",
    )


def resolve(request, labels, semantic, certainty):
    """High precision action cues override isolated subject words. Visual requirements remain sticky."""
    functional = matches(request, FUNCTIONAL)
    lookup = matches(request, LOOKUP) and not matches(
        request,
        r"fix|(?:and|en|dan|then) (?:"
        + ACTION
        + r"|update|delete|verwijder|refactor|migrate)|pas .* aan|verander|wijzig|migreer",
    )
    code_style = matches(request, RESTRUCTURE) and matches(
        request, r"functie|methode|function|method|code"
    )
    visual = (
        "visual" in labels
        or matches(request, VISUAL_CUES)
        or (
            not functional
            and not lookup
            and not code_style
            and not matches(request, DOC)
            and semantic == "visual"
            and certainty >= 0.52
        )
    )
    if visual:
        return "visual"
    if matches(request, REVIEW) or "review" in labels:
        return "review"
    if lookup:
        return "discovery"
    if matches(request, SCHEMA) or "migration" in labels:
        return "migration"
    if semantic == "migration" and matches(
        request,
        r"fixtures?|(?:sample|training|demo|example|seed) data(?:set)?|"
        r"(?:voorbeeld|cursus|demo|test)data(?:set)?|voorbeeldgegevens",
    ):
        return "implementation"
    if "architecture" in labels or matches(request, ARCH):
        return "architecture"
    if matches(request, INFRA):
        return "infrastructure"
    if matches(request, SPEC):
        return "documentation"
    if functional and matches(request, BROWSER_CHECK) and not matches(request, FAILURE):
        return "testing"
    if matches(request, ANALYSIS) and not matches(request, FAILURE):
        return "research"
    if matches(request, DOC):
        return "documentation"
    if matches(request, RESTRUCTURE):
        return "refactor"
    if matches(
        request,
        r"(?:unit|integration|regression|deterministic|automated) (?:test|suite)s?|test suites?|testgevallen|unittests?",
    ) and not matches(request, r"flaky|fails?|failing|faalt|debug\w*|fix|broken"):
        return "testing"
    if matches(request, FAILURE) and not matches(
        request, r"test (?:the )?(?:failure|exception|error)|tests? for|tests? voor"
    ):
        return "debugging"
    if matches(
        request,
        r"wire .{0,85} (?:into|to|with)|hook .{0,70} up to|connect .{0,75} (?:to|with)|sluit .{0,64} aan op",
    ):
        return "integration"
    if (
        matches(request, r"breid .{0,64} uit met|extend .{0,64} (?:by|with|to)")
        and "debugging" not in labels
    ):
        return "implementation"
    category = (labels or ["implementation"])[0]
    if (
        category in ("discovery", "review", "research")
        and not matches(request, PROTECTED)
        and matches(
            request,
            r"(?:and|en|daarna|then|also|vervolgens) (?:ook )?(?:" + ACTION + r")",
        )
    ):
        return "implementation"
    # Weak one-word associations should not turn an explicit implementation into a migration.
    if semantic != "visual" and (
        (not labels and certainty >= 0.18)
        or (
            category == "implementation"
            and certainty >= 0.63
            and semantic
            in (
                "testing",
                "documentation",
                "performance",
                "debugging",
                "refactor",
                "research",
            )
        )
    ):
        return semantic
    return category
