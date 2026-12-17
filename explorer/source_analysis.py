"""Static source analysis with Python's ``ast`` module.

The Architecture & Source Explorer discovers the project's modules, classes,
functions, docstrings, signatures and internal imports *by parsing the code*,
not from a hand-written list, so the explorer always matches the real source.

Safety: files are only read and parsed — never imported or executed — and only
files inside the project folder are considered.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from config import PROJECT_ROOT

# Package → (layer label, colour token, one-line role)
PACKAGES: dict[str, tuple[str, str, str]] = {
    "hardware": ("Hardware", "amber", "Simulated physical satellite (ground truth)"),
    "firmware": ("Firmware", "blue", "Emulated embedded software on the onboard computer"),
    "communication": ("Communication", "violet", "Protocol, framing, links and transports"),
    "digital_twin": ("Digital Twin", "twin", "Synchronization, models, prediction, anomalies"),
    "software": ("Application", "success", "Ground application: operations, storage, analytics"),
    "simulation": ("Simulation", "text2", "Engine, clock, environment, events, faults"),
    "explorer": ("Explorer", "text2", "Source analysis and safe function experiments"),
    "experiments": ("Experiments", "text2", "Guided engineering experiments"),
    "curriculum": ("Curriculum", "text2", "Lifecycle, tutorial and concept texts"),
    "ui": ("User interface", "text2", "Tkinter windows and widgets"),
    "tests": ("Tests", "text2", "unittest suites"),
    "": ("Application", "text2", "Entry point and configuration"),
}


@dataclass
class FunctionInfo:
    """A function or method found in the source."""

    module: str
    qualname: str
    name: str
    class_name: Optional[str]
    lineno: int
    end_lineno: int
    signature: str
    docstring: str
    calls: list[str] = field(default_factory=list)
    decorators: list[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        return self.docstring.strip().splitlines()[0] if self.docstring.strip() else ""


@dataclass
class ClassInfo:
    module: str
    name: str
    lineno: int
    end_lineno: int
    bases: list[str]
    docstring: str
    methods: list[FunctionInfo] = field(default_factory=list)
    is_dataclass: bool = False
    is_enum: bool = False

    @property
    def summary(self) -> str:
        return self.docstring.strip().splitlines()[0] if self.docstring.strip() else ""


@dataclass
class ModuleInfo:
    path: str  # relative, forward slashes, e.g. "firmware/embedded_controller.py"
    package: str
    docstring: str
    line_count: int
    classes: list[ClassInfo] = field(default_factory=list)
    functions: list[FunctionInfo] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)  # internal modules imported (dotted)
    error: str = ""

    @property
    def layer(self) -> str:
        return PACKAGES.get(self.package, PACKAGES[""])[0]

    @property
    def summary(self) -> str:
        return self.docstring.strip().splitlines()[0] if self.docstring.strip() else ""

    @property
    def dotted(self) -> str:
        return self.path[:-3].replace("/", ".")

    def all_functions(self) -> list[FunctionInfo]:
        items = list(self.functions)
        for cls in self.classes:
            items.extend(cls.methods)
        return items


def _unparse(node: Optional[ast.AST]) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except Exception:  # pragma: no cover - very old/odd syntax
        return "…"


def _signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    args = node.args
    parts: list[str] = []
    positional = list(args.posonlyargs) + list(args.args)
    defaults = [None] * (len(positional) - len(args.defaults)) + list(args.defaults)
    for arg, default in zip(positional, defaults):
        text = arg.arg + (f": {_unparse(arg.annotation)}" if arg.annotation else "")
        if default is not None:
            text += f" = {_unparse(default)}"
        parts.append(text)
    if args.vararg:
        parts.append("*" + args.vararg.arg)
    elif args.kwonlyargs:
        parts.append("*")
    for arg, default in zip(args.kwonlyargs, args.kw_defaults):
        text = arg.arg + (f": {_unparse(arg.annotation)}" if arg.annotation else "")
        if default is not None:
            text += f" = {_unparse(default)}"
        parts.append(text)
    if args.kwarg:
        parts.append("**" + args.kwarg.arg)
    returns = f" -> {_unparse(node.returns)}" if node.returns else ""
    return f"{node.name}({', '.join(parts)}){returns}"


def _calls(node: ast.AST) -> list[str]:
    names: list[str] = []
    for child in ast.walk(node):
        if isinstance(child, ast.Call):
            func = child.func
            if isinstance(func, ast.Name):
                names.append(func.id)
            elif isinstance(func, ast.Attribute):
                names.append(func.attr)
    seen: list[str] = []
    for name in names:
        if name not in seen:
            seen.append(name)
    return seen


def _function(module: str, node: ast.FunctionDef | ast.AsyncFunctionDef, class_name: Optional[str]) -> FunctionInfo:
    qual = f"{class_name}.{node.name}" if class_name else node.name
    return FunctionInfo(module, qual, node.name, class_name, node.lineno, getattr(node, "end_lineno", node.lineno),
                        _signature(node), ast.get_docstring(node) or "", _calls(node),
                        [_unparse(d) for d in node.decorator_list])


def analyse_file(path: Path, root: Path = PROJECT_ROOT) -> ModuleInfo:
    """Parse one file (read-only) into a :class:`ModuleInfo`."""
    rel = path.relative_to(root).as_posix()
    package = rel.split("/")[0] if "/" in rel else ""
    source = path.read_text(encoding="utf-8")
    info = ModuleInfo(rel, package, "", source.count("\n") + 1)
    try:
        tree = ast.parse(source, filename=rel)
    except SyntaxError as exc:
        info.error = f"SyntaxError: {exc}"
        return info
    info.docstring = ast.get_docstring(tree) or ""
    internal = set(PACKAGES) - {""} | {"config"}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            info.functions.append(_function(rel, node, None))
        elif isinstance(node, ast.ClassDef):
            decorators = [_unparse(d) for d in node.decorator_list]
            bases = [_unparse(b) for b in node.bases]
            cls = ClassInfo(rel, node.name, node.lineno, getattr(node, "end_lineno", node.lineno), bases,
                            ast.get_docstring(node) or "", is_dataclass=any("dataclass" in d for d in decorators),
                            is_enum=any(b.endswith("Enum") for b in bases))
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    cls.methods.append(_function(rel, item, node.name))
            info.classes.append(cls)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if node.module.split(".")[0] in internal and node.module not in info.imports:
                info.imports.append(node.module)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in internal and alias.name not in info.imports:
                    info.imports.append(alias.name)
    return info


class ProjectIndex:
    """Index of every Python module of the project."""

    SKIP = {"__pycache__", ".git", "build", "dist", "venv", ".venv"}

    def __init__(self, root: Path = PROJECT_ROOT) -> None:
        self.root = root.resolve()
        self.modules: dict[str, ModuleInfo] = {}
        self.refresh()

    def refresh(self) -> None:
        self.modules.clear()
        for path in sorted(self.root.rglob("*.py")):
            if any(part in self.SKIP for part in path.relative_to(self.root).parts):
                continue
            try:
                info = analyse_file(path, self.root)
            except (OSError, UnicodeDecodeError) as exc:
                info = ModuleInfo(path.relative_to(self.root).as_posix(), "", "", 0, error=str(exc))
            self.modules[info.path] = info

    # ------------------------------------------------------------ queries
    def module(self, path: str) -> Optional[ModuleInfo]:
        return self.modules.get(path.replace("\\", "/"))

    def path_of(self, module: str) -> Optional[Path]:
        """Absolute path of a project module; None for anything outside the project."""
        info = self.module(module)
        if info is None:
            return None
        full = (self.root / info.path).resolve()
        return full if self.root in full.parents or full == self.root else None

    def source(self, module: str) -> str:
        path = self.path_of(module)
        return path.read_text(encoding="utf-8") if path else ""

    def find_function(self, module: str, name: str) -> Optional[FunctionInfo]:
        """Find ``name`` (``Class.method``, ``function`` or a descriptive label) in ``module``,
        falling back to a project-wide search. Descriptive labels like
        ``"summarize / linear_trend"`` resolve to their first identifier."""
        candidates = _identifiers(name)
        info = self.module(module)
        for candidate in candidates:
            if info is not None:
                found = _lookup(info, candidate)
                if found:
                    return found
            for other in self.modules.values():
                found = _lookup(other, candidate)
                if found:
                    return found
        return None

    def find_class(self, name: str, module: Optional[str] = None) -> Optional[ClassInfo]:
        order = [self.modules[module]] if module in self.modules else []
        order += list(self.modules.values())
        for info in order:
            for cls in info.classes:
                if cls.name == name:
                    return cls
        return None

    def importers_of(self, module: str) -> list[str]:
        """Modules that import ``module`` (by dotted name)."""
        dotted = module[:-3].replace("/", ".") if module.endswith(".py") else module
        return sorted(m.path for m in self.modules.values() if dotted in m.imports)

    def callers_of(self, function_name: str) -> list[FunctionInfo]:
        """Functions whose body calls ``function_name`` (name-based, approximate)."""
        return [f for m in self.modules.values() for f in m.all_functions() if function_name in f.calls]

    def packages(self) -> dict[str, list[ModuleInfo]]:
        grouped: dict[str, list[ModuleInfo]] = {}
        for info in self.modules.values():
            grouped.setdefault(info.package, []).append(info)
        return grouped

    def statistics(self) -> dict[str, int]:
        return {
            "modules": len(self.modules),
            "classes": sum(len(m.classes) for m in self.modules.values()),
            "functions": sum(len(m.all_functions()) for m in self.modules.values()),
            "lines": sum(m.line_count for m in self.modules.values()),
        }


def _identifiers(label: str) -> list[str]:
    """Candidate identifiers from an event's function label."""
    out: list[str] = []
    for token in label.replace("→", " ").replace("/", " ").replace("(", " ").replace(",", " ").split():
        token = token.strip(" .:")
        if token and all(part.isidentifier() for part in token.split(".")):
            out.append(token)
    return out


def _lookup(info: ModuleInfo, name: str) -> Optional[FunctionInfo]:
    for function in info.all_functions():
        if function.qualname == name or (("." not in name) and function.name == name and function.class_name is None):
            return function
    if "." in name:
        cls_name = name.split(".")[0]
        for cls in info.classes:
            if cls.name == cls_name:
                return FunctionInfo(info.path, cls.name, cls.name, None, cls.lineno, cls.end_lineno,
                                    f"class {cls.name}({', '.join(cls.bases)})", cls.docstring)
    for cls in info.classes:
        if cls.name == name:
            return FunctionInfo(info.path, cls.name, cls.name, None, cls.lineno, cls.end_lineno,
                                f"class {cls.name}({', '.join(cls.bases)})", cls.docstring)
    return None


_INDEX: Optional[ProjectIndex] = None


def project_index() -> ProjectIndex:
    """Shared, lazily built index (parsing ~100 files takes well under a second)."""
    global _INDEX
    if _INDEX is None:
        _INDEX = ProjectIndex()
    return _INDEX
