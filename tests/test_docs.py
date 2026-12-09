"""Keep the documentation honest.

The UML class diagrams in docs/architecture.md are checked against the code, so a rename, a new
class or a new API field that isn't reflected in them fails the build. Relative links in the
README and docs must point at files and headings that exist.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "pricescout"
ARCHITECTURE = ROOT / "docs" / "architecture.md"
DOCS = [ROOT / "README.md", ROOT / "TODO.md", *sorted((ROOT / "docs").glob("*.md"))]


# ---- what the diagrams say -------------------------------------------------

@dataclass
class DrawnClass:
    name: str
    stereotype: str | None = None
    attributes: set[str] = field(default_factory=set)
    methods: set[str] = field(default_factory=set)
    literals: set[str] = field(default_factory=set)  # bare lines, e.g. enumeration values


_CLASS_OPEN = re.compile(r"^class (\w+)\s*\{$")
_CLASS_BARE = re.compile(r"^class (\w+)$")
_INHERITS = re.compile(r"^(\w+) <\|-- (\w+)")
_MEMBER = re.compile(r"^[+\-#~]?(\w+)\s*(\(|:)")


def class_diagrams() -> list[str]:
    blocks = re.findall(r"```mermaid\n(.*?)```", ARCHITECTURE.read_text(encoding="utf-8"), re.S)
    return [b for b in blocks if b.lstrip().startswith("classDiagram")]


def drawn() -> tuple[dict[str, DrawnClass], list[tuple[str, str]]]:
    classes: dict[str, DrawnClass] = {}
    inherits: list[tuple[str, str]] = []
    for block in class_diagrams():
        current: DrawnClass | None = None
        for raw in block.splitlines():
            line = raw.strip()
            if current is not None:
                if line == "}":
                    current = None
                elif line.startswith("<<") and line.endswith(">>"):
                    current.stereotype = line[2:-2]
                elif m := _MEMBER.match(line):
                    (current.methods if m.group(2) == "(" else current.attributes).add(m.group(1))
                elif re.fullmatch(r"\w+", line):
                    current.literals.add(line)
                continue
            if m := _CLASS_OPEN.match(line) or _CLASS_BARE.match(line):
                current = classes.setdefault(m.group(1), DrawnClass(m.group(1)))
                if line.endswith("{") is False:
                    current = None
            elif m := _INHERITS.match(line):
                inherits.append((m.group(1), m.group(2)))
    return classes, inherits


# ---- what the code says ----------------------------------------------------

@dataclass
class CodeClass:
    name: str
    module: str
    bases: list[str]
    members: set[str]
    fields: list[str]  # annotated class-level names, in order (Pydantic/dataclass fields)
    computed: set[str]  # properties
    is_model: bool
    enum_members: set[str]


@dataclass
class CodeModule:
    name: str
    functions: set[str]
    names: set[str]  # module-level assignments
    literals: dict[str, set[str]]  # Literal[...] aliases and their values


def _code() -> tuple[dict[str, CodeClass], dict[str, CodeModule]]:
    classes: dict[str, CodeClass] = {}
    modules: dict[str, CodeModule] = {}
    for path in sorted(PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        module = CodeModule(path.stem, set(), set(), {})
        modules[path.stem] = module
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                module.functions.add(node.name)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        module.names.add(target.id)
                        value = node.value
                        if isinstance(value, ast.Subscript) and ast.unparse(value.value) == "Literal":
                            module.literals[target.id] = {ast.literal_eval(e) for e in ast.walk(value.slice) if isinstance(e, ast.Constant)}
            elif isinstance(node, ast.ClassDef):
                bases = [ast.unparse(b).split(".")[-1] for b in node.bases]
                members, fields, computed, enum_members = set(), [], set(), set()
                for item in node.body:
                    if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        members.add(item.name)
                        if any(ast.unparse(d) in ("property", "computed_field") for d in item.decorator_list):
                            computed.add(item.name)
                        for sub in ast.walk(item):  # self.x = ... anywhere in a method
                            if isinstance(sub, (ast.Assign, ast.AnnAssign)):
                                for t in (sub.targets if isinstance(sub, ast.Assign) else [sub.target]):
                                    if isinstance(t, ast.Attribute) and ast.unparse(t.value) == "self":
                                        members.add(t.attr)
                    elif isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                        members.add(item.target.id)
                        fields.append(item.target.id)
                    elif isinstance(item, ast.Assign):
                        for t in item.targets:
                            if isinstance(t, ast.Name):
                                members.add(t.id)
                                enum_members.add(t.id)
                classes[node.name] = CodeClass(
                    node.name, path.stem, bases, members, fields, computed,
                    is_model="BaseModel" in bases, enum_members=enum_members if "Enum" in bases else set(),
                )
    return classes, modules


CODE_CLASSES, CODE_MODULES = _code()
DRAWN, INHERITS = drawn()


def _with_inherited(name: str) -> set[str]:
    cls = CODE_CLASSES[name]
    members = set(cls.members)
    for base in cls.bases:
        if base in CODE_CLASSES:
            members |= _with_inherited(base)
    return members


# ---- the checks ------------------------------------------------------------

def test_architecture_has_class_diagrams():
    assert len(class_diagrams()) == 4


def test_every_public_class_is_drawn():
    missing = sorted(n for n in CODE_CLASSES if not n.startswith("_") and n not in DRAWN)
    assert missing == [], f"add these classes to docs/architecture.md: {missing}"


@pytest.mark.parametrize("name", sorted(DRAWN))
def test_drawn_class_exists_with_its_members(name):
    d = DRAWN[name]
    if d.stereotype == "module":
        module = CODE_MODULES.get(name)
        assert module, f"«module» {name} is not a module in pricescout/"
        assert d.methods <= module.functions, f"{name}: no such functions {d.methods - module.functions}"
        assert d.attributes <= module.names, f"{name}: no such names {d.attributes - module.names}"
        return
    if name not in CODE_CLASSES:  # a Literal alias drawn as an enumeration
        assert d.stereotype == "enumeration", f"{name} is drawn but isn't a class in pricescout/"
        aliases = [m.literals[name] for m in CODE_MODULES.values() if name in m.literals]
        assert aliases, f"{name} is not a Literal alias in pricescout/"
        assert d.literals == aliases[0], f"{name}: drawn {sorted(d.literals)}, code has {sorted(aliases[0])}"
        return
    code = CODE_CLASSES[name]
    members = _with_inherited(name)
    assert d.methods <= members, f"{name}: no such methods {d.methods - members}"
    assert d.attributes <= members, f"{name}: no such attributes {d.attributes - members}"
    if code.enum_members:
        assert d.literals == code.enum_members, f"{name}: drawn {sorted(d.literals)}, code has {sorted(code.enum_members)}"


@pytest.mark.parametrize("name", sorted(n for n, c in CODE_CLASSES.items() if c.is_model))
def test_api_models_are_drawn_with_every_field(name):
    """Pydantic models are the API's response shapes, so their diagrams must be complete."""
    code, d = CODE_CLASSES[name], DRAWN[name]
    expected = set(code.fields) | code.computed
    assert d.attributes == expected, (
        f"{name}: missing {sorted(expected - d.attributes)}, not in code {sorted(d.attributes - expected)}"
    )


@pytest.mark.parametrize("base, child", INHERITS)
def test_inheritance_arrows_match_the_code(base, child):
    assert base in CODE_CLASSES[child].bases


def test_every_subclass_relationship_inside_the_package_is_drawn():
    actual = {(b, c.name) for c in CODE_CLASSES.values() for b in c.bases if b in CODE_CLASSES}
    assert actual <= set(INHERITS), f"draw these: {sorted(actual - set(INHERITS))}"


# ---- links -----------------------------------------------------------------

def _slug(heading: str) -> str:
    """GitHub's anchor for a heading."""
    text = re.sub(r"[`*_]", "", heading.strip().lower())
    text = re.sub(r"[^\w\- ]", "", text)
    return text.replace(" ", "-")


def _anchors(path: Path) -> set[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    return {_slug(m) for m in re.findall(r"^#{1,6} (.+)$", text, re.M)}


def _links(path: Path) -> list[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    return [m for m in re.findall(r"\]\(([^)\s]+)\)", text) if not re.match(r"[a-z]+:", m)]


@pytest.mark.parametrize("doc", DOCS, ids=lambda p: p.relative_to(ROOT).as_posix())
def test_relative_links_resolve(doc):
    for link in _links(doc):
        target, _, anchor = link.partition("#")
        path = (doc.parent / target).resolve() if target else doc
        assert path.exists(), f"{doc.name}: broken link {link}"
        if anchor and path.suffix == ".md":
            assert anchor in _anchors(path), f"{doc.name}: no heading for #{anchor} in {path.name}"
