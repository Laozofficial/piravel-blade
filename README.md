# piravel-blade

Laravel's Blade, compiled to Python. The template engine of
[Piravel](https://github.com/Laozofficial/piravel), usable on its own.

```html
@extends('layouts.app')

@section('title', $post.title)

@section('content')
    <x-alert type="success" :message="$flash" class="mb-4" />

    <h1>{{ $post.title }}</h1>
    <p>By {{ $post.author.name }}, {{ $post.created_at.strftime('%d %b %Y') }}</p>

    @forelse($post.comments as $comment)
        <x-card>
            <x-slot:header>{{ $comment.author.name }}</x-slot>
            {{ $comment.body }}
        </x-card>
    @empty
        <p>No comments yet.</p>
    @endforelse
@endsection

@push('scripts')<script src="/js/post.js"></script>@endpush
```

Blade templates and tutorials paste in unchanged: `{{ }}` escapes, `{!! !!}` does not,
`$post->author->name` works and so does the shorter `$post.author.name`. Expressions are
Python with Laravel's spelling: `&&`, `||`, `!`, `??`, `a ? b : c`, `true`, `null`,
`count($x)` and `['key' => value]` arrays all translate.

```python
from piravel_blade import Blade

blade = Blade(['resources/views'], cachePath='storage/framework/views')
html = blade.render('posts.show', {'post': post, 'flash': 'Saved.'})

blade.share('appName', 'My App')
blade.directive('money', lambda expression: f"__e(f'NGN {{{expression}:,.2f}}')")
blade.if_('admin', lambda: currentUser().isAdmin)
```

## Directives

- Output: `{{ }}`, `{!! !!}`, `@{{ }}`, `{{-- comments --}}`, `@verbatim`, `@json`
- Control flow: `@if` `@elseif` `@else` `@endif`, `@unless`, `@isset`, `@empty`, `@switch`
  `@case` `@default`, `@auth` `@guest`, `@env` `@production`, `@error`
- Loops: `@foreach` with `$loop`, `@forelse` `@empty`, `@for` (both `$i = 0; $i < n; $i++`
  and `$i in range(n)`), `@while`, `@break` `@continue` with conditions
- Layouts: `@extends`, `@section` `@endsection` `@show` `@parent`, `@yield`, `@hasSection`,
  `@include` `@includeIf` `@includeWhen` `@includeUnless` `@includeFirst`, `@each`
- Stacks: `@push` `@prepend` `@stack` `@once` `@pushOnce`
- Components: `<x-name>` tags with `:bound` attributes, `<x-slot:name>`, `@props`, `@aware`,
  `$slot`, `$attributes.merge()`; `components/card.blade.html` or `components/card/index.blade.html`
- Forms: `@csrf`, `@method`, `@class`, `@style`, `@checked` `@selected` `@disabled`
  `@readonly` `@required`
- Code: `@python ... @endpython` (and `@php` as an alias), custom `Blade.directive()` and
  `Blade.if_()`

## Errors teach

A failing template raises `BladeError` with the view name and the template line, and an
undefined variable says what to pass from the controller:

```
Undefined variable $nobody. Pass it from the controller: view('pages.broken', {'nobody': ...}),
or guard it with @isset or ??. (view [pages.broken], line 3)
```

## Development

```
git clone https://github.com/Laozofficial/piravel-blade
cd piravel-blade
pip install -e ".[dev]"
pytest
```

MIT licensed, like Laravel.
