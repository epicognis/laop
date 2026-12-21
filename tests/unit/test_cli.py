from laop.cli import iter_sse, read_env_file


def test_iter_sse_parses_events():
    lines = [
        "event: start",
        'data: {"model":"m"}',
        "",
        "event: token",
        'data: {"text":"Hi"}',
        "",
        "event: done",
        'data: {"finish_reason":"stop"}',
    ]
    assert list(iter_sse(iter(lines))) == [
        ("start", {"model": "m"}),
        ("token", {"text": "Hi"}),
        ("done", {"finish_reason": "stop"}),
    ]


def test_iter_sse_ignores_empty_blocks():
    assert list(iter_sse(iter(["", "", "event: x", ""]))) == []


def test_read_env_file(tmp_path):
    f = tmp_path / "env"
    f.write_text("# comment\n\nLAOP_API_TOKEN='abc=def'\nOTHER = x\nnoequals\n")
    assert read_env_file(f) == {"LAOP_API_TOKEN": "abc=def", "OTHER": "x"}
    assert read_env_file(tmp_path / "missing") == {}
