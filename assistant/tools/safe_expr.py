"""Safe AST-based mathematical, logical, unary, binary, ternary & comparison evaluator.

NEVER calls Python `eval()` or `exec()`. Explicitly allows only safe AST nodes:
- Unary: `+x`, `-x`, `~x`, `not x`, postfix `n!`
- Binary: `+`, `-`, `*`, `/`, `//`, `%`, `**` / `^`, `&`, `|`, `<<`, `>>`
- Ternary: `a if cond else b` AND C-style `cond ? a : b`
- Comparisons & chained comparisons: `<`, `<=`, `>`, `>=`, `==`, `!=`
- Boolean logic: `and`, `or`, `not`, `True`, `False`
- Whitelisted pure math functions and session variables (`a = 190`, `ans`, etc.)
"""

from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass, field
from typing import Any

_MAX_AST_NODES = 120
_MAX_EXPONENT = 200
_MAX_SHIFT = 64

_SAFE_FUNCS: dict[str, Any] = {
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
    "sqrt": math.sqrt,
    "cbrt": lambda x: math.copysign(abs(x) ** (1.0 / 3.0), x),
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "sind": lambda d: math.sin(math.radians(d)),
    "cosd": lambda d: math.cos(math.radians(d)),
    "tand": lambda d: math.tan(math.radians(d)),
    "log": lambda x, b=10: math.log(x, b),
    "ln": math.log,
    "exp": math.exp,
    "gcd": math.gcd,
    "lcm": math.lcm,
    "factorial": lambda n: math.factorial(int(n)) if 0 <= int(n) <= 200 and float(n).is_integer() else (_ for _ in ()).throw(ValueError("factorial requires integer 0..200")),
    "min": min,
    "max": max,
    "pow": lambda a, b: a ** b if abs(b) <= _MAX_EXPONENT else (_ for _ in ()).throw(ValueError("exponent too large")),
}
_SAFE_CONSTS: dict[str, float | bool] = {
    "pi": math.pi,
    "e": math.e,
    "true": True,
    "false": False,
}

_BIN_OPS = {
    ast.Add: ("+", operator.add),
    ast.Sub: ("-", operator.sub),
    ast.Mult: ("*", operator.mul),
    ast.Div: ("/", operator.truediv),
    ast.FloorDiv: ("//", operator.floordiv),
    ast.Mod: ("%", operator.mod),
    ast.BitAnd: ("&", operator.and_),
    ast.BitOr: ("|", operator.or_),
}
_CMP_OPS = {
    ast.Lt: ("<", operator.lt),
    ast.LtE: ("<=", operator.le),
    ast.Gt: (">", operator.gt),
    ast.GtE: (">=", operator.ge),
    ast.Eq: ("==", operator.eq),
    ast.NotEq: ("!=", operator.ne),
}


@dataclass
class SafeEvalResult:
    ok: bool
    value: Any = None
    expression: str = ""
    steps: list[str] = field(default_factory=list)
    error: str = ""
    used_vars: list[str] = field(default_factory=list)


def _fmt_val(val: Any) -> str:
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if math.isfinite(val) and abs(val - round(val)) < 1e-9:
            return str(int(round(val)))
        return f"{val:.6f}".rstrip("0").rstrip(".")
    return str(val)


def _convert_c_ternary(expr: str) -> str:
    """Convert non-nested/right-nested `cond ? a : b` into Python `((a) if (cond) else (b))`."""
    s = expr.strip()
    if "?" not in s or ":" not in s:
        return s
    # Guard trailing question mark with no ':' after it
    q_idx = _find_top_level(s, "?")
    if q_idx == -1:
        return s
    colon_idx = _find_matching_colon(s, q_idx + 1)
    if colon_idx == -1:
        return s
    cond = s[:q_idx].strip()
    true_br = _convert_c_ternary(s[q_idx + 1 : colon_idx].strip())
    false_br = _convert_c_ternary(s[colon_idx + 1 :].strip())
    return f"(({true_br}) if ({cond}) else ({false_br}))"


def _find_top_level(s: str, ch: str) -> int:
    depth = 0
    for i, c in enumerate(s):
        if c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif c == ch and depth == 0:
            return i
    return -1


def _find_matching_colon(s: str, start: int) -> int:
    depth = 0
    nested_q = 0
    for i in range(start, len(s)):
        c = s[i]
        if c == "(":
            depth += 1
        elif c == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            if c == "?":
                nested_q += 1
            elif c == ":":
                if nested_q == 0:
                    return i
                nested_q -= 1
    return -1


def _preprocess_expr(raw: str) -> str:
    from assistant.nlp.symbols import normalize_math_symbols

    s = normalize_math_symbols(raw.strip().replace(",", ""))
    # Strip trailing standalone question mark (not C ternary).
    if s.endswith("?") and ":" not in s:
        s = s[:-1].strip()
    # Convert C-style ternary `cond ? a : b` BEFORE `=` normalization!
    s = _convert_c_ternary(s)
    # Convert postfix factorial `5!` or `(2+3)!` -> `factorial(...)` (avoid `!=`).
    s = re.sub(r"(\d+|\([^()]*\))!(?!=)", r"factorial(\1)", s)
    # Convert bitwise `xor` keyword -> `__bxor__`? Wait: keep `^` as power (standard math) and allow `^` as power.
    s = s.replace("^", "**")
    # Support implicit multiplication for digits before `(` or variable (e.g. `2(3+4)`, `2x`, `3a`) WITHOUT breaking keywords `if`/`else`/`and`/`or`/`not`!
    s = re.sub(r"(\d)\s*\(", r"\1*(", s)
    s = re.sub(r"(\d)([a-df-hj-zA-Z])(?![a-zA-Z])", r"\1*\2", s)
    # Convert single `=` (not `==`, `!=`, `<=`, `>=`) when clearly comparing? Handled by caller for assignments; inside expr avoid breaking!
    s = re.sub(r"(?<![=!<>])=(?!=)", "==", s)
    # Lowercase boolean literals for Python AST (True/False/and/or/not/if/else)
    s = re.sub(r"\bTRUE\b|\btrue\b", "True", s)
    s = re.sub(r"\bFALSE\b|\bfalse\b", "False", s)
    return s


def safe_eval(
    raw_expr: str,
    *,
    variables: dict[str, Any] | None = None,
    record_steps: bool = True,
) -> SafeEvalResult:
    """Safely evaluate unary, binary, ternary, comparison, and boolean math expressions."""
    env: dict[str, Any] = {}
    for k, v in (variables or {}).items():
        try:
            if isinstance(v, bool):
                env[k.casefold()] = v
            elif isinstance(v, (int, float)):
                env[k.casefold()] = v
            else:
                sv = str(v).strip()
                if sv.casefold() in {"true", "false"}:
                    env[k.casefold()] = sv.casefold() == "true"
                elif re.fullmatch(r"[+-]?\d+", sv):
                    env[k.casefold()] = int(sv)
                else:
                    env[k.casefold()] = float(sv)
        except ValueError:
            continue

    expr_str = _preprocess_expr(raw_expr)
    if not expr_str or len(expr_str) > 220 or "__" in expr_str:
        return SafeEvalResult(ok=False, expression=raw_expr, error="Expression empty or disallowed.")

    try:
        tree = ast.parse(expr_str, mode="eval")
    except SyntaxError as exc:
        return SafeEvalResult(ok=False, expression=expr_str, error=f"Syntax error: {exc.msg}")

    if sum(1 for _ in ast.walk(tree)) > _MAX_AST_NODES:
        return SafeEvalResult(ok=False, expression=expr_str, error="Expression exceeds complexity limit.")

    steps: list[str] = []
    used_vars: list[str] = []

    def _ev(node: ast.AST) -> Any:
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float, bool)):
                return node.value
            raise ValueError("Only numeric and boolean constants are allowed.")
        if isinstance(node, ast.Name):
            low = node.id.casefold()
            if low in env:
                if node.id not in used_vars:
                    used_vars.append(node.id)
                val = env[low]
                if record_steps:
                    steps.append(f"Substitute `{node.id}` = `{_fmt_val(val)}`")
                return val
            if low in _SAFE_CONSTS:
                return _SAFE_CONSTS[low]
            raise ValueError(f"Unknown variable `{node.id}`.")
        if isinstance(node, ast.UnaryOp):
            operand = _ev(node.operand)
            if isinstance(node.op, ast.UAdd):
                res = +operand
                sym = "+"
            elif isinstance(node.op, ast.USub):
                res = -operand
                sym = "-"
            elif isinstance(node.op, ast.Invert):
                if not isinstance(operand, int) or isinstance(operand, bool):
                    raise ValueError("Bitwise NOT (~) requires an integer.")
                res = ~operand
                sym = "~"
            elif isinstance(node.op, ast.Not):
                res = not operand
                sym = "not "
            else:
                raise ValueError("Unsupported unary operator.")
            if record_steps:
                steps.append(f"Unary: `{sym}{_fmt_val(operand)}` = `{_fmt_val(res)}`")
            return res
        if isinstance(node, ast.BinOp):
            left = _ev(node.left)
            right = _ev(node.right)
            if isinstance(node.op, ast.Pow):
                if isinstance(right, (int, float)) and abs(right) > _MAX_EXPONENT:
                    raise ValueError(f"Exponent exceeds safety bound ({_MAX_EXPONENT}).")
                if isinstance(left, int) and isinstance(right, int) and right > 0 and left.bit_length() * right > 4096:
                    raise ValueError("Power result exceeds integer safety bound.")
                res = left ** right
                if isinstance(res, complex):
                    raise ValueError("Result is complex (not a real number).")
                sym = "^"
            elif isinstance(node.op, ast.LShift):
                if not (isinstance(left, int) and isinstance(right, int)) or not (0 <= right <= _MAX_SHIFT):
                    raise ValueError("Shift requires integers and 0 <= shift <= 64.")
                res = left << right
                sym = "<<"
            elif isinstance(node.op, ast.RShift):
                if not (isinstance(left, int) and isinstance(right, int)) or not (0 <= right <= _MAX_SHIFT):
                    raise ValueError("Shift requires integers and 0 <= shift <= 64.")
                res = left >> right
                sym = ">>"
            elif isinstance(node.op, ast.BitXor):
                if not (isinstance(left, int) and isinstance(right, int)):
                    raise ValueError("Bitwise XOR requires integers.")
                res = left ^ right
                sym = "xor"
            elif type(node.op) in _BIN_OPS:
                sym, fn = _BIN_OPS[type(node.op)]
                if type(node.op) in (ast.Div, ast.FloorDiv, ast.Mod) and right == 0:
                    raise ZeroDivisionError("Division by zero is undefined.")
                res = fn(left, right)
            else:
                raise ValueError("Unsupported binary operator.")
            if isinstance(res, float) and not math.isfinite(res):
                raise ValueError("Non-finite result.")
            if record_steps:
                steps.append(f"`{_fmt_val(left)} {sym} {_fmt_val(right)}` = `{_fmt_val(res)}`")
            return res
        if isinstance(node, ast.IfExp):
            cond = bool(_ev(node.test))
            branch = "true" if cond else "false"
            chosen = _ev(node.body if cond else node.orelse)
            if record_steps:
                steps.append(f"Ternary condition is `{cond}` → took **{branch}** branch = `{_fmt_val(chosen)}`")
            return chosen
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                vals: list[bool] = []
                res = True
                for v in node.values:
                    bv = bool(_ev(v))
                    vals.append(bv)
                    if not bv:
                        res = False
                        break
                if record_steps:
                    steps.append(f"Logic: `{' and '.join(str(x) for x in vals)}` = `{res}`")
                return res
            if isinstance(node.op, ast.Or):
                vals = []
                res = False
                for v in node.values:
                    bv = bool(_ev(v))
                    vals.append(bv)
                    if bv:
                        res = True
                        break
                if record_steps:
                    steps.append(f"Logic: `{' or '.join(str(x) for x in vals)}` = `{res}`")
                return res
            raise ValueError("Unsupported boolean operator.")
        if isinstance(node, ast.Compare):
            left = _ev(node.left)
            overall = True
            parts = [_fmt_val(left)]
            cur = left
            for op, comp in zip(node.ops, node.comparators):
                if type(op) not in _CMP_OPS:
                    raise ValueError("Unsupported comparison operator.")
                sym, fn = _CMP_OPS[type(op)]
                nxt = _ev(comp)
                ok = bool(fn(cur, nxt))
                parts.extend([sym, _fmt_val(nxt)])
                if not ok:
                    overall = False
                cur = nxt
            if record_steps:
                steps.append(f"Compare: `{' '.join(parts)}` = `{overall}`")
            return overall
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise ValueError("Only direct whitelisted math functions are allowed.")
            fn_name = node.func.id.casefold()
            if fn_name not in _SAFE_FUNCS or node.keywords:
                raise ValueError(f"Function `{node.func.id}` is not allowed.")
            args = [_ev(a) for a in node.args]
            if len(args) > 8:
                raise ValueError("Too many arguments.")
            res = _SAFE_FUNCS[fn_name](*args)
            if isinstance(res, float) and not math.isfinite(res):
                raise ValueError("Non-finite function result.")
            if record_steps:
                arg_s = ", ".join(_fmt_val(a) for a in args)
                steps.append(f"`{fn_name}({arg_s})` = `{_fmt_val(res)}`")
            return res
        raise ValueError(f"Disallowed expression node: {type(node).__name__}")

    try:
        value = _ev(tree.body)
    except ZeroDivisionError as exc:
        return SafeEvalResult(ok=False, expression=expr_str, error=str(exc))
    except Exception as exc:
        return SafeEvalResult(ok=False, expression=expr_str, error=str(exc))

    # Deduplicate consecutive identical steps while preserving order.
    dedup_steps = list(dict.fromkeys(steps))
    return SafeEvalResult(
        ok=True,
        value=value,
        expression=expr_str,
        steps=dedup_steps,
        used_vars=used_vars,
    )
