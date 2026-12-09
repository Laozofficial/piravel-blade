import pytest

from piravel_blade import translate


@pytest.mark.parametrize("blade, python", [
    ("$post.author.name", "_dot(_dot(post, 'author'), 'name')"),
    ("$post->author->name", "_dot(_dot(post, 'author'), 'name')"),
    ("$items[0].title", "_dot(items[0], 'title')"),
    ("$user.posts().count()", "_dot(_dot(user, 'posts')(), 'count')()"),
    ("count($items)", "len(items)"),
    ("$x != null", "x != None"),
    ("$a.b['k'].c(1, $d.e)", "_dot(_dot(a, 'b')['k'], 'c')(1, _dot(d, 'e'))"),
    ("$class", "class_"),
    ("['a' => 1, 'b' => $x]", "{'a': 1, 'b': x}"),
    ("['btn', 'active' => $on]", "['btn', {'active': on}]"),
    ("[1, 2]", "[1, 2]"),
    ("auth().user().name", "_dot(_dot(auth(), 'user')(), 'name')"),
    ("auth()->user()->name", "_dot(_dot(auth(), 'user')(), 'name')"),
    ("config('app.name').upper()", "_dot(config('app.name'), 'upper')()"),
    ("($a + $b).real", "_dot((a + b), 'real')"),
])
def test_translation(blade, python):
    assert translate(blade) == python


def test_boolean_operators_and_literals():
    assert translate("$a && !$b || $c").split() == ["a", "and", "not", "b", "or", "c"]
    assert translate("true").strip() == "True" and translate("null") == "None"


def test_null_coalescing_and_ternary():
    assert translate("$name ?? 'Guest'").replace(" ", "") == "_coalesce(lambda:name,lambda:'Guest')"
    assert translate("$a ? 'yes' : 'no'").replace(" ", "") == "('yes'ifaelse'no')"
    assert translate("$a ? $b ? 1 : 2 : 3").replace(" ", "") == "((1ifbelse2)ifaelse3)"
    assert translate("$a ?: 'fallback'").replace(" ", "") == "(aor'fallback')"
    assert translate("$x ? ['a' => 1] : {'b': 2}").replace(" ", "") == "({'a':1}ifxelse{'b':2})"


def test_strings_are_left_alone():
    assert translate("'$not->a var' . $x") == "_concat('$not->a var', x)"
    assert translate('"a && b"') == '"a && b"'
