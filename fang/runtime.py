"""What a compiled template calls while it renders: the helpers behind `_dot`, `$loop`,
`$attributes`, `$slot` and friends."""

from __future__ import annotations

import html
import json
from typing import Any, Callable, Iterable


class HtmlString(str):
    """A string that is already HTML; `{{ $slot }}` prints it unescaped."""

    def __html__(this) -> str:
        return str(this)


class FangError(Exception):
    def __init__(this, message: str, view: str | None = None, line: int | None = None) -> None:
        this.view = view
        this.line = line
        where = f" (view [{view}]" + (f", line {line})" if line else ")") if view else ""
        super().__init__(f"{message}{where}")


def escape(value: Any) -> str:
    if value is None:
        return ""
    if hasattr(value, "__html__"):
        return value.__html__()
    if isinstance(value, bool):
        return "true" if value else "false"
    return html.escape(str(value), quote=True)


def dot(target: Any, name: str) -> Any:
    """`$post.author.name`: an attribute when the object has one, else a key when it is a dict."""
    if target is None:
        raise FangError(f"Trying to read \"{name}\" on null. Check the variable before this one in the chain.")
    if isinstance(target, dict):
        if name in target:
            return target[name]
        attribute = getattr(target, name, _MISSING)
        if attribute is not _MISSING:
            return attribute
        raise FangError(f"Key \"{name}\" is not in the dict. Available keys: {', '.join(map(str, target))[:200]}")
    try:
        return getattr(target, name)
    except AttributeError:
        try:
            return target[name]
        except (TypeError, KeyError, IndexError):
            raise FangError(f"{type(target).__name__} has no attribute or key named \"{name}\".") from None


def concat(*values: Any) -> str:
    """PHP's `.` operator: `'Edit ' . $post->title`. Like PHP, null is empty, true is "1", false is empty."""
    def asText(value: Any) -> str:
        if value is None or value is False:
            return ""
        if value is True:
            return "1"
        return str(value)

    return "".join(asText(value) for value in values)


def coalesce(*attempts: Callable[[], Any]) -> Any:
    """`$a ?? $b`: the first value that exists and is not None, swallowing missing names."""
    for attempt in attempts[:-1]:
        try:
            value = attempt()
        except (NameError, FangError, KeyError, AttributeError, IndexError):
            continue
        if value is not None:
            return value
    return attempts[-1]()


def isset(*values: Any) -> bool:
    return all(value is not None for value in values)


def empty(value: Any) -> bool:
    return not value


_MISSING = object()


class Loop:
    """The `$loop` variable inside @foreach, with Laravel's properties."""

    def __init__(this, items: Iterable[Any], parent: "Loop | None" = None) -> None:
        if isinstance(items, dict):
            this.keys: list[Any] | None = list(items.keys())
            this.items = list(items.values())
        else:
            this.keys = None
            this.items = list(items)
        this.count = len(this.items)
        this.index = 0
        this.iteration = 1
        this.parent = parent
        this.depth = parent.depth + 1 if parent else 1

    def __iter__(this):
        for index, item in enumerate(this.items):
            this.index = index
            this.iteration = index + 1
            yield item

    def pairs(this):
        """`@foreach($items as $key => $value)`: dict keys, or positions for a list."""
        for index, item in enumerate(this.items):
            this.index = index
            this.iteration = index + 1
            yield (this.keys[index] if this.keys is not None else index), item

    @property
    def remaining(this) -> int:
        return this.count - this.iteration

    @property
    def first(this) -> bool:
        return this.index == 0

    @property
    def last(this) -> bool:
        return this.iteration == this.count

    @property
    def even(this) -> bool:
        return this.iteration % 2 == 0

    @property
    def odd(this) -> bool:
        return this.iteration % 2 == 1


class AttributeBag:
    """`$attributes` inside a component: every attribute that is not a declared prop."""

    def __init__(this, attributes: dict[str, Any] | None = None) -> None:
        this.attributes = dict(attributes or {})

    def get(this, key: str, default: Any = None) -> Any:
        return this.attributes.get(key, default)

    def has(this, key: str) -> bool:
        return key in this.attributes

    def merge(this, defaults: dict[str, Any] | None = None) -> "AttributeBag":
        merged = dict(defaults or {})
        for key, value in this.attributes.items():
            if key == "class" and "class" in merged:
                merged["class"] = f"{merged['class']} {value}".strip()
            elif key == "style" and "style" in merged:
                merged["style"] = f"{merged['style'].rstrip(';')}; {value}".strip()
            else:
                merged[key] = value
        return AttributeBag(merged)

    def class_(this, classes: Any) -> "AttributeBag":
        return this.merge({"class": classList(classes)})

    def only(this, *keys: str) -> "AttributeBag":
        wanted = set(_flatten(keys))
        return AttributeBag({key: value for key, value in this.attributes.items() if key in wanted})

    def exclude(this, *keys: str) -> "AttributeBag":
        unwanted = set(_flatten(keys))
        return AttributeBag({key: value for key, value in this.attributes.items() if key not in unwanted})

    def filter(this, predicate: Callable[[Any, str], bool]) -> "AttributeBag":
        return AttributeBag({key: value for key, value in this.attributes.items() if predicate(value, key)})

    def whereStartsWith(this, prefix: str) -> "AttributeBag":
        return this.filter(lambda value, key: key.startswith(prefix))

    def whereDoesntStartWith(this, prefix: str) -> "AttributeBag":
        return this.filter(lambda value, key: not key.startswith(prefix))

    def toDict(this) -> dict[str, Any]:
        return dict(this.attributes)

    def __getitem__(this, key: str) -> Any:
        return this.attributes[key]

    def __contains__(this, key: str) -> bool:
        return key in this.attributes

    def __html__(this) -> str:
        return str(this)

    def __str__(this) -> str:
        pieces = []
        for key, value in this.attributes.items():
            if value is False or value is None:
                continue
            if value is True:
                pieces.append(key)
            else:
                pieces.append(f'{key}="{html.escape(str(value), quote=True)}"')
        return " ".join(pieces)

    def __repr__(this) -> str:
        return f"AttributeBag({this.attributes!r})"


def classList(classes: Any) -> str:
    """@class: a list of names, or a dict of name -> condition, or a mix."""
    if isinstance(classes, str):
        return classes
    names: list[str] = []
    if isinstance(classes, dict):
        for name, condition in classes.items():
            if condition:
                names.append(str(name))
    else:
        for item in classes:
            if isinstance(item, dict):
                names.extend(name for name, condition in item.items() if condition)
            elif item:
                names.append(str(item))
    return " ".join(names)


def styleList(styles: Any) -> str:
    if isinstance(styles, str):
        return styles
    rules: list[str] = []
    if isinstance(styles, dict):
        for rule, condition in styles.items():
            if condition:
                rules.append(str(rule).rstrip(";") + ";")
    else:
        for item in styles:
            if isinstance(item, dict):
                rules.extend(str(rule).rstrip(";") + ";" for rule, condition in item.items() if condition)
            elif item:
                rules.append(str(item).rstrip(";") + ";")
    return " ".join(rules)


def toJson(value: Any, **options: Any) -> HtmlString:
    if hasattr(value, "toDict"):
        value = value.toDict()
    return HtmlString(json.dumps(value, default=_jsonDefault, **options))


def toJavaScript(value: Any) -> HtmlString:
    """@js($value): the value as a JavaScript expression, as Laravel's Js::from() writes it.

    Text becomes a quoted string, numbers, booleans and None their literals, and anything else
    JSON.parse('...'). The characters that could end a <script> tag or an HTML attribute are
    written as unicode escapes, so the result is safe in both places.
    """
    if hasattr(value, "toDict"):
        value = value.toDict()
    if value is None or isinstance(value, (bool, int, float)):
        return HtmlString(json.dumps(value))
    if isinstance(value, str):
        insideQuotes = _escapeForMarkup(json.dumps(value)[1:-1]).replace('\\"', "\\u0022")
        return HtmlString("'" + insideQuotes + "'")
    encoded = _escapeForMarkup(json.dumps(value, default=_jsonDefault))
    return HtmlString("JSON.parse('" + encoded.replace("\\", "\\\\") + "')")


def _escapeForMarkup(encoded: str) -> str:
    for character, escaped in (("<", "\\u003C"), (">", "\\u003E"), ("&", "\\u0026"), ("'", "\\u0027")):
        encoded = encoded.replace(character, escaped)
    return encoded


def _jsonDefault(value: Any) -> Any:
    if hasattr(value, "toDict"):
        return value.toDict()
    return str(value)


def _flatten(keys: Iterable[Any]) -> list[str]:
    flattened: list[str] = []
    for key in keys:
        if isinstance(key, (list, tuple, set)):
            flattened.extend(_flatten(key))
        else:
            flattened.append(key)
    return flattened
