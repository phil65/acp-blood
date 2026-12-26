"""Generate, from the ACP schemas, `schema.blood` (types + codecs) and `methods.blood` (typed
calls) for v2, `schema_v1.blood` and `methods_v1.blood` for v1, and `examples/roundtrip.blood` (codec check).

    python3 -I tools/generate.py [--check]
    python3 -I tools/generate.py --fetch COMMIT    # another commit of the upstream schema first

`tools/patch_fields_v*.txt` list the fields where an omitted key, `null` and a value mean three
different things (`MaybeUndefined` in the Rust SDK); JSON Schema cannot say that.
"""

import json
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UPSTREAM = "https://raw.githubusercontent.com/agentclientprotocol/agent-client-protocol"


def fetch(commit: str) -> None:
    for name in ("v1/schema", "v1/meta", "v2/schema", "v2/meta"):
        with urllib.request.urlopen(f"{UPSTREAM}/{commit}/schema/{name}.unstable.json") as r:
            (ROOT / f"schema/{name}.unstable.json").write_bytes(r.read())
    (ROOT / "schema/COMMIT").write_text(commit + "\n")


if "--fetch" in sys.argv:
    fetch(sys.argv[sys.argv.index("--fetch") + 1])
COMMIT = (ROOT / "schema/COMMIT").read_text().strip()
VALUE = "std.json.Value"
BAD = "std.json.Bad"

# The JSON-RPC envelopes come from the `jsonrpc` package; the rest are plain JSON.
SKIP = {f"{s}{k}" for s in ("Agent", "Client", "Proxy") for k in ("Request", "Response", "Notification")}
SKIP |= {"ExtRequest", "ExtResponse", "ExtNotification"}
PASSED_THROUGH = {
    "RequestId": "jsonrpc.Id",
    "ExtRequest": VALUE,
    "ExtResponse": VALUE,
    "ExtNotification": VALUE,
    "ProxySuccessorResponse": VALUE,
    "ErrorData": VALUE,  # its shape depends on the error code, which a decoder here cannot see
    "MessageMcpResponse": "acp.wire.McpAnswer",  # one of two shapes without a discriminator
}

SCHEMA: dict = {}
DEFS: dict = {}
PATCH: set[str] = set()
ALIAS: dict[str, str] = {}
VERSION, SPACE = 0, ""


def load(version: int) -> None:
    """Makes `version` the one that everything below reads."""
    global SCHEMA, DEFS, PATCH, ALIAS, VERSION, SPACE  # noqa: PLW0603
    SCHEMA = json.loads((ROOT / f"schema/v{version}/schema.unstable.json").read_text())
    DEFS = SCHEMA["$defs"]
    PATCH = set((ROOT / f"tools/patch_fields_v{version}.txt").read_text().split())
    VERSION, SPACE = version, "acp" if version == 2 else f"acp.v{version}"
    ALIAS = dict(PASSED_THROUGH)
    for name, d in DEFS.items():
        if set(d) - {"description", "x-side", "x-method"} == {"allOf"}:
            ALIAS[name] = d["allOf"][0]["$ref"].rsplit("/", 1)[1]


def tables() -> dict[str, dict[str, dict[str, str]]]:
    """Per side the methods it answers, with the types of `request` and `result`, or `notification`."""
    if "x-methods" in SCHEMA:
        return {s: {m: {k: v.rsplit("/", 1)[1] for k, v in x.items()} for m, x in t.items()} for s, t in SCHEMA["x-methods"].items()}
    out: dict = {}
    kinds = {"Request": "request", "Response": "result", "Notification": "notification"}
    for name, d in DEFS.items():
        if "x-method" in d:
            (kind,) = [k for end, k in kinds.items() if name.endswith(end)]
            out.setdefault(d["x-side"], {}).setdefault(d["x-method"], {})[kind] = name
    return {s: dict(sorted(t.items())) for s, t in out.items()}


KEYWORDS = set(
    "as break const continue copy default defer else enum errdefer extern fail fails false fn for fork from "
    "if impl in is layer let linear loop match move mut namespace needs priv provide pub race recur region "
    "requires return scope self service struct test trait true try type unsafe view where while with".split()
)
SCOPE = "ElicitationScope"


def snake(s: str) -> str:
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s.lstrip("_"))
    return s.replace("-", "_").lower()


def ident(s: str) -> str:
    s = snake(s)
    return f"r#{s}" if s in KEYWORDS else s


def pascal(s: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in re.split(r"[_\-/.$ ]+", s) if p)


def q(s: str) -> str:
    return json.dumps(s).replace("$", "$$")


def ref(o: dict) -> str | None:
    if "$ref" in o:
        n = o["$ref"].rsplit("/", 1)[1]
        return ALIAS.get(n, n)
    if len(o.get("allOf", [])) == 1:
        return ref(o["allOf"][0])
    return None


def doc(text: str | None, indent: str = "") -> str:
    if not text:
        return ""
    first = text.strip().split("\n\n")[0].replace("\n", " ")
    return f"{indent}/// {first}\n"


def base_type(p: dict) -> tuple[str, bool]:
    """The Blood type of a property and whether `null` is allowed."""
    if r := ref(p):
        return r, False
    if "anyOf" in p:
        rest = [v for v in p["anyOf"] if v != {"type": "null"}]
        assert len(rest) == 1 and len(p["anyOf"]) == 2, p
        return base_type(rest[0])[0], True
    t = p.get("type")
    if t is None:
        return VALUE, False
    null = isinstance(t, list)
    if null:
        (t,) = [x for x in t if x != "null"]
    match t:
        case "string":
            return "str", null
        case "boolean":
            return "bool", null
        case "number":
            return "f64", null
        case "integer":
            fmt = p.get("format", "int64")
            return {"uint16": "u16", "uint32": "u32", "uint64": "u64", "int32": "i32", "int64": "i64"}[fmt], null
        case "array":
            return f"Vec<{base_type(p['items'])[0]}>", null
        case "object":
            extra = p.get("additionalProperties")
            if isinstance(extra, dict):
                return f"std.Map<str, {base_type(extra)[0]}>", null
            return VALUE, null
    raise AssertionError(p)


class Field:
    def __init__(self, owner: str, key: str, p: dict, required: bool) -> None:
        self.key, self.name, self.doc = key, ident(key), p.get("description")
        self.type, null = base_type(p)
        # Shapes the codecs would get wrong; none of them occurs in ACP so far.
        assert not (required and null), f"{owner}.{key}: required and nullable"
        for inner in (p.get("items"), p.get("additionalProperties")):
            assert not isinstance(inner, dict) or not base_type(inner)[1], f"{owner}.{key}: nullable elements"
        self.lenient = bool(p.get("x-deserialize-default-on-error"))
        self.items = bool(p.get("x-deserialize-skip-invalid-items"))
        self.null_ok = bool(p.get("x-deserialize-default-on-null"))
        self.required = required
        clears = re.search(r"`null`\s+clears", self.doc or "")
        assert not clears or f"{owner}.{key}" in PATCH, f"{owner}.{key}: `null` clears it, so tools/patch_fields_v{VERSION}.txt should list it"
        if f"{owner}.{key}" in PATCH:
            self.kind = "patch"
        elif required and not null:
            self.kind = "plain"
        elif self.type.startswith("Vec<") and not null:
            self.kind = "list"  # omitted and empty mean the same
        elif p.get("default") == {}:
            self.kind = "default"
        else:
            self.kind = "opt"

    @property
    def full(self) -> str:
        return {"patch": f"std.FieldPatch<{self.type}>", "opt": f"Option<{self.type}>"}.get(self.kind, self.type)

    @property
    def empty(self) -> str:
        return "Map.new()" if self.type.startswith("std.Map<") else f"{self.type} {{}}"

    def decl(self) -> str:
        default = {"patch": " = .Unchanged", "opt": " = .None", "list": " = Vec.new()", "default": f" = {self.empty}"}
        return f"{doc(self.doc, '    ')}    pub {self.name}: {self.full}{default.get(self.kind, '')}\n"

    @property
    def local(self) -> str:
        return "f_" + snake(self.key)

    def init(self) -> str:
        if self.kind == "plain":
            return f"        let {self.local}: Option<{self.type}> = .None\n"
        start = {"patch": ".Unchanged", "opt": ".None", "list": "Vec.new()", "default": self.empty}
        return f"        let {self.local}: {self.full} = {start[self.kind]}\n"

    def read(self) -> str:
        item = self.type[4:-1] if self.type.startswith("Vec<") else ""
        strict = f"p.decode<{self.type}>()?"
        match self.kind:
            case "patch" if self.items:
                return f"acp.wire.list_patch<{item}>(p.read_raw()?)"
            case "patch" if self.lenient:
                return f"acp.wire.patch<{self.type}>(p.read_raw()?)"
            case "opt" if self.items:
                return f"acp.wire.list_opt<{item}>(p.read_raw()?)"
            case "opt" if self.lenient:
                return f"acp.wire.opt<{self.type}>(p.read_raw()?)"
            case "patch" | "opt":
                return f"p.decode<{self.full}>()?"
            case "list" if self.items:
                return f"acp.wire.list<{item}>(p.read_raw()?)"
            case "list" if self.lenient:
                return f"acp.wire.opt<{self.type}>(p.read_raw()?) ?? Vec.new()"
            case "list" if self.null_ok:
                return f"p.decode<Option<{self.type}>>()? ?? Vec.new()"
            case "default" if self.lenient:
                return f"acp.wire.opt<{self.type}>(p.read_raw()?) ?? {self.empty}"
            case "default" if self.null_ok:
                return f"p.decode<Option<{self.type}>>()? ?? {self.empty}"
            case "plain" if self.items:
                return f".Some(acp.wire.list<{item}>(p.read_raw()?))"
            case "plain" if self.lenient and item:
                return f".Some(acp.wire.opt<{self.type}>(p.read_raw()?) ?? Vec.new())"
            case "plain" if self.lenient:
                raise AssertionError(f"required lenient {self.key}")
            case "plain":
                return f".Some({strict})"
        return strict

    def finish(self) -> tuple[str, str]:
        if self.kind == "plain":
            return f"        let .Some(v_{snake(self.key)}) = move {self.local} else {{ fail acp.wire.missing({q(self.key)}) }}\n", f"v_{snake(self.key)}"
        return "", self.local

    def write(self) -> str:
        args = f"(mut out, mut at, mut first, {q(self.key)}, x.{self.name})"
        call = {"patch": "field_patch", "opt": "field_opt"}.get(self.kind, "field")
        if self.kind == "list":
            return f"    if x.{self.name}.len() > 0 {{ acp.wire.field{args} }}\n"
        return f"    acp.wire.{call}{args}\n"


def impl(name: str, to_json: str, from_json: str, param: str = "bytes", absent: str | None = None) -> str:
    absent = absent or f"fail acp.wire.missing({q(name)})"
    return (
        f"impl std.Json for {name} {{\n"
        f"    fn to_json(x: Self, mut out: [u8], mut at: u64) {{\n{to_json}    }}\n"
        f"    fn from_json(bytes: [u8], mut at: u64) -> {name} fails {{ {BAD} }} {{ std.Json.from_json_at(bytes, mut at, 0)? }}\n"
        f"    fn from_json_at(bytes: [u8], mut at: u64, _depth: u64) -> {name} fails {{ {BAD} }} {{\n{from_json}    }}\n"
        f"    fn absent() -> {name} fails {{ {BAD} }} {{ {absent} }}\n"
        "}\n\n"
    )


OBJECT_TO_JSON = """        let first = true
        std.json.put(mut out, mut at, "{{")
        {name}.put_fields(x, mut out, mut at, mut first)
        std.json.put(mut out, mut at, "}}")
"""
PUT = "pub fn {name}.put_fields(x: {name}, mut out: [u8], mut at: u64, mut first: bool) {{\n"
SPAN = """        let start = std.json.skip_ws(bytes, at)
        let end = start
        std.json.skip_value(bytes, mut end)?
        let raw = bytes[start..end]
"""


def envelope(name: str) -> set[str]:
    """The keys other types write beside those of `name`, which is flattened into them."""
    keys: set[str] = set()
    for outer, d in DEFS.items():
        for v in d.get("anyOf", []) + d.get("oneOf", []):
            if outer != name and "properties" in v and ref({"allOf": v.get("allOf", [])}) == name:
                keys |= {*v["properties"], *d.get("properties", {}), *envelope(outer)}
    return keys


def struct(name: str, d: dict, fields: list[Field], tail: tuple[str, str] | None = None) -> str:
    """`tail` is a union flattened into the object: (field name, type)."""
    out = doc(d.get("description")) + f"@derive(std.Eq)\npub struct {name} {{\n"
    out += "".join(f.decl() for f in fields)
    if tail:
        out += f"    pub {tail[0]}: {tail[1]}\n"
    out += "}\n\n" + PUT.format(name=name)
    if not fields and not tail:
        out = out.replace("(x: ", "(_x: ").replace("mut out:", "mut _out:").replace("mut at:", "mut _at:").replace("mut first:", "mut _first:")
    out += "".join(f.write() for f in fields)
    if tail:
        out += f"    {tail[1]}.put_fields(x.{tail[0]}, mut out, mut at, mut first)\n"
    out += "}\n\n"
    body = SPAN + "        let p = std.json.Pull.new(raw)\n" + "".join(f.init() for f in fields)
    body += "        p.enter_object()?\n        while p.next_field_key()? is .Some(k) {\n"
    if fields:
        arms = [f"            if std.json.key_eq(k, {q(f.key)}) {{ {f.local} = {f.read()} }}" for f in fields]
        body += " else ".join(a if i == 0 else a.strip() for i, a in enumerate(arms)).replace(" else ", "\n            else ")
        body += "\n            else { p.skip_value()? }\n        }\n"
    else:
        body = body.replace("is .Some(k)", "is .Some(_)") + "            p.skip_value()?\n        }\n"
    inits = []
    for f in fields:
        pre, val = f.finish()
        body += pre
        inits.append(f"{f.name}: move {val}")
    if tail:
        body += f"        let tail: {tail[1]} = acp.wire.decode(raw)?\n"
        inits.append(f"{tail[0]}: move tail")
    body += "        at = end\n"
    body += f"        {name} {{ {', '.join(inits)} }}\n"
    return out + impl(name, OBJECT_TO_JSON.format(name=name), body)


def tag_of(variants: list[dict]) -> str | None:
    for v in variants:
        for k, p in v.get("properties", {}).items():
            if "const" in p:
                return k
    return None


def tagged(name: str, d: dict, variants: list[dict], base: list[str], owner: str = "") -> str:
    key = tag_of(variants)
    assert key
    decl, put, read, null, unknown, needed = "", "", "", "", "", ""
    for v in variants:
        payload = ref({"allOf": v.get("allOf", [])}) or ref(v)
        mine = set(DEFS.get(payload or "", {}).get("properties", {}))
        assert not mine & {key, *base}, f"{name}: {payload} repeats a field of its envelope"
        assert not payload or set(v.get("properties", {})) <= {key}, f"{name}: {payload} with fields beside it"
    assert sum("const" not in v.get("properties", {}).get(key, {}) and v.get("properties", {}).get(key, {}).get("type") != "string" for v in variants) < 2, name
    for v in variants:
        props = v.get("properties", {})
        const = props.get(key, {}).get("const")
        if const is None:
            if props.get(key) == {"type": "null"}:
                decl += doc(f"`{key}` is missing or `null`.", "    ") + "    Unspecified\n"
                put += "        .Unspecified => {}\n"
                null = ".Unspecified"
            elif key not in props and (payload := ref(v)):  # told apart by having no tag
                variant = pascal(v.get("title") or payload)
                decl += doc(v.get("description"), "    ") + f"    {variant}({payload})\n"
                put += f"        .{variant}(v) => {payload}.put_fields(v, mut out, mut at, mut first)\n"
                null = f".{variant}(acp.wire.decode<{payload}>(raw)?)"
            elif key not in props:  # the same, with a single field; an unknown tag beside it is no obstacle
                ((k, p),) = props.items()
                t, optional = base_type(p)
                assert k in v["required"] and not optional and not null, f"{name}: {props}"
                variant = pascal(v["title"])
                decl += doc(v.get("description"), "    ") + f"    {variant}({t})\n"
                put += f"        .{variant}(v) => acp.wire.field(mut out, mut at, mut first, {q(k)}, v)\n"
                null = f".{variant}(std.json.Cursor.new(raw).field({q(k)})?.decode<{t}>()?)"
                unknown = f"        let plain: Option<{t}> = acp.wire.member(raw, {q(k)})\n"
                unknown += f"        if !({' || '.join('tag == ' + q(o['properties'][key]['const']) for o in variants if key in o.get('properties', {}))}) && plain is .Some(v) {{ return .{variant}(v.clone()) }}\n"
            else:
                assert props[key].get("type") == "string", f"{name}: {props}"
                for k in v.get("required", []):  # the rest are read by the enclosing struct
                    if k != key and k not in base:
                        t, optional = base_type(props[k])
                        assert not optional, f"{name}: optional {k}"
                        needed += f"                let _: {t} = std.json.Cursor.new(raw).field({q(k)})?.decode()?\n"
            continue
        variant = pascal(const)
        decl += doc(v.get("description"), "    ")
        extra = {k: p for k, p in props.items() if k != key}
        tagw = f"acp.wire.field(mut out, mut at, mut first, {q(key)}, {q(const)})"
        if payload := ref({"allOf": v.get("allOf", [])}):
            decl += f"    {variant}({payload})\n"
            put += f"        .{variant}(v) => {{ {tagw}; {payload}.put_fields(v, mut out, mut at, mut first) }}\n"
            value = f".{variant}(acp.wire.decode<{payload}>(raw)?)"
        elif extra:
            ((k, p),) = extra.items()
            t, optional = base_type(p)
            assert k in v["required"] and not optional, f"{name}.{const}.{k}: optional"
            decl += f"    {variant}({t})\n"
            put += f"        .{variant}(v) => {{ {tagw}; acp.wire.field(mut out, mut at, mut first, {q(k)}, v) }}\n"
            value = f".{variant}(std.json.Cursor.new(raw).field({q(k)})?.decode<{t}>()?)"
        else:
            decl += f"    {variant}\n"
            put += f"        .{variant} => {tagw}\n"
            value = f".{variant}"
        read += f"            {q(const)} => {value},\n"
    decl += doc("A member this version of the protocol does not name.", "    ") + "    Other(acp.wire.Unknown)\n"
    put += "        .Other(u) => acp.wire.unknown_fields(mut out, mut at, mut first, u)\n"
    out = doc(d.get("description")) + f"@derive(std.Eq)\npub enum {name} {{\n{decl}}}\n\n"
    out += PUT.format(name=name) + f"    match x {{\n{put}    }}\n}}\n\n"
    body = SPAN + f"        let found = acp.wire.tag(raw, {q(key)})?\n"
    body += f"        at = end\n        let .Some(tag) = move found else {{ {'return ' + null if null else f'fail acp.wire.missing({q(key)})'} }}\n"
    body += unknown
    names = ", ".join(q(b) for b in dict.fromkeys([*base, *sorted(envelope(owner or name))]))
    other = f".Other(acp.wire.unknown(raw, move tag, [{names}])?)"
    if needed:
        other = f"{{\n{needed}                {other}\n            }}"
    body += f"        match tag {{\n{read}            _ => {other},\n        }}\n"
    return out + impl(name, OBJECT_TO_JSON.format(name=name), body)


def untagged(name: str, d: dict, variants: list[dict], fields: bool = False) -> str:
    decl, write, put, read = "", "", "", ""
    for v in variants:
        t = ref(v) or base_type(v)[0]
        variant = pascal(v.get("title") or t.rsplit(".", 1)[-1])
        if variant == "Str":
            variant = "Text"
        decl += doc(v.get("description"), "    ") + f"    {variant}({t})\n"
        write += f"            .{variant}(v) => std.Json.to_json(v, mut out, mut at)\n"
        put += f"        .{variant}(v) => {t}.put_fields(v, mut out, mut at, mut first)\n"
        strict = f"(try {{ acp.wire.decode<{t}>(raw)? }}).ok()"
        read += f"        let as_{snake(variant)}: Option<{t}> = {strict}\n        if move as_{snake(variant)} is .Some(v) {{ return .{variant}(move v) }}\n"
    out = doc(d.get("description")) + f"@derive(std.Eq)\npub enum {name} {{\n{decl}}}\n\n"
    if fields:
        out += PUT.format(name=name) + f"    match x {{\n{put}    }}\n}}\n\n"
    body = SPAN + "        at = end\n" + read
    body += f'        fail {BAD} {{ at: start, field: .None, expected: "{name}", found: .Other }}\n'
    return out + impl(name, f"        match x {{\n{write}        }}\n", body)


def open_enum(name: str, d: dict, variants: list[dict]) -> str:
    consts = [v for v in variants if "const" in v]
    is_open = len(consts) < len(variants)
    decl = "".join(doc(v.get("description"), "    ") + f"    {pascal(v['const'])}\n" for v in consts)
    # `other` can be a named member, and so can `unknown`, so the open end is `Unrecognized`.
    if is_open:
        decl += doc("A value this version of the protocol does not name.", "    ") + "    Unrecognized(str)\n"
    out = doc(d.get("description")) + f"@derive(std.Eq)\npub enum {name} {{\n{decl}}}\n\n"
    arms = "".join(f"        .{pascal(v['const'])} => {q(v['const'])}\n" for v in consts)
    if is_open:
        arms += "        .Unrecognized(s) => s\n"
    out += f"pub fn {name}.as_str(x: {name}) -> view str {{\n    match x {{\n{arms}    }}\n}}\n\n"
    read = "".join(f"            {q(v['const'])} => .{pascal(v['const'])},\n" for v in consts)
    other = ".Unrecognized(move s)" if is_open else f'fail {BAD} {{ at, field: .None, expected: "{name}", found: .Str }}'
    body = f"        let s: str = std.Json.from_json_at(bytes, mut at, 0)?\n        match s {{\n{read}            _ => {other},\n        }}\n"
    return out + impl(name, f"        std.json.put_str(mut out, mut at, {name}.as_str(x))\n", body)


def newtype(name: str, d: dict) -> str:
    t = base_type(d)[0]
    out = doc(d.get("description"))
    derive = "std.Eq, std.Hash, std.Show" + ("" if t == "str" else ", Copy")
    out += f"@derive({derive}, std.Json)\n@std.Json(transparent)\npub struct {name} {{ pub value: {t} }}\n\n"
    if t == "str":
        out += f"pub fn {name}.new(value: str) -> {name} {{ {name} {{ value: value.clone() }} }}\n\n"
    return out


def generate_type(name: str, d: dict) -> str:
    variants = d.get("anyOf") or d.get("oneOf")
    req = set(d.get("required", []))
    if d.get("type") == "object":
        key = tag_of(variants) if variants else None
        fields = [Field(name, k, p, k in req) for k, p in d.get("properties", {}).items() if k != key]
        if not variants:
            return struct(name, d, fields)
        if key is None:
            assert {ref(v) for v in variants} == {"ElicitationSessionScope", "ElicitationRequestScope"}, name
            return struct(name, d, fields, ("scope", SCOPE)).replace("scope:", "r#scope:").replace("x.scope", "x.r#scope")
        kind = f"{name}Kind"
        return struct(name, d, fields, ("kind", kind)) + tagged(kind, {}, variants, [f.key for f in fields], name)
    if variants is None:
        return newtype(name, d)
    if all(v.get("type") == "string" for v in variants):
        return open_enum(name, d, variants)
    if all(v.get("type") == "integer" for v in variants):
        out = newtype(name, {"description": d.get("description"), "type": "integer", "format": "int32"})
        for v in variants:
            if "const" in v:
                label = snake(v.get("title", "")).replace(" ", "_").upper() or f"CODE_{abs(v['const'])}"
                out += doc(v.get("description")) + f"pub const {name}.{label}: i32 = {v['const']}\n\n"
        return out
    if tag_of(variants):
        return tagged(name, d, variants, [])
    return untagged(name, d, variants)


def schema() -> str:
    head = f"/// Types and JSON codecs of ACP v{VERSION} with its unstable parts, from schema commit {COMMIT[:12]}.\n/// Generated by `tools/generate.py`; do not edit.\nnamespace {SPACE}\n\n"
    out = [head]
    out.append(untagged(SCOPE, {"description": "What an elicitation belongs to."},
                        [{"title": "session", "$ref": "#/$defs/ElicitationSessionScope"},
                         {"title": "request", "$ref": "#/$defs/ElicitationRequestScope"}], fields=True))
    for name, d in DEFS.items():
        if name not in SKIP and name not in ALIAS:
            out.append(generate_type(name, d))
    return "".join(out).rstrip() + "\n"


def named(name: str) -> str:
    return ALIAS.get(name, name)


def methods() -> str:
    """v2's calls are methods of `Client` and `Agent`; those of v1 are functions of `acp.v1`."""
    out = f"/// The methods each side answers in v{VERSION}, and typed calls for them.\n/// Generated by `tools/generate.py`; do not edit.\nnamespace {SPACE}\n\n"
    lib, inner = ("", "{}.") if VERSION == 2 else ("acp.", "")
    for side, other in (("agent", "Client"), ("client", "Agent")):
        table = tables()[side] | tables()["protocol"]
        calls = [(m, x) for m, x in table.items() if "request" in x]
        notes = [(m, x) for m, x in table.items() if "notification" in x]
        for label, rows, key, what in (("Call", calls, "request", "request"), ("Note", notes, "notification", "notification")):
            name = f"{side.capitalize()}{label}"
            typed = [(m, pascal(re.sub(r"^session/", "", m)), named(x[key])) for m, x in rows]
            out += f"/// A {what} the {side} receives.\n@derive(std.Eq)\npub enum {name} {{\n"
            out += "".join(f"    /// `{m}`\n    {v}({t})\n" for m, v, t in typed)
            out += f"    /// An extension method; its name starts with `_`.\n    Ext {{ method: str, params: {VALUE} }}\n}}\n\n"
            out += f"/// Decodes the parameters of `method`; omitted ones read as `{{}}`.\npub fn {name}.decode(method: str, params: Option<str>) -> {name} fails {{ jsonrpc.RpcError }} {{\n"
            out += '    let raw: str = params ?? "{}"\n    match method {\n'
            out += "".join(f"        {q(m)} => .{v}(acp.wire.params<{t}>(raw)?),\n" for m, v, t in typed)
            out += f"        _ => {{\n            if !method.starts_with(\"_\") {{ fail jsonrpc.RpcError.method_not_found_name(method) }}\n            .Ext {{ method: method.clone(), params: acp.wire.params<{VALUE}>(raw)? }}\n        }}\n    }}\n}}\n\n"
        for m, x in calls:
            t, r = named(x["request"]), named(x["result"])
            fn = inner.format(other) + (snake(re.sub(r"Request$", "", t)) if t != VALUE else snake(m.replace("/", "_")))
            if other == "Client":
                out += f"/// `{m}`: sends it and waits for the answer; what arrives meanwhile is kept for `Client.next`.\n"
                out += f"pub fn {fn}(mut c: {lib}Client, params: {t}) -> {r} fails {{ {lib}CallError, std.sys.IoError }} {{ c.call<{t}, {r}>({q(m)}, params)? }}\n\n"
            else:
                out += f"/// `{m}`: the answer arrives as `AgentEvent.Reply` with this ID; read it with `decode_result<{r}>()`.\n"
                out += f"pub fn {fn}(mut a: {lib}Agent, params: {t}) -> jsonrpc.Id {{ a.peer.request({q(m)}, params) }}\n\n"
        for m, x in notes:
            t = named(x["notification"])
            fn = inner.format(other) + snake(re.sub(r"Notification$", "", t))
            if VERSION == 1 and any(x.get("request") == t.replace("Notification", "Request") for s in ("agent", "client") for x in tables()[s].values()):
                fn = snake(t)  # v1's functions share one namespace
            if VERSION == 1 and m in tables()["protocol"]:
                continue  # the same message as in v2
            if other == "Client":
                out += f"/// `{m}`\npub fn {fn}(mut c: {lib}Client, params: {t}) fails {{ std.sys.IoError }} {{ c.notify({q(m)}, params)? }}\n\n"
            else:
                out += f"/// `{m}`\npub fn {fn}(mut a: {lib}Agent, params: {t}) {{ a.peer.notify({q(m)}, params) }}\n\n"
    return out.rstrip() + "\n"


def roundtrip() -> str:
    """A small program for `tools/roundtrip.py`: `v2.Type<TAB>json` per line in, re-encoded JSON out."""
    names = []
    for version in (2, 1):
        load(version)
        names += [(f"v{version}.{n}", f"{SPACE}.{n}") for n in DEFS if n not in SKIP and n not in ALIAS]
    out = "/// Re-encodes `v2.Type<TAB>json` lines, for `tools/roundtrip.py`.\n/// Generated by `tools/generate.py`; do not edit.\nnamespace acp.roundtrip\n\n"
    out += f"priv fn again<T: std.Json>(json: str) -> str fails {{ {BAD} }} {{ std.json.encode(std.json.decode<T>(json)?) }}\n\n"
    out += f"priv fn convert(name: str, json: str) -> str fails {{ {BAD} }} {{\n    match name {{\n"
    out += "".join(f"        {q(n)} => again<{t}>(json)?,\n" for n, t in names)
    out += f"        _ => fail {BAD} {{ at: 0, field: .None, expected: \"a type name\", found: .Str }}\n    }}\n}}\n\n"
    out += """pub fn main() needs { std.sys.Stdio } fails { std.sys.IoError, Malformed } {
    let input = std.bytes.Bytes.new()
    while std.sys.Stdio.read_in(mut input)? > 0 {}
    let text = input.to_str()?
    let out = std.bytes.Bytes.new()
    for line in text.lines() {
        let tab = line.find("\\t") ?? 0
        let r = try { convert(line[0..tab], line[tab + 1..line.len()])? } catch { e => "error: $e" }
        out.push_str(r)
        out.push_byte('\\n')
    }
    std.sys.Stdio.write_out(out)?
}
"""
    return out


def main() -> int:
    files = {"examples/roundtrip.blood": roundtrip()}
    for version, end in ((1, "_v1"), (2, "")):
        load(version)
        files |= {f"schema{end}.blood": schema(), f"methods{end}.blood": methods()}
    stale = [n for n, text in files.items() if not (ROOT / n).exists() or (ROOT / n).read_text() != text]
    if "--check" in sys.argv:
        print("stale: " + ", ".join(stale) if stale else "up to date")
        return bool(stale)
    for n in stale:
        (ROOT / n).write_text(files[n])
    print({n: t.count("\n") for n, t in files.items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
