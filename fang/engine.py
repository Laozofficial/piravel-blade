"""The Fang factory and the renderer that runs compiled templates.

    fang = Fang(['resources/views'])
    html = fang.render('posts.index', {'posts': posts})

    fang.share('appName', 'My App')
    fang.directive('datetime', lambda expression: f"__e({expression}.strftime('%d %b %Y'))")
"""

from __future__ import annotations

import hashlib
import html
import os
import re
import traceback
from pathlib import Path
from typing import Any, Callable, Iterable

from fang.compiler import PARENT_PLACEHOLDER, Compiled, Compiler
from fang.expressions import translate, variableName
from fang.runtime import (
    AttributeBag,
    FangError,
    HtmlString,
    Loop,
    classList,
    coalesce,
    concat,
    dot,
    empty,
    escape,
    isset,
    styleList,
    toJavaScript,
    toJson,
)

# Templates are .fang.html. A plain .html file is found too, for pages with no Fang syntax.
EXTENSIONS = (".fang.html", ".html")


class View:
    def __init__(this, fang: "Fang", name: str, data: dict[str, Any]) -> None:
        this.fang = fang
        this.name = name
        this.data = data

    def with_(this, key: str | dict[str, Any], value: Any = None) -> "View":
        if isinstance(key, dict):
            this.data.update(key)
        else:
            this.data[key] = value
        return this

    def render(this) -> str:
        return this.fang.render(this.name, this.data)

    def __str__(this) -> str:
        return this.render()

    def __html__(this) -> str:
        return this.render()


class Fang:
    def __init__(this, paths: Iterable[str | os.PathLike] = (), cachePath: str | os.PathLike | None = None) -> None:
        this.paths: list[Path] = [Path(path) for path in paths]
        this.cachePath: Path | None = Path(cachePath) if cachePath else None
        this.shared: dict[str, Any] = {}
        this.customDirectives: dict[str, Callable[[str], str]] = {}
        this.composers: list[tuple[str, Callable[[View], Any]]] = []
        this._compiled: dict[str, tuple[float, Any, Compiled]] = {}
        # With watchFiles off a template is found and read once, then served from memory without
        # asking the disk whether it changed. For production, where files change only on deploy.
        this.watchFiles: bool = True
        this._byName: dict[str, tuple[Any, Compiled, Path]] = {}
        this._strings: dict[str, tuple[Any, Compiled]] = {}
        # Hooks the framework fills in; sensible defaults so templates render anywhere
        this.csrfToken: Callable[[], str] = lambda: ""
        this.authCheck: Callable[..., bool] = lambda *guard: False
        # gateCheck(method, abilities, arguments) answers @can, @cannot and @canany; method is
        # 'check', 'denies' or 'any', as on Laravel's Gate. Without a framework, nothing is allowed.
        this.gateCheck: Callable[[str, Any, list], bool] = lambda method, abilities, arguments: method == "denies"
        this.environment: Callable[[], str] = lambda: "production"
        # sessionValue(key) answers @session; None means the session does not hold the key
        this.sessionValue: Callable[[str], Any] = lambda key: None
        # translate(key, replace, locale) answers @lang, translateChoice(key, number, replace, locale)
        # answers @choice. Without a framework the key itself is shown.
        this.translate: Callable[..., Any] = lambda key, replace=None, locale=None: key
        this.translateChoice: Callable[..., Any] = lambda key, number, replace=None, locale=None: key
        # vite(entrypoints, buildDirectory) answers @vite with the page's <script> and <link> tags
        this.vite: Callable[..., str] = _noVite
        this.viteReactRefresh: Callable[[], str] = _noVite
        this.errors: Callable[[], dict[str, list[str]]] = lambda: {}

    # Configuration -------------------------------------------------------------------------

    def addPath(this, path: str | os.PathLike, prepend: bool = False) -> "Fang":
        if prepend:
            this.paths.insert(0, Path(path))
        else:
            this.paths.append(Path(path))
        return this

    def share(this, key: str | dict[str, Any], value: Any = None) -> "Fang":
        if isinstance(key, dict):
            this.shared.update(key)
        else:
            this.shared[key] = value
        return this

    def directive(this, name: str, handler: Callable[[str], str]) -> "Fang":
        """handler(expression) returns the Python statement(s) the directive compiles to.
        The expression arrives already translated (`$x.y` is valid Python by then)."""
        this.customDirectives[name] = lambda raw: handler(translate(raw) if raw else "")
        this._compiled.clear()
        this._byName.clear()
        this._strings.clear()
        return this

    def if_(this, name: str, condition: Callable[..., bool]) -> "Fang":
        """Fang.if_('admin', lambda: ...) gives @admin ... @elseadmin ... @endadmin."""
        this.shared[f"__if_{name}"] = condition
        this.customDirectives[name] = lambda raw: f"if __if_{name}({translate(raw) if raw else ''}):"
        this.customDirectives[f"else{name}"] = lambda raw: "else:"
        this.customDirectives[f"end{name}"] = lambda raw: ""
        this._compiled.clear()
        this._byName.clear()
        this._strings.clear()
        return this

    def composer(this, pattern: str, callback: Callable[[View], Any]) -> "Fang":
        this.composers.append((pattern, callback))
        return this

    # Finding templates -----------------------------------------------------------------------

    def exists(this, name: str) -> bool:
        try:
            this.find(name)
            return True
        except FileNotFoundError:
            return False

    def find(this, name: str) -> Path:
        relative = name.replace("::", "/").replace(".", "/")
        for base in this.paths:
            for extension in EXTENSIONS:
                candidate = base / f"{relative}{extension}"
                if candidate.is_file():
                    return candidate
        searched = ", ".join(str(path) for path in this.paths) or "(no view paths registered)"
        raise FileNotFoundError(
            f"View [{name}] not found. Looked for {relative}.fang.html in: {searched}.\n"
            f"Create resources/views/{relative}.fang.html or check the name passed to view().")

    # Rendering --------------------------------------------------------------------------------

    def make(this, name: str, data: dict[str, Any] | None = None) -> View:
        return View(this, name, dict(data or {}))

    def render(this, name: str, data: dict[str, Any] | None = None) -> str:
        renderer = Renderer(this)
        return renderer.renderView(name, dict(data or {}))

    def renderString(this, source: str, data: dict[str, Any] | None = None) -> str:
        renderer = Renderer(this)
        return renderer.renderSource(source, dict(data or {}), "inline")

    def compileString(this, source: str, name: str = "inline") -> str:
        return Compiler(this.customDirectives).compile(source, name).python

    def flushCache(this) -> None:
        this._compiled.clear()
        this._byName.clear()
        this._strings.clear()
        if this.cachePath and this.cachePath.is_dir():
            for file in this.cachePath.glob("*.py"):
                file.unlink()

    # Compilation cache ------------------------------------------------------------------------

    def compiled(this, name: str) -> tuple[Any, Compiled, Path]:
        if not this.watchFiles:
            known = this._byName.get(name)
            if known is not None:
                return known
        path = this.find(name)
        key = str(path)
        modified = path.stat().st_mtime
        cached = this._compiled.get(key)
        if cached and cached[0] == modified:
            if not this.watchFiles:
                this._byName[name] = (cached[1], cached[2], path)
            return cached[1], cached[2], path
        source = path.read_text(encoding="utf-8")
        compiledTemplate = Compiler(this.customDirectives).compile(source, name)
        code = compile(compiledTemplate.python, f"fang:{name}", "exec")
        this._compiled[key] = (modified, code, compiledTemplate)
        if this.cachePath:
            this.cachePath.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
            (this.cachePath / f"{digest}.py").write_text(
                f"# {path}\n" + compiledTemplate.python, encoding="utf-8")
        if not this.watchFiles:
            this._byName[name] = (code, compiledTemplate, path)
        return code, compiledTemplate, path

    def compiledString(this, source: str, name: str) -> tuple[Any, Compiled]:
        digest = hashlib.sha1(source.encode("utf-8")).hexdigest()
        cached = this._strings.get(digest)
        if cached:
            return cached
        compiledTemplate = Compiler(this.customDirectives).compile(source, name)
        code = compile(compiledTemplate.python, f"fang:{name}", "exec")
        this._strings[digest] = (code, compiledTemplate)
        return code, compiledTemplate


class Renderer:
    """One render call: owns the output buffers, sections, stacks, loops and components."""

    def __init__(this, fang: Fang) -> None:
        this.fang = fang
        this.buffers: list[list[str]] = [[]]
        this.sections: dict[str, str] = {}
        this.sectionStack: list[str] = []
        this.pushes: dict[str, list[str]] = {}
        this.pushStack: list[tuple[str, bool]] = []
        this.loops: list[Loop] = []
        this.components: list[dict[str, Any]] = []
        this.componentData: list[dict[str, Any]] = []
        this.onceKeys: set[str] = set()
        this.layoutStack: list[str | None] = []
        this.renderStack: list[str] = []

    # Output ----------------------------------------------------------------------------------------

    def write(this, text: str) -> None:
        this.buffers[-1].append(text)

    def echo(this, value: Any) -> None:
        this.buffers[-1].append(escape(value))

    def raw(this, value: Any) -> None:
        if value is None:
            return
        this.buffers[-1].append(str(value))

    def _pushBuffer(this) -> None:
        this.buffers.append([])

    def _popBuffer(this) -> str:
        return "".join(this.buffers.pop())

    # Views ------------------------------------------------------------------------------------------

    def renderView(this, name: str, data: dict[str, Any]) -> str:
        code, compiledTemplate, _path = this.fang.compiled(name)
        return this._run(code, compiledTemplate, name, data)

    def renderSource(this, source: str, data: dict[str, Any], name: str) -> str:
        code, compiledTemplate = this.fang.compiledString(source, name)
        return this._run(code, compiledTemplate, name, data)

    def _run(this, code: Any, compiledTemplate: Compiled, name: str, data: dict[str, Any]) -> str:
        namespace = this._namespace(data)
        this.layoutStack.append(None)
        this.renderStack.append(name)
        this._pushBuffer()
        try:
            exec(code, namespace)
        except FileNotFoundError:
            raise  # a missing view or component already says what to create
        except FangError as error:
            if error.view is not None:
                raise
            raise this._describe(error, compiledTemplate, name) from error
        except Exception as error:
            raise this._describe(error, compiledTemplate, name) from error
        finally:
            this.renderStack.pop()
        output = this._popBuffer()
        layout = this.layoutStack.pop()
        if layout:
            parentData = {key: value for key, value in namespace.items() if not key.startswith("_") and key != "loop"}
            output += this.renderView(layout, parentData)
        return output

    def _namespace(this, data: dict[str, Any]) -> dict[str, Any]:
        namespace: dict[str, Any] = {
            "__env": this,
            "__w": this.write,
            "__e": this.echo,
            "__r": this.raw,
            "_dot": dot,
            "_coalesce": coalesce,
            "_concat": concat,
            "_isset": isset,
            "_empty": empty,
            "_try": _try,
            "_escape": escape,
            "_classList": classList,
            "_styleList": styleList,
            "_json": toJson,
            "_js": toJavaScript,
            "_componentView": lambda name: "components." + str(name).replace("::", "."),
            "_str": lambda value: "" if value is None else str(value),
            "_tuple": lambda *values: values[0] if len(values) == 1 and isinstance(values[0], (list, tuple)) else values,
            "loop": this.loops[-1] if this.loops else None,
        }
        for key, value in {**this.fang.shared, **data}.items():
            namespace[variableName(key)] = value
        namespace["__ns"] = namespace
        return namespace

    def _describe(this, error: Exception, compiledTemplate: Compiled, name: str) -> FangError:
        line = None
        for frame in reversed(traceback.extract_tb(error.__traceback__)):
            if frame.filename == f"fang:{name}":
                index = frame.lineno - 1
                line = compiledTemplate.lineMap[index] if 0 <= index < len(compiledTemplate.lineMap) else None
                break
        message = str(error)
        if isinstance(error, NameError):
            missing = re.search(r"name '(\w+)' is not defined", message)
            if missing:
                variable = missing.group(1)
                message = (f"Undefined variable ${variable}. Pass it from the controller: "
                           f"view('{name}', {{'{variable}': ...}}), or guard it with @isset or ??.")
        return FangError(message, name, line)

    # Layouts -----------------------------------------------------------------------------------------

    def extend(this, layout: str) -> None:
        this.layoutStack[-1] = layout

    def startSection(this, name: str) -> None:
        this.sectionStack.append(name)
        this._pushBuffer()

    def inlineSection(this, name: str, content: Any) -> None:
        this._extendSection(name, escape(content))

    def stopSection(this, overwrite: bool = False) -> str:
        if not this.sectionStack:
            raise FangError("@endsection without a matching @section.", this.renderStack[-1] if this.renderStack else None)
        name = this.sectionStack.pop()
        content = this._popBuffer()
        if overwrite:
            this.sections[name] = content
        else:
            this._extendSection(name, content)
        return name

    def appendSection(this) -> str:
        name = this.sectionStack.pop()
        content = this._popBuffer()
        this.sections[name] = this.sections.get(name, "") + content
        return name

    def _extendSection(this, name: str, content: str) -> None:
        if name in this.sections:
            # the child rendered first; its @parent marks where this (parent) content goes
            content = this.sections[name].replace(PARENT_PLACEHOLDER, content)
        this.sections[name] = content

    def yieldSection(this) -> str:
        name = this.stopSection()
        return this.yieldContent(name)

    def yieldContent(this, name: str, default: Any = "") -> str:
        content = this.sections.get(name)
        if content is None:
            content = escape(default) if not hasattr(default, "__html__") else str(default)
        return content.replace(PARENT_PLACEHOLDER, "")

    def hasSection(this, name: str) -> bool:
        return name in this.sections

    # Includes --------------------------------------------------------------------------------------------

    def _currentData(this, namespace: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in namespace.items() if not key.startswith("_") and key != "loop"}

    def include(this, namespace: dict[str, Any], name: str, data: dict[str, Any] | None = None) -> HtmlString:
        return HtmlString(this.renderView(name, {**this._currentData(namespace), **(data or {})}))

    def includeIf(this, namespace: dict[str, Any], name: str, data: dict[str, Any] | None = None) -> HtmlString:
        if not this.fang.exists(name):
            return HtmlString("")
        return this.include(namespace, name, data)

    def includeWhen(this, namespace, condition: Any, name: str, data: dict | None = None) -> HtmlString:
        return this.include(namespace, name, data) if condition else HtmlString("")

    def includeUnless(this, namespace, condition: Any, name: str, data: dict | None = None) -> HtmlString:
        return this.include(namespace, name, data) if not condition else HtmlString("")

    def includeFirst(this, namespace, names: list[str], data: dict | None = None) -> HtmlString:
        for name in names:
            if this.fang.exists(name):
                return this.include(namespace, name, data)
        raise FileNotFoundError(f"None of the views exist: {', '.join(names)}")

    def each(this, namespace, name: str, items: Iterable[Any], variable: str, emptyView: str | None = None) -> HtmlString:
        pieces = []
        itemList = list(items.items()) if isinstance(items, dict) else list(enumerate(items))
        for key, value in itemList:
            pieces.append(this.renderView(name, {**this._currentData(namespace), "key": key, variable: value}))
        if not pieces and emptyView:
            if emptyView.startswith("raw|"):
                return HtmlString(emptyView[4:])
            return HtmlString(this.renderView(emptyView, this._currentData(namespace)))
        return HtmlString("".join(pieces))

    # Stacks ---------------------------------------------------------------------------------------------------

    def startPush(this, name: str) -> None:
        this.pushStack.append((name, False))
        this._pushBuffer()

    def startPrepend(this, name: str) -> None:
        this.pushStack.append((name, True))
        this._pushBuffer()

    def stopPush(this) -> None:
        name, prepend = this.pushStack.pop()
        content = this._popBuffer()
        bucket = this.pushes.setdefault(name, [])
        if prepend:
            bucket.insert(0, content)
        else:
            bucket.append(content)

    def yieldPushContent(this, name: str) -> str:
        return "".join(this.pushes.get(name, []))

    def once(this, key: str) -> bool:
        if key in this.onceKeys:
            return False
        this.onceKeys.add(key)
        return True

    # Loops ------------------------------------------------------------------------------------------------------

    def pushLoop(this, items: Any) -> Loop:
        if items is None:
            items = []
        loop = Loop(items, this.loops[-1] if this.loops else None)
        this.loops.append(loop)
        return loop

    def popLoop(this) -> Loop | None:
        this.loops.pop()
        return this.loops[-1] if this.loops else None

    # Components -------------------------------------------------------------------------------------------------

    def startComponent(this, view: str, data: dict[str, Any] | None = None) -> None:
        this.components.append({"view": view, "data": dict(data or {}), "slots": {}, "slotStack": []})
        this._pushBuffer()

    def startSlot(this, name: str, attributes: dict[str, Any] | None = None) -> None:
        frame = this.components[-1]
        frame["slotStack"].append((name, attributes or {}))
        this._pushBuffer()

    def stopSlot(this) -> None:
        frame = this.components[-1]
        name, attributes = frame["slotStack"].pop()
        content = this._popBuffer()
        frame["slots"][name] = Slot(content, attributes)

    def renderComponent(this, namespace: dict[str, Any]) -> HtmlString:
        frame = this.components.pop()
        content = this._popBuffer()
        view = this._resolveComponentView(frame["view"])
        data = {
            **this._currentData(namespace),
            **frame["data"],
            "slot": Slot(content, {}),
            "attributes": AttributeBag(frame["data"]),
            **{variableName(name): slot for name, slot in frame["slots"].items()},
        }
        this.componentData.append(data)
        try:
            return HtmlString(this.renderView(view, data))
        finally:
            this.componentData.pop()

    def _resolveComponentView(this, view: str) -> str:
        for candidate in (view, f"{view}.index"):
            if this.fang.exists(candidate):
                return candidate
        raise FileNotFoundError(
            f"Component [{view.removeprefix('components.')}] not found. Create "
            f"resources/views/{view.replace('.', '/')}.fang.html, or run: venom make:component "
            f"{view.removeprefix('components.')}")

    def props(this, declared: Any) -> dict[str, Any]:
        """@props(['type', 'message']) or @props({'type': 'info'}): declared names become
        variables and leave $attributes; the rest stay in the bag."""
        if not this.componentData:
            return {}
        data = this.componentData[-1]
        bag: AttributeBag = data["attributes"]
        defaults: dict[str, Any] = {}
        if isinstance(declared, dict):
            defaults.update(declared)
        else:
            for item in declared:  # ['type' => 'info', 'message'] arrives as [{'type': 'info'}, 'message']
                if isinstance(item, dict):
                    defaults.update(item)
                else:
                    defaults[item] = None
        variables: dict[str, Any] = {}
        for name, default in defaults.items():
            if bag.has(name):
                variables[variableName(_camel(name))] = bag.attributes.pop(name)
            else:
                variables[variableName(_camel(name))] = default
        variables["attributes"] = bag
        return variables

    def aware(this, declared: Any) -> dict[str, Any]:
        names = list(declared) if not isinstance(declared, dict) else list(declared)
        found: dict[str, Any] = {}
        # Ancestors are either still capturing their slot (open frames) or already rendering
        ancestors = [frame["data"] for frame in this.components] + this.componentData[:-1]
        for data in reversed(ancestors):
            for name in names:
                if name in data and name not in found:
                    found[variableName(_camel(name))] = data[name]
        if isinstance(declared, dict):
            for name, default in declared.items():
                found.setdefault(variableName(_camel(name)), default)
        return found

    # Framework hooks ---------------------------------------------------------------------------------------------

    def csrfField(this) -> str:
        return f'<input type="hidden" name="_token" value="{html.escape(this.fang.csrfToken(), quote=True)}">'

    def authCheck(this, *guard: Any) -> bool:
        return bool(this.fang.authCheck(*guard))

    def gate(this, method: str, abilities: Any, *arguments: Any) -> bool:
        """@can('update', $post) asks gateCheck('check', 'update', [post])."""
        return bool(this.fang.gateCheck(method, abilities, list(arguments)))

    def environment(this) -> str:
        return this.fang.environment()

    def sessionValue(this, key: str) -> Any:
        return this.fang.sessionValue(key)

    def translate(this, key: str, replace: dict[str, Any] | None = None, locale: str | None = None) -> str:
        return str(this.fang.translate(key, replace or {}, locale))

    def translateChoice(this, key: str, number: Any, replace: dict[str, Any] | None = None,
                        locale: str | None = None) -> str:
        return str(this.fang.translateChoice(key, number, replace or {}, locale))

    def vite(this, entrypoints: Any = None, buildDirectory: str | None = None) -> str:
        return str(this.fang.vite(entrypoints, buildDirectory))

    def viteReactRefresh(this) -> str:
        return str(this.fang.viteReactRefresh())

    def hasError(this, field: str) -> bool:
        return bool(this.fang.errors().get(field))

    def firstError(this, field: str) -> str:
        messages = this.fang.errors().get(field) or []
        return messages[0] if messages else ""

    def dd(this, *values: Any) -> None:
        raise FangError("@dd: " + ", ".join(repr(value) for value in values))

    def dump(this, *values: Any) -> str:
        return "".join(f"<pre>{html.escape(repr(value))}</pre>" for value in values)


class Slot(HtmlString):
    """`$slot` and named slots: the HTML plus the attributes written on <x-slot>."""

    def __new__(cls, content: str, attributes: dict[str, Any] | None = None):
        instance = super().__new__(cls, content)
        instance.attributes = AttributeBag(attributes or {})
        return instance

    def isEmpty(this) -> bool:
        return not this.strip()

    def isNotEmpty(this) -> bool:
        return bool(this.strip())


def _noVite(*arguments: Any) -> str:
    raise FangError(
        "@vite needs something to answer it. Inside a Venom app it works out of the box; on its own, "
        "set fang.vite to a function that returns the tags: fang.vite = lambda entrypoints, buildDirectory: '...'")


def _try(attempt: Callable[[], Any]) -> Any:
    try:
        return attempt()
    except (NameError, FangError, KeyError, AttributeError, IndexError):
        return None


def _camel(name: str) -> str:
    parts = re.split(r"[-_]", name)
    return parts[0] + "".join(part[:1].upper() + part[1:] for part in parts[1:])
