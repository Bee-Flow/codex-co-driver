"""Constrain existing grants using clause ownership. No predicted permission."""

import clauses8f, policy, reading8e, intent8h, semantic8f, re


def supported(req, parsed):
    s = req.segments[req.primary]
    body = intent8h.MODAL.sub("", clauses8f.predicate(s.text))
    predicate = any(
        rx.match(body)
        for rx in (
            policy._EDIT,
            reading8e.LOCAL,
            reading8e.EDIT,
            intent8h.CREATE,
            semantic8f.OUTCOME,
            intent8h.AUTHOR,
        )
    )
    if s.kind == "change" and not predicate:
        verb = policy._EDIT.search(body)
        if verb and (
            re.search(r"n['’]t\b", body[: verb.start()])
            or (
                not body[verb.end() :].strip()
                and req.primary
                and not re.fullmatch(
                    r"\w+ (?:\w+ )?(?:a|an|the) ", body[: verb.start()]
                )
                and req.original[: s.start]
                .rstrip()
                .lower()
                .endswith(("and", "or", "en", "of"))
                and not s.paths
            )
            or not body.startswith("let's ")
            and any(
                a.kind in ("answer", "research")
                and req.original[: a.start].rstrip().endswith((".", "!", "?"))
                for a in req.segments[1:]
            )
            and not parsed["has_data"]
            and not s.paths
            and not s.depends
        ):
            return False
        if (
            parsed.get("context_only8k")
            and not s.paths
            and not parsed.get("reference_span")
            and parsed["authority_reason8"] == "unknown"
        ):
            return False
    for a in req.segments[s.index + 1 :]:
        if (
            a.kind == "unknown"
            and not a.paths
            and req.original[: a.start].rstrip().endswith((".", "!", "?", ";"))
        ):
            # An unresolved imperative referring back to the prior directive cannot be ignored.
            if (
                re.match(r"^\w+ (?:that|this|my|the|your|it)\b", a.text)
                and not parsed.get("solo")
                and not intent8h.mandatory(a.text)
                and not parsed["has_data"]
            ):
                return False
    return True
