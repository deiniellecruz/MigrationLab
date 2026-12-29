"""Check that relative Markdown links in the docs point to existing paths.

Uses only the standard library and makes no network requests.
"""

from pathlib import Path
import re
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[2]
DOC_DIRS = ("docs", "examples", "research")
SKIP_DIRS = (
    Path("docs/release/v0.1.0/proposed"),
    Path("research/history"),
)

FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
LINK_DEST_RE = re.compile(
    r"\]\(\s*(<[^>]*>|[^()\s]*(?:\([^()]*\)[^()\s]*)*)"
    r"(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)"
)
SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")


def doc_files(root: Path) -> list[Path]:
    files = sorted(p for p in root.glob("*.md") if p.is_file())
    for dirname in DOC_DIRS:
        base = root / dirname
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.md")):
            if not path.is_file():
                continue
            rel = path.relative_to(root)
            if any(rel == skip or skip in rel.parents for skip in SKIP_DIRS):
                continue
            files.append(path)
    return files


def _strip_ignored(text: str) -> str:
    """Blank HTML comments, fenced code blocks and inline code while preserving line numbers."""
    out: list[str] = []
    i = 0
    n = len(text)
    at_line_start = True
    fence: str | None = None
    in_comment = False

    while i < n:
        if fence is not None:
            nl = text.find("\n", i)
            end = n if nl == -1 else nl + 1
            line = text[i:end]
            m = FENCE_RE.match(line)
            if (
                m
                and m.group(1)[0] == fence[0]
                and len(m.group(1)) >= len(fence)
                and line[m.end():].strip() == ""
            ):
                fence = None
            if nl != -1:
                out.append("\n")
            i = end
            at_line_start = True
            continue

        if in_comment:
            end = text.find("-->", i)
            if end == -1:
                out.append("\n" * text.count("\n", i))
                break
            out.append("\n" * text.count("\n", i, end + 3))
            i = end + 3
            in_comment = False
            at_line_start = False
            continue

        if at_line_start:
            nl = text.find("\n", i)
            line_end = n if nl == -1 else nl
            line = text[i:line_end]
            m = FENCE_RE.match(line)
            if m and (m.group(1)[0] == "~" or "`" not in line[m.end():]):
                fence = m.group(1)
                if nl != -1:
                    out.append("\n")
                    i = nl + 1
                else:
                    i = n
                at_line_start = True
                continue

        if text.startswith("<!--", i):
            in_comment = True
            i += 4
            at_line_start = False
            continue

        if text[i] == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            tick_len = j - i
            para_end = text.find("\n\n", j)
            close = text.find("`" * tick_len, j)
            while close != -1 and (
                (para_end == -1 or close < para_end)
                and close + tick_len < n
                and text[close + tick_len] == "`"
            ):
                next_pos = close
                while next_pos < n and text[next_pos] == "`":
                    next_pos += 1
                close = text.find("`" * tick_len, next_pos)
            if close != -1 and (para_end == -1 or close < para_end):
                span_nl = text.count("\n", i, close + tick_len)
                out.append("\n" * span_nl if span_nl else " ")
                i = close + tick_len
            else:
                out.append(text[i:j])
                i = j
            at_line_start = False
            continue

        ch = text[i]
        out.append(ch)
        at_line_start = ch == "\n"
        i += 1

    return "".join(out)


def _is_escaped(text: str, pos: int) -> bool:
    backslashes = 0
    pos -= 1
    while pos >= 0 and text[pos] == "\\":
        backslashes += 1
        pos -= 1
    return backslashes % 2 == 1


def find_broken_links(root: Path) -> list[str]:
    broken: list[str] = []
    for path in doc_files(root):
        rel = path.relative_to(root).as_posix()
        cleaned = _strip_ignored(path.read_text(encoding="utf-8"))
        for match in LINK_DEST_RE.finditer(cleaned):
            if _is_escaped(cleaned, match.start()):
                continue
            target = match.group(1)
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            if (
                not target
                or target.startswith(("#", "//"))
                or SCHEME_RE.match(target)
            ):
                continue
            path_part = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not path_part:
                continue
            if not (path.parent / path_part).exists():
                line = cleaned.count("\n", 0, match.start()) + 1
                broken.append(f"{rel}:{line}: {target}")
    return broken


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_repository_doc_links():
    assert doc_files(ROOT)
    broken = find_broken_links(ROOT)
    assert not broken, "Broken documentation links:\n" + "\n".join(broken)


def test_accepts_valid_relative_links_and_ignores_non_file_links(tmp_path):
    _write(tmp_path / "docs/target.md", "# Target\n")
    _write(tmp_path / "docs/nested/page.md", "# Page\n")
    _write(tmp_path / "docs/with space.md", "# Space\n")
    _write(tmp_path / "docs/img.png", "png")
    _write(
        tmp_path / "docs/index.md",
        "\n".join(
            [
                "[sibling](target.md)",
                "[heading](nested/page.md#missing-heading)",
                "[dir](nested)",
                "[encoded](with%20space.md)",
                "[angle](<with space.md>)",
                '[titled](target.md "Title")',
                "[![alt](img.png)](target.md)",
                "[https](https://example.com/missing.md)",
                "[http](http://example.com/missing.md)",
                "[mail](mailto:user@example.com)",
                "[proto-rel](//example.com/missing.md)",
                "[anchor](#does-not-exist)",
                r"[escaped\]\(not-a-link.md\)",
                "Inline `[code](missing-inline.md)` and ``code `[x](missing-2.md)` ``",
                "<!-- [comment](missing-comment.md) -->",
                "<!--",
                "[multiline](missing-multiline.md)",
                "-->",
                "```markdown",
                "[fenced](missing-fenced.md)",
                "```",
                "~~~markdown",
                "[tilde](missing-tilde.md)",
                "~~~",
            ]
        ),
    )
    assert find_broken_links(tmp_path) == []


def test_rejects_broken_relative_link_with_file_line_and_target(tmp_path):
    _write(
        tmp_path / "docs/bad.md",
        "\n".join(
            [
                "line 1",
                "<!--",
                "line 3 comment",
                "-->",
                "```",
                "line 6 code",
                "```",
                "See [missing](no-such-file.md#section).",
                "[![alt](missing.png)](missing.md)",
            ]
        ),
    )
    assert find_broken_links(tmp_path) == [
        "docs/bad.md:8: no-such-file.md#section",
        "docs/bad.md:9: missing.png",
        "docs/bad.md:9: missing.md",
    ]


def test_skips_excluded_and_unscoped_directories(tmp_path):
    _write(tmp_path / "docs/release/v0.1.0/proposed/draft.md", "[x](gone.md)\n")
    _write(tmp_path / "research/history/old.md", "[x](gone.md)\n")
    _write(tmp_path / "migproto/notes.md", "[x](gone.md)\n")
    assert find_broken_links(tmp_path) == []


def test_code_and_comment_markers_do_not_hide_following_broken_links(tmp_path):
    _write(
        tmp_path / "README.md",
        "\n".join(
            [
                "<!-- ``` --> [after-comment](missing-1.md)",
                "```",
                "<!-- unclosed inside code",
                "```",
                "[after-fence](missing-2.md)",
                "```inline``` [after-inline](missing-3.md)",
            ]
        ),
    )
    assert find_broken_links(tmp_path) == [
        "README.md:1: missing-1.md",
        "README.md:5: missing-2.md",
        "README.md:6: missing-3.md",
    ]
