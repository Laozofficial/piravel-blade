import re

import pytest

from fang import Fang, FangError


def squeeze(html):
    return re.sub(r"\s+", " ", html).strip()


def test_layout_sections_includes_each_and_stacks(fang):
    html = fang.render("pages.home", {
        "pageTitle": "Home <3", "user": {"name": "Ada", "admin": True}, "items": ["a", "b"],
    })
    assert "<title>Home &lt;3</title>" in html
    assert squeeze(html).count("Site nav | Home") == 1
    assert "<p>Welcome, Ada.</p>" in html
    assert "<small>Ada is happy</small>" in html
    assert "<b>admin tools</b>" in html
    assert "<li>0:a</li><li>1:b</li>" in html
    assert "default footer" in html
    assert html.index("<script>zero</script>") < html.index("<script>one</script>") < html.index("<script>two</script>")
    assert "@parent" not in html and "VENOM_PARENT" not in html


def test_each_renders_the_empty_view(fang):
    html = fang.render("pages.home", {"pageTitle": "t", "user": {"name": "Ada", "admin": False}, "items": []})
    assert "<li>no items</li>" in html and "admin tools" not in html


def test_components_props_slots_attributes_and_aware(fang):
    html = fang.render("pages.components", {"error": "Bad <input>", "domain": "example.com"})
    text = squeeze(html)
    assert '<div class="alert alert-error mb-4" id="first">' in text
    assert "Bad &lt;input&gt;" in text
    assert '<div class="alert alert-info">' in text and "<strong>Heads up</strong>" in text
    assert "Body text with Bad &lt;input&gt;" in text
    assert '<section class="card"><header>Top</header>Inside</section>' in text
    assert '<label>E-mail<input name="email" required placeholder="you@example.com"></label>' in text
    assert '<li class="text-red">One</li> <li class="text-red">Two</li>' in text


def test_once_and_missing_component(fang):
    assert fang.render("pages.once") == "<style>once</style>123"
    with pytest.raises(FileNotFoundError) as missing:
        fang.renderString("<x-nope />")
    assert "make:component nope" in str(missing.value)


def test_render_errors_name_the_view_and_line(fang):
    with pytest.raises(FangError) as caught:
        fang.render("pages.broken", {"user": {"name": "Ada"}})
    assert caught.value.view == "pages.broken" and caught.value.line == 3


def test_shared_data_views_and_cache(fang, tmp_path):
    fang.share("user", {"name": "Shared", "admin": False})
    view = fang.make("partials.greeting").with_("mood", "calm")
    assert str(view) == "<small>Shared is calm</small>"
    assert fang.exists("partials.greeting") and not fang.exists("partials.nothing")
    from fang import Fang
    from tests.conftest import VIEWS

    caching = Fang([VIEWS], cachePath=tmp_path)
    caching.render("partials.greeting", {"user": {"name": "x"}, "mood": "x"})
    assert list(tmp_path.glob("*.py")), "compiled Python is written to the cache folder"
    caching.flushCache()
    assert not list(tmp_path.glob("*.py"))


def test_dynamic_component_picks_its_component_while_rendering(tmp_path):
    components = tmp_path / "components"
    (components / "forms").mkdir(parents=True)
    (components / "alert.fang.html").write_text("<div class=\"{{ $type }}\">{{ $slot }}</div>", encoding="utf-8")
    (components / "forms" / "input.fang.html").write_text("<input name=\"{{ $name }}\">", encoding="utf-8")
    fang = Fang([tmp_path])
    assert fang.renderString(
        '<x-dynamic-component :component="$which" type="error">Oops</x-dynamic-component>', {"which": "alert"}
    ) == '<div class="error">Oops</div>'
    assert fang.renderString('<x-dynamic-component :component="$which" name="email" />', {"which": "forms.input"}) == \
        '<input name="email">'
    assert fang.renderString('<x-dynamic-component component="alert" type="info">Hi</x-dynamic-component>') == \
        '<div class="info">Hi</div>'
    with pytest.raises(SyntaxError, match="needs the component to render"):
        fang.renderString('<x-dynamic-component type="info" />')


def test_component_attributes_may_hold_arrows_and_comparisons(tmp_path):
    components = tmp_path / "components"
    components.mkdir()
    (components / "field.fang.html").write_text("<input {{ $attributes }}>", encoding="utf-8")
    (components / "box.fang.html").write_text("<div {{ $attributes }}>{{ $slot }}</div>", encoding="utf-8")
    fang = Fang([tmp_path])
    user = {"name": "Ada", "age": 36}
    rendered = fang.renderString('<x-field name="name" :value="$user->name" required />', {"user": user})
    assert rendered == '<input name="name" value="Ada" required>'
    rendered = fang.renderString("<x-box :adult='$user->age > 18'>{{ $user->name }}</x-box>", {"user": user})
    assert rendered == '<div adult>Ada</div>'
