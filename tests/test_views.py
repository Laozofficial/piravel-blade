import re

import pytest

from piravel_blade import BladeError


def squeeze(html):
    return re.sub(r"\s+", " ", html).strip()


def test_layout_sections_includes_each_and_stacks(blade):
    html = blade.render("pages.home", {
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
    assert "@parent" not in html and "PIRAVEL_PARENT" not in html


def test_each_renders_the_empty_view(blade):
    html = blade.render("pages.home", {"pageTitle": "t", "user": {"name": "Ada", "admin": False}, "items": []})
    assert "<li>no items</li>" in html and "admin tools" not in html


def test_components_props_slots_attributes_and_aware(blade):
    html = blade.render("pages.components", {"error": "Bad <input>", "domain": "example.com"})
    text = squeeze(html)
    assert '<div class="alert alert-error mb-4" id="first">' in text
    assert "Bad &lt;input&gt;" in text
    assert '<div class="alert alert-info">' in text and "<strong>Heads up</strong>" in text
    assert "Body text with Bad &lt;input&gt;" in text
    assert '<section class="card"><header>Top</header>Inside</section>' in text
    assert '<label>E-mail<input name="email" required placeholder="you@example.com"></label>' in text
    assert '<li class="text-red">One</li> <li class="text-red">Two</li>' in text


def test_once_and_missing_component(blade):
    assert blade.render("pages.once") == "<style>once</style>123"
    with pytest.raises(FileNotFoundError) as missing:
        blade.renderString("<x-nope />")
    assert "make:component nope" in str(missing.value)


def test_render_errors_name_the_view_and_line(blade):
    with pytest.raises(BladeError) as caught:
        blade.render("pages.broken", {"user": {"name": "Ada"}})
    assert caught.value.view == "pages.broken" and caught.value.line == 3


def test_shared_data_views_and_cache(blade, tmp_path):
    blade.share("user", {"name": "Shared", "admin": False})
    view = blade.make("partials.greeting").with_("mood", "calm")
    assert str(view) == "<small>Shared is calm</small>"
    assert blade.exists("partials.greeting") and not blade.exists("partials.nothing")
    from piravel_blade import Blade
    from tests.conftest import VIEWS

    caching = Blade([VIEWS], cachePath=tmp_path)
    caching.render("partials.greeting", {"user": {"name": "x"}, "mood": "x"})
    assert list(tmp_path.glob("*.py")), "compiled Python is written to the cache folder"
    caching.flushCache()
    assert not list(tmp_path.glob("*.py"))
