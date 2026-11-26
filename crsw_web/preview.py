"""A look at the top of a file before downloading it: the first lines of
a text file, the first rows of a table.

Pure functions over the first `PREVIEW_BYTES` of a file. Nothing here
talks to the store or the browser; `crsw_web.app` reads the bytes and
renders what `sample` returns. Whatever comes back is plain text for a
template to escape: nothing from a file is ever sent as its own type.

It is a preview, not a reader. A file whose kind is not listed here, or
whose opening bytes are not text, has no preview and is downloaded as
before."""
import csv
import io
from typing import Dict, List, Optional

from crsw_deposit import filetypes

PREVIEW_BYTES = 64 * 1024   # all that is ever read of a file, whatever its size
PREVIEW_LINES = 200         # of a text file
PREVIEW_ROWS = 50           # of a table, under its header
PREVIEW_COLUMNS = 50

# By extension, as `filetypes.extension` gives it. Web pages are shown
# as their source, never rendered. System scripts are not listed: they
# are refused at deposit (r13).
TEXT_TYPES = frozenset((
    "txt", "md", "rst", "log", "json", "jsonl", "ndjson", "geojson", "xml", "kml", "gml",
    "yaml", "yml", "toml", "ini", "cfg", "py", "r", "rmd", "do", "sql", "js", "tex", "bib",
    "html", "htm"))
# A table's extension and its delimiter; None means look at the first line.
TABLE_TYPES = {"csv": None, "tsv": "\t", "tab": "\t"}
CSV_DELIMITERS = (",", ";", "\t")

NOT_TEXT = "This file does not look like text, so there is no preview. Download it instead."


def kind(member: str) -> Optional[str]:
    """`"text"` or `"table"` for a member path that has a preview, None
    for one that has not."""
    ext = filetypes.extension(member)
    if ext in TABLE_TYPES:
        return "table"
    if ext in TEXT_TYPES:
        return "text"
    return None


def decode(data: bytes, truncated: bool) -> Optional[str]:
    """The sample as text, or None when it is not text.

    UTF-8 first (a byte-order mark is dropped), UTF-16 when the file
    opens with its mark, Windows-1252 as the last resort because every
    byte means something in it. A NUL byte means a binary file. When the
    sample is only the top of the file, the last line is dropped: it is
    probably cut short, perhaps in the middle of a character."""
    if truncated:
        end = max(data.rfind(b"\n"), data.rfind(b"\r"))
        if end >= 0:
            data = data[:end + 1]
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data[:len(data) - len(data) % 2].decode("utf-16", errors="replace")
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def text_sample(text: str, truncated: bool) -> Dict:
    """The first `PREVIEW_LINES` lines, and whether the file has more."""
    lines = text.splitlines()
    return {"kind": "text", "text": "\n".join(lines[:PREVIEW_LINES]),
            "lines": min(len(lines), PREVIEW_LINES),
            "more": truncated or len(lines) > PREVIEW_LINES}


def delimiter_of(text: str) -> str:
    """The commonest of comma, semicolon and tab in the first line; a
    comma when none appears."""
    first = text.split("\n", 1)[0]
    return max(CSV_DELIMITERS, key=first.count)


def table_sample(text: str, truncated: bool, delimiter: Optional[str]) -> Optional[Dict]:
    """The header and the first `PREVIEW_ROWS` rows, every row as wide as
    the widest shown (short rows are padded) and no wider than
    `PREVIEW_COLUMNS`. None when the text cannot be read as a table."""
    rows = []  # type: List[List[str]]
    more = truncated
    try:
        reader = csv.reader(io.StringIO(text, newline=""),
                            delimiter=delimiter or delimiter_of(text))
        for row in reader:
            if not row:
                continue                      # a blank line
            if len(rows) > PREVIEW_ROWS:      # the header and the rows are in hand
                more = True
                break
            rows.append(row)
    except csv.Error:
        return None
    if not rows:
        return None
    width = max(len(r) for r in rows)
    shown = min(width, PREVIEW_COLUMNS)
    rows = [(r + [""] * width)[:shown] for r in rows]
    return {"kind": "table", "header": rows[0], "rows": rows[1:], "more": more,
            "columns": width, "columns_shown": shown}


def sample(member: str, data: bytes, truncated: bool) -> Dict:
    """What the page shows for one file: a `"text"` or `"table"` sample,
    or `{"kind": "none", "why": ...}`. `data` is the first bytes of the
    file and `truncated` says whether the file goes on after them. A
    table that cannot be read as one is shown as text."""
    text = decode(data, truncated)
    if text is None:
        return {"kind": "none", "why": NOT_TEXT}
    if not text.strip():
        return {"kind": "none", "why": "This file is empty."}
    ext = filetypes.extension(member)
    if ext in TABLE_TYPES:
        table = table_sample(text, truncated, TABLE_TYPES[ext])
        if table:
            return table
    return text_sample(text, truncated)
