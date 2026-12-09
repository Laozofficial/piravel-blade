"""Turns a Blade expression into Python.

Blade expressions are Python with Laravel's spelling where the two differ:

    {{ $post.author.name }}          -> _dot(_dot(post, 'author'), 'name')
    {{ $post->author->name }}        -> the same
    {{ $items[0].title }}            -> _dot(items[0], 'title')
    {{ $user.posts().count() }}      -> _dot(_dot(user, 'posts')(), 'count')()
    {{ $name ?? 'Guest' }}           -> _coalesce(lambda: name, lambda: 'Guest')
    {{ 'Edit ' . $post->title }}     -> _concat('Edit ', _dot(post, 'title'))
    @if($a && !$b || $c)             -> if a and not b or c:
    {{ count($items) }}              -> len(items)
    true / false / null              -> True / False / None

`$x` is the variable x. Dots and arrows both read an attribute or a dict key through
`_dot`, so a template never cares whether it was handed a Model, an object or a dict.
"""

from __future__ import annotations

import keyword
import re

WORDS = {
    "true": "True", "false": "False", "null": "None", "TRUE": "True", "FALSE": "False", "NULL": "None",
    "and": "and", "or": "or", "not": "not",
    "count": "len", "strlen": "len", "isset": "_isset", "empty": "_empty",
}

_IDENTIFIER_START = re.compile(r"[A-Za-z_]")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def variableName(name: str) -> str:
    """`$class` cannot become the Python name `class`; it becomes `class_` on both sides."""
    return name + "_" if keyword.iskeyword(name) else name


def translate(source: str) -> str:
    source = source.strip()
    if not source:
        return "''"
    ternary = _splitTernary(source)
    if ternary is not None:
        condition, whenTrue, whenFalse = ternary
        if whenTrue.strip() == "":
            # PHP's `$a ?: $b`
            return f"({translate(condition)} or {translate(whenFalse)})"
        return f"({translate(whenTrue)} if {translate(condition)} else {translate(whenFalse)})"
    parts = _splitTopLevel(source, "??")
    if len(parts) > 1:
        wrapped = _translateOne(parts[-1])
        for part in reversed(parts[:-1]):
            wrapped = f"_coalesce(lambda: {_translateOne(part)}, lambda: {wrapped})"
        return wrapped
    return _translateOne(source)


def _splitTernary(source: str) -> tuple[str, str, str] | None:
    """`cond ? a : b` at the top level, leaving `??` alone. Returns None when there is none."""
    depth = 0
    position = 0
    question = None
    while position < len(source):
        character = source[position]
        if character in "'\"":
            position = _stringEnd(source, position)
            continue
        if character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
        elif depth == 0 and character == "?":
            if source[position + 1:position + 2] == "?":
                position += 2
                continue
            question = position
            break
        position += 1
    if question is None:
        return None
    # find the matching top-level ':' after the '?', skipping nested ternaries
    depth = 0
    nested = 0
    position = question + 1
    while position < len(source):
        character = source[position]
        if character in "'\"":
            position = _stringEnd(source, position)
            continue
        if character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
        elif depth == 0 and character == "?" and source[position + 1:position + 2] != "?":
            nested += 1
        elif depth == 0 and character == ":":
            if nested:
                nested -= 1
            else:
                return source[:question], source[question + 1:position], source[position + 1:]
        position += 1
    return None


def _translateOne(source: str) -> str:
    pieces = _splitConcatenation(source)
    if len(pieces) > 1:
        return "_concat(" + ", ".join(_translateOne(piece.strip()) for piece in pieces) + ")"
    return _translatePiece(source)


def _splitConcatenation(source: str) -> list[str]:
    """Split on PHP's string `.` at the top level. A dot is concatenation when it has a space on
    either side or a variable or string right after it: `'a' . $b`, `$a.' x'`, `$a.$b`. A dot
    glued to a name on both sides (`$post.title`) reads an attribute, and `1.5` stays a number."""
    pieces: list[str] = []
    depth = 0
    position = 0
    start = 0
    while position < len(source):
        character = source[position]
        if character in "'\"":
            position = _stringEnd(source, position)
            continue
        if character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
        elif character == "." and depth == 0 and _isConcatenationDot(source, position):
            pieces.append(source[start:position])
            start = position + 1
        position += 1
    pieces.append(source[start:])
    return pieces if len(pieces) > 1 and all(piece.strip() for piece in pieces) else [source]


def _isConcatenationDot(source: str, position: int) -> bool:
    before = source[position - 1] if position > 0 else ""
    after = source[position + 1] if position + 1 < len(source) else ""
    if source.startswith("...", position) or (position > 0 and source[position - 1] == "."):
        return False
    if before.isdigit() and after.isdigit():
        return False
    return before.isspace() or after.isspace() or after in "$'\""


def _translatePiece(source: str) -> str:
    output: list[str] = []
    position = 0
    length = len(source)
    chainStart: int | None = None

    def flushChainOff() -> None:
        nonlocal chainStart
        chainStart = None

    while position < length:
        character = source[position]

        if character in "'\"":
            end = _stringEnd(source, position)
            output.append(source[position:end])
            position = end
            flushChainOff()
            continue

        if character == "$" and position + 1 < length and _IDENTIFIER_START.match(source[position + 1]):
            match = _IDENTIFIER.match(source, position + 1)
            name = match.group(0)
            output.append(variableName(name))
            position = match.end()
            chainStart = len(output) - 1
            position = _consumeChain(source, position, output, chainStart)
            flushChainOff()
            continue

        if _IDENTIFIER_START.match(character):
            match = _IDENTIFIER.match(source, position)
            word = match.group(0)
            output.append(WORDS.get(word, word))
            position = match.end()
            continue

        if character.isdigit():
            match = re.compile(r"\d+(?:\.\d+)?").match(source, position)
            output.append(match.group(0))
            position = match.end()
            continue

        two = source[position:position + 2]
        if two == "&&":
            output.append(" and ")
            position += 2
            continue
        if two == "||":
            output.append(" or ")
            position += 2
            continue
        if two == "->":
            # an arrow outside a $chain: `auth()->user()` on a plain call reads like the dot form
            match = _IDENTIFIER.match(source, position + 2)
            if match is not None and output and _endsChainable(output[-1]):
                start = _groupStart(output)
                output[start:] = [f"_dot({''.join(output[start:])}, {match.group(0)!r})"]
                position = match.end()
                continue
            output.append(".")
            position += 2
            continue
        if character == "!" and two != "!=":
            output.append(" not ")
            position += 1
            continue
        if character == "[":
            end = _groupEnd(source, position)
            output.append(_translateArray(source[position + 1:end - 1]))
            position = end
            position = _consumeChain(source, position, output, len(output) - 1)
            continue

        if character == "(":
            end = _groupEnd(source, position)
            output.append("(")
            output.append(_translateArguments(source[position + 1:end - 1]))
            output.append(")")
            position = end
            continue

        if character == "." and output and _endsChainable(output[-1]) and position + 1 < length and _IDENTIFIER_START.match(source[position + 1]):
            # `len($items).bit_length()` style: a dot after a call or bracket group continues as _dot too
            match = _IDENTIFIER.match(source, position + 1)
            start = _groupStart(output)
            output[start:] = [f"_dot({''.join(output[start:])}, {match.group(0)!r})"]
            position = match.end()
            continue

        output.append(character)
        position += 1

    return "".join(output)


def _consumeChain(source: str, position: int, output: list[str], chainStart: int) -> int:
    """After `$name`, keep reading `.attr`, `->attr`, `[index]` and `(call)` parts."""
    length = len(source)
    while position < length:
        two = source[position:position + 2]
        if two == "->" or (source[position] == "." and position + 1 < length and _IDENTIFIER_START.match(source[position + 1])):
            skip = 2 if two == "->" else 1
            match = _IDENTIFIER.match(source, position + skip)
            if match is None:
                break
            output[chainStart:] = [f"_dot({''.join(output[chainStart:])}, {match.group(0)!r})"]
            position = match.end()
            continue
        if source[position] in "([":
            end = _groupEnd(source, position)
            inner = source[position + 1:end - 1]
            output[chainStart:] = [f"{''.join(output[chainStart:])}{source[position]}{_translateArguments(inner)}{source[end - 1]}"]
            position = end
            continue
        break
    return position


def _translateArguments(inner: str) -> str:
    """Each argument of a call is a full expression of its own, so `strip_tags($header ?? '')`
    and `route('show', $post->id ?: 1)` translate inside the parentheses too."""
    if not inner.strip():
        return ""
    pieces = []
    for piece in _splitTopLevel(inner, ","):
        name, equals, value = piece.partition("=")
        if equals and _NAME.match(name.strip()) and not value.startswith("=") and not name.rstrip().endswith(("!", "<", ">")):
            pieces.append(f"{name.strip()}={translate(value)}")
        else:
            pieces.append(translate(piece))
    return ", ".join(pieces)


def _translateArray(inner: str) -> str:
    """PHP's `['a' => 1, 'b' => 2]` is a dict; `['btn', 'active' => $x]` (as @class takes it) is a
    list whose keyed entries become one-item dicts; `[1, 2]` stays a list."""
    items = [item for item in _splitTopLevel(inner, ",") if item.strip()]
    keyed = [item for item in items if _splitTopLevel(item, "=>").__len__() > 1]
    if not items:
        return "[]"
    if len(keyed) == len(items):
        pairs = []
        for item in items:
            key, value = _splitTopLevel(item, "=>")[:2]
            pairs.append(f"{_translateOne(key.strip())}: {translate(value)}")
        return "{" + ", ".join(pairs) + "}"
    pieces = []
    for item in items:
        parts = _splitTopLevel(item, "=>")
        if len(parts) > 1:
            pieces.append(f"{{{_translateOne(parts[0].strip())}: {translate(parts[1])}}}")
        else:
            pieces.append(translate(item))
    return "[" + ", ".join(pieces) + "]"


def _endsChainable(piece: str) -> bool:
    return piece.endswith(")") or piece.endswith("]")


def _groupStart(output: list[str]) -> int:
    """Where the operand a trailing `.name` applies to begins: `auth().user()` is one operand, not `)`."""
    index = len(output) - 1
    while True:
        if output[index] in (")", "]"):
            depth = 0
            while index >= 0:
                if output[index] in (")", "]"):
                    depth += 1
                elif output[index] in ("(", "["):
                    depth -= 1
                    if depth == 0:
                        break
                index -= 1
            index = max(index, 0)
        if index > 0 and (_NAME.match(output[index - 1]) or _endsChainable(output[index - 1])):
            index -= 1
            if output[index] in (")", "]"):
                continue
        return index


_NAME = re.compile(r"^[A-Za-z_]\w*$")


def _stringEnd(source: str, start: int) -> int:
    quote = source[start]
    position = start + 1
    while position < len(source):
        if source[position] == "\\":
            position += 2
            continue
        if source[position] == quote:
            return position + 1
        position += 1
    return len(source)


def _groupEnd(source: str, start: int) -> int:
    """Index just past the bracket group opening at `start`, respecting strings and nesting."""
    opening = source[start]
    closing = {"(": ")", "[": "]", "{": "}"}[opening]
    depth = 0
    position = start
    while position < len(source):
        character = source[position]
        if character in "'\"":
            position = _stringEnd(source, position)
            continue
        if character == opening:
            depth += 1
        elif character == closing:
            depth -= 1
            if depth == 0:
                return position + 1
        position += 1
    raise SyntaxError(f"Unbalanced {opening!r} in expression: {source}")


def _splitTopLevel(source: str, separator: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    position = 0
    start = 0
    while position < len(source):
        character = source[position]
        if character in "'\"":
            position = _stringEnd(source, position)
            continue
        if character in "([{":
            depth += 1
        elif character in ")]}":
            depth -= 1
        elif depth == 0 and source.startswith(separator, position):
            parts.append(source[start:position])
            position += len(separator)
            start = position
            continue
        position += 1
    parts.append(source[start:])
    return parts


def splitArguments(source: str) -> list[str]:
    """Top-level comma split: `'view', {'a': 1}, $x` -> three pieces."""
    pieces = _splitTopLevel(source, ",")
    return [piece.strip() for piece in pieces if piece.strip()]
