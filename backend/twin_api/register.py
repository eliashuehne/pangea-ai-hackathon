"""Number register: every number in the README, the twin and the film has an
id, a value and a receipt.

Files
  data/numbers.d/<area>.json  fragments, one per area; each holds only ids of
                              its own area: {"area": "<area>", "numbers": [...]}
  data/numbers.json           the register, written only by `build`
  data/calllog.jsonl          the toolkit call log the receipts point into

Commands
  build          merge the fragments, resolve every source, write the register
  check          verify fragments, register, call log, README and twin ids;
                 exit code 1 on errors (--strict: unverified entries count too)
  show <id>...   print entries with the logged call and the value at the path
  table          print the today-versus-plan table (markdown)
  readme         rewrite the generated blocks in README.md

Entry
  id      <city>.<area>.<subject>.<measure>, 4 to 6 segments of a-z, 0-9 and _,
          e.g. valencia.today.flood_river.residents_in_zone. Hazard subjects
          are the toolkit layer names; any_zone means at least one counted zone.
  value   number or string; build fills it from the source when it is missing
  unit    e.g. residents, m2, m, km2, ha, %, count
  text    one English sentence saying what the number is
  source  one of
          {"kind": "toolkit", "tool", "call_id", "path", "round"?, "scale"?}
          {"kind": "toolkit", "tool", "call_ids": [...], "path", "across"?}
              the same path read in several calls (read_sites in batches),
              summed; across "max" or "min" instead of the default "sum"
          {"kind": "script", "script", "command", "inputs", "call_ids", "step",
           "output", "path", "round"?, "scale"?}
          {"kind": "calc", "expr", "inputs": {"<name>": "<id>"}, "step"?, "round"?}
          {"kind": "external", "url", "title", "step"?}
  Set by build: data_version (from the call log), verified, call_id (the
  receipt the twin shows; null while the entry is not verified) and problems.

  round   decimals of the value (negative rounds to tens, hundreds, ...);
          without it the decimals of the given value are used
  scale   factor applied to the raw value before rounding (100 for percent)

Path syntax, into the logged toolkit response or into the script's output
(JSON, GeoJSON or CSV as a list of rows):
  payload.hazards[layer=flood_river].residents_in_zone
  networks["without_paths_bridge_at_0.5"].largest_part_residents
  payload.sites[0].values.flood_river.value
  payload.sites|len    payload.sites|sum:exposure.flood_river.residents_in_zone
  payload.sites|sumprod:residents*exposure.flood_river.zone_share
      (declared residents times zone share, summed over the sites)
  A toolkit path that starts with args. reads the logged call arguments.

Schema, source kinds and examples for fragment writers: data/numbers.d/README.md.
Standard library only. Run: uv run python -m twin_api.register (from backend/) <command>
"""
from __future__ import annotations

import argparse
import ast
import csv
import json
import operator
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from .calllog import LOG, calls_by_id
from .paths import REPO_ROOT as ROOT
FRAGMENTS = ROOT / "data" / "numbers.d"
REGISTER = ROOT / "data" / "numbers.json"
README = ROOT / "README.md"
TWIN = ROOT / "web" / "src"

SCHEMA = 1
BOUNDARY_REF = "e39384d8b7900f24"
ID_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9][a-z0-9_]*){3,5}$")
CITIES = ("valencia", "san_francisco", "sao_paulo", "karachi", "venice", "new_york", "mumbai")
KINDS = ("toolkit", "script", "calc", "external")


def city_of(number_id: str) -> str | None:
    """The city a register id names in its first segment (``karachi.today...``), or None."""
    prefix = number_id.split(".", 1)[0]
    return prefix if prefix in CITIES else None


def for_project(numbers: list[dict], project_id: str) -> list[dict]:
    """The entries of the shared register that belong to one project: every entry except
    those whose id names another city. data/numbers.json holds Valencia, Karachi and San
    Francisco side by side; a project gets only its own."""
    own = project_id.replace("-", "_")
    return [n for n in numbers if city_of(str(n.get("id", ""))) in (None, own)]
REQUIRED = ("id", "unit", "text", "source")
HAZARDS = [
    # (layer, label in the README table)
    ("flood_river", "River flood, 1-in-500-year flood"),
    ("flood_coast", "Coastal flood, 1-in-1000-year storm tide on the sea level of 2100"),
    ("wildfire", "Wildfire, wildland-urban interface or burnt 2017 to 2024"),
    ("liquefaction", "Liquefaction"),
    ("landslide", "Landslide"),
]
TABLE_BEGIN = "<!-- numbers:table:begin -->"
TABLE_END = "<!-- numbers:table:end -->"


class Problem(Exception):
    pass


# ---------------------------------------------------------------- inputs

def load_log() -> dict:
    return calls_by_id(LOG, missing_ok=True)


def load_fragments() -> tuple[list, list]:
    """Return (entries, errors). Each entry gets the private key _file."""
    entries, errors = [], []
    if not FRAGMENTS.is_dir():
        return entries, [f"missing folder {rel(FRAGMENTS)}"]
    # One file per area; a city of its own may keep its areas in a subfolder (numbers.d/sao_paulo/plan.json).
    for path in sorted(FRAGMENTS.rglob("*.json")):
        area = path.stem
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            errors.append(f"{rel(path)}: not valid JSON ({exc})")
            continue
        if isinstance(data, dict):
            if data.get("area", area) != area:
                errors.append(f"{rel(path)}: area {data.get('area')!r} differs from the file name")
            items = data.get("numbers", [])
        else:
            items = data
        if not isinstance(items, list):
            errors.append(f"{rel(path)}: numbers must be a list")
            continue
        for item in items:
            if not isinstance(item, dict):
                errors.append(f"{rel(path)}: every entry must be an object")
                continue
            item = dict(item)
            item["_file"] = rel(path)
            item["_area"] = area
            entries.append(item)
    return entries, errors


def rel(path: Path) -> str:
    try:
        return str(Path(path).resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


_FILE_CACHE: dict = {}


def load_output(name: str):
    path = ROOT / name
    if name in _FILE_CACHE:
        return _FILE_CACHE[name]
    if not path.exists():
        raise Problem(f"output file {name} does not exist")
    if path.suffix == ".csv":
        with open(path, encoding="utf-8", newline="") as fh:
            rows = [{k: as_number(v) for k, v in row.items()} for row in csv.DictReader(fh)]
        data = rows
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
    _FILE_CACHE[name] = data
    return data


def as_number(text):
    if text is None:
        return None
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        return text


# ---------------------------------------------------------------- paths

TOKEN_RE = re.compile(r"""
    \["(?P<qkey>[^"]*)"\]
  | \[(?P<index>-?\d+)\]
  | \[(?P<skey>[^=\]]+)=(?P<sval>[^\]]*)\]
  | \.?(?P<key>[^.\[\]|]+)
""", re.X)


def parse_path(path: str) -> tuple[list, str]:
    main, _, agg = path.partition("|")
    tokens, pos = [], 0
    while pos < len(main):
        m = TOKEN_RE.match(main, pos)
        if not m or m.end() == pos:
            raise Problem(f"cannot read path {path!r} at {main[pos:]!r}")
        if m.group("qkey") is not None:
            tokens.append(("key", m.group("qkey")))
        elif m.group("index") is not None:
            tokens.append(("index", int(m.group("index"))))
        elif m.group("skey") is not None:
            tokens.append(("select", (m.group("skey"), m.group("sval"))))
        else:
            tokens.append(("key", m.group("key")))
        pos = m.end()
    return tokens, agg


def walk(obj, tokens: list, path: str):
    cur = obj
    for kind, arg in tokens:
        if kind == "key":
            if not isinstance(cur, dict) or arg not in cur:
                raise Problem(f"path {path!r}: no key {arg!r}")
            cur = cur[arg]
        elif kind == "index":
            if not isinstance(cur, list) or not -len(cur) <= arg < len(cur):
                raise Problem(f"path {path!r}: no index [{arg}]")
            cur = cur[arg]
        else:
            key, val = arg
            if not isinstance(cur, list):
                raise Problem(f"path {path!r}: [{key}={val}] needs a list")
            hit = [x for x in cur if isinstance(x, dict) and str(x.get(key)) == val]
            if not hit:
                raise Problem(f"path {path!r}: no element with {key}={val}")
            if len(hit) > 1:
                raise Problem(f"path {path!r}: {len(hit)} elements with {key}={val}")
            cur = hit[0]
    return cur


def resolve(obj, path: str):
    tokens, agg = parse_path(path)
    cur = walk(obj, tokens, path)
    if not agg:
        return cur
    if agg == "len":
        if not isinstance(cur, (list, dict)):
            raise Problem(f"path {path!r}: |len needs a list")
        return len(cur)
    op, _, sub = agg.partition(":")
    if op not in ("sum", "max", "min", "sumprod") or not isinstance(cur, list):
        raise Problem(f"path {path!r}: unknown aggregate {agg!r}")
    if op == "sumprod":
        left, star, right = sub.partition("*")
        if not star:
            raise Problem(f"path {path!r}: |sumprod needs <path>*<path>")
        pairs = [(resolve(item, left), resolve(item, right)) for item in cur]
        if any(not (is_number(a) and is_number(b)) for a, b in pairs):
            raise Problem(f"path {path!r}: |sumprod found a value that is not a number")
        return sum(a * b for a, b in pairs)
    vals = [resolve(item, sub) if sub else item for item in cur]
    if any(not is_number(v) for v in vals):
        raise Problem(f"path {path!r}: |{op} found a value that is not a number")
    return {"sum": sum, "max": max, "min": min}[op](vals)


# ---------------------------------------------------------------- numbers

def is_number(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def decimals_of(v) -> int | None:
    if not is_number(v):
        return None
    if isinstance(v, int):
        return 0
    text = repr(v)
    if "e" in text or "E" in text:
        return None
    return len(text.split(".")[1].rstrip("0")) if "." in text else 0


def round_half_up(x, nd: int):
    q = Decimal(1).scaleb(-nd)
    d = Decimal(repr(x)).quantize(q, rounding=ROUND_HALF_UP)
    return int(d) if nd <= 0 else float(d)


def default_round(x) -> int | None:
    if isinstance(x, int):
        return None
    ax = abs(x)
    return 0 if ax >= 100 else 1 if ax >= 10 else 2


def shaped(raw, src: dict, value=None):
    """The raw value after scale and round, and the decimals used."""
    if not is_number(raw):
        return raw, None
    x = raw * src.get("scale", 1)
    nd = src.get("round")
    if nd is None:
        nd = decimals_of(value) if value is not None and is_number(value) else default_round(x)
    if nd is None:
        return x, None
    return round_half_up(x, nd), nd


def same(a, b) -> bool:
    if is_number(a) and is_number(b):
        return abs(a - b) <= 1e-9 * max(1.0, abs(a), abs(b))
    return a == b


def fmt(v) -> str:
    if is_number(v):
        if isinstance(v, int) or float(v).is_integer() and abs(v) >= 1000:
            return f"{int(v):,}"
        return f"{v:,}"
    return str(v)


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos}


def calc(expr: str, env: dict):
    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and is_number(node.value):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in env:
                raise Problem(f"expr {expr!r}: unknown name {node.id!r}")
            return env[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.left), ev(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in ("min", "max", "abs") and not node.keywords):
            return {"min": min, "max": max, "abs": abs}[node.func.id](*[ev(a) for a in node.args])
        raise Problem(f"expr {expr!r}: only numbers, names, + - * / and min, max, abs")
    try:
        return ev(ast.parse(expr, mode="eval"))
    except SyntaxError as exc:
        raise Problem(f"expr {expr!r}: {exc.msg}") from None


# ---------------------------------------------------------------- build

def entry_errors(e: dict) -> list:
    """Schema errors of one entry (ids, required fields, source kind)."""
    errs = []
    for key in REQUIRED:
        if not e.get(key):
            errs.append(f"has no {key}")
    eid = e.get("id")
    if isinstance(eid, str):
        if not ID_RE.match(eid):
            errs.append("id does not match <city>.<area>.<subject>.<measure> "
                        "(lower case a-z, 0-9 and _, 4 to 6 segments)")
        parts = eid.split(".")
        if parts[0] not in CITIES:
            errs.append(f"id names no known city {CITIES}")
        if len(parts) > 1 and parts[1] != e["_area"]:
            errs.append(f"id belongs to area {parts[1]!r}, not to {e['_area']!r} (file name)")
    elif eid is not None:
        errs.append("id must be a string")
    src = e.get("source")
    if not isinstance(src, dict) or src.get("kind") not in KINDS:
        errs.append(f"source.kind must be one of {KINDS}")
    return errs


def validate(entries: list) -> tuple[list, list]:
    """Split entries into accepted ones and rejected ones with their errors.

    A rejected entry does not enter the register; the register lists it under
    "rejected", and build and check report it, so one broken fragment does not
    hold back the numbers of the others.
    """
    accepted, rejected, seen = [], [], {}
    for e in sorted(entries, key=lambda x: (x.get("_file", ""), str(x.get("id")))):
        errs = entry_errors(e)
        eid = e.get("id")
        if isinstance(eid, str) and eid in seen and not errs:
            errs.append(f"id is already defined in {seen[eid]}")
        if errs:
            rejected.append({"file": e.get("_file"), "id": eid, "errors": errs})
            continue
        seen[eid] = e.get("_file")
        accepted.append(e)
    return accepted, rejected


def resolve_entry(e: dict, calls: dict, done: dict) -> dict:
    """Resolve one entry. Returns the register entry (without private keys)."""
    src = dict(e["source"])
    kind = src["kind"]
    out = {k: v for k, v in e.items() if not k.startswith("_")}
    problems, versions, receipt = [], set(), None
    given = e.get("value")
    raw = None
    try:
        if kind == "toolkit":
            cids = src.get("call_ids") or ([src["call_id"]] if src.get("call_id") else [])
            if not cids or not src.get("path"):
                raise Problem("toolkit source needs call_id (or call_ids) and path")
            if len(set(cids)) != len(cids):
                raise Problem("call_ids lists a call twice")
            path = src["path"]
            vals = []
            for cid in cids:
                call = calls.get(cid)
                if call is None:
                    raise Problem(f"call_id {cid} is not in data/calllog.jsonl")
                if src.get("tool") and call.get("tool") != src["tool"]:
                    raise Problem(f"call {cid} is a {call.get('tool')} call, not {src['tool']}")
                if call.get("status") not in (None, "finished"):
                    raise Problem(f"call {cid} has status {call.get('status')}")
                resp = call.get("response")
                if isinstance(resp, dict) and resp.get("pending"):
                    raise Problem(f"call {cid} still has pending parts")
                root = call.get("args") if path.startswith("args.") else resp
                vals.append(resolve(root, path[5:] if path.startswith("args.") else path))
                versions.add(call.get("data_version"))
            if len(vals) == 1:
                raw = vals[0]
            else:
                across = src.get("across", "sum")
                if across not in ("sum", "max", "min") or not all(is_number(v) for v in vals):
                    raise Problem("several calls need numbers and across = sum, max or min")
                raw = {"sum": sum, "max": max, "min": min}[across](vals)
            receipt = cids[0]
        elif kind == "script":
            for cid in src.get("call_ids", []):
                call = calls.get(cid)
                if call is None:
                    problems.append(f"input call_id {cid} is not in data/calllog.jsonl")
                else:
                    versions.add(call.get("data_version"))
            for name in src.get("inputs", []):
                if not (ROOT / name).exists():
                    problems.append(f"input file {name} does not exist")
            if src.get("script") and not (ROOT / src["script"]).exists():
                problems.append(f"script {src['script']} does not exist")
            if not src.get("step"):
                problems.append("script source needs a step")
            receipt = (src.get("call_ids") or [None])[0]
            if not (src.get("output") and src.get("path")):
                raise Problem("script source needs output and path: the value is not checked")
            raw = resolve(load_output(src["output"]), src["path"])
        elif kind == "calc":
            env = {}
            for name, ref in (src.get("inputs") or {}).items():
                dep = done.get(ref)
                if dep is None:
                    raise Problem(f"calc input {ref} is not in the register")
                if not dep.get("verified"):
                    problems.append(f"calc input {ref} is not verified")
                env[name] = dep.get("value")
                if dep.get("data_version"):
                    versions.add(dep["data_version"])
                receipt = receipt or dep.get("call_id")
            raw = calc(src.get("expr", ""), env)
        else:  # external
            if not str(src.get("url", "")).startswith("https://"):
                problems.append("external source needs an https url")
            if given is None:
                raise Problem("external source needs a value")
            raw = given
    except Problem as exc:
        problems.append(str(exc))
        raw = None

    if raw is not None:
        value, nd = shaped(raw, src, given)
        if given is None:
            out["value"] = value
        elif not same(given, value):
            problems.append(f"value {fmt(given)} differs from the source: {fmt(value)}"
                            + (f" (raw {raw!r})" if raw != value else ""))
        if is_number(raw) and raw != value:
            out["raw"] = raw
    elif given is None:
        out["value"] = None

    versions.discard(None)
    if len(versions) > 1:
        problems.append(f"inputs from several data versions: {sorted(versions)}")
    out["data_version"] = sorted(versions)[0] if versions else None
    out["verified"] = not problems
    out["call_id"] = receipt if not problems else None
    out["problems"] = problems
    if not problems:
        del out["problems"]
    return out


def build_register(calls: dict) -> tuple[dict, list]:
    """Return (register, file_errors). Rejected entries are listed in the register."""
    entries, file_errors = load_fragments()
    accepted, rejected = validate(entries)
    done: dict = {}
    pending = sorted(accepted, key=lambda e: e["id"])
    # toolkit, script and external first; calc entries once their inputs exist
    for e in [x for x in pending if x["source"]["kind"] != "calc"]:
        done[e["id"]] = resolve_entry(e, calls, done)
    calcs = [x for x in pending if x["source"]["kind"] == "calc"]
    while calcs:
        ready = [e for e in calcs
                 if all(r in done for r in (e["source"].get("inputs") or {}).values())]
        if not ready:  # missing inputs or a cycle: resolve anyway and report it
            ready = calcs
        for e in ready:
            done[e["id"]] = resolve_entry(e, calls, done)
        calcs = [e for e in calcs if e["id"] not in done]
    versions = sorted({e["data_version"] for e in done.values() if e.get("data_version")})
    register = {
        "schema": SCHEMA,
        "about": ("Every number shown in the README, the twin and the film. Built by "
                  "uv run python -m twin_api.register (from backend/) build from data/numbers.d/; checked by "
                  "uv run python -m twin_api.register (from backend/) check against data/calllog.jsonl."),
        "boundary_ref": BOUNDARY_REF,
        "data_versions": versions,
        "count": len(done),
        "verified": sum(1 for e in done.values() if e["verified"]),
        "rejected_count": len(rejected),
        "numbers": [order_keys(done[k]) for k in sorted(done)],
        "rejected": rejected,
    }
    return register, file_errors


KEY_ORDER = ("id", "value", "unit", "text", "verified", "call_id", "data_version",
             "source", "raw", "display", "used_in", "note", "problems")


def order_keys(e: dict) -> dict:
    out = {k: e[k] for k in KEY_ORDER if k in e}
    out.update({k: v for k, v in e.items() if k not in out})
    return out


def dump(register: dict) -> str:
    return json.dumps(register, indent=1, ensure_ascii=False) + "\n"


def report_rejected(register: dict, limit: int = 12) -> list:
    """One line per fragment file with rejected entries, plus a few examples."""
    lines, by_file = [], {}
    for r in register.get("rejected", []):
        by_file.setdefault(r["file"], []).append(r)
    for name, rows in by_file.items():
        lines.append(f"{name}: {len(rows)} entries rejected")
        for r in rows[:limit]:
            lines.append(f"  {r['id']!r}: {'; '.join(r['errors'])}")
        if len(rows) > limit:
            lines.append(f"  ... and {len(rows) - limit} more")
    return lines


def cmd_build(_ns) -> int:
    calls = load_log()
    register, file_errors = build_register(calls)
    REGISTER.write_text(dump(register), encoding="utf-8")
    open_ = [e for e in register["numbers"] if not e["verified"]]
    print(f"wrote {rel(REGISTER)}: {register['count']} numbers, "
          f"{register['verified']} verified, {len(open_)} not verified, "
          f"{register['rejected_count']} rejected")
    for e in open_:
        print(f"  not verified: {e['id']}: {'; '.join(e.get('problems', []))}")
    for err in file_errors:
        print("error:", err)
    for line in report_rejected(register):
        print("rejected:", line)
    return 1 if file_errors or register["rejected_count"] else 0


# ---------------------------------------------------------------- check

README_DROP = [
    # a block that holds no register numbers (ports, versions, commands)
    re.compile(r"<!-- numbers:ignore:begin -->.*?<!-- numbers:ignore:end -->", re.S),
    re.compile(r"```.*?```", re.S),          # fenced code
    re.compile(r"<!--.*?-->", re.S),          # comments
    re.compile(r"`[^`\n]*`"),                 # inline code
    re.compile(r"\]\([^)]*\)"),               # link targets
    re.compile(r"https?://\S+"),              # bare links
]
README_IGNORE = [
    re.compile(r"\b\d{4}-\d{2}-\d{2}[a-z]?\b"),          # dates, data versions
    re.compile(r"\b\d{1,2}:\d{2}\b"),                    # clock times
    re.compile(r"\b1-in-[\d,]+(?:-year)?\b"),             # return periods of the brief
    re.compile(r"\bSSP\d-\d\.\d\b"),                     # climate scenarios
    re.compile(r"(?<![\d,.])(?:1[5-9]|20|21)\d{2}(?!\d|[.,]\d)"),  # years
    re.compile(r"^[ \t]*\d+\.[ \t]", re.M),              # ordered list markers
    re.compile(r"\b\d+(?:st|nd|rd|th)\b"),               # ordinals
]
README_NUMBER = re.compile(r"(?<![\w.,-])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w])")


def readme_numbers(text: str) -> list[tuple[str, float, int, int]]:
    """(token, value, decimals, line) for every number in README prose."""
    for rx in README_DROP:
        text = rx.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
    for rx in README_IGNORE:
        text = rx.sub(lambda m: " " * len(m.group(0)), text)
    found = []
    for m in README_NUMBER.finditer(text):
        token = m.group(0)
        whole = m.group(1).replace(",", "")
        dec = m.group(2) or ""
        value = float(whole + dec) if dec else int(whole)
        line = text.count("\n", 0, m.start()) + 1
        found.append((token, value, len(dec) - 1 if dec else 0, line))
    return found


def matches(value, decimals: int, entry_value) -> bool:
    if not is_number(entry_value):
        return False
    return same(round_half_up(entry_value, decimals), value)


SKIP_PARTS = {".git", "node_modules", "vendor", "raw", "numbers.d", ".claude", ".venv", "dist"}


def twin_ids() -> dict:
    """Register ids quoted in the twin's code and in the repo's data files.

    Data files are JSON and GeoJSON outside data/raw and data/numbers.d, for
    example the field "numbers" in network/crossings.geojson that maps
    feature fields to register ids.
    """
    found: dict = {}
    rx = re.compile(r"""['"`]((?:%s)\.[a-z0-9_]+(?:\.[a-z0-9_]+){2,4})['"`]""" % "|".join(CITIES))
    paths = []
    if TWIN.is_dir():
        for pattern in ("*.js", "*.ts", "*.tsx"):
            paths += sorted(TWIN.rglob(pattern))
    for pattern in ("*.json", "*.geojson"):
        paths += sorted(ROOT.rglob(pattern))
    for path in paths:
        if SKIP_PARTS & set(path.relative_to(ROOT).parts) or path == REGISTER:
            continue
        if path.stat().st_size > 30_000_000:
            continue
        for m in rx.finditer(path.read_text(encoding="utf-8", errors="replace")):
            found.setdefault(m.group(1), rel(path))
    return found


def cmd_check(ns) -> int:
    errors, warnings = [], []
    calls = load_log()
    register, file_errors = build_register(calls)
    errors += file_errors
    if register["rejected_count"]:
        errors.append(f"{register['rejected_count']} entries rejected:")
        errors += ["  " + line for line in report_rejected(register)]
    entries = register["numbers"]

    # the register file matches the fragments and the call log
    if not REGISTER.exists():
        errors.append(f"{rel(REGISTER)} is missing: run uv run python -m twin_api.register (from backend/) build")
    else:
        current = REGISTER.read_text(encoding="utf-8")
        if current != dump(register):
            errors.append(f"{rel(REGISTER)} is out of date: run uv run python -m twin_api.register (from backend/) build")

    for e in entries:
        problems = e.get("problems", [])
        mismatch = [p for p in problems if "differs from the source" in p]
        if mismatch:
            errors.append(f"{e['id']}: {'; '.join(mismatch)}")
        elif problems:
            (errors if ns.strict else warnings).append(
                f"{e['id']}: not verified: {'; '.join(problems)}")

    main_version = max(register["data_versions"], key=lambda v: sum(
        1 for e in entries if e.get("data_version") == v), default=None)
    for e in entries:
        if e.get("data_version") and e["data_version"] != main_version:
            warnings.append(f"{e['id']}: data version {e['data_version']}, "
                            f"most numbers use {main_version}")

    # README: every number in prose has a register entry with that value
    values = [e["value"] for e in entries if is_number(e.get("value")) and e["verified"]]
    unverified = [e["value"] for e in entries if is_number(e.get("value")) and not e["verified"]]
    if README.exists():
        text = README.read_text(encoding="utf-8")
        for tok, val, dec, line in readme_numbers(text):
            if any(matches(val, dec, v) for v in values):
                continue
            if any(matches(val, dec, v) for v in unverified):
                (errors if ns.strict else warnings).append(
                    f"README.md line {line}: {tok} matches only entries that are not verified")
            else:
                errors.append(f"README.md line {line}: {tok} is not a value in the register")
        if TABLE_BEGIN in text:
            block = text.split(TABLE_BEGIN, 1)[1].split(TABLE_END, 1)[0].strip()
            if block != table_markdown(register).strip():
                errors.append("README.md: the today-versus-plan table is out of date: "
                              "run uv run python -m twin_api.register (from backend/) readme")
    else:
        warnings.append("README.md is missing")

    # twin: every id it asks for exists
    ids = {e["id"]: e for e in entries}
    for tid, where in sorted(twin_ids().items()):
        if tid not in ids:
            warnings.append(f"{where} asks for {tid}, which is not in the register")
        elif not ids[tid]["verified"]:
            warnings.append(f"{where} shows {tid}, which is not verified")

    # call log: one entry per call id, every downloaded file still on disk
    log_lines, seen, versions = 0, {}, {}
    if LOG.exists():
        with open(LOG, encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                log_lines += 1
                entry = json.loads(line)
                cid = entry.get("call_id")
                if cid:
                    if cid in seen:
                        warnings.append(f"data/calllog.jsonl line {n}: call {cid} also on line {seen[cid]}")
                    seen.setdefault(cid, n)
                    versions[entry.get("data_version")] = versions.get(entry.get("data_version"), 0) + 1
                for f in entry.get("files") or []:
                    if f.get("path") and not (ROOT / f["path"]).exists():
                        warnings.append(f"data/calllog.jsonl line {n}: file {f['path']} is missing")
                    elif not f.get("path"):
                        warnings.append(f"data/calllog.jsonl line {n}: a download of call {cid} failed")
    print(f"call log: {log_lines} entries, {len(seen)} with a call id, data versions "
          + ", ".join(f"{v} ({c})" for v, c in sorted(versions.items(), key=lambda x: str(x[0]))))

    for w in warnings:
        print("warning:", w)
    for err in errors:
        print("error:", err)
    print(f"{len(entries)} numbers, {register['verified']} verified; "
          f"{len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


# ---------------------------------------------------------------- show, table

def cmd_show(ns) -> int:
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    calls = load_log()
    ids = {e["id"]: e for e in register["numbers"]}
    rc = 0
    for wanted in ns.ids:
        hits = [ids[wanted]] if wanted in ids else [e for k, e in ids.items() if k.startswith(wanted)]
        if not hits:
            print(f"{wanted}: not in the register")
            rc = 1
        for e in hits:
            src = e["source"]
            print(f"{e['id']} = {fmt(e.get('value'))} {e.get('unit', '')}")
            print(f"  {e.get('text', '')}")
            print(f"  verified: {'yes' if e['verified'] else 'no'}"
                  + ("" if e["verified"] else f" ({'; '.join(e.get('problems', []))})"))
            if src["kind"] == "toolkit":
                cids = src.get("call_ids") or [src.get("call_id")]
                for cid in cids:
                    call = calls.get(cid, {})
                    print(f"  receipt: {src.get('tool')} call {cid}, data version "
                          f"{call.get('data_version')}, logged {call.get('ts_utc')}")
                    print(f"  arguments: {json.dumps(call.get('args'), ensure_ascii=False)[:300]}")
                if len(cids) > 1:
                    print(f"  the value at the path is taken from each call: {src.get('across', 'sum')}")
                print(f"  path: {src['path']} -> {e.get('raw', e.get('value'))!r}"
                      + (f", scale {src['scale']}" if "scale" in src else "")
                      + (f", rounded to {src['round']} decimals" if "round" in src else ""))
            elif src["kind"] == "script":
                print(f"  script: {src.get('script')}; inputs from calls {', '.join(src.get('call_ids', []))}")
                print(f"  step: {src.get('step')}")
                print(f"  command: {src.get('command')}")
                if src.get("output"):
                    print(f"  output: {src['output']} at {src.get('path')} -> "
                          f"{e.get('raw', e.get('value'))!r}")
            elif src["kind"] == "calc":
                print(f"  calc: {src.get('expr')} with "
                      + ", ".join(f"{k} = {v}" for k, v in (src.get("inputs") or {}).items()))
            else:
                print(f"  source: {src.get('title')} {src.get('url')}")
            print()
    return rc


def cell(register_ids: dict, key: str) -> str:
    e = register_ids.get(key)
    if e is None or not e.get("verified") or e.get("value") is None:
        return "open"
    return fmt(e["value"])


def table_markdown(register: dict) -> str:
    ids = {e["id"]: e for e in register["numbers"]}
    rows = [
        "| Hazard (worst case of the brief) | Residents in the zone today "
        "| Residents in the zone with the plan | Built area in the zone today (m²) "
        "| Built area in the zone with the plan (m²) |",
        "|---|---:|---:|---:|---:|",
    ]
    for layer, label in HAZARDS:
        rows.append(f"| {label} "
                    f"| {cell(ids, f'valencia.today.{layer}.residents_in_zone')} "
                    f"| {cell(ids, f'valencia.plan.{layer}.residents_in_zone')} "
                    f"| {cell(ids, f'valencia.today.{layer}.built_m2_in_zone')} "
                    f"| {cell(ids, f'valencia.plan.{layer}.built_m2_in_zone')} |")
    return "\n".join(rows) + "\n"


def cmd_table(_ns) -> int:
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    print(table_markdown(register), end="")
    return 0


def cmd_readme(_ns) -> int:
    register = json.loads(REGISTER.read_text(encoding="utf-8"))
    text = README.read_text(encoding="utf-8")
    if TABLE_BEGIN not in text or TABLE_END not in text:
        print(f"README.md has no {TABLE_BEGIN} ... {TABLE_END} block")
        return 1
    head, rest = text.split(TABLE_BEGIN, 1)
    _, tail = rest.split(TABLE_END, 1)
    new = f"{head}{TABLE_BEGIN}\n{table_markdown(register)}{TABLE_END}{tail}"
    if new != text:
        README.write_text(new, encoding="utf-8")
        print("README.md: table updated")
    else:
        print("README.md: table already current")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Number register: build, check, show")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build").set_defaults(fn=cmd_build)
    p = sub.add_parser("check")
    p.add_argument("--strict", action="store_true", help="unverified entries are errors")
    p.set_defaults(fn=cmd_check)
    p = sub.add_parser("show")
    p.add_argument("ids", nargs="+", help="ids or id prefixes")
    p.set_defaults(fn=cmd_show)
    sub.add_parser("table").set_defaults(fn=cmd_table)
    sub.add_parser("readme").set_defaults(fn=cmd_readme)
    ns = ap.parse_args()
    return ns.fn(ns)


if __name__ == "__main__":
    sys.exit(main())
