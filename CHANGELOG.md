# Changelog

Every release of venom-fang is listed here, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow
[Semantic Versioning](https://semver.org/). Releases live on the branch of their line
(`0.x` now, `1.x` after 1.0) and each one is tagged, so any version can be installed,
read and patched:

    pip install "venom-fang==0.0.3"
    git checkout v0.0.1

## [Unreleased]

## [0.0.4] - 2026-12-10

### Added

- `@can`, `@cannot` and `@canany`, with `@elsecan`, `@elsecannot`, `@elsecanany`, `@else` and their `@end...` (or `@endif`), as in Blade. They ask the `gateCheck(method, abilities, arguments)` hook, which the framework connects to its Gate. Without one, nothing is allowed.

## [0.0.3] - 2026-12-09

### Removed

- Templates named `.fang.php` are no longer found. Name them `.fang.html`.

### Fixed

- `fang.__version__` reports the installed version.

## [0.0.2] - 2026-12-09

### Changed

- Piravel is now Venom. This package was published as `piravel-blade` 0.0.1 and is now `venom-fang` (`pip install venom-fang`). Nothing else changed.

## [0.0.1] - 2026-12-09

The first release. The Fang template engine.

[Unreleased]: https://github.com/Laozofficial/venom-fang/compare/v0.0.4...0.x
[0.0.4]: https://github.com/Laozofficial/venom-fang/compare/v0.0.3...v0.0.4
[0.0.3]: https://github.com/Laozofficial/venom-fang/compare/v0.0.2...v0.0.3
[0.0.2]: https://github.com/Laozofficial/venom-fang/compare/v0.0.1...v0.0.2
[0.0.1]: https://github.com/Laozofficial/venom-fang/releases/tag/v0.0.1
