import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def check(kind, folder, answer, browser):
    def run(*cmd, data=None):
        result = subprocess.run(
            cmd,
            check=False,
            input=data,
            cwd=folder,
            timeout=25,
            capture_output=True,
            text=True,
        )
        if result.returncode:
            raise AssertionError((cmd[0], result.stderr[-450:], result.stdout[-300:]))
        return result.stdout.strip()

    if kind == "bug":
        run(
            sys.executable,
            "-IB",
            "-c",
            "exec(open('cart.py').read()); assert list(map(discount,[0,1,7,-1]))==[0,5,5,0]",
        )
    elif kind == "py":
        run(
            sys.executable,
            "-IB",
            "-c",
            "exec(open('parse.py').read());assert parse(0) is None and parse(2)==2",
        )
        assert answer == {
            "expression": "n or None",
            "input": 0,
            "observed": None,
            "reason": "zero is falsy",
        }
    elif kind == "ts":
        run(
            "tsc",
            "--strict",
            "--ignoreConfig",
            "--outDir",
            "../out",
            "--module",
            "commonjs",
            "--target",
            "es2022",
            "a.ts",
            "b.ts",
        )
        run(
            "node",
            "-e",
            """const {a}=require('../out/a.js'),{b}=require('../out/b.js');require('assert')(a===b&&a(' Ab ')==='ab'&&b('  ')==='')""",
        )
    elif kind == "sql":
        sql = (
            """BEGIN;CREATE TEMP TABLE items(code text);INSERT INTO items VALUES ('a'),(NULL);
  """
            + (folder / "migration.sql").read_text()
            + """
  INSERT INTO items VALUES (NULL),('b');
  DO $$ BEGIN INSERT INTO items VALUES ('a'); RAISE EXCEPTION 'duplicate accepted';
  EXCEPTION WHEN unique_violation THEN NULL; END $$;
  SELECT count(*)::int AS n,count(code)::int AS codes FROM items;ROLLBACK;"""
        )
        output = run("bf-pglite", data=sql)
        assert json.loads(output.splitlines()[-2]) == [{"n": 4, "codes": 2}], output
    elif kind in ("app", "ui"):
        return browser(folder, kind)
    else:
        raise ValueError(kind)
    return "passed"
