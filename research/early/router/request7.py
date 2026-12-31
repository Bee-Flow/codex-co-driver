"""Small compositional request frames. Never reads model predictions or prior replies."""

import itertools
import re

from frames6 import ARTIFACT, PRODUCT, SOURCE, STEMS, TARGET, tokens

# Keep clause dependencies in coordinated questions. A requested capability,
# a conjugated operation, and a requested response have different objects.
OBJECTS = PRODUCT | SOURCE | TARGET
UNRESOLVED = {
    "if",
    "als",
    "indien",
    "wanneer",
    "zodra",
    "mits",
    "tenzij",
    "misschien",
    "might",
    "maybe",
    "zou",
    "voorstel",
    "uitleg",
    "advies",
    "voorbeeld",
    "alleen",
    "uitsluitend",
    "enkel",
    "zonder",
    "later",
    "straks",
    "eerst",
    "voorlopig",
    "niet",
    "geen",
    "niks",
    "niets",
    "nooit",
    "toestemming",
    "bevestiging",
    "akkoord",
    "ongemoeid",
    "ongewijzigd",
    "onveranderd",
    "hetzelfde",
    "behouden",
    "blijft",
}
VERBS = STEMS | {
    "aanpas",
    "aanpass",
    "verhelp",
    "oplos",
    "toevoeg",
    "bijwerk",
    "doorvoer",
    "uitbreid",
}
DIAGNOSE = {
    "onderzoek",
    "onderzoeken",
    "onderzoekt",
    "uitzoeken",
    "uitzoekt",
    "achterhalen",
    "achterhaalt",
    "nalopen",
    "nagaan",
    "achterhaal",
    "analyseer",
    "analyseren",
    "analyseert",
    "bekijken",
    "bekijkt",
}
RESPONSES = ARTIFACT | {
    "instructie",
    "instructies",
    "instructions",
    "instruction",
    "briefing",
    "handleiding",
}


def frame(text):
    ws = tokens(text)
    if not ws or len(ws) > 90:
        return None
    w = set(ws)
    if w & {
        "schrijf",
        "geef",
        "formuleer",
        "draft",
        "compose",
        "write",
        "produce",
    } and (
        w & (RESPONSES - ARTIFACT)
        and w & {"voor", "for", "om", "to"}
        and not w & {"bestand", "file", "files", "bestanden"}
    ):
        return "brief"
    if (
        w & {"estimate", "inschatten", "schatten", "ramen", "nagaan", "hoeveel"}
        and w & {"tijd", "werk", "moeite", "kosten", "hours", "effort", "time", "cost"}
        and w & {"om", "zou", "would", "to"}
    ):
        return "estimate"
    if (
        w & {"bestanden", "bestand", "code", "project", "repo", "app"}
        and "laat" in w
        and "zoals" in w
        and w & {"zijn", "is", "staan"}
    ):
        return "preserve"
    if w & UNRESOLVED or w & RESPONSES or re.search(r"[;:,\n]|[.!?]\s+\w", text):
        return None
    directed = ws[:2] in (
        ["kan", "je"],
        ["kun", "je"],
        ["wil", "je"],
        ["kunt", "u"],
    ) or ws[:4] in (["ik", "wil", "dat", "je"], ["wij", "willen", "dat", "je"])
    if ws[:2] in (["kan", "je"], ["kun", "je"], ["wil", "je"], ["kunt", "u"]):
        ws = ws[2:]
    if ws[:4] in (["ik", "wil", "dat", "je"], ["wij", "willen", "dat", "je"]):
        ws = ws[4:]
    if not ws:
        return None
    if ws[:2] == ["zorg", "ervoor"]:
        ws = ws[:1] + ws[2:]
    if (
        ws[:2] == ["zorg", "dat"]
        and w & OBJECTS
        and ws[2:3] in (["ik"], ["we"], ["wij"], ["gebruikers"])
        and not w
        & {
            "hoe",
            "waarom",
            "welke",
            "of",
            "wat",
            "waar",
            "waarmee",
            "begrijp",
            "weet",
            "leer",
            "snap",
            "uitleggen",
            "zien",
            "lezen",
            "begrijpen",
            "leren",
        }
        and ws.count("dat") == 1
        and w & {"kan", "kunnen"}
        and any(t.endswith("en") and len(t) > 5 for t in ws[3:])
    ):
        return "capability"

    def operation(t):
        return (
            t in VERBS
            or (t.endswith("t") and t[:-1] in VERBS)
            or (t.endswith("en") and t[:-2] in VERBS)
        )

    if directed and "en" in ws:
        j = ws.index("en")
        before, after = ws[:j], ws[j + 1 :]
        if (
            before
            and (before[0] in DIAGNOSE or before[-1] in DIAGNOSE)
            and not set(before) & {"hoe", "of", "wat", "welke"}
            and after
            and operation(after[-1])
            and set(after) & (OBJECTS | {"dit", "dat", "het"})
            and not set(after)
            & {
                "of",
                "hoe",
                "waarom",
                "om",
                "te",
                "zou",
                "moet",
                "kan",
                "kunnen",
                "kunt",
            }
        ):
            return "remedy"
    if (
        directed
        and ws[0] in {"de", "het", "mijn", "onze", "deze", "dit"}
        and w & OBJECTS
        and not w & {"hoe", "waarom", "of", "moet", "mag", "zou"}
    ):
        for i, t in enumerate(ws):
            if t in {"om", "te", "die", "dat", "waarmee"}:
                break
            if (
                operation(t)
                and set(ws[:i]) & OBJECTS
                and ws[i + 1 : i + 2] in ([], ["dat"], ["zodat"], ["voor"], ["met"])
            ):
                return "capability"
    return None


def limits(text):
    return sorted(
        {
            label
            for clause in re.split(r"[.;!?\n]+", text)
            for label in _limits_clause(clause)
        }
    )


def _limits_clause(text):
    ws = tokens(text)
    result = []
    for i, word in enumerate(ws):
        if word in {
            "geen",
            "niet",
            "no",
            "never",
            "not",
            "zonder",
            "without",
            "don",
            "nooit",
        }:
            tail = ws[i + 1 : i + 6]
            if word in ("niet", "nooit") and i and ws[i - 1] not in ("en", "of"):
                tail = [ws[i - 1], *tail]
            for label, verbs in (
                ("commit", ("commit", "push")),
                ("deployment", ("deploy", "uitrol", "publiceer", "publish")),
                ("deletion", ("delet", "remov", "verwijder", "wis")),
            ):
                if any(v.startswith(verbs) for v in tail):
                    result.append(label)
    return sorted(set(result))


def exclusive_response(text):
    """Bidirectional exclusivity attached to the delivery channel."""
    words = tokens(text)
    channels = {
        "reply",
        "response",
        "answer",
        "text",
        "chat",
        "antwoord",
        "reactie",
        "terugkoppeling",
        "uitleg",
        "advies",
        "bevindingen",
        "instructie",
        "instructies",
    }
    return any(
        {a, b} & channels
        and {a, b} & {"only", "solely", "alleen", "uitsluitend", "enkel"}
        for a, b in itertools.pairwise(words)
    )


def protected_object(text):
    """Check both SOV and SVO word orders inside each contrastive clause."""
    objects = {
        "code",
        "workspace",
        "broncode",
        "bestand",
        "bestanden",
        "file",
        "files",
        "repo",
        "repository",
        "bestandsboom",
        "project",
    }
    negate = {
        "niet",
        "nooit",
        "niks",
        "niets",
        "geen",
        "never",
        "not",
        "no",
        "without",
        "zonder",
    }
    for clause in re.split(r"[.;!?\n]|\b(?:maar|but)\b", text):
        ws = tokens(clause)
        for i, word in enumerate(ws):
            if word not in objects:
                continue
            tail = set(ws[i + 1 : i + 6])
            if tail & negate and (
                tail
                & {
                    "aan",
                    "veranderen",
                    "wijzigen",
                    "aanpassen",
                    "bewerken",
                    "opslaan",
                    "verwijderen",
                    "schrijven",
                    "aangeraakt",
                    "gewijzigd",
                    "veranderd",
                    "bewerkt",
                    "aanraken",
                    "touch",
                    "modified",
                    "changed",
                    "touched",
                    "edited",
                    "written",
                }
                or set(ws[max(0, i - 5) : i])
                & {
                    "wijzig",
                    "verander",
                    "bewerk",
                    "herschrijf",
                    "raak",
                    "verwijder",
                    "laat",
                }
            ):
                return True
    return False
