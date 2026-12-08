# Contributing to piravel-blade

Read the Piravel constitution first:
https://github.com/Laozofficial/piravel/blob/main/docs/design.md

Rules that matter most here:

- Directive names are Blade's. If Blade has it, spell it the same way; `@python` is the one
  addition, with `@php` kept as an alias so pasted templates work.
- Templates keep the `$`. `$post.author.name` is preferred; `->` must keep working.
- The compiler emits plain Python a person can read in `storage/framework/views`. If the
  generated code is hard to follow, the compiler is wrong.
- Every error names the view and the template line, and says what to do next.
- Readable variable names everywhere. No single-letter loop variables.
- Tests render real views from `tests/views`; an inline string test is fine for one directive.
