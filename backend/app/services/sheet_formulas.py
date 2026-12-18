"""Small pure-Python evaluator for simple spreadsheet formulas (T3).

Supports numbers, strings, booleans, same-sheet A1 references/ranges, arithmetic,
comparisons and a fixed set of functions (SUM, AVERAGE, COUNT, COUNTA, MIN, MAX,
IF, ROUND). No eval/exec, macros, external links or network calls. Unsupported
formulas, cycles, errors and resource-limit violations yield no value instead of
raising; the parser never crashes workbook parsing.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any, Literal

DEFAULT_MAX_FORMULAS = 2000
DEFAULT_MAX_DEPTH = 50
DEFAULT_MAX_STEPS = 50_000
MAX_FORMULA_LENGTH = 8_192
MAX_COLUMN_INDEX = 16_384
MAX_ROW_INDEX = 1_048_576

SUPPORTED_FUNCTIONS = frozenset({"SUM", "AVERAGE", "COUNT", "COUNTA", "MIN", "MAX", "IF", "ROUND"})

Status = Literal["ok", "unsupported", "error"]


@dataclass(frozen=True)
class FormulaResult:
    value: Any = None
    status: Status = "ok"


class _FormulaFailure(Exception):
    def __init__(self, status: Status) -> None:
        super().__init__(status)
        self.status = status


class _Unsupported(_FormulaFailure):
    def __init__(self) -> None:
        super().__init__("unsupported")


class _CalcError(_FormulaFailure):
    def __init__(self) -> None:
        super().__init__("error")


@dataclass(frozen=True)
class _Token:
    kind: str
    value: Any = None


_CELL_REF_RE = re.compile(r"^\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6})$")
_IDENT_RE = re.compile(r"[A-Za-zА-Яа-яЁё_$][A-Za-zА-Яа-яЁё0-9_.$]*")
_NUMBER_RE = re.compile(r"(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?")
_OPERATORS_TWO = ("<=", ">=", "<>")
_OPERATORS_ONE = set("+-*/^><=")


def _column_index(letters: str) -> int:
    value = 0
    for char in letters.upper():
        value = value * 26 + (ord(char) - 64)
    return value


def _column_letter(index: int) -> str:
    letters = ""
    while index:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _parse_ref(text: str) -> tuple[int, int] | None:
    match = _CELL_REF_RE.match(text.strip())
    if not match:
        return None
    col = _column_index(match.group(1))
    row = int(match.group(2))
    if col < 1 or col > MAX_COLUMN_INDEX or row < 1 or row > MAX_ROW_INDEX:
        return None
    return row, col


def _address(row: int, col: int) -> str:
    return f"{_column_letter(col)}{row}"


def _tokenize(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    index = 0
    length = len(text)
    while index < length:
        char = text[index]
        if char.isspace():
            index += 1
            continue
        if char == '"':
            index += 1
            chars: list[str] = []
            while index < length:
                if text[index] == '"':
                    if index + 1 < length and text[index + 1] == '"':
                        chars.append('"')
                        index += 2
                        continue
                    index += 1
                    break
                chars.append(text[index])
                index += 1
            else:
                raise _Unsupported()
            tokens.append(_Token("string", "".join(chars)))
            continue
        number_match = _NUMBER_RE.match(text, index)
        if number_match:
            raw = number_match.group(0)
            index = number_match.end()
            try:
                value = float(raw)
            except ValueError as exc:
                raise _Unsupported() from exc
            if not math.isfinite(value):
                raise _CalcError()
            tokens.append(_Token("number", value))
            continue
        if text.startswith(_OPERATORS_TWO, index):
            tokens.append(_Token("op", text[index : index + 2]))
            index += 2
            continue
        if char in _OPERATORS_ONE:
            tokens.append(_Token("op", char))
            index += 1
            continue
        if char == "(":
            tokens.append(_Token("lparen"))
            index += 1
            continue
        if char == ")":
            tokens.append(_Token("rparen"))
            index += 1
            continue
        if char in {",", ";"}:
            tokens.append(_Token("sep", char))
            index += 1
            continue
        if char == ":":
            tokens.append(_Token("colon"))
            index += 1
            continue
        ident_match = _IDENT_RE.match(text, index)
        if ident_match:
            raw = ident_match.group(0)
            index = ident_match.end()
            upper = raw.upper()
            if upper in {"TRUE", "ИСТИНА"}:
                tokens.append(_Token("bool", True))
            elif upper in {"FALSE", "ЛОЖЬ"}:
                tokens.append(_Token("bool", False))
            else:
                tokens.append(_Token("ident", raw))
            continue
        raise _Unsupported()
    tokens.append(_Token("eof"))
    return tokens


@dataclass(frozen=True)
class _Literal:
    value: Any


@dataclass(frozen=True)
class _CellRef:
    address: str


@dataclass(frozen=True)
class _RangeRef:
    start_row: int
    start_col: int
    end_row: int
    end_col: int


@dataclass(frozen=True)
class _Unary:
    op: str
    operand: Any


@dataclass(frozen=True)
class _Binary:
    op: str
    left: Any
    right: Any


@dataclass(frozen=True)
class _Call:
    name: str
    args: tuple[Any, ...]


class _Parser:
    def __init__(self, tokens: list[_Token], *, max_depth: int) -> None:
        self.tokens = tokens
        self.index = 0
        self.max_depth = max_depth
        self.depth = 0

    def _peek(self) -> _Token:
        return self.tokens[self.index]

    def _advance(self) -> _Token:
        token = self.tokens[self.index]
        self.index += 1
        return token

    def _enter(self) -> None:
        self.depth += 1
        if self.depth > self.max_depth:
            raise _CalcError()

    def _leave(self) -> None:
        self.depth -= 1

    def parse(self) -> Any:
        node = self._parse_expression()
        if self._peek().kind != "eof":
            raise _Unsupported()
        return node

    def _parse_expression(self) -> Any:
        return self._parse_comparison()

    def _parse_comparison(self) -> Any:
        node = self._parse_additive()
        while self._peek().kind == "op" and self._peek().value in {
            "=",
            "<>",
            ">",
            "<",
            ">=",
            "<=",
        }:
            op = self._advance().value
            right = self._parse_additive()
            node = _Binary(op, node, right)
        return node

    def _parse_additive(self) -> Any:
        node = self._parse_multiplicative()
        while self._peek().kind == "op" and self._peek().value in {"+", "-"}:
            op = self._advance().value
            right = self._parse_multiplicative()
            node = _Binary(op, node, right)
        return node

    def _parse_multiplicative(self) -> Any:
        node = self._parse_unary()
        while self._peek().kind == "op" and self._peek().value in {"*", "/"}:
            op = self._advance().value
            right = self._parse_unary()
            node = _Binary(op, node, right)
        return node

    def _parse_unary(self) -> Any:
        if self._peek().kind == "op" and self._peek().value in {"+", "-"}:
            self._enter()
            try:
                op = self._advance().value
                operand = self._parse_unary()
                return _Unary(op, operand)
            finally:
                self._leave()
        return self._parse_power()

    def _parse_power(self) -> Any:
        node = self._parse_primary()
        if self._peek().kind == "op" and self._peek().value == "^":
            self._enter()
            try:
                self._advance()
                right = self._parse_unary()
                return _Binary("^", node, right)
            finally:
                self._leave()
        return node

    def _parse_primary(self) -> Any:
        token = self._peek()
        if token.kind == "number":
            self._advance()
            return _Literal(token.value)
        if token.kind == "string":
            self._advance()
            return _Literal(token.value)
        if token.kind == "bool":
            self._advance()
            return _Literal(token.value)
        if token.kind == "lparen":
            self._enter()
            try:
                self._advance()
                node = self._parse_expression()
                if self._peek().kind != "rparen":
                    raise _Unsupported()
                self._advance()
                return node
            finally:
                self._leave()
        if token.kind == "ident":
            if self.index + 1 < len(self.tokens) and self.tokens[self.index + 1].kind == "lparen":
                return self._parse_call()
            ref = _parse_ref(token.value)
            if ref is None:
                raise _Unsupported()
            self._advance()
            if self._peek().kind != "colon":
                return _CellRef(_address(ref[0], ref[1]))
            self._advance()
            end_token = self._advance()
            if end_token.kind != "ident":
                raise _Unsupported()
            end_ref = _parse_ref(end_token.value)
            if end_ref is None:
                raise _Unsupported()
            return _RangeRef(
                min(ref[0], end_ref[0]),
                min(ref[1], end_ref[1]),
                max(ref[0], end_ref[0]),
                max(ref[1], end_ref[1]),
            )
        raise _Unsupported()

    def _parse_call(self) -> _Call:
        token = self._advance()
        name = str(token.value).upper()
        self._enter()
        try:
            self._advance()  # (
            args: list[Any] = []
            if self._peek().kind == "rparen":
                self._advance()
                return _Call(name, ())
            while True:
                args.append(self._parse_expression())
                if self._peek().kind == "rparen":
                    self._advance()
                    break
                if self._peek().kind == "sep":
                    self._advance()
                    continue
                raise _Unsupported()
            return _Call(name, tuple(args))
        finally:
            self._leave()


class _RangeValue:
    def __init__(
        self,
        evaluator: _Evaluator,
        node: _RangeRef,
        depth: int,
    ) -> None:
        self._evaluator = evaluator
        self._node = node
        self._depth = depth

    def values(self) -> list[Any]:
        values: list[Any] = []
        for row in range(self._node.start_row, self._node.end_row + 1):
            for col in range(self._node.start_col, self._node.end_col + 1):
                self._evaluator._step()
                values.append(self._evaluator._get_cell(_address(row, col), self._depth + 1))
        return values


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _normalize_number(value: float) -> int | float:
    if not math.isfinite(value):
        raise _CalcError()
    if value == 0:
        return 0
    if float(value).is_integer() and abs(value) <= 1e15:
        return int(value)
    return float(value)


def _normalize_result(value: Any) -> Any:
    if isinstance(value, _RangeValue):
        raise _CalcError()
    if value is None:
        return 0
    if isinstance(value, bool):
        return value
    if _is_number(value):
        return _normalize_number(float(value))
    if isinstance(value, str):
        return value[:2_000]
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    return str(value)[:2_000]


def _truthy(value: Any) -> bool:
    if isinstance(value, _RangeValue):
        raise _CalcError()
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if _is_number(value):
        return value != 0
    if isinstance(value, str):
        upper = value.strip().upper()
        if upper == "TRUE":
            return True
        if upper == "FALSE":
            return False
        raise _CalcError()
    raise _CalcError()


def _to_number(value: Any) -> float:
    if isinstance(value, _RangeValue):
        raise _CalcError()
    if value is None:
        return 0.0
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if _is_number(value):
        number = float(value)
        if not math.isfinite(number):
            raise _CalcError()
        return number
    raise _CalcError()


def _compare_values(op: str, left: Any, right: Any) -> bool:
    if isinstance(left, _RangeValue) or isinstance(right, _RangeValue):
        raise _CalcError()
    if left is None:
        left = "" if isinstance(right, str) else 0
    if right is None:
        right = "" if isinstance(left, str) else 0
    if isinstance(left, str) and isinstance(right, str):
        a, b = left.casefold(), right.casefold()
    elif (isinstance(left, bool) or _is_number(left)) and (
        isinstance(right, bool) or _is_number(right)
    ):
        a, b = _to_number(left), _to_number(right)
    elif left is None and right is None:
        a, b = 0, 0
    elif op in {"=", "<>"}:
        return (left == right) if op == "=" else (left != right)
    else:
        raise _CalcError()
    if op == "=":
        return a == b
    if op == "<>":
        return a != b
    if op == ">":
        return a > b
    if op == "<":
        return a < b
    if op == ">=":
        return a >= b
    if op == "<=":
        return a <= b
    raise _Unsupported()


class _Evaluator:
    def __init__(
        self,
        cells: Mapping[str, Any],
        *,
        max_depth: int,
        max_steps: int,
    ) -> None:
        self.cells = {str(address).strip().upper(): value for address, value in cells.items()}
        self.max_depth = max_depth
        self.max_steps = max_steps
        self.steps = 0
        self.memo: dict[str, FormulaResult] = {}
        self.stack: list[str] = []

    def _step(self) -> None:
        self.steps += 1
        if self.steps > self.max_steps:
            raise _CalcError()

    def _get_cell(self, address: str, depth: int) -> Any:
        address = address.upper()
        if depth > self.max_depth:
            raise _CalcError()
        if address in self.stack:
            raise _CalcError()
        raw = self.cells.get(address)
        if raw is None:
            return None
        if isinstance(raw, str) and raw.strip().startswith("="):
            existing = self.memo.get(address)
            if existing is not None:
                if existing.status == "ok":
                    return existing.value
                raise _FormulaFailure(existing.status)
            formula = raw.strip()
            if len(formula) > MAX_FORMULA_LENGTH:
                self.memo[address] = FormulaResult(None, "unsupported")
                raise _Unsupported()
            self.stack.append(address)
            try:
                ast = _Parser(_tokenize(formula[1:]), max_depth=self.max_depth).parse()
                value = self._eval_node(ast, depth + 1)
                result = FormulaResult(_normalize_result(value), "ok")
            except _FormulaFailure as exc:
                result = FormulaResult(None, exc.status)
            except RecursionError:
                result = FormulaResult(None, "error")
            except Exception:  # noqa: BLE001 - evaluator must never break parsing
                result = FormulaResult(None, "error")
            finally:
                self.stack.pop()
            self.memo[address] = result
            if result.status == "ok":
                return result.value
            raise _FormulaFailure(result.status)
        return raw

    def _eval_node(self, node: Any, depth: int) -> Any:
        self._step()
        if depth > self.max_depth:
            raise _CalcError()
        if isinstance(node, _Literal):
            return node.value
        if isinstance(node, _CellRef):
            return self._get_cell(node.address, depth + 1)
        if isinstance(node, _RangeRef):
            return _RangeValue(self, node, depth)
        if isinstance(node, _Unary):
            value = _to_number(self._eval_node(node.operand, depth + 1))
            return -value if node.op == "-" else value
        if isinstance(node, _Binary):
            if node.op in {"=", "<>", ">", "<", ">=", "<="}:
                left = self._eval_node(node.left, depth + 1)
                right = self._eval_node(node.right, depth + 1)
                return _compare_values(node.op, left, right)
            left = _to_number(self._eval_node(node.left, depth + 1))
            right = _to_number(self._eval_node(node.right, depth + 1))
            if node.op == "+":
                return left + right
            if node.op == "-":
                return left - right
            if node.op == "*":
                return left * right
            if node.op == "/":
                if right == 0:
                    raise _CalcError()
                return left / right
            if node.op == "^":
                if left == 0 and right < 0:
                    raise _CalcError()
                try:
                    result = left**right
                except (OverflowError, ValueError, ZeroDivisionError) as exc:
                    raise _CalcError() from exc
                if isinstance(result, complex) or not math.isfinite(float(result)):
                    raise _CalcError()
                return result
            raise _Unsupported()
        if isinstance(node, _Call):
            return self._eval_call(node, depth)
        raise _Unsupported()

    def _eval_call(self, node: _Call, depth: int) -> Any:
        name = node.name
        args = node.args
        if name == "IF":
            if len(args) not in (2, 3):
                raise _CalcError()
            condition = _truthy(self._eval_node(args[0], depth + 1))
            if condition:
                return self._eval_node(args[1], depth + 1)
            if len(args) == 3:
                return self._eval_node(args[2], depth + 1)
            return False

        evaluated = [self._eval_node(arg, depth + 1) for arg in args]

        def flatten(values: list[Any]):
            for value in values:
                if isinstance(value, _RangeValue):
                    yield from value.values()
                else:
                    yield value

        if name in {"SUM", "AVERAGE", "COUNT", "COUNTA", "MIN", "MAX"}:
            numbers: list[float] = []
            non_empty = 0
            for value in flatten(evaluated):
                if value is None or (isinstance(value, str) and value == ""):
                    continue
                non_empty += 1
                if _is_number(value):
                    numbers.append(float(value))
            if name == "SUM":
                return sum(numbers)
            if name == "AVERAGE":
                if not numbers:
                    raise _CalcError()
                return sum(numbers) / len(numbers)
            if name == "COUNT":
                return len(numbers)
            if name == "COUNTA":
                return non_empty
            if name == "MIN":
                return min(numbers) if numbers else 0
            if name == "MAX":
                return max(numbers) if numbers else 0
        if name == "ROUND":
            if len(evaluated) != 2:
                raise _CalcError()
            number = _to_number(evaluated[0])
            digits_value = _to_number(evaluated[1])
            if not math.isfinite(digits_value) or abs(digits_value) > 100:
                raise _CalcError()
            digits = int(digits_value)
            try:
                quant = Decimal(1).scaleb(-digits)
                rounded = Decimal(str(number)).quantize(quant, rounding=ROUND_HALF_UP)
                return float(rounded)
            except (InvalidOperation, ValueError, OverflowError) as exc:
                raise _CalcError() from exc
        raise _Unsupported()


def evaluate_sheet_formulas(
    cells: Mapping[str, Any],
    *,
    max_formulas: int = DEFAULT_MAX_FORMULAS,
    max_depth: int = DEFAULT_MAX_DEPTH,
    max_steps: int = DEFAULT_MAX_STEPS,
) -> dict[str, FormulaResult]:
    """Evaluate all formula cells in one sheet and return address -> result."""
    normalized = {str(key).strip().upper(): value for key, value in cells.items()}
    formula_addresses = [
        address
        for address, value in normalized.items()
        if isinstance(value, str) and value.strip().startswith("=")
    ]

    def sort_key(address: str) -> tuple[int, int]:
        ref = _parse_ref(address)
        return ref if ref is not None else (0, 0)

    formula_addresses.sort(key=sort_key)
    results: dict[str, FormulaResult] = {}
    evaluator = _Evaluator(
        normalized,
        max_depth=max(1, int(max_depth)),
        max_steps=max(1, int(max_steps)),
    )
    limit = max(0, int(max_formulas))
    for index, address in enumerate(formula_addresses):
        if index >= limit:
            results[address] = FormulaResult(None, "error")
            continue
        try:
            value = evaluator._get_cell(address, 0)
            results[address] = FormulaResult(_normalize_result(value), "ok")
        except _FormulaFailure as exc:
            results[address] = FormulaResult(None, exc.status)
        except Exception:  # noqa: BLE001 - never break worksheet parsing
            results[address] = FormulaResult(None, "error")
    return results


def evaluate_formula(
    formula: str,
    cells: Mapping[str, Any] | None = None,
) -> FormulaResult:
    """Evaluate one formula string against an optional cell map (convenience)."""
    if not isinstance(formula, str) or not formula.strip():
        return FormulaResult(None, "unsupported")
    cleaned = formula.strip()
    if not cleaned.startswith("="):
        cleaned = f"={cleaned}"
    source = dict(cells or {})
    source["__SELF__"] = cleaned
    result = evaluate_sheet_formulas(source, max_formulas=1).get("__SELF__")
    return result or FormulaResult(None, "unsupported")
