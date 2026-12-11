import datetime

import pytest

from fang import Fang, FangError


def render(source, **data):
    return Fang().renderString(source, data)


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
    fang = Fang()
    fang.csrfToken = lambda: "tok<en"
    fang.authCheck = lambda *guard: True
    fang.environment = lambda: "local"
    fang.errors = lambda: {"email": ["Email is required."]}
    assert fang.renderString("@csrf") == '<input type="hidden" name="_token" value="tok&lt;en">'
    assert fang.renderString("@auth in @endauth@guest out @endguest@env('local', 'testing')dev@endenv@production prod@endproduction") == " in dev"
    assert fang.renderString("@error('email'){{ $message }}@enderror@error('name')never@enderror") == "Email is required."


def test_can_cannot_and_canany_ask_the_gate():
    asked = []

    def gateCheck(method, abilities, arguments):
        asked.append((method, abilities, arguments))
        allowed = {"update", "view"}
        names = abilities if isinstance(abilities, list) else [abilities]
        if method == "check":
            return all(name in allowed for name in names)
        if method == "any":
            return any(name in allowed for name in names)
        return not all(name in allowed for name in names)

    fang = Fang()
    fang.gateCheck = gateCheck
    post = {"id": 7}
    assert fang.renderString("@can('update', $post)edit@endcan", {"post": post}) == "edit"
    assert asked[-1] == ("check", "update", [post])
    assert fang.renderString("@can('delete', $post)delete@elsecan('view', $post)view@else none@endcan", {"post": post}) == "view"
    assert fang.renderString("@can('delete')yes@else no@endcan") == " no"
    assert fang.renderString("@cannot('delete', $post)read only@endcannot", {"post": post}) == "read only"
    assert fang.renderString("@cannot('update')x@elsecannot('delete')y@endcannot") == "y"
    assert fang.renderString("@canany(['delete', 'update'], $post)some@endcanany", {"post": post}) == "some"
    assert fang.renderString("@canany(['delete', 'publish'])some@elsecanany(['view'])view@endcanany") == "view"
    assert fang.renderString("@can('update')ok@endif") == "ok"


def test_without_a_framework_can_allows_nothing():
    fang = Fang()
    assert fang.renderString("@can('update')yes@else no@endcan") == " no"
    assert fang.renderString("@cannot('update')denied@endcannot") == "denied"


def test_custom_directives_and_custom_conditionals():
    fang = Fang()
    fang.directive("datetime", lambda expression: f"__e({expression}.strftime('%Y'))")
    fang.if_("admin", lambda role=None: role == "admin")
    assert fang.renderString("@datetime($d)", {"d": datetime.datetime(2026, 1, 1)}) == "2026"
    assert fang.renderString("@admin('admin')yes@elseadmin no@endadmin") == "yes"
    assert fang.renderString("@admin('user')yes@elseadmin no@endadmin") == " no"


def test_unknown_at_words_are_plain_text():
    assert render("mail me at ada@example.com @media screen {}") == "mail me at ada@example.com @media screen {}"


def test_errors_point_at_the_template_line():
    with pytest.raises(FangError) as caught:
        render("line one\n{{ $user.name }}\n{{ $nobody }}", user={"name": "x"})
    assert caught.value.line == 3 and "Undefined variable $nobody" in str(caught.value)
    with pytest.raises(FangError) as caught:
        render("{{ $user.nope }}", user={"name": "x"})
    assert "nope" in str(caught.value) and caught.value.line == 1
    with pytest.raises(SyntaxError) as unclosed:
        render("@if($x) never closed")
    assert "@endif" in str(unclosed.value)
    with pytest.raises(SyntaxError) as mismatched:
        render("@foreach($x as $y)@endif")
    assert "@endforeach" in str(mismatched.value)


def test_session_shows_the_block_only_when_the_session_holds_the_key():
    fang = Fang()
    fang.sessionValue = {"status": "Saved <b>"}.get
    source = "@session('status')<p>{{ $value }}</p>@endsession@session('missing')never@endsession"
    assert fang.renderString(source) == "<p>Saved &lt;b&gt;</p>"
    assert Fang().renderString(source) == ""


def test_lang_and_choice_ask_the_translator():
    fang = Fang()
    fang.translate = lambda key, replace, locale: f"{key}|{replace}|{locale}"
    fang.translateChoice = lambda key, number, replace, locale: f"{key}|{number}|{replace}"
    assert fang.renderString("@lang('messages.welcome', ['name' => $name], 'fr')", {"name": "Ada"}) == \
        "messages.welcome|{'name': 'Ada'}|fr"
    assert fang.renderString("@choice('messages.apples', $count)", {"count": 3}) == "messages.apples|3|{}"
    assert render("@lang('messages.welcome')") == "messages.welcome"


def test_js_writes_a_safe_javascript_expression():
    assert render("@js($n)|@js($flag)|@js($nothing)", n=3, flag=True, nothing=None) == "3|true|null"
    assert render("@js($text)", text="it's </script> \"here\"") == \
        r"'it\u0027s \u003C/script\u003E \u0022here\u0022'"
    written = render("@js($user)", user={"name": "Ada's <b>", "tags": [1, 2]})
    assert written == r"""JSON.parse('{"name": "Ada\\u0027s \\u003Cb\\u003E", "tags": [1, 2]}')"""
    assert "<" not in written and "'" not in written[len("JSON.parse('"):-2]


def test_vite_asks_the_hook_and_explains_itself_without_one():
    fang = Fang()
    fang.vite = lambda entrypoints, buildDirectory: f"<script src=\"{entrypoints}\" data-build=\"{buildDirectory}\"></script>"
    fang.viteReactRefresh = lambda: "<script>refresh</script>"
    assert fang.renderString("@vite('resources/js/app.js')") == \
        '<script src="resources/js/app.js" data-build="None"></script>'
    assert fang.renderString("@vite(['a.css', 'b.js'], 'bundle')@viteReactRefresh") == \
        '<script src="[\'a.css\', \'b.js\']" data-build="bundle"></script><script>refresh</script>'
    with pytest.raises(FangError, match="@vite needs something to answer it"):
        render("@vite('resources/js/app.js')")


def test_an_address_is_not_mistaken_for_a_directive():
    assert render("Write to hello@js.org or team@session.dev, @if(true)yes@endif") ==         "Write to hello@js.org or team@session.dev, yes"
