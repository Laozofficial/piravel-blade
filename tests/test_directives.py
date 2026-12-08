import datetime

import pytest

from piravel_blade import Blade, BladeError


def render(source, **data):
    return Blade().renderString(source, data)


def test_echo_escapes_and_raw_does_not():
    assert render("{{ $x }}|{!! $x !!}|@{{ literal }}", x="<b>") == "&lt;b&gt;|<b>|{{ literal }}"
    assert render("{{ $missing ?? 'none' }}") == "none"
    assert render("{{ $flag }}", flag=True) == "true"
    assert render("{{ $nothing }}", nothing=None) == ""


def test_comments_and_verbatim():
    assert render("a{{-- gone --}}b @verbatim{{ raw }}@if(x)@endverbatim") == "ab {{ raw }}@if(x)"


def test_conditionals():
    source = "@if($n > 1)many@elseif($n == 1)one@else none@endif"
    assert [render(source, n=value) for value in (2, 1, 0)] == ["many", "one", " none"]
    assert render("@unless($ok)no@endunless", ok=False) == "no"
    assert render("@isset($a)set@endisset@isset($b)never@endisset", a=1) == "set"
    assert render("@empty($items)empty@endempty", items=[]) == "empty"
    assert render("@switch($s)@case(1)one@break@case(2)two@break@default other@endswitch", s=2) == "two"


def test_loops_and_the_loop_variable():
    source = "@foreach($items as $item){{ $loop.iteration }}:{{ $item }}{{ $loop.last ? '' : ',' }}@endforeach"
    assert render(source, items=["a", "b"]) == "1:a,2:b"
    assert render("@foreach($d as $k => $v){{ $k }}={{ $v }};@endforeach", d={"x": 1, "y": 2}) == "x=1;y=2;"
    assert render("@forelse($i as $x){{ $x }}@empty nothing@endforelse", i=[]) == " nothing"
    assert render("@for($i = 0; $i < 3; $i++){{ $i }}@endfor") == "012"
    assert render("@for($i in range(2)){{ $i }}@endfor") == "01"
    assert render("@foreach($o as $a)@foreach($i as $b){{ $loop.parent.iteration }}{{ $loop.depth }}@endforeach@endforeach",
                  o=[1, 2], i=[1]) == "1222"
    assert render("@foreach($i as $x)@continue($x == 2)@break($x == 4){{ $x }}@endforeach", i=[1, 2, 3, 4, 5]) == "13"


def test_python_blocks():
    assert render("@php\n    total = sum(items)\n@endphp{{ $total }}", items=[1, 2]) == "3"
    assert render("@python($x = 5){{ $x }}") == "5"


def test_attribute_helpers():
    assert render("@class(['btn', 'on' => $on, 'off' => false])", on=True) == 'class="btn on"'
    assert render("@style(['color: red', 'font-weight: bold' => $bold])", bold=False) == 'style="color: red;"'
    assert render("<input @checked($c) @selected($s) @disabled($d) @required(true)>", c=True, s=False, d=True) \
        == "<input checked  disabled required>"
    assert render("@json($d)", d={"a": [1, "<"]}) == '{"a": [1, "<"]}'
    assert render("@method('PUT')") == '<input type="hidden" name="_method" value="PUT">'


def test_csrf_auth_env_and_error_hooks():
    blade = Blade()
    blade.csrfToken = lambda: "tok<en"
    blade.authCheck = lambda *guard: True
    blade.environment = lambda: "local"
    blade.errors = lambda: {"email": ["Email is required."]}
    assert blade.renderString("@csrf") == '<input type="hidden" name="_token" value="tok&lt;en">'
    assert blade.renderString("@auth in @endauth@guest out @endguest@env('local', 'testing')dev@endenv@production prod@endproduction") == " in dev"
    assert blade.renderString("@error('email'){{ $message }}@enderror@error('name')never@enderror") == "Email is required."


def test_custom_directives_and_custom_conditionals():
    blade = Blade()
    blade.directive("datetime", lambda expression: f"__e({expression}.strftime('%Y'))")
    blade.if_("admin", lambda role=None: role == "admin")
    assert blade.renderString("@datetime($d)", {"d": datetime.datetime(2026, 1, 1)}) == "2026"
    assert blade.renderString("@admin('admin')yes@elseadmin no@endadmin") == "yes"
    assert blade.renderString("@admin('user')yes@elseadmin no@endadmin") == " no"


def test_unknown_at_words_are_plain_text():
    assert render("mail me at ada@example.com @media screen {}") == "mail me at ada@example.com @media screen {}"


def test_errors_point_at_the_template_line():
    with pytest.raises(BladeError) as caught:
        render("line one\n{{ $user.name }}\n{{ $nobody }}", user={"name": "x"})
    assert caught.value.line == 3 and "Undefined variable $nobody" in str(caught.value)
    with pytest.raises(BladeError) as caught:
        render("{{ $user.nope }}", user={"name": "x"})
    assert "nope" in str(caught.value) and caught.value.line == 1
    with pytest.raises(SyntaxError) as unclosed:
        render("@if($x) never closed")
    assert "@endif" in str(unclosed.value)
    with pytest.raises(SyntaxError) as mismatched:
        render("@foreach($x as $y)@endif")
    assert "@endforeach" in str(mismatched.value)
