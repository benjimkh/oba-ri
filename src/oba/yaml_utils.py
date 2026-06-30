from __future__ import annotations

from typing import Any


def load_yaml(text: str) -> Any:
    lines = [line.rstrip("\n") for line in text.splitlines()]
    return _parse_block(lines, 0, 0)[0]


def dump_yaml(value: Any) -> str:
    return _dump(value, 0).rstrip() + "\n"


def _parse_block(lines: list[str], index: int, indent: int) -> tuple[Any, int]:
    while index < len(lines) and _skip(lines[index]):
        index += 1
    if index >= len(lines):
        return {}, index
    stripped = lines[index].lstrip(" ")
    if stripped.startswith("- "):
        return _parse_list(lines, index, indent)
    return _parse_dict(lines, index, indent)


def _parse_dict(lines: list[str], index: int, indent: int) -> tuple[dict[str, Any], int]:
    result: dict[str, Any] = {}
    while index < len(lines):
        line = lines[index]
        if _skip(line):
            index += 1
            continue
        current_indent = _indent(line)
        if current_indent < indent:
            break
        if current_indent > indent:
            raise ValueError(f"Unexpected indentation: {line}")
        stripped = line.strip()
        if stripped.startswith("- "):
            break
        if ":" not in stripped:
            raise ValueError(f"Invalid mapping line: {line}")
        key, raw_value = stripped.split(":", 1)
        key = key.strip()
        raw_value = raw_value.strip()
        if raw_value == "":
            child, index = _parse_block(lines, index + 1, indent + 2)
            result[key] = child
            continue
        if raw_value == ">":
            block, index = _parse_folded(lines, index + 1, indent + 2)
            result[key] = block
            continue
        result[key] = _parse_scalar(raw_value)
        index += 1
    return result, index


def _parse_list(lines: list[str], index: int, indent: int) -> tuple[list[Any], int]:
    result: list[Any] = []
    while index < len(lines):
        line = lines[index]
        if _skip(line):
            index += 1
            continue
        current_indent = _indent(line)
        if current_indent < indent:
            break
        if current_indent != indent:
            raise ValueError(f"Unexpected list indentation: {line}")
        stripped = line.strip()
        if not stripped.startswith("- "):
            break
        item = stripped[2:].strip()
        if item == "":
            child, index = _parse_block(lines, index + 1, indent + 2)
            result.append(child)
            continue
        if ":" in item and not _quoted(item):
            key, raw_value = item.split(":", 1)
            entry: dict[str, Any] = {}
            if raw_value.strip():
                entry[key.strip()] = _parse_scalar(raw_value.strip())
                index += 1
            else:
                child, index = _parse_block(lines, index + 1, indent + 2)
                entry[key.strip()] = child
            while index < len(lines):
                next_line = lines[index]
                if _skip(next_line):
                    index += 1
                    continue
                next_indent = _indent(next_line)
                if next_indent < indent + 2:
                    break
                if next_indent > indent + 2:
                    raise ValueError(f"Unexpected nested indentation: {next_line}")
                nested = next_line.strip()
                if nested.startswith("- "):
                    break
                nested_key, nested_value = nested.split(":", 1)
                nested_key = nested_key.strip()
                nested_value = nested_value.strip()
                if nested_value == "":
                    child, index = _parse_block(lines, index + 1, indent + 4)
                    entry[nested_key] = child
                    continue
                if nested_value == ">":
                    block, index = _parse_folded(lines, index + 1, indent + 4)
                    entry[nested_key] = block
                    continue
                entry[nested_key] = _parse_scalar(nested_value)
                index += 1
            result.append(entry)
            continue
        result.append(_parse_scalar(item))
        index += 1
    return result, index


def _parse_folded(lines: list[str], index: int, indent: int) -> tuple[str, int]:
    parts: list[str] = []
    while index < len(lines):
        line = lines[index]
        if _skip(line):
            index += 1
            continue
        current_indent = _indent(line)
        if current_indent < indent:
            break
        parts.append(line[indent:].strip())
        index += 1
    return " ".join(parts), index


def _parse_scalar(value: str) -> Any:
    if value in {"null", "Null", "NULL"}:
        return None
    if value in {"true", "True"}:
        return True
    if value in {"false", "False"}:
        return False
    if value.startswith(("'", '"')) and value.endswith(("'", '"')) and len(value) >= 2:
        return value[1:-1]
    if value.startswith("[") and value.endswith("]"):
        inner = value[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part.strip()) for part in inner.split(",")]
    try:
        return int(value)
    except ValueError:
        pass
    return value


def _dump(value: Any, indent: int) -> str:
    prefix = " " * indent
    if isinstance(value, dict):
        chunks: list[str] = []
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                chunks.append(f"{prefix}{key}:")
                chunks.append(_dump(item, indent + 2))
            elif isinstance(item, str) and "\n" not in item and len(item) > 80:
                chunks.append(f"{prefix}{key}: >")
                for part in item.split(" "):
                    chunks.append(f"{' ' * (indent + 2)}{part}")
            else:
                chunks.append(f"{prefix}{key}: {_format_scalar(item)}")
        return "\n".join(chunks)
    if isinstance(value, list):
        chunks = []
        for item in value:
            if isinstance(item, dict):
                first = True
                for key, nested in item.items():
                    if first and not isinstance(nested, (dict, list)):
                        chunks.append(f"{prefix}- {key}: {_format_scalar(nested)}")
                        first = False
                    elif first:
                        chunks.append(f"{prefix}- {key}:")
                        chunks.append(_dump(nested, indent + 4))
                        first = False
                    else:
                        if isinstance(nested, (dict, list)):
                            chunks.append(f"{' ' * (indent + 2)}{key}:")
                            chunks.append(_dump(nested, indent + 4))
                        else:
                            chunks.append(f"{' ' * (indent + 2)}{key}: {_format_scalar(nested)}")
                if first:
                    chunks.append(f"{prefix}- {{}}")
            elif isinstance(item, (dict, list)):
                chunks.append(f"{prefix}-")
                chunks.append(_dump(item, indent + 2))
            else:
                chunks.append(f"{prefix}- {_format_scalar(item)}")
        return "\n".join(chunks)
    return f"{prefix}{_format_scalar(value)}"


def _format_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        if value == "" or any(ch in value for ch in [":", "#", "[", "]"]) or value.strip() != value:
            return f'"{value}"'
        return value
    return str(value)


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _skip(line: str) -> bool:
    stripped = line.strip()
    return stripped == "" or stripped.startswith("#")


def _quoted(value: str) -> bool:
    return value.startswith(("'", '"'))
