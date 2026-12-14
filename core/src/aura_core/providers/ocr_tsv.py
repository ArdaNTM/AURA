"""Decode the fixed, local Tesseract line layout into bounded preview pixels."""
from dataclasses import dataclass
import re

_MAX_LINES = 256
_MAX_ROWS = 8192
_MAX_ROW_TEXT = 32000
_HEADER = "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext"
_INTEGER = re.compile(r"[0-9]{1,6}")


@dataclass(frozen=True, slots=True)
class OCRLine:
    text: str
    x: int
    y: int
    width: int
    height: int


def _safe_text(text: object) -> bool:
    # Render as plain text; reject nonprinting controls and line/column escapes.
    return (isinstance(text, str) and 1 <= len(text) <= _MAX_ROW_TEXT
            and text.isprintable() and text == text.strip())


def validate_lines(value: object, size: tuple[int, int]) -> tuple[OCRLine, ...]:
    if not isinstance(value, list) or len(value) > _MAX_LINES:
        raise ValueError("Invalid OCR line layout")
    result = []
    total = max(0, len(value) - 1)
    for row in value:
        if not isinstance(row, dict) or set(row) != {"text", "x", "y", "width", "height"}:
            raise ValueError("Invalid OCR line fields")
        text, x, y, width, height = (row[k] for k in ("text", "x", "y", "width", "height"))
        if (not _safe_text(text) or any(type(n) is not int for n in (x, y, width, height))
                or min(x, y) < 0 or min(width, height) < 1
                or x + width > size[0] or y + height > size[1]):
            raise ValueError("OCR line does not fit the selected preview")
        total += len(text)
        if total > _MAX_ROW_TEXT:
            raise ValueError("OCR line text exceeds output budget")
        result.append(OCRLine(text, x, y, width, height))
    return tuple(result)


def extract_tsv(text: str, size: tuple[int, int]) -> list[dict[str, object]]:
    rows = text.split("\n")
    if len(rows) > _MAX_ROWS or not rows or rows[0].removesuffix("\r") != _HEADER:
        raise ValueError("Unexpected local OCR TSV structure")
    lines: dict[tuple[int, ...], tuple[tuple[int, ...], list[str]]] = {}
    seen_words: set[tuple[int, ...]] = set()
    for row in rows[1:]:
        if not row:
            continue
        fields = row.removesuffix("\r").split("\t", 11)
        if len(fields) != 12 or not all(_INTEGER.fullmatch(v) for v in fields[:10]):
            raise ValueError("Invalid local OCR TSV row")
        level, page, block, para, line, word, x, y, width, height = map(int, fields[:10])
        if page != 1 or level not in (1, 2, 3, 4, 5):
            raise ValueError("Unexpected local OCR TSV page")
        if level < 4:
            continue
        key = (block, para, line)
        if min(key) < 1 or min(width, height) < 1 or x + width > size[0] or y + height > size[1]:
            raise ValueError("OCR line outside the selected preview")
        if level == 4:
            if key in lines or len(lines) >= _MAX_LINES or word != 0:
                raise ValueError("Invalid local OCR TSV line index")
            lines[key] = ((x, y, width, height), [])
            continue
        if key not in lines or word < 1 or (*key, word) in seen_words:
            raise ValueError("Invalid local OCR TSV word index")
        seen_words.add((*key, word))
        value = fields[11].strip()
        if not value:
            continue
        bx, by, bw, bh = lines[key][0]
        if (not _safe_text(value) or x < bx or y < by or x + width > bx + bw or y + height > by + bh):
            raise ValueError("OCR word outside its recognized line")
        lines[key][1].append(value)
    result = [
        {"text": " ".join(words), "x": box[0], "y": box[1], "width": box[2], "height": box[3]}
        for box, words in lines.values() if words
    ]
    validate_lines(result, size)
    return result
