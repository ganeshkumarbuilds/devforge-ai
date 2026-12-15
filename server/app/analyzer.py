"""Static architecture, dependency, API route, and data-model analyzer."""

import re
from pathlib import PurePosixPath

LAYER_ORDER = ("frontend", "backend", "database", "tests", "devops", "docs", "config")

JS_IMPORT_RE = re.compile(
    r"""(?:import\s+[\s\S]*?\s+from\s+|import\s+|require\s*\(\s*)["']([^"']+)["']""",
    re.MULTILINE,
)
PY_FROM_RE = re.compile(r"""^\s*from\s+(\.+[\w.]*|[\w.]+)\s+import\s+""", re.MULTILINE)
PY_IMPORT_RE = re.compile(r"""^\s*import\s+([\w., ]+)""", re.MULTILINE)

FASTAPI_ROUTE_RE = re.compile(
    r"""@(?:app|router)\.(get|post|put|patch|delete)\(\s*["']([^"']+)["']""",
    re.IGNORECASE,
)
EXPRESS_ROUTE_RE = re.compile(
    r"""\b(?:app|router)\.(get|post|put|patch|delete)\(\s*["']([^"']+)["']""",
    re.IGNORECASE,
)
SQL_TABLE_RE = re.compile(
    r"""CREATE\s+TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+["'`]?(\w+)["'`]?\s*\(([\s\S]*?)\)""",
    re.IGNORECASE,
)
PRISMA_MODEL_RE = re.compile(r"""model\s+(\w+)\s*\{([\s\S]*?)\}""")
PY_CLASS_RE = re.compile(r"""^class\s+(\w+)\s*\(([^)]+)\)\s*:""", re.MULTILINE)


def classify_layer(path: str) -> str:
    lower = path.lower()
    name = PurePosixPath(lower).name
    if (
        "test" in lower
        or ".spec." in lower
        or ".test." in lower
        or lower.startswith("tests/")
    ):
        return "tests"
    if (
        name == "dockerfile"
        or name.startswith(("docker-compose", "compose.", "render.", "vercel.", "netlify.", "nixpacks."))
        or lower.startswith((".github/", "nginx/", "scripts/"))
        or name == ".dockerignore"
    ):
        return "devops"
    if lower.endswith((".sql", ".prisma")) or "/models" in lower or "/schema" in lower or "migration" in lower:
        return "database"
    if lower.endswith((".md", ".txt")) or name.startswith("readme"):
        return "docs"
    if (
        lower.startswith(("client/", "frontend/", "src/components/", "src/pages/", "app/", "pages/", "public/"))
        or lower.endswith((".jsx", ".tsx", ".css", ".scss", ".html", ".vue", ".svelte"))
    ):
        return "frontend"
    if (
        lower.startswith(("server/", "backend/", "api/", "routes/", "controllers/"))
        or lower.endswith((".py", ".go", ".rs", ".java", ".rb", ".php"))
    ):
        return "backend"
    if name in ("package.json", "requirements.txt", "pyproject.toml", "tsconfig.json", "vite.config.js", ".env.example"):
        return "config"
    if lower.endswith((".js", ".ts")):
        return "backend" if "server" in lower or "api" in lower else "frontend"
    return "config"


def _resolve_relative(source_path: str, spec: str, path_set: set[str]) -> str | None:
    if not spec.startswith("."):
        return None
    base = PurePosixPath(source_path).parent
    joined = PurePosixPath(*(base / spec).parts)
    parts: list[str] = []
    for part in joined.parts:
        if part in ("", "."):
            continue
        if part == "..":
            if parts:
                parts.pop()
        else:
            parts.append(part)
    stem = "/".join(parts)
    candidates = [
        stem,
        *(f"{stem}{ext}" for ext in (".js", ".jsx", ".ts", ".tsx", ".py", ".css", ".json")),
        *(f"{stem}/index{ext}" for ext in (".js", ".jsx", ".ts", ".tsx")),
        f"{stem}/__init__.py",
    ]
    for candidate in candidates:
        if candidate in path_set:
            return candidate
    return None


def _resolve_python(source_path: str, mod: str, path_set: set[str]) -> str | None:
    if mod.startswith("."):
        dots = len(mod) - len(mod.lstrip("."))
        rest = mod.lstrip(".").replace(".", "/")
        parent = PurePosixPath(source_path).parent
        for _ in range(max(0, dots - 1)):
            parent = parent.parent
        rel = f"{parent.as_posix()}/{rest}".lstrip("./")
        for cand in (f"{rel}.py", f"{rel}/__init__.py"):
            if cand in path_set:
                return cand
    else:
        rel = mod.replace(".", "/")
        for cand in (f"{rel}.py", f"{rel}/__init__.py", f"server/{rel}.py", f"server/app/{rel}.py"):
            if cand in path_set:
                return cand
    return None


def analyze_architecture(files: list[dict]) -> dict:
    path_set = {f["path"] for f in files}
    nodes = []
    edges = []
    seen_edges = set()
    endpoints = []
    models = []
    relationships = []
    layer_counts = {layer: 0 for layer in LAYER_ORDER}
    total_lines = 0

    for f in files:
        path = f["path"]
        content = f.get("content") or ""
        lines = content.count("\n") + 1 if content else 0
        total_lines += lines
        layer = classify_layer(path)
        layer_counts[layer] = layer_counts.get(layer, 0) + 1

        imports: list[str] = []
        lower = path.lower()
        if lower.endswith((".js", ".jsx", ".ts", ".tsx", ".mjs")):
            for spec in JS_IMPORT_RE.findall(content):
                imports.append(spec)
                target = _resolve_relative(path, spec, path_set)
                if target and target != path and (path, target) not in seen_edges:
                    seen_edges.add((path, target))
                    edges.append({"source": path, "target": target, "kind": "import"})
            for method, route in EXPRESS_ROUTE_RE.findall(content):
                endpoints.append({"method": method.upper(), "path": route, "file": path, "framework": "Express"})
        elif lower.endswith(".py"):
            for mod in PY_FROM_RE.findall(content):
                imports.append(mod)
                target = _resolve_python(path, mod, path_set)
                if target and target != path and (path, target) not in seen_edges:
                    seen_edges.add((path, target))
                    edges.append({"source": path, "target": target, "kind": "import"})
            for line in PY_IMPORT_RE.findall(content):
                for part in line.split(","):
                    mod = part.strip().split(" ")[0]
                    if mod:
                        imports.append(mod)
                        target = _resolve_python(path, mod, path_set)
                        if target and target != path and (path, target) not in seen_edges:
                            seen_edges.add((path, target))
                            edges.append({"source": path, "target": target, "kind": "import"})
            for method, route in FASTAPI_ROUTE_RE.findall(content):
                endpoints.append({"method": method.upper(), "path": route, "file": path, "framework": "FastAPI"})
            for cls_name, bases in PY_CLASS_RE.findall(content):
                if any(b in bases for b in ("Base", "Model", "BaseModel", "SQLModel")):
                    models.append({"name": cls_name, "file": path, "kind": "Python Model", "fields": []})

        if lower.endswith(".sql"):
            for statement in content.split(";"):
                table_match = SQL_TABLE_RE.search(statement)
                if table_match:
                    for target in re.findall(r'(?i)\bREFERENCES\s+["`]?(\w+)', statement):
                        relationships.append({"from": table_match[1], "to": target})
            for table, body in SQL_TABLE_RE.findall(content):
                cols = [
                    col.strip().split()[0].strip('"`')
                    for col in body.splitlines()
                    if col.strip()
                    and not col.strip().upper().startswith(("PRIMARY", "FOREIGN", "CONSTRAINT", "UNIQUE", "CHECK", "--"))
                ]
                models.append({"name": table, "file": path, "kind": "SQL Table", "fields": cols[:12]})
        elif lower.endswith(".prisma"):
            for name, body in PRISMA_MODEL_RE.findall(content):
                for target in re.findall(r"(?m)^\s*\w+\s+(\w+)\??\s+@relation\(", body):
                    relationships.append({"from": name, "to": target})
                fields = [
                    line.strip().split()[0]
                    for line in body.splitlines()
                    if line.strip() and not line.strip().startswith(("//", "@@"))
                ]
                models.append({"name": name, "file": path, "kind": "Prisma Model", "fields": fields[:12]})

        nodes.append(
            {
                "id": path,
                "path": path,
                "name": PurePosixPath(path).name,
                "layer": layer,
                "language": f.get("language") or PurePosixPath(path).suffix.lstrip("."),
                "lines": lines,
                "size": len(content),
                "importCount": len(imports),
            }
        )

    return {
        "relationships": relationships[:100],
        "nodes": nodes,
        "edges": edges,
        "endpoints": endpoints[:80],
        "models": models[:60],
        "summary": {
            "totalFiles": len(files),
            "totalLines": total_lines,
            "layerCounts": layer_counts,
            "edgeCount": len(edges),
            "endpointCount": len(endpoints),
            "modelCount": len(models),
            "testFiles": layer_counts.get("tests", 0),
        },
    }
