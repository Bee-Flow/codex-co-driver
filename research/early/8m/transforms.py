"""Allowlisted ETL vocabulary for the fixture. No dynamic evaluation."""

from decimal import Decimal

OPS = {
    "strip": str.strip,
    "lower": str.lower,
    "upper": str.upper,
    "spaces": lambda x: " ".join(x.split()),
    "compact": lambda x: x.replace("-", ""),
    "split": lambda x: [a.strip() for a in x.split(",")],
    "unique": lambda x: list(dict.fromkeys(x)) if isinstance(x, list) else x,
    "money": lambda x: format(Decimal(int(x)) / 100, ".2f"),
    "iso": lambda x: x.replace("/", "-"),
}


def apply(stages, s):
    for k in stages:
        s = OPS[k](s)
    return s
