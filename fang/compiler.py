"""Compiles a Fang template into Python source.

The output is a flat module: text becomes `__w('...')`, `{{ }}` becomes `__e(expr)`, and
each directive becomes the Python statement it stands for. Every generated line remembers
the template line it came from, so an error during rendering points back at the template.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass, field
from typing import Any, Callable

from fang.expressions import splitArguments, translate, variableName

PARENT_PLACEHOLDER = "@@VENOM_PARENT@@"


@dataclass
class Compiled:
    python: str
    lineMap: list[int] = field(default_factory=list)  # generated line (1-based index) -> template line


class Compiler:
    def __init__(this, customDirectives: dict[str, Callable[[str], str]] | None = None) -> None:
        this.customDirectives = customDirectives or {}

    # Entry point ---------------------------------------------------------------------

    def compile(this, source: str, name: str = "template") -> Compiled:
        this.name = name
        this.lines: list[str] = []
        this.lineMap: list[int] = []
        this.indentLevel = 0
        this.blocks: list[dict[str, Any]] = []
        this.switchCounter = 0
        this.verbatimBlocks: list[str] = []

        source = this._stripComments(source)
        source = this._extractVerbatim(source)
        source = this._extractPythonBlocks(source)
        source = compileComponentTags(source)

        this.templateLine = 1
        for kind, value, line in this._tokenize(source):
            this.templateLine = line
            if kind == "text":
                this._text(value)
            elif kind == "echo":
                this._emit(f"__e({translate(value)})")
            elif kind == "raw":
                this._emit(f"__r({translate(value)})")
            else:
                directiveName, arguments = value
                this._directive(directiveName, arguments)
        if this.blocks:
            opened = this.blocks[-1]
            raise SyntaxError(
                f"@{opened['name']} opened on line {opened['line']} of view [{name}] was never closed. "
                f"Add @end{opened['name']}.")
        return Compiled("\n".join(this.lines) + "\n", list(this.lineMap))

    # Emitting Python --------------------------------------------------------------------

    def _emit(this, code: str) -> None:
        this.lines.append("    " * this.indentLevel + code)
        this.lineMap.append(this.templateLine)

    def _emitBlock(this, code: str) -> None:
        for line in code.splitlines():
            this._emit(line)

    def _text(this, text: str) -> None:
        if not text:
            return
        for index, piece in enumerate(text.split("\n")):
            if index:
                this.templateLine += 1
                piece = "\n" + piece
            if piece:
                this._emit(f"__w({piece!r})")

    def _indent(this) -> None:
        this.indentLevel += 1

    def _dedent(this) -> None:
        if this.indentLevel == 0:
            raise SyntaxError(f"Unexpected closing directive on line {this.templateLine} of view [{this.name}].")
        this.indentLevel -= 1

    def _open(this, name: str, **extra: Any) -> None:
        this.blocks.append({"name": name, "line": this.templateLine, **extra})
        this._indent()

    def _close(this, *expected: str) -> dict[str, Any]:
        if not this.blocks:
            raise SyntaxError(
                f"@end{expected[0]} on line {this.templateLine} of view [{this.name}] has no matching @{expected[0]}.")
        block = this.blocks[-1]
        if block["name"] not in expected:
            raise SyntaxError(
                f"@end{expected[0]} on line {this.templateLine} of view [{this.name}] closes @{block['name']} "
                f"from line {block['line']}. Did you mean @end{block['name']}?")
        this.blocks.pop()
        this._dedent()
        return block

    # Pre-processing --------------------------------------------------------------------------

    def _stripComments(this, source: str) -> str:
        return re.sub(r"\{\{--.*?--\}\}", lambda match: "\n" * match.group(0).count("\n"), source, flags=re.S)

    def _extractVerbatim(this, source: str) -> str:
        def keep(match: re.Match) -> str:
            this.verbatimBlocks.append(match.group(1))
            return f"@__verbatim({len(this.verbatimBlocks) - 1})"

        return re.sub(r"@verbatim\s*(.*?)@endverbatim", keep, source, flags=re.S)

    def _extractPythonBlocks(this, source: str) -> str:
        """@python ... @endpython (and Laravel's @php ... @endphp) hold plain Python statements."""
        def keep(match: re.Match) -> str:
            this.pythonBlocks.append(match.group(2))
            return f"@__python({len(this.pythonBlocks) - 1})"

        this.pythonBlocks: list[str] = []
        pattern = r"@(python|php)(?![ \t]*\()[ \t]*\r?\n?(.*?)@end\1"
        return re.sub(pattern, keep, source, flags=re.S)

    # Tokenizing ----------------------------------------------------------------------------------

    _TOKEN = re.compile(
        r"(?P<escapedEcho>@\{\{.*?\}\}|@\{!!.*?!!\})"
        r"|(?P<raw>\{!!\s*(?P<rawExpr>.*?)\s*!!\})"
        r"|(?P<echo>\{\{\s*(?P<echoExpr>.*?)\s*\}\})"
        r"|(?P<directive>@(?P<directiveName>[A-Za-z_][A-Za-z0-9_]*))",
        re.S,
    )

    def _tokenize(this, source: str):
        position = 0
        line = 1
        for match in this._TOKEN.finditer(source):
            if match.start() < position:
                continue  # inside the arguments of a directive already consumed
            text = source[position:match.start()]
            if text:
                yield "text", text, line
                line += text.count("\n")
            kind = match.lastgroup
            tokenLine = line
            if match.group("escapedEcho") is not None:
                yield "text", match.group(0)[1:], tokenLine
                position = match.end()
            elif match.group("raw") is not None:
                yield "raw", match.group("rawExpr"), tokenLine
                position = match.end()
            elif match.group("echo") is not None:
                yield "echo", match.group("echoExpr"), tokenLine
                position = match.end()
            else:
                name = match.group("directiveName")
                end = match.end()
                arguments = None
                if not this._knowsDirective(name):
                    yield "text", match.group(0), tokenLine
                    position = end
                    continue
                rest = source[end:]
                argumentMatch = re.match(r"[ \t]*\(", rest)
                if argumentMatch:
                    closing = _balancedEnd(source, end + argumentMatch.end() - 1)
                    arguments = source[end + argumentMatch.end():closing - 1]
                    end = closing
                elif name in _NEEDS_ARGUMENTS:
                    # hello@js.org is an address, not the @js directive
                    yield "text", match.group(0), tokenLine
                    position = end
                    continue
                yield "directive", (name, arguments), tokenLine
                position = end
            line += source[match.start():position].count("\n")
        tail = source[position:]
        if tail:
            yield "text", tail, line

    def _knowsDirective(this, name: str) -> bool:
        return name in this.customDirectives or hasattr(this, f"_directive_{name}") or name in _ALIASES

    # Directives --------------------------------------------------------------------------------------

    def _directive(this, name: str, arguments: str | None) -> None:
        if name in this.customDirectives:
            code = this.customDirectives[name](arguments if arguments is not None else "")
            # A custom directive may open a block ("if ...:"), continue one ("else:") or close one ("")
            if name.startswith("end") and this.blocks and this.blocks[-1]["name"] == name[3:]:
                if code.strip():
                    this._emitBlock(code)
                this._close(name[3:])
            elif name.startswith("else") and this.blocks and this.blocks[-1]["name"] == name[4:]:
                this._dedent()
                this._emitBlock(code or "else:")
                this._indent()
            elif code.rstrip().endswith(":"):
                this._emitBlock(code)
                this._open(name)
            elif code.strip():
                this._emitBlock(code)
            return
        name = _ALIASES.get(name, name)
        getattr(this, f"_directive_{name}")(arguments)

    def _directive___verbatim(this, arguments):
        this._text(this.verbatimBlocks[int(arguments)])

    # Conditionals
    def _directive_if(this, arguments):
        this._emit(f"if {translate(arguments)}:")
        this._open("if")

    def _directive_elseif(this, arguments):
        this._dedent()
        this._emit(f"elif {translate(arguments)}:")
        this._indent()

    def _directive_else(this, arguments):
        this._dedent()
        this._emit("else:")
        this._indent()

    def _directive_endif(this, arguments):
        this._close("if", "unless", "isset", "empty", "auth", "guest", "env", "production", "error",
                    "hasSection", "sectionMissing", "can", "cannot", "canany")

    def _directive_unless(this, arguments):
        this._emit(f"if not ({translate(arguments)}):")
        this._open("unless")

    def _directive_endunless(this, arguments):
        this._close("unless")

    def _directive_isset(this, arguments):
        this._emit(f"if _isset({_guarded(arguments)}):")
        this._open("isset")

    def _directive_endisset(this, arguments):
        this._close("isset")

    def _directive_empty(this, arguments):
        if arguments is None and this.blocks and this.blocks[-1]["name"] == "forelse":
            # the @empty branch of @forelse
            this._dedent()
            this._dedent()
            this._emit("else:")
            this._indent()
            this.blocks[-1]["emptySeen"] = True
            return
        this._emit(f"if _empty({_guarded(arguments)}):")
        this._open("empty")

    def _directive_endempty(this, arguments):
        this._close("empty")

    def _directive_auth(this, arguments):
        this._emit(f"if __env.authCheck({translate(arguments) if arguments else ''}):")
        this._open("auth")

    def _directive_endauth(this, arguments):
        this._close("auth")

    def _directive_guest(this, arguments):
        this._emit(f"if not __env.authCheck({translate(arguments) if arguments else ''}):")
        this._open("guest")

    def _directive_endguest(this, arguments):
        this._close("guest")

    # Authorization: @can('update', $post), @cannot(...), @canany(['update', 'delete'], $post).
    # Each has its own else-if (@elsecan, @elsecannot, @elsecanany) and end; @else works in all three.
    def _gateCondition(this, method, arguments):
        return f"__env.gate('{method}', {translate(arguments)})"

    def _directive_can(this, arguments):
        this._emit(f"if {this._gateCondition('check', arguments)}:")
        this._open("can")

    def _directive_elsecan(this, arguments):
        this._dedent()
        this._emit(f"elif {this._gateCondition('check', arguments)}:")
        this._indent()

    def _directive_endcan(this, arguments):
        this._close("can")

    def _directive_cannot(this, arguments):
        this._emit(f"if {this._gateCondition('denies', arguments)}:")
        this._open("cannot")

    def _directive_elsecannot(this, arguments):
        this._dedent()
        this._emit(f"elif {this._gateCondition('denies', arguments)}:")
        this._indent()

    def _directive_endcannot(this, arguments):
        this._close("cannot")

    def _directive_canany(this, arguments):
        this._emit(f"if {this._gateCondition('any', arguments)}:")
        this._open("canany")

    def _directive_elsecanany(this, arguments):
        this._dedent()
        this._emit(f"elif {this._gateCondition('any', arguments)}:")
        this._indent()

    def _directive_endcanany(this, arguments):
        this._close("canany")

    def _directive_env(this, arguments):
        this._emit(f"if __env.environment() in _tuple({translate(arguments)}):")
        this._open("env")

    def _directive_endenv(this, arguments):
        this._close("env")

    def _directive_production(this, arguments):
        this._emit("if __env.environment() == 'production':")
        this._open("production")

    def _directive_endproduction(this, arguments):
        this._close("production")

    # @session('status') ... @endsession: the block shows when the session holds the key, and the
    # value is there as $value.
    def _directive_session(this, arguments):
        this._emit(f"if __env.sessionValue({translate(arguments)}) is not None:")
        this._open("session")
        this._emit(f"value = __env.sessionValue({translate(arguments)})")

    def _directive_endsession(this, arguments):
        this._close("session")

    # Translations: @lang('messages.welcome', ['name' => $name]) and @choice('messages.apples', 3)
    def _directive_lang(this, arguments):
        this._emit(f"__r(__env.translate({_translateArguments(arguments)}))")

    def _directive_choice(this, arguments):
        this._emit(f"__r(__env.translateChoice({_translateArguments(arguments)}))")

    # @js($user) writes a value as a JavaScript expression, safe inside a <script> tag or an attribute
    def _directive_js(this, arguments):
        this._emit(f"__r(_js({translate(arguments)}))")

    # Assets built by Vite: @vite(['resources/css/app.css', 'resources/js/app.js'])
    def _directive_vite(this, arguments):
        this._emit(f"__r(__env.vite({_translateArguments(arguments)}))")

    def _directive_viteReactRefresh(this, arguments):
        this._emit("__r(__env.viteReactRefresh())")

    def _directive_error(this, arguments):
        this._emit(f"if __env.hasError({translate(arguments)}):")
        this._open("error")
        this._emit(f"message = __env.firstError({translate(arguments)})")

    def _directive_enderror(this, arguments):
        this._close("error")

    def _directive_hasSection(this, arguments):
        this._emit(f"if __env.hasSection({translate(arguments)}):")
        this._open("hasSection")

    def _directive_sectionMissing(this, arguments):
        this._emit(f"if not __env.hasSection({translate(arguments)}):")
        this._open("sectionMissing")

    # Switch
    def _directive_switch(this, arguments):
        this.switchCounter += 1
        variable = f"__switch{this.switchCounter}"
        this._emit(f"{variable} = {translate(arguments)}")
        this._emit("if False:")
        this._open("switch", variable=variable)
        this._emit("pass")

    def _directive_case(this, arguments):
        block = this.blocks[-1]
        this._dedent()
        this._emit(f"elif {block['variable']} == {translate(arguments)}:")
        this._indent()

    def _directive_default(this, arguments):
        this._dedent()
        this._emit("else:")
        this._indent()

    def _directive_endswitch(this, arguments):
        this._close("switch")

    # Loops
    def _directive_foreach(this, arguments):
        iterable, variables = _splitForeach(arguments)
        this._emit(f"loop = __env.pushLoop({translate(iterable)})")
        if len(variables) == 2:
            this._emit(f"for {variables[0]}, {variables[1]} in loop.pairs():")
        else:
            this._emit(f"for {variables[0]} in loop:")
        this._open("foreach")

    def _directive_endforeach(this, arguments):
        this._close("foreach")
        this._emit("loop = __env.popLoop()")

    def _directive_forelse(this, arguments):
        iterable, variables = _splitForeach(arguments)
        this._emit(f"loop = __env.pushLoop({translate(iterable)})")
        this._emit("if loop.count:")
        this._indent()
        if len(variables) == 2:
            this._emit(f"for {variables[0]}, {variables[1]} in loop.pairs():")
        else:
            this._emit(f"for {variables[0]} in loop:")
        this._open("forelse")

    def _directive_endforelse(this, arguments):
        block = this.blocks[-1]
        if block.get("emptySeen"):
            this._close("forelse")
        else:
            this._close("forelse")
            this._dedent()
        this._emit("loop = __env.popLoop()")

    def _directive_for(this, arguments):
        pieces = [piece.strip() for piece in arguments.split(";")]
        if len(pieces) == 3:
            initialise, condition, step = pieces
            this._emit(_assignment(initialise))
            this._emit(f"while {translate(condition)}:")
            this._open("for", step=_assignment(step))
        else:
            target, _, iterable = arguments.partition(" in ")
            this._emit(f"for {translate(target)} in {translate(iterable)}:")
            this._open("for", step=None)

    def _directive_endfor(this, arguments):
        block = this.blocks[-1]
        if block.get("step"):
            this._emit(block["step"])
        this._close("for")

    def _directive_while(this, arguments):
        this._emit(f"while {translate(arguments)}:")
        this._open("while")

    def _directive_endwhile(this, arguments):
        this._close("while")

    def _directive_break(this, arguments):
        if any(block["name"] == "switch" for block in reversed(this.blocks)) and not this._insideLoopSinceSwitch():
            return
        if arguments:
            this._emit(f"if {translate(arguments)}: break")
        else:
            this._emit("break")

    def _directive_continue(this, arguments):
        if arguments:
            this._emit(f"if {translate(arguments)}: continue")
        else:
            this._emit("continue")

    def _insideLoopSinceSwitch(this) -> bool:
        for block in reversed(this.blocks):
            if block["name"] == "switch":
                return False
            if block["name"] in ("foreach", "forelse", "for", "while"):
                return True
        return False

    # Python blocks
    def _directive_python(this, arguments):
        this._emit(translate(arguments) if "=" not in arguments else _assignment(arguments))

    def _directive___python(this, arguments):
        body = textwrap.dedent(this.pythonBlocks[int(arguments)]).strip("\n")
        for line in body.splitlines():
            this._emit(line)
        this.templateLine += body.count("\n") + 1

    # Echo helpers
    def _directive_json(this, arguments):
        this._emit(f"__r(_json({translate(arguments)}))")

    def _directive_class(this, arguments):
        this._emit(f"__r('class=\"' + _escape(_classList({translate(arguments)})) + '\"')")

    def _directive_style(this, arguments):
        this._emit(f"__r('style=\"' + _escape(_styleList({translate(arguments)})) + '\"')")

    def _directive_checked(this, arguments):
        this._emit(f"__r('checked' if {translate(arguments)} else '')")

    def _directive_selected(this, arguments):
        this._emit(f"__r('selected' if {translate(arguments)} else '')")

    def _directive_disabled(this, arguments):
        this._emit(f"__r('disabled' if {translate(arguments)} else '')")

    def _directive_readonly(this, arguments):
        this._emit(f"__r('readonly' if {translate(arguments)} else '')")

    def _directive_required(this, arguments):
        this._emit(f"__r('required' if {translate(arguments)} else '')")

    def _directive_csrf(this, arguments):
        this._emit("__r(__env.csrfField())")

    def _directive_method(this, arguments):
        this._emit(f"__r('<input type=\"hidden\" name=\"_method\" value=\"' + _escape({translate(arguments)}) + '\">')")

    def _directive_dd(this, arguments):
        this._emit(f"__env.dd({translate(arguments)})")

    def _directive_dump(this, arguments):
        this._emit(f"__r(__env.dump({translate(arguments)}))")

    # Layouts
    def _directive_extends(this, arguments):
        this._emit(f"__env.extend({translate(arguments)})")

    def _directive_section(this, arguments):
        pieces = splitArguments(arguments)
        if len(pieces) >= 2:
            this._emit(f"__env.inlineSection({translate(pieces[0])}, {translate(pieces[1])})")
            return
        this._emit(f"__env.startSection({translate(pieces[0])})")

    def _directive_endsection(this, arguments):
        this._emit("__env.stopSection()")

    def _directive_show(this, arguments):
        this._emit("__r(__env.yieldSection())")

    def _directive_overwrite(this, arguments):
        this._emit("__env.stopSection(overwrite=True)")

    def _directive_append(this, arguments):
        this._emit("__env.appendSection()")

    def _directive_yield(this, arguments):
        this._emit(f"__r(__env.yieldContent({_translateArguments(arguments)}))")

    def _directive_parent(this, arguments):
        this._emit(f"__w({PARENT_PLACEHOLDER!r})")

    def _directive_include(this, arguments):
        this._emit(f"__r(__env.include(__ns, {_translateArguments(arguments)}))")

    def _directive_includeIf(this, arguments):
        this._emit(f"__r(__env.includeIf(__ns, {_translateArguments(arguments)}))")

    def _directive_includeWhen(this, arguments):
        this._emit(f"__r(__env.includeWhen(__ns, {_translateArguments(arguments)}))")

    def _directive_includeUnless(this, arguments):
        this._emit(f"__r(__env.includeUnless(__ns, {_translateArguments(arguments)}))")

    def _directive_includeFirst(this, arguments):
        this._emit(f"__r(__env.includeFirst(__ns, {_translateArguments(arguments)}))")

    def _directive_each(this, arguments):
        this._emit(f"__r(__env.each(__ns, {_translateArguments(arguments)}))")

    # Stacks
    def _directive_push(this, arguments):
        this._emit(f"__env.startPush({translate(arguments)})")

    def _directive_endpush(this, arguments):
        this._emit("__env.stopPush()")

    def _directive_pushOnce(this, arguments):
        pieces = splitArguments(arguments)
        key = translate(pieces[1]) if len(pieces) > 1 else repr(f"{this.name}:{this.templateLine}")
        this._emit(f"if __env.once({key}):")
        this._open("pushOnce")
        this._emit(f"__env.startPush({translate(pieces[0])})")

    def _directive_endPushOnce(this, arguments):
        this._emit("__env.stopPush()")
        this._close("pushOnce")

    def _directive_prepend(this, arguments):
        this._emit(f"__env.startPrepend({translate(arguments)})")

    def _directive_endprepend(this, arguments):
        this._emit("__env.stopPush()")

    def _directive_stack(this, arguments):
        this._emit(f"__r(__env.yieldPushContent({translate(arguments)}))")

    def _directive_once(this, arguments):
        key = translate(arguments) if arguments else repr(f"{this.name}:{this.templateLine}")
        this._emit(f"if __env.once({key}):")
        this._open("once")

    def _directive_endonce(this, arguments):
        this._close("once")

    # Components
    def _directive_component(this, arguments):
        this._emit(f"__env.startComponent({_translateArguments(arguments)})")

    def _directive_endcomponent(this, arguments):
        this._emit("__r(__env.renderComponent(__ns))")

    def _directive_slot(this, arguments):
        this._emit(f"__env.startSlot({_translateArguments(arguments)})")

    def _directive_endslot(this, arguments):
        this._emit("__env.stopSlot()")

    def _directive_props(this, arguments):
        this._emit(f"__ns.update(__env.props({translate(arguments)}))")

    def _directive_aware(this, arguments):
        this._emit(f"__ns.update(__env.aware({translate(arguments)}))")


# Directives that mean nothing without their parentheses, so the bare word is left as text
_NEEDS_ARGUMENTS = {"session", "lang", "choice", "js", "vite"}

_ALIASES = {
    "php": "python", "endphp": "endpython",
    "endPushOnce": "endPushOnce", "endpushonce": "endPushOnce", "pushonce": "pushOnce",
    "endComponent": "endcomponent", "endSlot": "endslot", "endIsset": "endisset", "endEmpty": "endempty",
    "endforeach": "endforeach", "endSection": "endsection", "stop": "endsection", "endError": "enderror",
    "elif": "elseif", "endSession": "endsession", "vitereactrefresh": "viteReactRefresh",
}


def _translateArguments(arguments: str | None) -> str:
    if not arguments:
        return ""
    return ", ".join(translate(piece) for piece in splitArguments(arguments))


def _guarded(arguments: str | None) -> str:
    """For @isset and @empty: each argument is evaluated behind a lambda so a variable that was
    never passed counts as missing instead of raising."""
    if not arguments:
        return ""
    return ", ".join(f"_try(lambda: {translate(piece)})" for piece in splitArguments(arguments))


def _splitForeach(arguments: str) -> tuple[str, list[str]]:
    match = re.match(r"^\s*(.+?)\s+as\s+(.+?)\s*$", arguments, re.S)
    if not match:
        raise SyntaxError(f"@foreach needs the form @foreach($items as $item), got: @foreach({arguments})")
    iterable, target = match.group(1), match.group(2)
    if "=>" in target:
        key, _, value = target.partition("=>")
        return iterable, [variableName(key.strip().lstrip("$")), variableName(value.strip().lstrip("$"))]
    return iterable, [variableName(target.strip().lstrip("$"))]


def _assignment(statement: str) -> str:
    """`$i = 0`, `$i++`, `$i += 2`, `$i--` as Python statements."""
    statement = statement.strip()
    if statement.endswith("++"):
        return f"{translate(statement[:-2])} += 1"
    if statement.endswith("--"):
        return f"{translate(statement[:-2])} -= 1"
    match = re.match(r"^(.+?)\s*(\+=|-=|\*=|/=|=)\s*(.+)$", statement, re.S)
    if match and match.group(2) == "=" and match.group(1).strip().endswith(("=", "!", "<", ">")):
        return translate(statement)
    if match:
        return f"{translate(match.group(1))} {match.group(2)} {translate(match.group(3))}"
    return translate(statement)


def _balancedEnd(source: str, openIndex: int) -> int:
    depth = 0
    position = openIndex
    while position < len(source):
        character = source[position]
        if character in "'\"":
            quote = character
            position += 1
            while position < len(source) and source[position] != quote:
                position += 2 if source[position] == "\\" else 1
        elif character == "(":
            depth += 1
        elif character == ")":
            depth -= 1
            if depth == 0:
                return position + 1
        position += 1
    raise SyntaxError("Unclosed directive parenthesis in template.")


# Component tags --------------------------------------------------------------------------------------

# Attributes may hold < and > inside their quotes: :value="old('name', $user->name)"
_TAG_ATTRIBUTES = r"(?P<attributes>(?:\s+(?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)?)"
_SELF_CLOSING = re.compile(r"<x-(?P<name>[\w\-.:]+)" + _TAG_ATTRIBUTES + r"\s*/>", re.S)
_OPENING = re.compile(r"<x-(?P<name>[\w\-.:]+)" + _TAG_ATTRIBUTES + r"\s*(?<!/)>", re.S)
_CLOSING = re.compile(r"</x-(?P<name>[\w\-.:]+)\s*>")
_ATTRIBUTE = re.compile(
    r"(?P<name>[:@]?[:\w\-.]+)(?:\s*=\s*(?P<value>\"[^\"]*\"|'[^']*'|[^\s\"'=<>`]+))?", re.S)


def compileComponentTags(source: str) -> str:
    """`<x-alert type="error" :message="$message">...</x-alert>` into @component directives."""

    def openTag(match: re.Match) -> str:
        name, attributes = match.group("name"), match.group("attributes") or ""
        if name.startswith("slot"):
            return _slotOpening(name, attributes)
        return _componentOpening(name, attributes)

    def selfClosing(match: re.Match) -> str:
        name, attributes = match.group("name"), match.group("attributes") or ""
        return _componentOpening(name, attributes) + "@endcomponent()"

    def closeTag(match: re.Match) -> str:
        return "@endslot()" if match.group("name").startswith("slot") else "@endcomponent()"

    source = _SELF_CLOSING.sub(selfClosing, source)
    source = _OPENING.sub(openTag, source)
    return _CLOSING.sub(closeTag, source)


def _slotOpening(name: str, attributes: str) -> str:
    slotName = name.partition(":")[2]
    parsed = _parseAttributes(attributes)
    if not slotName:
        slotName = str(parsed.pop("name", "default")).strip("'\"")
    pythonAttributes = "{" + ", ".join(f"{key!r}: {value}" for key, value in parsed.items()) + "}"
    return f"@slot({slotName!r}, {pythonAttributes})"


def _componentOpening(name: str, attributes: str) -> str:
    """The @component directive a tag stands for. `<x-dynamic-component :component="$name">`
    picks its component while the page renders; every other tag names it in the template."""
    if name != "dynamic-component":
        return f"@component({_componentView(name)!r}, {_attributesToPython(attributes)})"
    parsed = _parseAttributes(attributes)
    if "component" not in parsed:
        raise SyntaxError(
            "<x-dynamic-component> needs the component to render: "
            "<x-dynamic-component :component=\"$name\" /> or component=\"alert\".")
    chosen = parsed.pop("component")
    pythonAttributes = "{" + ", ".join(f"{key!r}: {value}" for key, value in parsed.items()) + "}"
    return f"@component(_componentView({chosen}), {pythonAttributes})"


def _componentView(name: str) -> str:
    return "components." + name.replace("::", ".")


def _attributesToPython(attributes: str) -> str:
    parsed = _parseAttributes(attributes)
    return "{" + ", ".join(f"{key!r}: {value}" for key, value in parsed.items()) + "}"


def _parseAttributes(attributes: str) -> dict[str, str]:
    """Attribute name -> Python expression source."""
    parsed: dict[str, str] = {}
    for match in _ATTRIBUTE.finditer(attributes.strip()):
        name, value = match.group("name"), match.group("value")
        if not name:
            continue
        if name.startswith("::"):
            parsed[name[1:]] = _attributeStringToPython(value)
        elif name.startswith(":"):
            parsed[name[1:]] = translate(_unquoteOnce(value)) if value is not None else "True"
        elif name.startswith("@"):
            parsed[name] = _attributeStringToPython(value)
        elif value is None:
            parsed[name] = "True"
        else:
            parsed[name] = _attributeStringToPython(value)
    return parsed


def _unquoteOnce(value: str) -> str:
    """Only the attribute's own quotes come off: `:url="'https://x.test'"` keeps the string inside."""
    if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
        return value[1:-1]
    return value


def _attributeStringToPython(value: str | None) -> str:
    """`"Hello {{ $name }}"` becomes `'Hello ' + _str(name)`."""
    if value is None:
        return "True"
    if value[:1] in "\"'" and value[-1:] == value[:1]:
        value = value[1:-1]
    pieces: list[str] = []
    position = 0
    for match in re.finditer(r"\{\{\s*(.*?)\s*\}\}|\{!!\s*(.*?)\s*!!\}", value, re.S):
        if match.start() > position:
            pieces.append(repr(value[position:match.start()]))
        expression = match.group(1) if match.group(1) is not None else match.group(2)
        pieces.append(f"_str({translate(expression)})")
        position = match.end()
    if position < len(value):
        pieces.append(repr(value[position:]))
    return " + ".join(pieces) if pieces else "''"
