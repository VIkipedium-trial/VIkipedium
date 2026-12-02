from kb.frontmatter import parse, update


def test_parse_splits_frontmatter_and_body():
    meta, body = parse("---\nid: F-0001\n---\nClaim.\n")
    assert meta == {"id": "F-0001"} and body == "Claim.\n"


def test_parse_crlf_equals_lf():
    assert parse("---\r\nid: F-0001\r\n---\r\nClaim.\r\n") == parse("---\nid: F-0001\n---\nClaim.\n")


def test_update_changes_key_keeps_body():
    out = update("---\nstatus: proposed\n---\nBody\n", {"status": "confirmed"})
    assert parse(out) == ({"status": "confirmed"}, "Body\n")


def test_bom_is_ignored():
    assert parse("\ufeff---\na: 1\n---\nbody")[0] == {"a": 1}


def test_closing_fence_at_end_of_file():
    assert parse("---\na: 1\n---") == ({"a": 1}, "")
