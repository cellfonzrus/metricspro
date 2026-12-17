"""WHAT THE PUBLISHED API MAP MAY CARRY — ONE HOME (index §CORE-101).

OWNER DIRECTIVE 2026-12-17, answering the access probe's run-351 card: *strip the internal notes,
keep the route list.*

THE MEASUREMENT THAT PRODUCED THIS FILE. `/openapi.json`, `/docs` and `/redoc` answer any stranger
`200` by declaration — that is policy, and the owner has now ruled on it. What the access probe
measured on 2026-12-16 is what those surfaces actually CARRIED: 1,595 routes and **620 KB of
internal engineering prose**, because FastAPI publishes every handler docstring verbatim as the
operation's ``description`` and every request model's class docstring as the schema's. Inside that
prose: owner directives quoted word for word, four tenant and partner names, measured per-tenant
business facts, 13 internal landing-table names, 155 migration numbers, and prose explaining what a
secret-gated bypass header unlocks across tenants. No credential value, no token and no tenant row
were ever in it — this closes a reconnaissance surface, it does not repair a data leak.

THE CLASS, and it is why this is a one home rather than an edit to a docstring. **A docstring is
written for whoever reads the code; nothing asked whether it was also being published.** Deleting
the 1,543 offending docstrings would repair today's instance and leave the mechanism intact, so the
next handler written would publish its notes again on the day it merged. The fact — *the published
map carries the SHAPE of a route and never the prose written beside it* — belongs in one place that
every published schema is derived through.

WHAT IS REMOVED, STRUCTURALLY AND NEVER BY A LIST OF PATHS:
  * every operation's ``description`` (the handler docstring), and
  * every schema definition's own ``description`` (the model class docstring), in
    ``components.schemas`` and in any nested ``$defs``.
A route added tomorrow is covered the moment it exists, because the rule is about the POSITION of
the key, not about which route it sits on.

★ WHAT IS KEPT, AND THE KEEPING IS THE OWNER'S RULING, NOT AN OVERSIGHT ★
  * every path, method, ``operationId``, ``summary``, tag, parameter, request and response schema —
    the route list, which the owner chose to leave open;
  * the framework's own generated response descriptions (``Successful Response``,
    ``Validation Error``), which are boilerplate and say nothing about this business;
  * ``info.description``, one authored line naming the product.
★ **The access probe reads its own daily module rotation from the deployed `/openapi.json`
  (§CORE-42), so closing that route would break the control that found this.** Keeping the route
  list is load-bearing, and `harness_published_api_prose.py` fails the build if it shrinks. ★

HONEST LIMIT, say it every time: the route list, the operation ids and the names of the four
secret-gated bypass HEADERS are still published, because they are parameters and not prose. They
tell a stranger where to aim. What is gone is everything that told them what they would find.
"""

# The published map describes a route; it never carries the prose written beside the code. Both
# names are the key FastAPI fills from a docstring — the operation's from the handler's, the
# schema's from the model class's.
PROSE_KEY = "description"

# Where that key is a docstring rather than a caller-facing fact. Each entry is a POSITION in the
# document, which is what makes the rule derived: nothing here names a route or a module.
#   operation  — paths.<path>.<method>.description      (the handler's docstring)
#   schema     — components.schemas.<name>.description  (the model class's docstring), and the same
#                key inside a nested $defs, which is where pydantic parks a referenced model
PROSE_POSITIONS = ("operation", "schema")

# The methods an OpenAPI path item may carry. Anything else under a path item (``parameters``,
# ``servers``, ``summary``) is not an operation and is left exactly as it was.
_OPERATION_KEYS = frozenset(
    {"get", "put", "post", "delete", "options", "head", "patch", "trace"}
)


def _without_schema_prose(node):
    """One schema definition, with its own docstring removed, and its ``$defs`` likewise.

    Total: anything that is not a mapping comes back unchanged, so a boolean schema (``true`` is a
    legal JSON Schema) or a ``$ref`` string is never mangled. Only the definition's OWN
    ``description`` goes; a property genuinely NAMED ``description`` is a field of the caller's body
    and is untouched, because it lives under ``properties`` and is not this key.
    """
    if not isinstance(node, dict):
        return node
    out = {k: v for k, v in node.items() if k != PROSE_KEY}
    defs = out.get("$defs")
    if isinstance(defs, dict):
        out["$defs"] = {k: _without_schema_prose(v) for k, v in defs.items()}
    return out


def without_internal_prose(schema):
    """The published form of an OpenAPI document: the route shape, never the prose beside the code.

    Pure and total — it copies, it never mutates its argument, and it is IDEMPOTENT, so a document
    that has already been through it comes back byte-identical. (``main.py`` relies on that: the
    framework caches the document it hands back, so this runs over an already-published schema on
    every call after the first.)

    A document of the wrong shape is returned unchanged rather than raising. This runs on the path
    that serves `/openapi.json`, and a schema the app cannot publish is a worse failure than one
    that still carries a note.
    """
    if not isinstance(schema, dict):
        return schema
    out = dict(schema)

    paths = out.get("paths")
    if isinstance(paths, dict):
        clean_paths = {}
        for path, item in paths.items():
            if not isinstance(item, dict):
                clean_paths[path] = item
                continue
            clean_item = {}
            for key, value in item.items():
                if key.lower() in _OPERATION_KEYS and isinstance(value, dict):
                    clean_item[key] = {
                        k: v for k, v in value.items() if k != PROSE_KEY
                    }
                else:
                    clean_item[key] = value
            clean_paths[path] = clean_item
        out["paths"] = clean_paths

    components = out.get("components")
    if isinstance(components, dict):
        schemas = components.get("schemas")
        if isinstance(schemas, dict):
            out["components"] = dict(components)
            out["components"]["schemas"] = {
                name: _without_schema_prose(body) for name, body in schemas.items()
            }

    return out


def operation_descriptions(schema):
    """Every operation in a document that still carries a docstring, as ``(path, method)`` pairs.

    The measurement the lock and the tests assert on, and the one the fix is judged by. Reading it
    from the document means a check cannot pass by asking the stripper whether it stripped.
    """
    found = []
    if not isinstance(schema, dict):
        return tuple(found)
    paths = schema.get("paths")
    if not isinstance(paths, dict):
        return tuple(found)
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        for method, op in item.items():
            if method.lower() in _OPERATION_KEYS and isinstance(op, dict):
                if op.get(PROSE_KEY):
                    found.append((path, method.lower()))
    return tuple(found)


def published_operations(schema):
    """Every ``(path, method)`` the document publishes — what must SURVIVE the stripping.

    ★ NO LOCKOUT ★ in this file's terms: the owner kept the route list, and the access probe reads
    its daily rotation from it. A "fix" that shrinks this set is the control breaking, not the leak
    closing.
    """
    out = []
    if not isinstance(schema, dict):
        return tuple(out)
    paths = schema.get("paths")
    if not isinstance(paths, dict):
        return tuple(out)
    for path, item in paths.items():
        if not isinstance(item, dict):
            continue
        for method in item:
            if method.lower() in _OPERATION_KEYS:
                out.append((path, method.lower()))
    return tuple(sorted(out))
