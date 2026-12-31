"""Independent, fixture-specific review. Accepts no solver code or reference imports."""

import ast
import json
import sys
from html.parser import HTMLParser
from pathlib import Path


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


kind, task, attempt, rev = sys.argv[1:]
data = json.load(sys.stdin)
files = {p.name: p.read_text() for p in Path.cwd().iterdir()}
if kind == "py":
    assert files == {"parse.py": "def parse(n): return n or None"}
    assert (
        data["reason"] == "zero is falsy"
        and data["observed"] is None
        and data["expression"] == "n or None"
        and type(data["input"]) == int
        and data["input"] == 0
    )
elif kind == "ts":
    assert set(files) == {"a.ts", "b.ts"}
    assert sum(x.count(".trim()") for x in files.values()) == 1
    assert "export const a=" in files["a.ts"] and "export const b=" in files["b.ts"]
    assert "import {normalize}" in files["b.ts"]
elif kind == "sql":
    assert set(files) == {"migration.sql"}
    import re

    assert re.fullmatch(
        r"CREATE UNIQUE INDEX \w+ ON items\(code\);",
        files["migration.sql"],
        re.IGNORECASE,
    )
elif kind == "bug":
    assert set(files) == {"cart.py"}
    tree = ast.parse(files["cart.py"])
    assert len(tree.body) == 1 and tree.body[0].name == "discount"
    assert isinstance(tree.body[0].body[0].value.test.ops[0], ast.Gt)
else:
    assert set(files) == {"index.html"}
    parser = Tags()
    parser.feed(files["index.html"])
    if kind == "app":
        assert [t for t, a in parser.tags] == ["button"]
        assert "onclick" in parser.tags[0][1]
    else:
        assert kind == "ui" and [t for t, a in parser.tags] == [
            "style",
            "article",
            "button",
        ]
        assert "100%" in files["index.html"]
print(json.dumps([[task, attempt, rev], "checker", "approved"]))
