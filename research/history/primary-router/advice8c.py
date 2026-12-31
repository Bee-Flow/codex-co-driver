"""One pre-plan, bounded semantic observation. No plan, assignment or grants.

The candidate's normal worker is disconnected. Historical rows and test doubles
enter at Worker.ask, after the same privacy and selection checks. V1 goals are
only a simulated protocol here, and have no corresponding live wire provider.
"""

from contextlib import contextmanager
from time import perf_counter

import advice5
import advisory
import compact3
import luna_rpc
import reading8e
import routeplan
import visual8

VERSION = "8e-selection-1"
SCHEMA = "segment-goals-1"
ARCHIVE = "legacy-six-axis"
MAX_GOALS = 8
COUNTERS = {
    "totalTokens",
    "inputTokens",
    "cachedInputTokens",
    "outputTokens",
    "reasoningOutputTokens",
}


def archive(value):
    """The old 'execute' meant predicted current edit, not permission or timing."""
    row = advice5.validated(value)
    return {
        "schema": ARCHIVE,
        "observation": row,
        "recommended_intent": row["intent"]
        if row["scores"]["intent"] >= 0.55
        else None,
        "requested_edits": (row["execute"] == "yes")
        if row["scores"]["execute"] >= 0.7
        else None,
        "goals": None,
        "segment": None,
    }


def goals(value, segments):
    """A claim must point at a local action and agree with its place in time.

    There is no field for arbitrary verbs, objects, paths or instructions.
    The local parser owns the relation to supporting clauses and the object.
    """
    refs = {s.index: s for s in segments}
    if set(value) != {"schema", "primary", "goals"} or value["schema"] != SCHEMA:
        raise ValueError("Invalid protocol")
    rows = value["goals"]
    primary = value["primary"]
    if (
        type(rows) is not list
        or not 1 <= len(rows) <= MAX_GOALS
        or type(primary) is not int
        or len(segments) != len(refs)
    ):
        raise ValueError("Invalid references")
    checked = {}
    for item in rows:
        if type(item) is not dict or set(item) != {"segment", "kind", "timing"}:
            raise ValueError("Invalid goal")
        idx = item["segment"]
        if type(idx) is not int or idx < 0 or idx not in refs or idx in checked:
            raise ValueError("Invalid goal reference")
        s = refs[idx]
        if (
            s.kind not in ("change", "answer", "research", "verify")
            or item["kind"] != s.kind
            or not s.text.strip()
            or item["timing"] != s.timing
            or s.timing not in ("now", "later", "conditional", "none")
            or s.kind == "change"
            and (
                not s.positive
                or s.timing == "none"
                or not s.obj.strip()
                or s.actor != "agent"
            )
        ):
            raise ValueError("Unsupported goal")
        checked[idx] = dict(item)
    changes = {s.index for s in segments if s.kind == "change" and s.positive}
    if (
        primary not in checked
        or not changes <= checked.keys()
        or any(
            dep not in checked or dep >= i for i in checked for dep in refs[i].depends
        )
        or (changes and primary not in changes)
    ):
        raise ValueError("Missing or competing goal")
    return {
        "schema": SCHEMA,
        "goals": list(checked.values()),
        "segment": primary,
        "requested_edits": True
        if changes
        else None
        if any(s.kind == "unknown" for s in segments)
        else False,
        "recommended_intent": None,
    }


@contextmanager
def scoped(data, catalog, context, parsed, segments, windows):
    # Fingerprint only. Neither context nor authority is sent to the adviser.
    identity = routeplan.fingerprint(
        (
            VERSION,
            SCHEMA,
            ARCHIVE,
            reading8e.SCHEMA,
            reading8e.PREFIX,
            data,
            catalog,
            context,
            parsed,
            windows,
            [
                (
                    s.index,
                    s.text,
                    s.kind,
                    s.timing,
                    s.positive,
                    s.actor,
                    s.obj,
                    s.depends,
                )
                for s in segments
            ],
        )
    )
    token = advice5.scope.set(identity)
    try:
        yield
    finally:
        advice5.scope.reset(token)


def consult(data, catalog, host, context, parsed, segments, windows):
    """No caller-supplied reply or executable option is accepted on the UI wire."""
    result: dict = {
        "status": "local",
        "asked": False,
        "valid": False,
        "applied": False,
        "recommended_intent": None,
        "requested_edits": None,
        "segment": None,
        "schema": None,
        "flags": [],
        "can_ask": False,
    }
    if not data or data.get("version") != 2 or "adopt" in data:
        return result
    if parsed.get("mode", "auto") != "auto" or parsed.get("manual"):
        return dict(result, status="preference")
    if (
        host.get("active_lanes") is None
        or host["active_lanes"] >= 4
        or any(w["remaining_percent"] <= 10 for w in windows)
    ):
        return dict(result, status="capacity")
    if any(
        parsed.get(k)
        for k in (
            "restricted",
            "conflict",
            "followup",
            "execute_attachment",
            "has_data",
            "visual",
        )
    ) or visual8.requires_design(parsed["text"].casefold(), parsed["action"]):
        return dict(result, status="ineligible")
    try:
        text = advisory.eligible_text(data, parsed=parsed)
        if not text:
            return dict(result, status="ineligible")
        # Never count compact3.action_features as an independent vote: its
        # features include the parser's own permission and goal decisions.
        student = compact3.evaluate(text, "student")
        if student["prob"] < 0.80:
            result["flags"].append("uncertain")
        if student["ood"]:
            result["flags"].append("unfamiliar")
        if parsed["permission"] == "unknown" or (len(set(parsed["goals"])) > 1):
            result["flags"].append("disagreement")
        if (
            any(
                s.kind == "unknown" or s.actor != "agent" or s.timing != "now"
                for s in segments
            )
            or len(segments) > 1
        ):
            result["flags"].append("relations")
        if not result["flags"]:
            return dict(result, status="settled")
        automatic = data.get("auto_luna") is True
        if not automatic and data.get("luna") is not True:
            return dict(result, can_ask=True)
        if len(data["text"].encode()) > 1600:
            return dict(result, status="ineligible")
        text = data["text"]
        advisor = luna_rpc.current(automatic)
        if advisor not in (luna_rpc.LUNA, luna_rpc.TERRA):
            return dict(result, status="unavailable")
        with scoped(data, catalog, context, parsed, segments, windows):
            result.update(asked=True, advisor=advisor)
            start = perf_counter()
            answer, metrics = (
                advisory.worker.ask(text, advisor)
                if automatic
                else advisory.worker.ask(text)
            )
            elapsed = (perf_counter() - start) * 1000
        if (
            type(metrics) is not dict
            or metrics.get("model", advisor) != advisor
            or metrics.get("effort", "low") != "low"
            or type(metrics.get("ms")) not in (float, int)
            or not 0 <= metrics["ms"] <= 18_000
            or elapsed > 27_500
        ):
            return dict(result, status="expired")
        reused = metrics.get("reused") is True
        tokens = metrics.get("tokens")
        usage = (
            {
                k: v
                for k, v in tokens.items()
                if k in COUNTERS and type(v) is int and 0 <= v < 2**63
            }
            if type(tokens) is dict and not reused
            else {}
        )
        # A bad semantic answer need not erase attributable usage.
        result.update(
            reused=reused,
            usage=usage,
            lookup_ms=round(elapsed, 3) if reused else None,
            duration_ms=metrics["ms"],
        )
        if type(answer) is not dict:
            raise ValueError("Invalid observation")
        if "version" in answer:
            signal = reading8e.validate(answer, text, segments)
        else:
            signal = goals(answer, segments) if "schema" in answer else archive(answer)
        return dict(result, **signal, status="observed", valid=True)
    except TimeoutError:
        return dict(result, status="timeout")
    except (OSError, RuntimeError):
        return dict(result, status="unavailable")
    except (ValueError, TypeError, KeyError, AttributeError, IndexError, OverflowError):
        return dict(result, status="invalid")
