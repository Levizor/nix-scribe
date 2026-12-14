import json
import re
from typing import Any

_DELIMITERS = frozenset(' \t\r\n{}[],:=#"')
_INT_RE = re.compile(r"^-?(?:0|[1-9][0-9]*)$")
_FLOAT_RE = re.compile(
    r"^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+(?:[eE][+-]?[0-9]+)?|[eE][+-]?[0-9]+)$"
)


class _SpaJsonParser:
    """Recursive-descent parser for PipeWire/WirePlumber SPA-JSON configs."""

    def __init__(self, text: str) -> None:
        self._text = text
        self._len = len(text)
        self._pos = 0

    def parse(self) -> dict[str, Any]:
        self._skip_ws_and_comments()
        if self._pos >= self._len:
            return {}

        if self._peek() == "{":
            obj = self._parse_object(expect_braces=True)
            self._skip_ws_and_comments()
            if self._pos < self._len:
                raise ValueError(f"Unexpected trailing content at position {self._pos}")
            return obj

        if self._peek() in ("[", "}", "]", ",", "=", ":"):
            raise ValueError(
                f"Expected SPA-JSON object at position {self._pos}, got {self._peek()!r}"
            )

        return self._parse_object(expect_braces=False)

    def _peek(self) -> str:
        return self._text[self._pos]

    def _skip_ws_and_comments(self) -> None:
        while self._pos < self._len:
            ch = self._text[self._pos]
            if ch in " \t\r\n":
                self._pos += 1
            elif ch == "#":
                newline = self._text.find("\n", self._pos)
                if newline == -1:
                    self._pos = self._len
                else:
                    self._pos = newline + 1
            else:
                break

    def _merge_entry(self, target: dict[str, Any], key: str, value: Any) -> None:
        existing = target.get(key)
        if isinstance(existing, dict) and isinstance(value, dict):
            for k, v in value.items():
                self._merge_entry(existing, k, v)
        elif isinstance(existing, list) and isinstance(value, list):
            existing.extend(value)
        else:
            target[key] = value

    def _parse_object(self, *, expect_braces: bool) -> dict[str, Any]:
        if expect_braces:
            if self._pos >= self._len or self._peek() != "{":
                raise ValueError(f"Expected '{{' at position {self._pos}")
            self._pos += 1

        result: dict[str, Any] = {}
        while True:
            self._skip_ws_and_comments()
            if self._pos >= self._len:
                if expect_braces:
                    raise ValueError("Unterminated SPA-JSON object")
                break
            if self._peek() == "}":
                if not expect_braces:
                    raise ValueError(f"Unexpected '}}' at position {self._pos}")
                self._pos += 1
                break

            key = self._parse_key()
            self._skip_ws_and_comments()

            if self._pos < self._len and self._peek() in ("=", ":"):
                self._pos += 1
                self._skip_ws_and_comments()

            if self._pos >= self._len or self._peek() in ("}", "]", ","):
                raise ValueError(
                    f"Missing value for key {key!r} at position {self._pos}"
                )

            value = self._parse_value()
            self._merge_entry(result, key, value)

            self._skip_ws_and_comments()
            if self._pos < self._len and self._peek() == ",":
                self._pos += 1

        return result

    def _parse_array(self) -> list[Any]:
        if self._pos >= self._len or self._peek() != "[":
            raise ValueError(f"Expected '[' at position {self._pos}")
        self._pos += 1

        items: list[Any] = []
        while True:
            self._skip_ws_and_comments()
            if self._pos >= self._len:
                raise ValueError("Unterminated SPA-JSON array")
            if self._peek() == "]":
                self._pos += 1
                break

            items.append(self._parse_value())

            self._skip_ws_and_comments()
            if self._pos < self._len and self._peek() == ",":
                self._pos += 1

        return items

    def _parse_key(self) -> str:
        ch = self._peek()
        if ch == '"':
            return self._parse_quoted_string()
        if ch in ("{", "}", "[", "]", ",", "=", ":"):
            raise ValueError(f"Expected object key at position {self._pos}, got {ch!r}")
        return self._read_bare_token()

    def _parse_value(self) -> Any:
        ch = self._peek()
        if ch == "{":
            return self._parse_object(expect_braces=True)
        if ch == "[":
            return self._parse_array()
        if ch == '"':
            return self._parse_quoted_string()
        if ch in ("}", "]", ",", "=", ":"):
            raise ValueError(f"Unexpected token {ch!r} at position {self._pos}")
        return self._parse_bare_value()

    def _parse_quoted_string(self) -> str:
        start = self._pos
        self._pos += 1
        while self._pos < self._len:
            ch = self._text[self._pos]
            if ch == "\\":
                self._pos += 2
                continue
            if ch == '"':
                self._pos += 1
                raw = self._text[start : self._pos]
                try:
                    decoded = json.loads(raw)
                except json.JSONDecodeError as e:
                    raise ValueError(
                        f"Invalid quoted string at position {start}: {e}"
                    ) from e
                return str(decoded)
            self._pos += 1
        raise ValueError(f"Unterminated string starting at position {start}")

    def _read_bare_token(self) -> str:
        start = self._pos
        while self._pos < self._len and self._text[self._pos] not in _DELIMITERS:
            self._pos += 1
        token = self._text[start : self._pos]
        if not token:
            raise ValueError(f"Expected token at position {start}")
        return token

    def _parse_bare_value(self) -> Any:
        token = self._read_bare_token()
        if token == "true":
            return True
        if token == "false":
            return False
        if token == "null":
            return None
        if _INT_RE.fullmatch(token):
            return int(token)
        if _FLOAT_RE.fullmatch(token):
            return float(token)
        return token


def parse_spa_json(content: str) -> dict[str, Any]:
    """Parses a PipeWire/WirePlumber SPA-JSON configuration document into a dict."""
    return _SpaJsonParser(content).parse()
