"""Bilingual task analysis and capability-constrained policy. Never executes project code."""

import json
import re
import time
from pathlib import Path

import capacity
import decide8c as dc
import goals
import history
import policy
import registry
import request8
import scope
import semantic6
from capacity import width
from intent import (
    DATA_CONVERSION,
    FOLLOW_ON_EDIT,
    FUNCTIONAL,
    HARD,
    MULTI_VIEW,
    PLAN_ONLY,
    PROTECTED,
    RESTRUCTURE,
    ROUTINE,
    SCHEMA,
    SPEC,
    TYPO,
    matches,
    pattern,
    primary_refactor,
    resolve,
)
from semantic import classify

MODES = ["auto", "eco", "fast", "quality", "persistent", "refactor", "research"]
PROFILES = {
    "architect": "Define boundaries, failure cases and compatibility before implementation.",
    "orchestrator": "Own scope, dependencies, integrated verification and delivery. Delegate only independent units.",
    "researcher": "Check first-party evidence and counterexamples. Summarize findings and uncertainty.",
    "scout": "Locate relevant files, owners, tests and entry points. Read only.",
    "engineer": "Implement the smallest maintainable change and verify behavior through normal entry points.",
    "refactorer": "Establish a baseline, freeze public contracts, transform small slices and compare results.",
    "typescript": "Track public types and references across packages. Use the pinned compiler and check generated APIs.",
    "javascript": "Check module format, runtime behavior and async failure paths with the project runner.",
    "go": "Resolve module and references with gopls. Check package diagnostics, tests and relevant vet checks.",
    "python": "Use the project interpreter and verify imports, typing and targeted pytest cases.",
    "rust": "Honor pinned toolchains and features. Check ownership, errors, tests and required doctests.",
    "cpp": "Honor the build preset and Qt lifetime rules. Check ABI boundaries and focused native tests.",
    "postgresql": "Use isolated data on the required PostgreSQL version. Verify locks, rollback and transaction boundaries.",
    "sqlite": "Exercise fixtures and schema changes on an isolated copy. Verify integrity and foreign keys.",
    "migration": "Check backward compatibility, data preservation, rollback, idempotency and partial failures.",
    "frontend": "Follow project components and tokens. Verify responsive behavior, accessibility and interaction states.",
    "designer": "Define hierarchy and interaction states. Inspect phone and desktop results against the brief.",
    "css": "Check cascade, component scope, tokens, breakpoints and visible regressions.",
    "browser": "Use isolated fixtures and repeatable browser assertions. Verify real user paths.",
    "tester": "Reproduce first, cover failure paths, and verify both the new case and required suite.",
    "performance": "Compare like-for-like runs with equal resources. Measure first and check correctness after changes.",
    "infra": "Inspect pinned builds, service boundaries, rollback and reproducibility. Respect deployment approvals.",
    "writer": "Use verified names and examples for the intended reader. Check commands and links.",
    "reviewer": "Fresh read-only review of the exact revision. Return concrete findings with evidence.",
    "integrator": "Reconcile contracts and generated output. Test combined behavior and compatibility.",
}
LANGUAGES = {
    "typescript": r"typescript|tsx?|tsconfig|vitest|ts-morph",
    "javascript": r"javascript|jsx?|node(?:\.js)?|npm|esm",
    "go": r"golang|gopls|go\.mod|gofmt|go (?=code|test|service|module|package|functie|function|api|backend|server|tool|client|programma|compiler|benchmark)|(?<=\.)go|(?<=in )go|(?<=met )go",
    "python": r"python\d*|pytest|ruff|mypy|py|django|fastapi|hypothesis",
    "rust": r"rust|rustup|rs|cargo|nextest",
    "cpp": r"c\+\+|cpp|qt[56]?|clazy|cmake|hpp",
    "css": r"css|scss|tailwind(?:css)?|stylelint|stylesheet",
    "postgresql": r"postgres(?:ql)?|pgbot|pgvector|pglite",
    "sqlite": r"sqlite3?|sqlite3def",
    "sql": r"sql|ddl|sqlc",
    "wasm": r"wasm|webassembly|binaryen",
}
RULES = {
    "visual": r"visual(?:ly|e|iseren)?|visueel|visuele|frontend|front-end|ui|ux|ux-design|css|scss|tailwind(?:css)?|lay-?out|wireframe|redesign|responsive|typograph\w*|typografie|kleur\w*|screenshot\w*|pixel(?:[- ]perfect|match|afstand)?|dark mode|dashboard|landing ?page|landingspagina|webdesign|mockups?|logo|paginaontwerp|interface design|styling|stijlblad|vormgeving|grafisch|button design|redesign|knop\w*|scherm(?:en)?|websites?|webpagina\w*|figma|(?:pagina|page|menu|app|site|venster|interface|form(?:ulier)?) .{0,32}(?:mooier|fraaier|strakker|moderner|opmaken|restylen|redesign|look better|prettier)|(?:verbeter|verfraai|vernieuw|restyle|polish) (?:de |het |the )?(?:uitstraling|vormgeving|pagina|interface|page)|opmaak|uitlijning|het uiterlijk|spacing|homepage|home page|startpagina|achtergrond(?:kleur|afbeelding|en)?|background colo(?:u)?r|colo(?:u)?rs?|contrast|navigatiebalk|navbar|navigation bar|visual hierarchy|visuele hiërarchie|primary action|empty state|lege toestand|uitlijnen|uitgelijnd|leesbaarder|herontwerp|ico(?:o?n|nen|ns)|iconography|toolbar|align(?:ment)?|vetgedrukt|lettertype|font(?:s)?|afbeelding(?:en)?|typestyle|kleur(en)?palet|huisstijl|padding|look and feel|visuele controle",
    "review": r"review(?:er|s|en)?|pull request|beoordeel|codebeoordeling|pr review|second opinion|inspect.*diff|audit|onder de loep|doorlichten|nakijken|van voor tot achter na",
    "migration": r"migrat\w*|migreer|backfill|alter table|schemawijzig\w*|schema change\w*|data conversie",
    "architecture": r"architect\w*|system design|ontwerp.*(?:systeem|modulegrenzen|service|platform|contract)|design.*(?:system|boundaries|platform|protocol|service)|module boundaries|boundaries between|adr",
    "refactor": r"refactor\w*|herstructur\w*|ontdubbel\w*|deduplicat\w*|rename|hernoem|extract.*(?:class|module|function)|split (?:up |out )?(?:the )?(?:monolith|module|class)|splits\w*|codemod|op de schop|onder handen nemen|reorgani[sz]\w*|restructure|modulegrenzen|dubbelingen",
    "documentation": r"documentation|documentatie|readme|handleiding|docs?|changelog|release notes|documenteer|document the|user guide|handboek|schrijf.*uitleg",
    "debugging": r"debug\w*|bug\w*|crash\w*|faalt|falen|broken|hangt|hangs|fix(?:es)?|los .* op|defect|reproduce(?:er|ren|d|s)?|race condition|flaky|timeout|exception|stacktrace|regression|regressie|foutmelding|diagnos\w*|root cause",
    "performance": r"performance|prestaties|benchmark\w*|latency|faster|sneller|traag|slow|geheugengebruik|throughput|optimaliseer|optimi[sz]\w*|profil\w*|cpu-?gebruik",
    "testing": r"tests?|testcase\w*|testdekking|coverage|unit ?tests?|pytest|vitest|test suite|end.to.end|playwright|axe-core|controleer.*werking|test(en|suite)\b",
    "infrastructure": r"docker\w*|kubernetes|k8s|pipeline\w*|ci/cd|github actions|ci|infra\w*|deploy\w*|build system|helm",
    "integration": r"integra(?:te|tion|tie|ties|ting)|integreer|koppel\w*|contract sync|cross.service|synchronis\w*",
    "discovery": r"locate|where (?:is|are|does)|find (?:all|the|which|references|where)|zoek|waar (?:staat|wordt|zit|vind)|toon (?:de |alle )?(?:bestanden|logs)|which files|welke bestanden|list (?:all|the)|summari[sz]e.*logs|vat.*logs.*samen",
    "research": r"research|onderzoek|investigate|compare|vergelijk|explain|leg .*uit|evaluate|analyseer|analy[sz]e|why|waarom|uitzoeken",
    "implementation": r"implement\w*|build|create|add|schrijf|maak|bouw|voeg|write|update|wijzig|pas .* aan|support|ontwikkel",
}
ROLES = {
    "architecture": "architect",
    "research": "researcher",
    "review": "reviewer",
    "discovery": "scout",
    "refactor": "refactorer",
    "debugging": "engineer",
    "testing": "tester",
    "performance": "performance",
    "migration": "migration",
    "infrastructure": "infra",
    "integration": "integrator",
    "documentation": "writer",
    "visual": "frontend",
}
VISUAL_ROLES = {"designer", "css", "frontend"}
RISK = r"auth(?:entication|orization)?|autorisatie|permissions?|tenant\w*|privacy|betalingen|payments?|credentials?|security|beveiliging|productie|production|destruct\w*|rollback|data loss|dataverlies|delete data|drop table|integrity|data.integriteit|shared contracts?|gedeelde contract\w*|concurrency|corrupt\w*|deadlock\w*|locking|cutover|live traffic|draaiende omgeving|disaster recovery"
LARGE = (
    r"large.scale|grootschalig\w*|hele app|all packages|alle pakketten|"
    r"(?:multiple|several|meerdere|verschillende) (?:services|modules|packages|pakketten|apps|diensten)|"
    r"system.wide|entire platform|cross.service|end.to.end|[1-9]\d+ (?:files|bestanden)|"
    r"shared library|gedeelde bibliotheek|across (?:the |several )?(?:cli|apps|packages|modules)|"
    r"alle (?:drie |vier )?(?:apps|services|pakketten)"
)


def index_hint(root):
    """Read only the fixed Git index header. Sparse and split indexes can undercount."""
    index = root / ".git/index"
    try:
        if not index.is_file() or index.is_symlink():
            return None
        with index.open("rb", buffering=0) as f:
            header = f.read(12)
        if (
            len(header) == 12
            and header[:4] == b"DIRC"
            and int.from_bytes(header[4:8]) in (2, 3, 4)
        ):
            return int.from_bytes(header[8:])
    except OSError:
        pass
    return None


def project_info(cwd):
    """Bounded manifest checks only. Test-file presence is a hint, never a coverage measurement."""
    roots = [cwd, *cwd.parents][:6]
    for index, folder in enumerate(roots):
        if (folder / ".git").exists() or folder == Path.home():
            roots = roots[: index + 1]
            break
    hints = {
        "go.mod": "go",
        "go.work": "go",
        "pyproject.toml": "python",
        "Cargo.toml": "rust",
        "CMakeLists.txt": "cpp",
        "tsconfig.json": "typescript",
        "package.json": "javascript",
    }
    languages = []
    tests = False
    bee = False
    for folder in roots:
        if folder == Path.home():
            break
        found = [lang for name, lang in hints.items() if (folder / name).is_file()]
        if found and not languages:
            languages = found
        bee |= folder == Path.home() / "Projects/Bee-Flow" or (
            (folder / "server").is_dir()
            and (folder / "agent-hub").is_dir()
            and (folder / "bf-check").exists()
        )
        tests |= any(
            (folder / item).exists()
            for item in ("tests", "test", "e2e", "pytest.ini", "vitest.config.ts")
        )
        if not tests:
            try:
                from itertools import islice

                tests = any(
                    re.search(r"_test\.go$|\.test\.|\.spec\.|^test_.*\.py$", item.name)
                    for item in islice(folder.iterdir(), 180)
                )
            except OSError:
                pass
    if (roots[-1] / ".git").is_file():
        try:
            with (roots[-1] / ".git").open() as meta:
                bee |= meta.readline(2048).startswith(
                    "gitdir: " + str(Path.home() / "Projects/Bee-Flow/.git/worktrees/")
                )
        except (OSError, UnicodeError):
            pass
    kind = (
        "bee-flow"
        if bee
        else "mixed"
        if len(languages) > 1 and set(languages) != {"javascript", "typescript"}
        else (languages or ["general"])[0]
    )
    return {
        "project": kind,
        "languages": languages,
        "test_evidence": "present" if tests else "unknown",
        "index_entries": index_hint(roots[-1]),
    }


def analyze(text, project, context=None, *, parsed=None):
    if not text.strip():
        raise ValueError("A task is required")
    parsed = parsed or policy.parse(text, context)
    text = parsed["text"]
    request = (
        text if len(text) <= 16000 else text[:12000] + " " + text[-4000:]
    ).casefold()
    protected = parsed["explicit_read"]
    request = pattern(PROTECTED).sub(" ", request)
    _, _, feedback, feedback_only = scope.preferences(request)
    solo, requested_count = parsed["solo"], parsed["requested_helpers"]
    feedback_only |= parsed["feedback_only"]
    labels = [key for key, regex in RULES.items() if matches(request, regex)]
    if (
        "visual" in labels
        and "leesbaarder" in request
        and matches(request, RESTRUCTURE)
        and not matches(request.replace("leesbaarder", ""), RULES["visual"])
    ):
        labels.remove("visual")
    langs = [key for key, regex in LANGUAGES.items() if matches(request, regex)]
    if (
        "Go" in text.split() or re.search(r"\bGo[,.?!:;-]", text)
    ) and "go" not in langs:
        langs.append("go")
    if not langs:
        langs = project["languages"][:2]
    semantic, certainty = classify(request)
    shadow = {}
    if certainty < 0.5:
        try:
            from ml_runtime import predict

            shadow = predict(request)
            if shadow.get("active") and shadow["confidence"] >= 0.8:
                semantic, certainty = shadow["intent"], shadow["confidence"]
        except (ImportError, KeyError, OSError, ValueError, TypeError):
            shadow = {}
    category = resolve(request, labels, semantic, certainty)
    if parsed["action"] == "prompt":
        category = "documentation"
    elif parsed["action"] == "explain" and category in ("implementation", "refactor"):
        category = "research"
    elif parsed["action"] == "review" and parsed["followup"]:
        category = "review"
    elif parsed["action"] == "confirm" and parsed["prior_category"] in RULES:
        category = parsed["prior_category"]
    direct = scope.project_wide(request)
    wide = direct or scope.covers_project(request)
    additional_edits = matches(request, FOLLOW_ON_EDIT)
    feedback_only = feedback_only and not additional_edits
    advice = (
        matches(
            request,
            r"^\s*(?:wat (?:betekent|is|zijn)|what (?:is|are|does)|hoe werkt|is het (?:verstandig|zinvol|mogelijk)|should (?:we|i)|how (?:can|do) (?:i|we)|hoe (?:kan|moet) ik)",
        )
        and not additional_edits
    )
    planning = (matches(request, PLAN_ONLY) or advice) and not additional_edits
    missing_target = (
        "refactor" in labels and not wide and scope.unspecified_refactor(request)
    )
    first_refactor = (wide or missing_target or feedback) and primary_refactor(
        scope.instructions(request)
    )
    routine = matches(request, ROUTINE) and not (
        additional_edits or first_refactor or matches(request, SCHEMA)
    )
    typo = matches(request, TYPO) and not matches(request, SCHEMA)
    if category != "visual":
        if feedback_only:
            category = "review"
        elif first_refactor and not planning:
            category = "refactor"
        elif (
            direct
            and matches(request, r"analy[sz]e|analyseer|analyseren|onderzoek\w*")
            and category in ("implementation", "discovery", "testing")
        ):
            category = "research"
        elif (
            wide
            and category == "discovery"
            and matches(
                request,
                r"problemen|knelpunten|issues|bottlenecks|design flaws|ontwerpfouten",
            )
        ):
            category = "review"
        elif typo and "documentation" in labels:
            category = "documentation"
        elif routine and matches(
            request,
            r"occurrences?|letterlijke tekst|exact string|tel hoeveel|total number of|count",
        ):
            category = "discovery"
        elif (
            wide
            and category == "testing"
            and matches(
                request,
                r"(?:haal|verwijder|remove|replace|vervang|introduce|implementeer|implement) .{0,100}(?:overal|throughout|across|uit alle|in alle)",
            )
        ):
            category = "implementation"
        elif routine and "testing" in labels:
            category = "testing"
        elif (
            wide
            and category == "documentation"
            and matches(
                request,
                r"introduce|implement|implementeer|voer .{0,110} in|replace|vervang|roll out",
            )
        ):
            category = "implementation"
        elif wide and matches(
            request,
            r"(?:controleer|scan|inspect|check) .{0,65}(?:repo\w*|project|codebase) (?:for|op)",
        ):
            category = "review"
    if (
        wide
        and category == "implementation"
        and matches(
            request,
            r"clean up|opruimen|verbeter|moderni[sz]\w+|reorgani[sz]\w+|restructure|simplify|vereenvoudig",
        )
    ):
        category = "refactor"
    if (
        category in ("review", "research", "discovery")
        and additional_edits
        and not protected
    ):
        category = (
            "debugging"
            if matches(request, r"fix|correct|herstel|repareer|repair")
            else "implementation"
        )
    if category != "visual":
        category = goals.deliverable(category, parsed)
    category, greenfield, concept = semantic6.analyze(category, parsed)
    evidence = parsed.get("request8")
    if evidence in ROLES and category not in {"visual", "architecture", "migration"}:
        category = evidence
    import visual8

    design = visual8.requires_design(request, parsed["action"])
    if design and category not in ("migration", "architecture"):
        category = "visual"
    visual = category == "visual" or design
    role = ROLES.get(category, "engineer")
    if visual:
        if design or matches(
            request, r"designer|design|ontwerp\w*|ux|redesign|wireframe|mockups?"
        ):
            role = "designer"
        elif "css" in langs:
            role = "css"
        elif matches(request, FUNCTIONAL):
            role = "browser"
    elif category == "testing" and matches(request, FUNCTIONAL):
        role = "browser"
    elif category in ("architecture", "integration") and matches(
        request, r"coordinate|orchestrat\w*|coördineer|verdeel het werk"
    ):
        role = "orchestrator"
    elif category in ("implementation", "debugging") and langs and langs[0] in PROFILES:
        role = langs[0]
    elif category == "implementation" and matches(
        request, r"coordinate|orchestrat\w*|coördineer"
    ):
        role = "orchestrator"
    components = sum(
        matches(request, expr)
        for expr in (
            r"frontend|agent-hub|webapp|front.end|webclient|web client|browser|site|\w*portal|\w*portaal",
            r"backend|server|api|back.end|gateway|(?:\w+)?services?|\w+systeem|endpoints?",
            r"database|schema|sql|postgres\w*|sqlite|persistence layer",
            r"mobile|mobiel(?:e)?|android|ios|telefoon|phone",
            r"desktop(?:client)?|native app",
            r"workers?|background jobs?|queue|wachtrij|consumers?|afnemers?|broker",
            r"schedulers?|taakplanner|planner",
            r"webhooks?",
            r"sdks?",
            r"cli|command.line",
            r"infrastructure|cluster|cloud",
            r"cache|redis|memcached",
            r"producers?|producenten|importtool",
            r"connectors?|integrations?|adapters?",
            r"\w+engine|engine|webwinkel|winkelmandje|storefront",
        )
    )
    broad = not (routine or typo) and (
        wide
        or (visual and matches(request, MULTI_VIEW))
        or (
            category == "review"
            and (
                matches(request, RISK)
                or matches(
                    request,
                    r"\w+[^,.!?]{1,60}, [^,.!?]{1,60},? (?:en|and) [^,.!?]{2,70}",
                )
            )
        )
        or matches(request, LARGE)
        or components >= 3
        or matches(
            request,
            r"across all|every (?:service|package|extension|plugin)|alle .{0,30}(?:services|modules|pakketten|plug-ins|applicaties)",
        )
    )
    shared = not (routine or typo) and (
        matches(
            request,
            r"shared contracts?|gedeelde contract\w*|cross.service|multiple services|meerdere services",
        )
        or components >= 2
    )
    schema_change = matches(request, SCHEMA) and (
        not visual
        or matches(
            request,
            r"sql|sqlite\w*|mysql|postgres\w*|database|data|records?|rows?|timestamps?|values?|keys?|schema|foreign key|gegevens|opgeslagen|rijen|tijdstempels?|velden|waarden",
        )
    )
    migrating = category == "migration" or (
        not (routine or typo)
        and category not in ("discovery", "documentation", "research")
        and (
            "migration" in labels or schema_change or matches(request, DATA_CONVERSION)
        )
    )
    risky = matches(request, RISK) or migrating or shared
    high = (
        risky
        or category == "architecture"
        or (broad and category in ("refactor", "integration", "review"))
        or (
            wide
            and category in ("implementation", "debugging", "performance", "visual")
        )
    )
    hard = (
        broad
        or matches(request, HARD)
        or matches(
            request,
            r"complex\w*|moeilijk\w*|ingewikkeld\w*|difficult|race condition|intermittent|distributed|distributed systems|sporadisch|repeated failure|persistent failure",
        )
    )
    # Neither a predicted category nor a semantic confidence can grant edit access.
    read_only = (
        parsed["permission"] != "write"
        or protected
        or (planning and not additional_edits)
        or feedback_only
    )
    explore = category == "refactor" and missing_target and not read_only
    simple = (
        category in ("discovery", "documentation")
        and len(request) < 240
        and not high
        and not matches(request, SPEC)
    )
    score = (
        1
        if simple
        else 2
        if category in ("documentation", "research", "testing", "refactor", "review")
        else 3
    )
    score = min(5, max(score + int(hard) + int(len(request) > 1500), 4 if high else 1))
    if visual and not (high or hard or shared):
        if routine or typo:
            score = 2
        elif design and greenfield:
            score = max(score, 4)
    if explore:
        score = max(3, score)
    has_specific_cue = bool(set(labels) - {"implementation"})
    confidence = 0.88 if has_specific_cue else min(0.78, 0.35 + certainty * 0.5)
    if semantic == category and labels and certainty > 0:
        confidence = min(0.98, 0.87 + certainty * 0.11)
    elif has_specific_cue and certainty >= 0.55:
        confidence -= 0.23
    if category not in labels and category != semantic:
        confidence = min(confidence, 0.69)
    if category not in labels and category != "implementation" and confidence < 0.55:
        confidence = 0.60
    result = goals.enrich(
        {
            "shadow": shadow,
            "category": category,
            "role": role,
            "languages": langs,
            "language": (langs or ["other"])[0],
            "project": project["project"],
            "test_evidence": project["test_evidence"],
            "complexity": score,
            "risk": "high" if high else "moderate" if score >= 3 else "low",
            "visual": visual,
            "components": max(1, components),
            "shared": shared,
            "broad": broad,
            "project_wide": wide,
            "scope": "project" if wide else "unspecified" if explore else "focused",
            "feedback_only": feedback_only,
            "feedback_after": feedback and bool(requested_count) and not read_only,
            "index_entries": project.get("index_entries"),
            "solo": solo,
            "sampled": len(text) > 16000,
            "agents_requested": bool(requested_count),
            "requested_helpers": requested_count,
            "routine": routine or typo or (advice and not wide and not hard),
            "read_only": read_only,
            "confidence": round(confidence, 2),
            "signals": labels[:5],
            "semantic": semantic,
            "semantic_score": round(certainty, 2),
            "context": ["small", "small", "medium", "large", "large"][score - 1],
            "estimated_minutes": [3, 10, 25, 60, 120][score - 1],
            "integrity": risky,
            "migrating": migrating,
            "difficult": hard,
            "automation": category
            in {"testing", "discovery", "refactor", "migration", "performance"},
        },
        parsed,
        context,
    )

    return semantic6.post(result, greenfield, concept, parsed)


def candidates(catalog):
    return {
        key: model
        for key, model in catalog["models"].items()
        if model["t3"] == "current" and not model["hidden"] and model["efforts"]
    }


def family_of(name):
    return name.rsplit("-", 1)[-1]


def execution_catalog(catalog):
    """Luna is isolated classification only. Native turns need working context."""
    return dict(
        catalog,
        task_only_luna=True,
        models={
            name: spec
            for name, spec in catalog["models"].items()
            if family_of(name) != "luna"
        },
    )


def choose_family(intent, mode, escalation):
    category = intent["category"]
    if (
        intent["risk"] == "high"
        or intent["role"] in ("reviewer", "architect", "orchestrator", "migration")
        or escalation >= 2
    ):
        return "astra", "xhigh" if intent[
            "complexity"
        ] >= 5 and mode == "quality" else "high"
    if (
        intent["visual"]
        and intent["complexity"] >= 4
        and (intent["broad"] or intent["shared"] or mode == "quality")
    ):
        return "astra", "high"
    if escalation or (intent["difficult"] and category == "debugging"):
        return ("astra", "high") if intent["complexity"] >= 3 else ("sol", "high")
    if intent["complexity"] == 1:
        return ("terra", "medium") if mode == "quality" else ("luna", "low")
    if intent["visual"] and intent["complexity"] <= 2:
        return "terra", "high" if mode == "quality" else "medium"
    if intent["confidence"] < 0.5 and category == "implementation":
        return "sol", "medium"
    if (
        category
        in ("testing", "research", "documentation", "refactor", *semantic6.EXTRA)
        and intent["complexity"] <= 2
    ):
        return "terra", "high" if mode == "quality" else "medium"
    return "sol", "high" if intent["complexity"] >= 4 or mode == "quality" else "medium"


def route(
    text,
    cwd,
    catalog,
    host,
    db=None,
    mode="auto",
    model=None,
    effort=None,
    role=None,
    parallel=None,
    windows=(),
    escalation=0,
    project=None,
    include_tools=True,
    visual_hint=False,
    image_input=False,
    context=None,
    preview_data=None,
    weekday=None,
):
    started = time.process_time()
    if (
        mode not in MODES
        or (role and role not in PROFILES)
        or (parallel is not None and not 1 <= parallel <= 4)
    ):
        raise ValueError("Invalid mode, role or parallelism")
    if not text.strip():
        raise ValueError("A task is required")
    from dataclasses import asdict

    import contracts8
    import routeplan
    import understanding

    draft = preview_data or {}
    mount = capacity.read_only_mount(cwd)
    enabled = dc.VARIANT != "no_decision"
    if enabled:
        import engine8g

        import action8j
        original_request = text
        text = action8j.adopted(text)
        context = engine8g.relevant(text, context)
    parsed = policy.parse(
        dc.prepared(text) if dc.VARIANT not in {"no_segments", "no_decision"} else text,
        context,
    )
    sandbox = draft.get("sandbox8c", "native")
    if not isinstance(sandbox, str) or sandbox not in {
        "native",
        "read-only",
        "workspace-write",
    }:
        sandbox = "unknown"
    limits = dc.Limits(
        mount,
        sandbox,
        draft.get("edits", True) is True,
        draft.get("truncated", False) is not False or len(text) > 64000,
        mode,
        role,
        model,
        effort,
        parsed["solo"] or parallel == 1,
        tuple(parsed["forbidden_roles"]),
        tuple(parsed["paths"]),
        tuple(parsed["exclusions"]),
        host.get("active_lanes"),
        any(w["remaining_percent"] <= 10 for w in windows),
    )
    req = dc.interpret(text, parsed, context, weekday=weekday)
    if enabled:
        from dataclasses import replace
        req = replace(req, original=original_request)
    import intent8f
    import reading8e
    import semantic8f

    if enabled:
        req, parsed = reading8e.refine(req, parsed)
        req, parsed = intent8f.refine(req, parsed)
        req, parsed, integration, goals, cooperation = intent8f.consult(
            req, parsed, limits, context
        )

        req, parsed = engine8g.analyse(req, parsed, goals, context)
    advice = {}
    if enabled and preview_data:
        import advice8c

        advice = advice8c.consult(
            draft,
            catalog,
            host,
            context,
            dict(
                parsed,
                mode=mode,
                manual=bool(model or effort),
                visual=image_input or visual_hint,
                bounds_hash=routeplan.fingerprint(
                    (dc.VERSION, asdict(limits), str(cwd))
                ),
            ),
            req.segments,
            windows,
        )
    req = reading8e.reconcile(req, parsed, advice)
    if enabled:
        import intent8h

        req, parsed = intent8h.refine(req, parsed, goals)
        req, parsed, estimates = action8j.resolve(req, parsed, goals)
    parsed["context_only8k"] = bool((context or {}).get("history"))
    decision = dc.decide(req, limits, parsed, advice)
    if enabled:
        parsed = dc.project(parsed, req, decision)
    facts = {
        "intended": parsed["intended8"],
        "timing": parsed["timing8"],
        "reason": parsed["authority_reason8"],
    }
    intent = analyze(text, project or project_info(cwd), context, parsed=parsed)
    intent["request_facts"] = facts
    if enabled:
        intent["decision8c"] = dc.view(req, limits, decision)
        intent.update(integration=integration, cooperation8f=cooperation)
        if preview_data:
            intent["advice8c"] = advice
        allowed = decision.action == "execute"
        intent["read_only"] = not allowed
        if allowed:
            intent.update(permission="write", action="implement", feedback_only=False)
            if "implementation" not in intent["stages"]:
                intent.update(
                    stages=["research", "implementation", "verification"],
                    primary_goal="implementation",
                )
            if intent["primary_goal"] != "rebuild":
                primary = req.segments[req.primary].text
                if (
                    re.search(r"\b(?:build|create|maak|bouwt?|ontwikkel)\b", primary)
                    and re.search(r"\b(?:web)?app(?:lication|licatie)?\b", primary)
                    and intent["category"] in {"testing", "documentation"}
                ):
                    if "webapp" in primary:
                        intent.update(
                            visual=True,
                            broad=True,
                            category="visual",
                            primary_goal="visual",
                            role="frontend",
                            complexity=max(4, intent["complexity"]),
                            risk="moderate"
                            if intent["risk"] == "low"
                            else intent["risk"],
                        )
                    else:
                        intent.update(
                            primary_goal="implementation",
                            category="implementation",
                            role="engineer",
                            risk="moderate"
                            if intent["risk"] == "low"
                            else intent["risk"],
                            complexity=max(3, intent["complexity"]),
                        )
                if (
                    re.search(r"\b(?:column|kolom)\b", primary)
                    and re.search(
                        r"\b(?:view|screen|weergave|scherm|layout|ui)\b", primary
                    )
                    and not re.search(
                        r"\b(?:sql|database|schema|migration|migratie|postgres|sqlite|data|storage)\b",
                        parsed["text"].casefold(),
                    )
                    and len(req.segments) == 1
                    and not matches(parsed["text"].casefold(), RISK)
                    and not intent["shared"]
                    and not intent["broad"]
                ):
                    intent.update(
                        category="visual",
                        primary_goal="visual",
                        role="designer",
                        visual=True,
                        migrating=False,
                        integrity=False,
                        risk="moderate",
                        complexity=3,
                    )
        else:
            intent.update(permission="read")
            if "implementation" in intent["stages"]:
                intent.update(stages=["research"], action="research")
        intent["delegation_category"] = intent["category"]
        proposed = advice.get("recommended_intent")
        if (
            advice.get("valid")
            and decision.desired is True
            and req.desired is None
            and not decision.confirmed
        ):
            advice["applied"] = True
        if (
            advice.get("valid")
            and draft.get("auto_luna")
            and proposed in understanding.LABELS
            and not intent["visual"]
            and intent["primary_goal"]
            not in {"prompt", "plan", "confirm", "rebuild", "feedback"}
        ):
            intent["category"] = proposed
            if allowed and proposed not in {"research", "discovery", "review"}:
                intent["primary_goal"] = proposed
            advice["applied"] = True
        if (
            not limits.solo
            and not limits.low
            and not limits.forbidden
            and limits.lanes is not None
            and limits.lanes < 3
        ):
            intent["decision8c"]["optional_team"] = bool(
                intent["shared"] or (intent["project_wide"] and intent["difficult"])
            )
    elif facts["timing"] != "now" or facts["intended"] != "change":
        intent["read_only"] = True
    intent["operation_limits"] = parsed.get("operation_limits", [])
    intent["bounds8"] = contracts8.bounds(parsed["paths"], parsed["exclusions"])
    targets = decision.targets
    if enabled and targets and not parsed["paths"] and not intent["read_only"]:
        intent["bounds8"] = contracts8.bounds(list(targets), parsed["exclusions"])
        intent["restricted"] = True
        intent["allowed_count"] = len(targets)
        if not re.search(
            r"\b(?:only read|read only|read no|no access|niet lezen|alleen lezen|lees alleen|geen andere|no other)\b",
            text.casefold(),
        ):
            intent["inferred_outputs8c"] = True
    intent["local_action8"] = parsed["permission"]
    intent["request8"] = parsed["request8"]
    text = parsed["text"]
    # A visual attachment can be visible in the composer but absent from the
    # hook's plain text. Check actual input support, not a particular family.
    if (visual_hint or image_input) and not intent["visual"]:
        role = role or "designer"
        intent["visual"] = True
    if role:
        intent["role"] = role
        if role == "migration":
            intent.update(
                migrating=True,
                risk="high",
                integrity=True,
                complexity=max(4, intent["complexity"]),
            )
        intent["visual"] |= role in VISUAL_ROLES
        if role in LANGUAGES and role not in intent["languages"]:
            intent["languages"].insert(0, role)
            intent["language"] = role
    if intent.get("followup") and context:
        prior = context.get("progress") or {}
        # Post-failure follow-ups reopen evidence. Never replay a previous action.
        if context.get("reassessment") or prior.get("needs_attention"):
            intent.update(
                difficult=True, routine=False, complexity=max(3, intent["complexity"])
            )
        if prior.get("goal") and intent["action"] == "confirm" and intent["read_only"]:
            intent["secondary_goals"] = list(
                dict.fromkeys([*intent["secondary_goals"], prior["goal"]])
            )
    import team8f

    if enabled:
        semantic8f.project(intent, parsed, goals, limits)
    team8f.apply(intent, req.original, limits)
    if enabled:
        intent.pop("cooperation8f", None)
        intent["actions8f"] = intent8f.describe(req, decision, parsed, intent, goals)
        engine8g.project(intent, req, context)
        action8j.bind(intent, req, estimates)
        engine8g.prepare(intent)
    category = intent.get("delegation_category", intent["category"])
    if not enabled and not intent["read_only"] and mount:
        intent["read_only"] = True
        facts["reason"] = "read-only-mount"
    if role in ("scout", "researcher", "reviewer"):
        intent["read_only"] = True
    if mode == "research":
        intent["read_only"] = True
        if not role and not intent["visual"]:
            intent["role"] = "researcher"
    if intent["read_only"]:
        intent.update(permission="read", feedback_first=False, feedback_after=False)
        if intent["action"] == "implement":
            intent.update(
                action="research", primary_goal="research", stages=["research"]
            )
    wide = intent["project_wide"] or (request8.ENABLED and request8.breadth(text))
    intent["investigation_scope"] = "project" if wide else "focused"
    intent["write_scope"] = (
        "none"
        if intent["read_only"]
        else "focused"
        if intent["restricted"] or intent.get("inferred_outputs8c")
        else intent["scope"]
        if intent["scope"] in {"unresolved", "unspecified"}
        else "project"
        if any(
            scope.project_wide(c) or request8.breadth(c)
            for c in parsed["change_clauses"]
        )
        else "focused"
    )
    # Overall breadth is descriptive. Project-wide investigation is not write authority.
    if wide and intent["scope"] == "focused":
        intent["scope"] = "project"
    refactor = (
        intent["primary_goal"] == "rebuild"
        or mode == "refactor"
        or intent["migrating"]
        or intent["scope"] == "unspecified"
        or (category == "refactor" and (intent["broad"] or intent["risk"] == "high"))
    )
    low = any(w["remaining_percent"] <= 10 for w in windows)
    family, requested = choose_family(intent, mode, escalation)
    pool = candidates(catalog)
    if image_input:
        pool = {
            key: spec
            for key, spec in pool.items()
            if "image" in (spec.get("input_modalities") or ())
        }
        if model and model not in pool:
            raise ValueError("Selected model is unavailable for image input")
    families = {family_of(key): key for key in reversed(pool)}
    if catalog.get("task_only_luna") and family == "luna":
        family, requested = next(
            ((key, "medium") for key in ("terra", "sol", "astra") if key in families),
            ("terra", "medium"),
        )
    if model:
        match = catalog["models"].get(model)
        if not match or match["hidden"] or match["t3"] not in ("legacy", "current"):
            raise ValueError("Model not selectable in the current T3 / Codex catalog")
    chosen = model or families.get(family)
    choice_reason = "override" if model or effort else "prior"
    reason = [f"{category}, {intent['risk']} risk", f"{family} {requested} prior"]
    if not chosen:
        for alternative in ("astra", "sol", "terra", "luna"):
            if alternative in families:
                chosen = families[alternative]
                choice_reason = "fallback"
                reason.append("preferred family unavailable")
                break
    if not chosen and pool:
        chosen = next(
            (name for name, spec in pool.items() if spec.get("codex_default")),
            next(iter(pool)),
        )
        choice_reason = "fallback"
        reason.append("discovered catalog fallback")
    if not chosen:
        raise ValueError(
            "No matching current model. Refresh the catalog and check T3 visibility."
        )
    options = catalog["models"][chosen]["efforts"]
    effort_chosen = effort or next(
        (
            e
            for e in [
                requested,
                "high",
                "medium",
                "low",
                catalog["models"][chosen].get("default_effort"),
                *options,
            ]
            if e in options
        ),
        None,
    )
    if not effort_chosen or effort_chosen not in options:
        raise ValueError("Unsupported reasoning option for this model")
    import switch8f

    chosen, effort_chosen, transition = switch8f.select(
        intent,
        pool,
        chosen,
        effort_chosen,
        text,
        manual=bool(model or effort),
        mode=mode,
        low_budget=low,
    )
    intent["transition8f"] = transition
    intent["candidate_set"] = history.digest(
        json.dumps(
            [
                (
                    name,
                    m["efforts"],
                    m.get("multi_agent"),
                    m.get("input_modalities"),
                    m.get("service_ids"),
                )
                for name, m in sorted(pool.items())
            ]
        )
    )
    if db is not None and not (
        model
        or effort
        or escalation
        or intent["risk"] == "high"
        or intent["role"] == "reviewer"
        or mode == "quality"
    ):
        available = {
            (name, e)
            for name, m in pool.items()
            for e in m["efforts"]
            if e in ("medium", "high", "xhigh", "max")
            or (e == "low" and intent["complexity"] <= 2)
        }
        learned = (
            (chosen, effort_chosen)
            if enabled
            else history.prefer(db, intent, (chosen, effort_chosen), available)
        )
        if learned != (chosen, effort_chosen):
            reason.append("first-pass outcomes separated at 99% Wilson intervals")
            chosen, effort_chosen = learned
            choice_reason = "history"
    estimate = (
        history.forecast(db, intent, chosen, effort_chosen) if db is not None else None
    )
    intent["duration_basis"] = "heuristic"
    if estimate:
        intent["estimated_minutes"] = estimate["minutes"]
        intent["duration_basis"] = "observed median"
        reason.append(
            f"estimated from {estimate['samples']} comparable measured threads"
        )
    if model or effort or role or parallel:
        reason.append("manual selection applied within safety limits")
    if escalation:
        reason.append("bounded reassessment after failure")
    if intent["project_wide"]:
        reason.append("the project itself is the requested scope")
    elif intent["scope"] == "unspecified":
        reason.append("no refactor target named, map boundaries before edits")
    if intent["feedback_only"]:
        reason.append("independent feedback only, no edits")
    if intent["solo"]:
        parallel = 1
        reason.append("single-agent scope requested")
    if intent["agents_requested"]:
        reason.append("explicit delegation requested")
    if intent["difficult"] and intent["read_only"]:
        large_audit = intent["project_wide"] and (intent["index_entries"] or 0) >= 500
        target = 4 if mode in ("research", "fast") else 3 if large_audit else 2
    elif (
        intent["broad"]
        or intent["scope"] == "unspecified"
        or intent["shared"]
        or intent["agents_requested"]
        or intent["migrating"]
        or (
            intent["difficult"]
            and category in ("debugging", "performance", "visual", "review")
        )
        or (mode == "fast" and intent["complexity"] >= 3)
    ):
        target = 2
    else:
        target = 1
    if (
        intent["read_only"]
        and intent["requested_helpers"] == 2
        and not intent["visual"]
    ):
        target = max(target, 3)
    if (
        intent["request8"] != "baseline"
        and not intent["read_only"]
        and not (
            intent["feedback_after"]
            or intent["risk"] == "high"
            or intent["agents_requested"]
        )
    ):
        # Experimental write inference cannot add a helper. Read restrictions
        # never cancel authorized independent read-only work.
        parallel = 1
    if intent["agents_requested"]:
        target = max(target, min(3, (intent["requested_helpers"] or 0) + 1))
    if not intent["read_only"] and (
        intent["risk"] == "high"
        or intent["feedback_after"]
        or mode == "quality"
        and intent["complexity"] >= 3
    ):
        target = max(target, 2)
    slots = width(host, parallel or target, not intent["read_only"], mode, low)
    if slots < (parallel or target):
        reason.append("limited concurrency by policy, capacity or recent quota")
    if low:
        reason.append("recent subscription window at or below 10% remaining")
    needs_registry = not matches(
        text,
        r"no tools|geen tools|directory listing|bestandsnamen|names of the .{0,30}files|filenames? only",
    )
    tools = (
        registry.select(
            text, cwd, category, intent["languages"], limit=2 if mode == "eco" else 4
        )
        if include_tools and needs_registry
        else []
    )
    if intent["primary_goal"] == "rebuild":
        reason.append(
            "Full rebuild needs architecture, integration and independent verification"
        )
    return dict(
        intent,
        model=chosen,
        effort=effort_chosen,
        mode=mode,
        parallelism=slots,
        limited=slots < (parallel or target),
        budget_low=low,
        service="default",
        independent_review=intent["risk"] == "high"
        or intent["feedback_after"]
        or (mode == "quality" and intent["complexity"] >= 3),
        refactor=refactor,
        profile=PROFILES[intent["role"]],
        tools=[t["name"] for t in tools],
        resources=host,
        reasons=reason,
        choice_reason=choice_reason,
        router_cpu_ms=round((time.process_time() - started) * 1000, 3),
    )
