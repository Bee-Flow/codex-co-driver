"""Fit a character n-gram nearest prototype classifier on parallel requests."""

import json
from pathlib import Path

pairs = {
    "refactor": "splits de factuurcode op|split the invoice logic into smaller functions|ontwar de kalendercode|untangle the calendar code|haal de logica uit het formulier|extract the form logic|verwijder duplicatie in de voorraadcode|remove duplication in inventory code|schoon de logcode op zonder gedragswijziging|clean up log code without changing behavior|maak de factuurcode modulair|modularize the invoice code|vereenvoudig de kalendercode zonder gedragswijziging|simplify calendar code without changing behavior",
    "build": "bouw een agenda|build a calendar|maak een nieuw formulier|create a new form|ontwikkel een voorraadapp|develop an inventory app|implementeer een nieuwe logger|implement a new logger",
    "change": "verander de kalenderkleur|change the calendar color|voeg een veld toe|add a field|verkort de factuurtitel|shorten the invoice title|pas de voorraad aan|adjust inventory",
    "fix": "repareer de kalender|repair the calendar|herstel de formulierfout|fix the form error|los de crash op|resolve the crash|zorg dat het log weer werkt|make the log work again",
    "research": "zoek uit waar de factuur blijft|find out where the invoice went|onderzoek de logs|investigate the logs|traceer de voorraad|trace inventory",
    "explain": "leg de factuur uit|explain the invoice|hoe werkt de agenda|how does the calendar work|licht het formulier toe|walk me through the form",
    "review": "beoordeel de kalender|review the calendar|kijk de factuur na|critique the invoice|geef feedback op het formulier|give feedback on the form",
    "test": "test de agenda|test the calendar|draai de tests|run the tests|probeer het formulier uit|exercise the form",
    "prompt": "schrijf een prompt voor de agenda|write a prompt for the calendar|maak een instructie voor de programmeur|draft instructions for the developer",
    "unknown": "wat nu|what now|misschien later|maybe later",
}
Path("G1/router/prototypes8g.json").write_text(
    json.dumps(
        {x: k for k, v in pairs.items() for x in v.split("|")}, sort_keys=True, indent=1
    )
)
