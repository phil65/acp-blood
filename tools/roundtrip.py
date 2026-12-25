"""Check the codecs: random valid values of every schema type must survive decode + encode.

    blood build acp.roundtrip.main -o build/roundtrip && python3 -I tools/roundtrip.py build/roundtrip [seed]
"""

import json
import random
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCE = (ROOT / "examples/roundtrip.blood").read_text()
DEFS: dict = {}
PATCH: set[str] = set()
TEXT = ["", "x", "héllo", 'quote " \\ \n', "日本", "_vendor/x", "a" * 40, "\u2028🙂"]


class Soft:
    """A value whose field may be missing afterwards: `null` or `[]` where that means omitted, or an unknown field."""

    def __init__(self, value: object) -> None:
        self.value = value


INTS = {"uint16": [0, 7, 65535], "uint32": [0, 2**32 - 1], "uint64": [0, 2**53 + 1, 2**64 - 1], "int32": [-32022, 0, 2**31 - 1]}


def load(version: str) -> list[str]:
    """Makes `version` the one values are made for, and gives the names of its types."""
    global DEFS, PATCH  # noqa: PLW0603
    DEFS = json.loads((ROOT / f"schema/{version}/schema.unstable.json").read_text())["$defs"]
    PATCH = set((ROOT / f"tools/patch_fields_{version}.txt").read_text().split())
    return [n for n in DEFS if f'"{version}.{n}" => again' in SOURCE]


def merge(a: dict, b: object) -> dict:
    return {**a, **b} if isinstance(b, dict) else a


def make(r: random.Random, o: dict, owner: str = "", depth: int = 0) -> object:
    if "$ref" in o:
        name = o["$ref"].rsplit("/", 1)[1]
        return make(r, DEFS[name], name, depth + 1)
    if "const" in o:
        return o["const"]
    out: object = None
    variants = o.get("anyOf") or o.get("oneOf")
    if variants:
        v = r.choice(variants)
        out = make(r, v, "", depth)
        if "properties" in v and "const" not in str(v["properties"]) and isinstance(out, dict):
            for k, p in v["properties"].items():  # the open end of a tagged union
                if p == {"type": "string"} or p.get("type") == "string":
                    out[k] = "_custom"
            if any(p.get("type") == "string" for p in v["properties"].values()):
                out["zExtra"] = {"b": [1, 2.5, None], "a": "kept"}
        if not (isinstance(out, dict) and o.get("properties")):
            return out
    for part in o.get("allOf", []):
        got = make(r, part, "", depth)
        out = merge(out, got) if isinstance(out, dict) else got
    if o.get("allOf") and "properties" not in o:
        return out
    t = o.get("type")
    if isinstance(t, list):
        t = r.choice(t)
    if t == "object" or "properties" in o:
        res = {}
        req = o.get("required", [])
        for k, p in o.get("properties", {}).items():
            if isinstance(out, dict) and k in out:
                continue
            if k in req or r.random() < max(0.15, 0.7 - depth * 0.12):
                v = make(r, p, "", depth + 1)
                soft = k not in req and f"{owner}.{k}" not in PATCH
                if soft and p.get("x-deserialize-default-on-null") and r.random() < 0.2:
                    v = None
                # Omitted and `null` (or an empty list) are the same thing except in patches.
                res[k] = Soft(v) if soft and v in (None, []) else v
        if "properties" in o and not variants and r.random() < 0.2:
            res["zzUnknown"] = Soft({"a": [1, {"b": None}]})
        extra = o.get("additionalProperties")
        if isinstance(extra, dict):
            res |= {f"k{i}": make(r, extra, "", depth + 1) for i in range(r.randrange(3))}
        elif extra and "properties" not in o:
            res |= {"k": r.choice([1, "v", None, {"n": 1.5}])}
        return merge(res, out)
    match t:
        case "string":
            return r.choice(TEXT)
        case "integer":
            low, high = o.get("minimum", -(2**63)), o.get("maximum", 2**64)
            return r.choice([n for n in INTS.get(o.get("format", ""), [-(2**63), 1 - 2**53, -1, 0, 2**53 - 1, 2**63 - 1]) if low <= n <= high] or [low])
        case "number":
            return r.choice([0.5, 1.25, -3.5, 1e21])
        case "boolean":
            return r.random() < 0.5
        case "array":
            return [make(r, o["items"], "", depth + 1) for _ in range(r.randrange(o.get("minItems", 0), 3) or o.get("minItems", 0))]
        case "null":
            return None
    return r.choice([1, "any", {"deep": [True]}, [1]])


def same(want: object, got: object) -> bool:
    """Equal, but for soft values and an omitted field with the default `{}` that is written out."""
    if isinstance(want, Soft):
        return same(want.value, got) or (want.value is None and got == {})
    if isinstance(want, dict) and isinstance(got, dict):
        extra = got.keys() - want.keys()
        return extra <= {"capabilities", "sessionCapabilities", "auth", "properties"} and all(got[k] == {} for k in extra) and all(same(v, got[k]) if k in got else isinstance(v, Soft) for k, v in want.items())
    if isinstance(want, list) and isinstance(got, list):
        return len(want) == len(got) and all(map(same, want, got))
    return want == got and isinstance(want, bool) == isinstance(got, bool)


def unique(pairs: list[tuple[str, object]]) -> dict:
    assert len({k for k, _ in pairs}) == len(pairs), f"repeated key in {pairs}"
    return dict(pairs)


def dump(value: object, **options: bool) -> str:
    return json.dumps(value, default=lambda soft: soft.value, **options)


def main() -> int:
    r = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 1)
    cases = [(f"{v}.{n}", make(r, DEFS[n], n)) for v in ("v1", "v2") for n in load(v) for _ in range(40)]
    text = "".join(f"{n}\t{dump(v, ensure_ascii=r.random() < 0.5)}\n" for n, v in cases)
    run = subprocess.run([sys.argv[1]], input=text.encode(), capture_output=True, check=True)
    lines = run.stdout.decode().split("\n")[:-1]
    assert len(lines) == len(cases), (len(lines), len(cases))
    bad: dict[str, list[str]] = {}
    for (n, want), line in zip(cases, lines, strict=True):
        if line.startswith("error:") or not same(want, json.loads(line, object_pairs_hook=unique)):
            bad.setdefault(n, []).append(f"  in  {dump(want)[:500]}\n  out {line[:500]}")
    for n, rows in list(bad.items())[:12]:
        print(f"{n}: {len(rows)} of 40\n{rows[0]}")
    print(f"{len(cases) // 40} types, {len(cases)} values, {sum(map(len, bad.values()))} wrong in {len(bad)} types")
    return bool(bad)


if __name__ == "__main__":
    raise SystemExit(main())
