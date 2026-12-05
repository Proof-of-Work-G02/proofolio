"""Contract schemas for the LLM client.

Two different jobs:

1. ``bundle_schema`` inlines every ``$ref`` so one self-contained schema remains. We validate the
   model's answer against this FULL schema, so every contract rule (patterns, lengths, ``const``,
   ``allOf``...) is enforced no matter what the API supports.
2. ``to_api_schema`` makes a simplified copy for the API's structured-output feature, which only
   understands a subset of JSON Schema (objects must be closed, many keywords are rejected).
   It only steers the model; the check in step 1 is the guarantee.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag, urljoin

ID_PREFIX = "https://proofolio.dev/contracts/"

# Keywords the API rejects or we cannot express. Enforced locally by the full schema instead.
_DROP = {
    "$schema", "$id", "$defs", "$comment", "title", "examples", "default",
    "allOf", "not", "if", "then", "else", "dependentRequired", "dependentSchemas",
    "propertyNames", "patternProperties", "minProperties", "maxProperties",
    "uniqueItems", "minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum",
    "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "pattern", "contains",
}  # fmt: skip
# String formats the API understands. Others are dropped (and mentioned in the description).
_API_FORMATS = {
    "date", "date-time", "time", "duration", "email", "hostname", "uri", "ipv4", "ipv6", "uuid",
}  # fmt: skip
# Dropped keywords worth telling the model about in the description.
_HINTS = (
    "minLength",
    "maxLength",
    "minimum",
    "maximum",
    "minItems",
    "maxItems",
    "pattern",
    "format",
)


def find_contracts_dir(explicit: str | os.PathLike[str] | None = None) -> Path:
    """The ``contracts/`` folder: ``explicit``, ``$CONTRACTS_DIR``, or found above this file."""
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit))
    if os.environ.get("CONTRACTS_DIR"):
        candidates.append(Path(os.environ["CONTRACTS_DIR"]))
    candidates.extend(p / "contracts" for p in Path(__file__).resolve().parents)
    for c in candidates:
        if (c / "schemas").is_dir():
            return c
    raise FileNotFoundError(
        "contracts/ folder not found. Set CONTRACTS_DIR (containers: copy or mount ./contracts)."
    )


def load_schema(name: str, contracts_dir: str | os.PathLike[str] | None = None) -> dict[str, Any]:
    """Load ``contracts/schemas/<name>.schema.json``, e.g. ``"extraction/cv-result"``."""
    path = find_contracts_dir(contracts_dir) / "schemas" / f"{name}.schema.json"
    loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return loaded


def _pointer(doc: Any, fragment: str) -> Any:
    node = doc
    for raw in [p for p in fragment.lstrip("#").split("/") if p]:
        part = raw.replace("~1", "/").replace("~0", "~")
        node = node[int(part)] if isinstance(node, list) else node[part]
    return node


class _Bundler:
    def __init__(self, contracts_dir: Path | None) -> None:
        self.contracts_dir = contracts_dir
        self.docs: dict[str, Any] = {}

    def doc(self, uri: str) -> Any:
        if uri not in self.docs:
            if not uri.startswith(ID_PREFIX):
                raise ValueError(f"cannot resolve $ref to {uri!r}: only {ID_PREFIX}* is supported")
            root = self.contracts_dir or find_contracts_dir()
            path = root / uri[len(ID_PREFIX) :]
            self.docs[uri] = json.loads(path.read_text(encoding="utf-8"))
        return self.docs[uri]

    def walk(self, node: Any, base: str, root: Any, stack: tuple[str, ...]) -> Any:
        if isinstance(node, list):
            return [self.walk(n, base, root, stack) for n in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            file_part, fragment = urldefrag(node["$ref"])
            target_uri = urljoin(base, file_part) if file_part else base
            if file_part and not base:
                raise ValueError(f"relative $ref {node['$ref']!r} needs the schema to have an $id")
            key = f"{target_uri}#{fragment}"
            if key in stack:
                raise ValueError(f"recursive $ref {key!r} is not supported")
            target_root = self.doc(target_uri) if file_part else root
            target = self.walk(
                copy.deepcopy(_pointer(target_root, fragment)),
                target_uri,
                target_root,
                (*stack, key),
            )
            extra = {k: v for k, v in node.items() if k != "$ref"}
            if extra and isinstance(target, dict):
                return {**target, **self.walk(extra, base, root, stack)}
            return target
        return {
            k: self.walk(v, base, root, stack)
            for k, v in node.items()
            if k not in ("$id", "$schema", "$defs")
        }


def bundle_schema(
    schema: dict[str, Any], contracts_dir: str | os.PathLike[str] | None = None
) -> dict[str, Any]:
    """Return ``schema`` with every ``$ref`` inlined (no ``$id``/``$defs`` left)."""
    root = Path(contracts_dir) if contracts_dir else None
    result = _Bundler(root).walk(schema, schema.get("$id", ""), schema, ())
    assert isinstance(result, dict)
    return result


def to_api_schema(bundled: dict[str, Any]) -> dict[str, Any]:
    """Simplified copy for the API: closed objects, supported keywords only, ``anyOf``."""
    return _simplify(copy.deepcopy(bundled))  # type: ignore[no-any-return]


def _simplify(node: Any) -> Any:
    if isinstance(node, list):
        return [_simplify(n) for n in node]
    if not isinstance(node, dict):
        return node
    out: dict[str, Any] = {}
    hints = [f"{k}={node[k]}" for k in _HINTS if k in node and not isinstance(node[k], dict)]
    if node.get("format") in _API_FORMATS:
        hints = [h for h in hints if not h.startswith("format=")]
    for key, value in node.items():
        if key in _DROP or (key == "format" and value not in _API_FORMATS):
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {name: _simplify(sub) for name, sub in value.items()}
        elif key == "oneOf":
            out["anyOf"] = _simplify(value)
        else:
            out[key] = _simplify(value)
    if hints:
        desc = str(out.get("description", "")).strip()
        out["description"] = f"{desc} (constraints: {', '.join(hints)})".strip()
    if out.get("type") == "object" or "properties" in out:
        out["additionalProperties"] = False
    return out


def complexity(api_schema: dict[str, Any]) -> tuple[int, int]:
    """(optional properties, union types) of an API schema: what the API's limits count."""
    optional = unions = 0

    def walk(node: Any) -> None:
        nonlocal optional, unions
        if isinstance(node, list):
            for item in node:
                walk(item)
        elif isinstance(node, dict):
            props = node.get("properties")
            if isinstance(props, dict):
                required = set(node.get("required", []))
                optional += sum(1 for name in props if name not in required)
                for sub in props.values():
                    walk(sub)
            if "anyOf" in node or isinstance(node.get("type"), list):
                unions += 1
            for key, value in node.items():
                if key != "properties":
                    walk(value)

    walk(api_schema)
    return optional, unions
