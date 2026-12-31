"""Small Dutch/English request grammar. No prediction participates in authority."""

from lexical6 import tokens

PRODUCT = {
    "app",
    "apps",
    "applicatie",
    "application",
    "applications",
    "webapp",
    "webapplicatie",
    "platform",
    "portal",
    "portaal",
    "website",
    "webshop",
    "webwinkel",
    "dashboard",
    "tool",
    "programma",
    "program",
    "game",
    "spel",
    "extension",
    "plugin",
    "dienst",
    "service",
}
BUILD = {
    "bouw",
    "bouwen",
    "bouwt",
    "ontwikkel",
    "ontwikkelen",
    "ontwikkelt",
    "maak",
    "maken",
    "maakt",
    "programmeer",
    "programmeren",
    "programmeert",
    "build",
    "create",
    "develop",
    "implement",
    "implementeer",
}
ARTIFACT = {
    "prompt",
    "prompts",
    "brief",
    "mail",
    "email",
    "tekst",
    "bericht",
    "gedicht",
    "samenvatting",
    "verhaal",
    "antwoord",
    "voorstel",
    "stappenplan",
    "planning",
    "roadmap",
    "poem",
    "story",
    "letter",
    "proposal",
    "reply",
    "summary",
    "checklist",
    "afvinklijstje",
    "paragraph",
    "memo",
    "message",
    "newsletter",
    "slogan",
    "blog",
    "artikel",
    "article",
    "betoog",
    "paragraaf",
    "suggestie",
    "advies",
    "speech",
}
SOURCE = {
    "file",
    "bestand",
    "repository",
    "repo",
    "codebase",
    "module",
    "template",
    "sjabloon",
    "component",
    "editor",
    "invoerveld",
    "handler",
    "builder",
    "generator",
    "database",
    "tabel",
    "files",
    "bestanden",
    "tests",
    "test",
    "endpoint",
    "api",
    "functie",
    "function",
    "screen",
    "scherm",
}
REQUEST = {
    "kun",
    "kan",
    "wil",
    "zou",
    "willen",
    "could",
    "can",
    "would",
    "will",
    "please",
    "graag",
}
DISCOURSE = {
    "alleen",
    "enkel",
    "uitsluitend",
    "niet",
    "geen",
    "nooit",
    "niets",
    "niks",
    "zonder",
    "tenzij",
    "als",
    "voorbeeld",
    "stel",
    "advies",
    "uitleg",
    "waarom",
    "hoe",
    "bespreken",
    "uitleggen",
    "voordat",
    "eerst",
    "later",
    "straks",
    "only",
    "never",
    "without",
    "not",
    "no",
    "unless",
    "if",
    "how",
    "why",
    "example",
    "explain",
    "suggest",
    "consider",
    "whether",
    "before",
}
PARTICLES = {
    "voer": "door",
    "pas": "aan",
    "voeg": "toe",
    "los": "op",
    "werk": "bij",
    "breng": "aan",
}
# A second-person predicate under an explicit request may be clause-final.
STEMS = {
    "bouw",
    "maak",
    "ontwikkel",
    "programmeer",
    "schrijf",
    "implementeer",
    "wijzig",
    "verbeter",
    "herstel",
    "repareer",
    "verwijder",
    "verander",
    "vervang",
    "installeer",
    "integreer",
    "optimaliseer",
    "corrigeer",
    "genereer",
}

TARGET = {
    "interface",
    "menu",
    "layout",
    "schermen",
    "parser",
    "renderer",
    "code",
    "software",
    "settings",
    "configuratie",
    "instellingen",
    "knop",
    "button",
    "field",
    "veld",
    "invoice",
    "factuur",
    "formulier",
    "form",
    "query",
    "pagina",
    "page",
    "vertalingen",
    "imports",
    "workflow",
    "plugin",
    "migratie",
    "migration",
    "fout",
    "foutje",
    "bug",
    "bugs",
    "probleem",
    "problemen",
    "improvements",
    "verbeteringen",
    "wijzigingen",
    "oplossing",
    "fix",
    "patch",
    "changes",
    "fixes",
    "verbeterpunten",
    "aanpassingen",
}


def frame(clause):
    ws = tokens(clause)
    if not ws:
        return None
    if len(ws) > 100:
        return None
    ws = [
        t for t in ws if t not in ("graag", "please", "alsjeblieft", "even", "eventjes")
    ]
    if not ws:
        return None
    if ws[0] in REQUEST:
        ws = ws[1:]
        if ws and ws[0] in ("je", "jij", "u", "you"):
            ws = ws[1:]
    while ws and ws[0] in (
        "dan",
        "nu",
        "ook",
        "please",
        "meteen",
        "gelijk",
        "eerst",
        "alvast",
    ):
        ws = ws[1:]
    if not ws:
        return None
    if ws[0] in ("outline", "schets", "summarize", "vat"):
        return "compose"
    w = set(ws)
    if (
        w & ARTIFACT
        and not w & SOURCE
        and (
            not w & PRODUCT
            or "prompt" in w
            or ws[0] in ("write", "draft", "schrijf", "compose", "give", "geef")
        )
        and (
            w
            & (
                BUILD
                | {
                    "write",
                    "draft",
                    "compose",
                    "give",
                    "schrijf",
                    "geef",
                    "formuleer",
                    "stel",
                    "opstellen",
                    "schrijven",
                }
            )
        )
    ):
        if "prompt" in w or "prompts" in w:
            return "prompt"
        return "compose"
    if w & (
        DISCOURSE
        | {
            "zodra",
            "mits",
            "nadat",
            "totdat",
            "when",
            "once",
            "until",
            "pending",
            "tenzij",
            "pas",
            "wanneer",
        }
    ):
        return None
    if (
        len(ws) >= 5
        and ws[0] in ("ik", "we", "wij")
        and ws[1] in ("wil", "will", "willen", "wens")
        and ws[2] == "dat"
        and ws[3] in ("je", "jij", "u")
    ):
        obj = ws[4:]
        if any(
            t
            in ("of", "zou", "kunt", "kan", "moet", "mag", "wilt", "voorbeeld", "vraag")
            for t in obj[:4]
        ):
            return None
        for i, t in enumerate(obj):
            if t in (
                "om",
                "die",
                "dat",
                "waarmee",
                "waar",
                "of",
                "zodat",
                "waardoor",
                "waarop",
                "wanneer",
            ):
                break
            if (
                i >= 1
                and set(obj[:i]) & (PRODUCT | SOURCE | TARGET)
                and (t in STEMS or (t.endswith("t") and t[:-1] in STEMS))
            ):
                # Free-form trailing text can change the force of the request.
                if i + 1 < len(obj) and obj[i + 1] not in (
                    "die",
                    "dat",
                    "waarmee",
                    "waar",
                    "waarin",
                    "voor",
                    "met",
                    "zodat",
                ):
                    return None
                return "direct"
    if (
        len(ws) > 2
        and w & (TARGET | SOURCE | PRODUCT)
        and ws[0] in PARTICLES
        and PARTICLES[ws[0]] == ws[-1]
    ):
        return "direct"
    if (
        len(ws) > 2
        and ws[0] == "apply"
        and ws[-1] in ("fixes", "changes", "improvements", "patch", "recommendations")
    ):
        return "direct"
    if (
        len(ws) > 2
        and ws[0] in ("build", "create", "develop", "bouw", "ontwikkel", "maak")
        and w & PRODUCT
    ):
        return "direct"
    return None


def greenfield(text):
    ws = tokens(text)
    for i, t in enumerate(ws):
        if (
            (
                t in PRODUCT
                or (
                    t.endswith(("app", "applicatie", "platform", "portaal"))
                    and len(t) > 6
                )
            )
            and i
            and ws[i - 1]
            in (
                "een",
                "an",
                "a",
                "nieuwe",
                "nieuw",
                "new",
                "complete",
                "volledige",
                "fresh",
                "entire",
            )
        ) and (set(ws[max(0, i - 3) : i]) & BUILD or set(ws[i + 1 : i + 3]) & BUILD):
            return True
    return False


def prohibition(text):
    """Recognize negated operations and protected objects across modifiers."""
    ws = tokens(text)
    for i, word in enumerate(ws):
        tail = set(ws[i + 1 : i + 8])
        if word in {"wacht", "wait", "hold", "pauzeer", "uitstellen", "postpone"} and (
            not tail
            or tail
            & {
                "off",
                "until",
                "for",
                "nog",
                "tot",
                "op",
                "even",
                "goedkeuring",
                "toestemming",
                "approval",
            }
        ):
            return True
        if word in {
            "pas",
            "na",
            "after",
            "until",
            "pending",
            "zodra",
            "nadat",
            "als",
            "once",
            "when",
            "if",
            "mits",
            "eerst",
            "first",
            "await",
        } and tail & {
            "toestemming",
            "akkoord",
            "bevestiging",
            "goedkeuring",
            "approval",
            "confirmation",
            "consent",
            "approve",
            "confirm",
        }:
            return True
    resources = {
        "file",
        "files",
        "bestand",
        "bestanden",
        "bestandenboom",
        "broncode",
        "code",
        "repository",
        "repo",
        "workspace",
        "worktree",
        "project",
        "schijf",
        "disk",
        "filesystem",
    }
    negatives = {
        "geen",
        "nooit",
        "niets",
        "niks",
        "nergens",
        "not",
        "never",
        "no",
        "without",
        "zonder",
        "don't",
        "niet",
    }
    for i, word in enumerate(ws):
        if word in negatives or (word == "don" and ws[i + 1 : i + 2] == ["t"]):
            tail = set(ws[i + 1 : i + 7])
            if word in ("without", "zonder") and not tail & {
                "write",
                "writing",
                "editing",
                "changing",
                "touching",
                "modifying",
                "altering",
                "edits",
                "wijzigen",
                "aanpassen",
                "bewerken",
                "schrijven",
                "veranderen",
            }:
                continue
            if tail & resources:
                return True
        if word in resources and set(ws[i + 1 : i + 5]) & {
            "ongemoeid",
            "ongewijzigd",
            "untouched",
            "onveranderd",
            "unchanged",
            "intact",
        }:
            return True
    return False
