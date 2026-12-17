"""Inspect generated source without installing dependencies or running user code."""
import ast
from collections import Counter
import re
import json
from html.parser import HTMLParser
import posixpath
from pathlib import PurePosixPath

from tree_sitter import Language, Parser
import tree_sitter_javascript
import tree_sitter_typescript

from . import runner

JS = Language(tree_sitter_javascript.language())
TS = Language(tree_sitter_typescript.language_typescript())
TSX = Language(tree_sitter_typescript.language_tsx())
LANGUAGES = {".js": JS, ".mjs": JS, ".cjs": JS, ".jsx": JS,
             ".ts": TS, ".mts": TS, ".cts": TS, ".tsx": TSX}
APP_EXTENSIONS = set(LANGUAGES) | {
    ".py", ".html", ".htm", ".vue", ".svelte", ".java", ".cs", ".go", ".rs",
    ".rb", ".php", ".kt", ".swift", ".dart", ".astro", ".ex", ".cpp", ".c",
}


class HTMLChecks(HTMLParser):
    """Inspect inline JS while leaving data blocks and external scripts alone."""
    def __init__(self):
        super().__init__()
        self.has_elements = False
        self.in_script = False
        self.references = []
        self.controls = set()
        self.scripts = []
        self.external = False
        self.handlers = []

    def handle_starttag(self, tag, attrs):
        self.has_elements = True
        attributes = dict(attrs)
        if tag in ("input", "textarea", "select", "button") and attributes.get("id") and "name" not in attributes:
            self.controls.add(attributes["id"])
        self.handlers.extend(value for key, value in attrs if key.startswith("on") and value)
        if tag == "script" and "src" in attributes:
            self.external = True
        if tag == "script":
            self.in_script = attributes.get("type", "") in (
                "", "module", "text/javascript", "application/javascript"
            ) and "src" not in attributes
        if tag == "script" or (tag == "link" and attributes.get("rel") == "stylesheet"):
            url = attributes.get("src" if tag == "script" else "href") or ""
            if url and ":" not in url and not url.startswith(("//", "#")):
                self.references.append(url.split("?")[0].split("#")[0])

    def handle_data(self, data):
        if not self.in_script:
            return
        self.scripts.append(data)
        if Parser(JS).parse(data.encode()).root_node.has_error:
            raise ValueError(f"Inline JavaScript syntax error near line {self.getpos()[0]}")

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False


def check_generated_page(page):
    """Catch direct, unused control bindings during generation, not in user edits."""
    html = HTMLChecks()
    html.feed(page)
    html.close()
    if html.external or not html.controls:
        return
    js = "\n".join(html.scripts + html.handlers)
    # A delegated listener, form or batch selector may read the same input indirectly.
    if re.search(r"querySelectorAll|getElementsBy|\.elements\b|FormData|\.target\.(?:value|checked)|\.closest\(", js):
        return
    names = Counter(re.findall(r"[\w$-]+", js))
    lookups = re.finditer(
        r"""\b(?:const|let|var)\s+([\w$]+)\s*=\s*document\.(getElementById|querySelector)\(\s*['"](#?[\w-]+)['"]\s*\)\s*(?:;|$)""",
        js, re.M,
    )
    for match in lookups:
        variable, method, selector = match.groups()
        if method == "querySelector" and not selector.startswith("#"):
            continue
        control = selector.lstrip("#")
        if control in html.controls and names[variable] == 1 and names[control] == 1:
            raise ValueError(f"Unused control #{control}. Read it and update the visible result when it changes.")


def check_files(files):
    seen = set()
    application = False
    for item in files:
        path = PurePosixPath(runner.source_path(item["path"]))
        if str(path).casefold() in seen:
            raise ValueError(f"Conflicting file names at {path}")
        seen.add(str(path).casefold())
        if (path.suffix.lower() in APP_EXTENSIONS and item["content"].strip()
                and not {"tests", "test", "__tests__"}.intersection(path.parts)
                and not path.name.startswith(("test_", "setup.py"))
                and not any(p in path.name for p in (".test.", ".spec.", ".config.", ".d.ts"))):
            application = True
    if not application:
        raise ValueError("Missing application source. Include the implementation, not just tests or setup files.")


def syntax(files, imports=None):
    for item in files:
        path = PurePosixPath(item["path"])
        text = item["content"]
        try:
            if path.suffix == ".py":
                tree = ast.parse(text, filename=str(path))
                compile(tree, str(path), "exec")
                if imports is not None:
                    for node in ast.walk(tree):
                        if isinstance(node, ast.ImportFrom) and node.level and node.module:
                            base = "../" * (node.level - 1) + node.module.replace(".", "/")
                            imports.append((path, base, "python"))
            elif path.name in ("package.json", "devforge.tests.json", "package-lock.json"):
                value = json.loads(text)
                if not isinstance(value, dict):
                    raise ValueError("Expected a JSON object")
                if path.name == "package.json":
                    for key in ("scripts", "dependencies", "devDependencies"):
                        if not isinstance(value.get(key, {}), dict):
                            raise ValueError(f"Expected an object for {key}")
                if path.name == "devforge.tests.json":
                    for key in ("unit", "integration"):
                        if key in value:
                            cmd = value[key]
                            if not isinstance(cmd, list) or not cmd or not all(
                                isinstance(arg, str) and arg and "\x00" not in arg for arg in cmd
                            ):
                                raise ValueError(f"Invalid {key} command array")
            elif path.suffix in (".html", ".htm"):
                html = HTMLChecks()
                html.feed(text)
                html.close()
                if not html.has_elements or html.in_script:
                    raise ValueError("Missing HTML elements or unclosed script")
                if imports is not None:
                    imports.extend((path, ref.lstrip("/"), "html") for ref in html.references)
            elif path.suffix in LANGUAGES:
                tree = Parser(LANGUAGES[path.suffix]).parse(text.encode())
                if tree.root_node.has_error:
                    node = tree.root_node
                    while child := next((c for c in node.children if c.has_error), None):
                        node = child
                    raise ValueError(f"Syntax error near line {node.start_point.row + 1}")
                if imports is not None:
                    for node in tree.root_node.named_children:
                        src = node.child_by_field_name("source")
                        if src and node.type in ("import_statement", "export_statement"):
                            spec = src.text.decode()[1:-1].split("?")[0].split("#")[0]
                            if spec.startswith(("./", "../")):
                                imports.append((path, spec, "js"))
        except (SyntaxError, ValueError, RecursionError) as exc:
            raise ValueError(f"{path}: {exc}") from exc


def check_imports(files, imports):
    paths = {item["path"] for item in files}
    for path, spec, language in imports:
        stem = posixpath.normpath(posixpath.join(str(path.parent), spec))
        if language == "html":
            if stem in paths or spec in paths:
                continue
        elif language == "python":
            if stem + ".py" in paths or any(p.startswith(stem + "/") for p in paths):
                continue
        else:
            candidates = {stem, stem + ".json"}
            if stem.endswith((".js", ".jsx", ".mjs", ".cjs")):
                # TypeScript source often imports the compiled extension.
                stem = posixpath.splitext(stem)[0]
            for ext in LANGUAGES:
                candidates.update((stem + ext, stem + "/index" + ext))
            if paths.intersection(candidates):
                continue
        raise ValueError(f"{path}: missing relative import {spec}")
