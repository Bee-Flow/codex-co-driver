"""Recognize visual output before choosing a model, never grant permission."""

import re

_SURFACE = re.compile(
    r"\b(?:games?|videogames?|spellen?|spel(?:letje)?|\w+(?:spel|game)|gameplay|"
    r"avatars?|characters?|personages?|scenes?|scènes?|widgets?|sprites?|canvas|"
    r"app(?:s|lication|licatie)?|websites?|interfaces?|kaartspel|simulator|wereld|mascot|mascotte)\b"
)
_MOTION = re.compile(
    r"\b(?:animat(?:e[ds]?|ing|ions?|ies?)|animeer|geanimeerd\w*|3d|2d|webgl|"
    r"three\.js|sprites?|pixel art|motion graphics|schaduwen|shaders?|particle effects?)\b"
)
_APPEARANCE = re.compile(
    r"\b(?:looks? like|feel(?:s)? like|lifelike|alive|levensecht\w*|leven(?:dig\w*)?|"
    r"uitzien|uitziet|uiterlijk|prachtig\w*|modern\w*|beautiful|stylish|realisti\w*|"
    r"mooie?|aesthetic|stunning|vloeiend\w*|bewegen\w*|sfeervol\w*)\b"
)
_INTERNAL = re.compile(
    r"\b(?:headless|cli|terminal|command[ -]line|opdrachtregel|zonder graphics|no graphics|logic only)\b"
)
_COMPONENT = re.compile(
    r"\b(?:protocol|engine|bot|algorithm|server|backend|api|move generator)\b"
)
_GAME = re.compile(r"\b(?:\w*games?|\w*spel|spelletje|spellen)\b")
_BUILD = re.compile(
    r"\b(?:build|make|develop|create|implement|design|maak|bouw|ontwikkel|ontwerp|herbouw|"
    r"bouwt|maakt|create a playable|playable|speelba\w*)\b"
)


def requires_design(request, action):
    if action in ("prompt", "explain") or not _SURFACE.search(request):
        return False
    if _INTERNAL.search(request):
        return False
    if _MOTION.search(request):
        return True
    # Distinguish a game server from a game with a server.
    component = _COMPONENT.search(request)
    game = _GAME.search(request)
    if component and not (
        game
        and game.end() < component.start()
        and re.search(
            r"\b(?:with|and|using|met|en|that|die)\b",
            request[game.end() : component.start()],
        )
    ):
        return False
    return bool(_APPEARANCE.search(request) or (game and _BUILD.search(request)))
