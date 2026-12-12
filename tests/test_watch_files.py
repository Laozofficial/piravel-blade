"""With watchFiles off, a template is read once and later edits are not picked up until the cache is flushed."""
from fang.engine import Fang


def test_templates_are_reread_when_watching(tmp_path):
    (tmp_path / "hello.fang.html").write_text("Hello {{ $name }}", encoding="utf-8")
    fang = Fang([tmp_path])
    assert fang.render("hello", {"name": "Ada"}) == "Hello Ada"
    (tmp_path / "hello.fang.html").write_text("Goodbye, dear {{ $name }}", encoding="utf-8")
    assert fang.render("hello", {"name": "Ada"}) == "Goodbye, dear Ada"


def test_templates_are_read_once_when_not_watching(tmp_path):
    (tmp_path / "hello.fang.html").write_text("Hello {{ $name }}", encoding="utf-8")
    fang = Fang([tmp_path])
    fang.watchFiles = False
    assert fang.render("hello", {"name": "Ada"}) == "Hello Ada"
    (tmp_path / "hello.fang.html").write_text("Goodbye, dear {{ $name }}", encoding="utf-8")
    assert fang.render("hello", {"name": "Ada"}) == "Hello Ada"
    (tmp_path / "hello.fang.html").unlink()
    assert fang.render("hello", {"name": "Grace"}) == "Hello Grace"


def test_flushing_the_cache_rereads_templates(tmp_path):
    (tmp_path / "hello.fang.html").write_text("Hello {{ $name }}", encoding="utf-8")
    fang = Fang([tmp_path])
    fang.watchFiles = False
    fang.render("hello", {"name": "Ada"})
    (tmp_path / "hello.fang.html").write_text("Goodbye, dear {{ $name }}", encoding="utf-8")
    fang.flushCache()
    assert fang.render("hello", {"name": "Ada"}) == "Goodbye, dear Ada"
