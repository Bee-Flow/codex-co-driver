"""Dry packet builder. Never opens a connection. Amounts in integer micro-units."""

from recount import pairs
from handoff import exclusion
from dataclasses import dataclass


@dataclass
class Ceiling:
    remaining: int

    def reserve(self, limit):
        if (
            type(self.remaining) != int
            or type(limit) != int
            or limit <= 0
            or limit > self.remaining
        ):
            raise PermissionError("Missing or insufficient hard ceiling")
        self.remaining -= limit


def preview(*, thread, phase, prior, selection, ctx, ceiling, worst_case):
    if (
        phase != "turn/start"
        or not thread
        or exclusion(prior, ctx)
        or type(selection) != int
        or selection not in (2, 3)
    ):
        raise PermissionError("Not an eligible turn boundary")
    ceiling.reserve(worst_case)
    model, effort = pairs[selection]
    return dict(
        enabled=False,
        method=phase,
        params=dict(
            threadId=thread,
            model=model,
            effort=effort,
            input=[
                dict(
                    type="text", text="Continue the authorized fixture and run checks."
                )
            ],
        ),
    )
