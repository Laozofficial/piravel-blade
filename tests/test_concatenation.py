"""PHP's string `.`: `'Edit ' . $post->title` joins strings; a glued dot still reads an attribute."""

from piravel_blade import Blade, translate


def render(tmp_path, template, data):
    (tmp_path / "page.blade.html").write_text(template, encoding="utf-8")
    return Blade([tmp_path]).render("page", data)


def test_spaced_dots_and_dots_before_variables_or_strings_concatenate():
    assert translate("'Edit ' . $post->title") == "_concat('Edit ', _dot(post, 'title'))"
    assert translate("$first.' '.$last") == "_concat(first, ' ', last)"
    assert translate("$a.$b") == "_concat(a, b)"


def test_glued_dots_numbers_and_strings_are_left_alone():
    assert translate("$post.title") == "_dot(post, 'title')"
    assert translate("1.5") == "1.5"
    assert translate("'a . b'") == "'a . b'"
    assert translate("route('posts.show', ['post' => $post->id])").startswith("route('posts.show'")


def test_concatenation_renders_like_php(tmp_path):
    html = render(tmp_path, "{{ 'Edit ' . $post->title }}|{{ 'Page ' . $page . ' of ' . $pages }}|{{ 'x' . $missing ?? 'fallback' }}",
                  {"post": {"title": "Hello <b>"}, "page": 2, "pages": 5})
    assert html == "Edit Hello &lt;b&gt;|Page 2 of 5|fallback"


def test_null_and_booleans_concatenate_like_php(tmp_path):
    assert render(tmp_path, "{{ 'a' . $nothing . $yes . $no }}", {"nothing": None, "yes": True, "no": False}) == "a1"


def test_section_titles_can_concatenate(tmp_path):
    (tmp_path / "layout.blade.html").write_text("<title>@yield('title')</title>", encoding="utf-8")
    html = render(tmp_path, "@extends('layout')\n@section('title', 'Edit ' . $post->title)", {"post": {"title": "Hi"}})
    assert "<title>Edit Hi</title>" in html
