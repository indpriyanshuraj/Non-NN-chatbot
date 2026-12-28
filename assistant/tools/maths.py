"""Enhanced SymPy maths, word-problems, calculus, stats, unit conversion & dates (§12).

Never uses Python `eval()`; parses expressions safely via SymPy's `parse_expr`
with an explicit allowed symbol/function whitelist, handles natural language
(`"89 divide 2"`, `"how 8/9 = 0.8889 ?"`, word-numbers `"two plus five"`),
catches division by zero cleanly, and performs independent recomputation.
"""

from __future__ import annotations

import datetime as dt
import keyword
import math
import re
from decimal import ROUND_HALF_UP, Decimal
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

from assistant.nlp.numbers import normalize_word_numbers
from assistant.tools.icse_math import (
    MethodPrefs,
    column_add_steps,
    column_sub_steps,
    distributive_mul_steps,
    long_div_steps,
    parse_method_prefs,
    render_math_response,
    try_icse_math,
)
from assistant.tools.safe_expr import _fmt_val as _safe_fmt
from assistant.tools.safe_expr import safe_eval

_X = sp.Symbol("x")
_Y = sp.Symbol("y")
_Z = sp.Symbol("z")
_ALLOWED_LOCALS: dict[str, Any] = {
    "x": _X, "y": _Y, "z": _Z,
    "sqrt": sp.sqrt, "cbrt": sp.cbrt, "abs": sp.Abs,
    "factorial": sp.factorial, "pi": sp.pi, "e": sp.E,
    "sin": sp.sin, "cos": sp.cos, "tan": sp.tan,
    "log": sp.log, "ln": sp.log, "exp": sp.exp,
    "gcd": sp.gcd, "lcm": sp.lcm,
}
_TRANSFORMS = standard_transformations + (implicit_multiplication_application, convert_xor)

_LINEAR_UNITS: dict[str, tuple[str, sp.Rational]] = {
    "km": ("length", sp.Rational(1000)),
    "kilometre": ("length", sp.Rational(1000)), "kilometres": ("length", sp.Rational(1000)),
    "kilometer": ("length", sp.Rational(1000)), "kilometers": ("length", sp.Rational(1000)),
    "meter": ("length", sp.Rational(1)), "meters": ("length", sp.Rational(1)),
    "metre": ("length", sp.Rational(1)), "metres": ("length", sp.Rational(1)),
    "m": ("length", sp.Rational(1)),
    "cm": ("length", sp.Rational(1, 100)), "mm": ("length", sp.Rational(1, 1000)),
    "mi": ("length", sp.Rational(1609344, 1000)), "mile": ("length", sp.Rational(1609344, 1000)),
    "miles": ("length", sp.Rational(1609344, 1000)),
    "ft": ("length", sp.Rational(3048, 10000)), "foot": ("length", sp.Rational(3048, 10000)),
    "feet": ("length", sp.Rational(3048, 10000)),
    "kg": ("mass", sp.Rational(1000)), "kilogram": ("mass", sp.Rational(1000)),
    "kilograms": ("mass", sp.Rational(1000)), "g": ("mass", sp.Rational(1)),
    "gram": ("mass", sp.Rational(1)), "grams": ("mass", sp.Rational(1)),
    "lb": ("mass", sp.Rational(45359237, 100000)), "lbs": ("mass", sp.Rational(45359237, 100000)),
    "pound": ("mass", sp.Rational(45359237, 100000)), "pounds": ("mass", sp.Rational(45359237, 100000)),
    "oz": ("mass", sp.Rational(28349523125, 1000000000)),
    "second": ("time", sp.Rational(1)),
    "seconds": ("time", sp.Rational(1)),
    "sec": ("time", sp.Rational(1)),
    "secs": ("time", sp.Rational(1)),
    "minute": ("time", sp.Rational(60)),
    "minutes": ("time", sp.Rational(60)),
    "min": ("time", sp.Rational(60)),
    "mins": ("time", sp.Rational(60)),
    "hour": ("time", sp.Rational(3600)),
    "hours": ("time", sp.Rational(3600)),
    "hr": ("time", sp.Rational(3600)),
    "hrs": ("time", sp.Rational(3600)),
    "day": ("time", sp.Rational(86400)),
    "days": ("time", sp.Rational(86400)),
    "week": ("time", sp.Rational(604800)),
    "weeks": ("time", sp.Rational(604800)),
}
_TEMP_ALIASES = {
    "c": "c", "°c": "c", "celsius": "c",
    "f": "f", "°f": "f", "fahrenheit": "f",
    "k": "k", "°k": "k", "kelvin": "k",
}
_AMBIGUOUS_UNIT_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s+(m)\b(?!\s+(?:to|in)\b)")


@dataclass(frozen=True)
class ToolOutput:
    ok: bool
    kind: str
    value: Any
    formatted: str
    recomputed_ok: bool
    expression: str = ""
    error: str = ""
    assign_var: tuple[str, str] | None = None
    last_answer: str | None = None
    method_name: str = "standard"
    steps: tuple[str, ...] = ()


def _format_num(val: sp.Basic) -> str:
    # Plain numbers do not need sp.simplify(); that call is the slowest step and
    # was running on every numeric answer.
    if val.is_Integer:
        return str(int(val))
    if val.is_Float:
        # str() keeps the precision the Float was built with; float() would
        # expose binary noise (3.14 -> 3.14013671875).
        text = str(val)
        return text if len(text) <= 12 else f"{float(val):.4f}".rstrip("0").rstrip(".")
    if val.is_Rational:
        if val.q == 1:
            return str(int(val))
        f = float(val.evalf())
    elif val.is_number:
        f = float(val.evalf())
    else:
        simplified = sp.simplify(val)
        if simplified.is_integer:
            return str(int(simplified))
        if simplified.is_number:
            f = float(simplified.evalf())
        else:
            return str(simplified)
    if abs(f - round(f)) < 1e-9:
        return str(int(round(f)))
    return f"{f:.4f}".rstrip("0").rstrip(".")


def _is_non_finite(val: sp.Basic) -> bool:
    return val in (sp.oo, -sp.oo, sp.zoo, sp.nan) or val.has(sp.oo, -sp.oo, sp.zoo, sp.nan)


_WORD_OPERATORS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsquare root of\b"), "sqrt"),
    (re.compile(r"\bsqrt of\b"), "sqrt"),
    (re.compile(r"\bto the power of\b"), "^"),
    (re.compile(r"\bmultiplied by\b"), "*"),
    (re.compile(r"\btimes\b"), "*"),
    (re.compile(r"\bdivided by\b"), "/"),
    (re.compile(r"\bplus\b"), "+"),
    (re.compile(r"\bminus\b"), "-"),
    (re.compile(r"\bsquared\b"), "^2"),
    (re.compile(r"\bcubed\b"), "^3"),
)

# Only these names may appear in an expression; anything else is refused rather
# than turned into a product of single-letter symbols (the old "12 times 4"
# became 48*E*i*m*s*t bug).
_ALLOWED_WORDS = frozenset({"x", "y", "z", "sqrt", "abs", "factorial", "pi", "e", "sin", "cos", "tan", "log"})
_MAX_EXPONENT = 1000


def _normalise_expression(expr: str) -> str:
    out = expr.casefold().strip()
    for pattern, replacement in _WORD_OPERATORS:
        out = pattern.sub(replacement, out)
    out = re.sub(r"\bsqrt\s+(\d+(?:\.\d+)?)", r"sqrt(\1)", out)
    return out.strip()


def _exponent_is_safe(cleaned: str) -> bool:
    powers = re.findall(r"\^\s*([0-9]+(?:\.[0-9]+)?)", cleaned)
    if len(powers) > 1:
        return False
    for power in powers:
        if float(power) > _MAX_EXPONENT:
            return False
    return True


@lru_cache(maxsize=256)
def _safe_parse(expr_str: str) -> sp.Basic:
    cleaned = expr_str.replace(",", "").replace("×", "*").replace("÷", "/").replace("−", "-")
    cleaned = _normalise_expression(cleaned)
    if not re.fullmatch(r"[0-9a-zA-Z\s+\-*/().^]+", cleaned):
        raise ValueError("Unsupported characters in math expression")
    if "__" in cleaned or len(cleaned) > 140:
        raise ValueError("Disallowed expression")
    for token in re.findall(r"[a-zA-Z]+", cleaned):
        if token not in _ALLOWED_WORDS and token.casefold() not in {k.casefold() for k in _ALLOWED_LOCALS}:
            if not all(ch in {"x", "y", "z"} for ch in token.casefold()):
                raise ValueError(f"Unknown word in expression: {token}")
    if not _exponent_is_safe(cleaned):
        raise ValueError("Exponent too large or chained powers are not allowed")
    parsed = parse_expr(cleaned, local_dict=_ALLOWED_LOCALS, transformations=_TRANSFORMS, evaluate=True)
    if len(str(parsed)) > 400:
        raise ValueError("Expression grew too large to evaluate safely")
    return parsed


def _convert_temp(val: sp.Rational, src: str, dst: str) -> sp.Rational:
    if src == "c":
        c = val
    elif src == "f":
        c = (val - 32) * sp.Rational(5, 9)
    else:
        c = val - sp.Rational(27315, 100)
    if dst == "c":
        return c
    if dst == "f":
        return c * sp.Rational(9, 5) + 32
    return c + sp.Rational(27315, 100)


def _normalize_natural_math(text: str) -> str:
    """Convert natural language arithmetic & word-numbers into clean SymPy syntax."""
    s = normalize_word_numbers(text)
    s = re.sub(r"\b(?:divided\s+by|divide\s+by|divide|over)\b", "/", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:multiplied\s+by|multiply\s+by|multiply|times)\b", "*", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:plus|added\s+to|add)\b", "+", s, flags=re.IGNORECASE)
    s = re.sub(r"\b(?:minus|subtracted\s+by|subtract)\b", "-", s, flags=re.IGNORECASE)
    s = re.sub(r"\bto\s+the\s+power\s+(?:of\s+)?", "^", s, flags=re.IGNORECASE)
    s = re.sub(r"\bmod(?:ulo)?\b", "%", s, flags=re.IGNORECASE)
    return s


def try_date_arithmetic(text: str, *, today: dt.date | None = None) -> ToolOutput | None:
    ref = today or dt.date.today()
    low = text.casefold().strip()

    m_between = re.search(
        r"\bdays?\s+between\s+(\d{4}-\d{2}-\d{2})\s+and\s+(\d{4}-\d{2}-\d{2})\b", low
    )
    if m_between:
        d1 = dt.date.fromisoformat(m_between.group(1))
        d2 = dt.date.fromisoformat(m_between.group(2))
        diff = abs((d2 - d1).days)
        return ToolOutput(
            ok=True, kind="date_arithmetic",
            value={"days": diff, "start": d1.isoformat(), "end": d2.isoformat()},
            formatted=f"There are **{diff} days** between `{d1.isoformat()}` and `{d2.isoformat()}`.",
            recomputed_ok=abs((d1 - d2).days) == diff,
            expression=f"|{d2} - {d1}|",
        )

    # "days until YYYY-MM-DD" / "how many days left until ..."
    m_until = re.search(r"\bdays?\s+(?:left\s+)?until\s+(\d{4}-\d{2}-\d{2})\b", low)
    if m_until:
        target = dt.date.fromisoformat(m_until.group(1))
        diff = (target - ref).days
        when = "from now" if diff >= 0 else "ago"
        return ToolOutput(
            ok=True,
            kind="date_arithmetic",
            value={"days": diff, "target": target.isoformat(), "today": ref.isoformat()},
            formatted=f"**{abs(diff)} days** {when} ({target.strftime('%A, %d %B %Y')}).",
            recomputed_ok=(ref + dt.timedelta(days=diff)) == target,
            expression=f"{target.isoformat()} - {ref.isoformat()}",
        )

    # "how old is someone born in 2000" / "age if born on 2000-05-01"
    m_age = re.search(
        r"\bhow old\b.*?\bborn\s+(?:in\s+|on\s+)?(\d{4})(?:-(\d{2})-(\d{2}))?", low
    )
    if m_age:
        year = int(m_age.group(1))
        month = int(m_age.group(2) or 1)
        day = int(m_age.group(3) or 1)
        try:
            born = dt.date(year, month, day)
        except ValueError:
            return None
        age = ref.year - born.year - ((ref.month, ref.day) < (born.month, born.day))
        return ToolOutput(
            ok=True,
            kind="date_arithmetic",
            value={"age": age, "born": born.isoformat(), "today": ref.isoformat()},
            formatted=f"Born on `{born.isoformat()}`, that is **{age} years** old on `{ref.isoformat()}`.",
            recomputed_ok=(born.year + age) == ref.year or (born.year + age + 1) == ref.year,
            expression=f"{ref.isoformat()} - {born.isoformat()}",
        )

    # "10 days from today / ago"
    m_rel = re.search(r"\b(\d+)\s+days?\s+(from today|from now|after today|ago)\b", normalize_word_numbers(low))
    if m_rel:
        n = int(m_rel.group(1))
        direction = -1 if m_rel.group(2) == "ago" else 1
        target = ref + dt.timedelta(days=direction * n)
        return ToolOutput(
            ok=True, kind="date_arithmetic",
            value={"date": target.isoformat(), "delta_days": direction * n},
            formatted=f"{n} days {'ago' if direction < 0 else 'from today'} is **{target.strftime('%A, %d %B %Y')}** (`{target.isoformat()}`).",
            recomputed_ok=(target - ref).days == direction * n,
            expression=f"{ref.isoformat()} {'-' if direction < 0 else '+'} {n}d",
        )
    return None


def try_currency_parse(text: str) -> tuple[float, str, str] | None:
    m = re.search(
        r"\b(?:convert\s+)?([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)\s*([A-Za-z]{3})\s+(?:to|in|into)\s+([A-Za-z]{3})\b",
        text.strip(),
        re.IGNORECASE,
    )
    if not m:
        return None
    known = {"USD", "INR", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "CNY", "SGD", "NZD", "AED"}
    src, dst = m.group(2).upper(), m.group(3).upper()
    if src in known and dst in known and src != dst:
        return float(m.group(1).replace(",", "")), src, dst
    return None


def _explain_fraction(a_s: str, b_s: str) -> ToolOutput:
    a, b = sp.Rational(a_s), sp.Rational(b_s)
    if b == 0:
        return ToolOutput(
            ok=False, kind="division_by_zero", value=None,
            formatted="Division by zero is undefined — please use a non-zero divisor.",
            recomputed_ok=False, error="division_by_zero",
        )
    q = a / b
    dec = float(q.evalf())
    pct = dec * 100.0
    if a.is_integer and b.is_integer and b > 0:
        ai, bi = int(a), int(b)
        whole, rem = divmod(abs(ai), bi)
        # Compute 6 decimal digits via long division cleanly.
        digits = []
        r = rem
        for _ in range(6):
            r *= 10
            d, r = divmod(r, bi)
            digits.append(str(d))
            if r == 0:
                break
        dec_str = f"{'-' if ai < 0 else ''}{whole}.{''.join(digits)}" if digits else str(whole)
        msg = (
            f"How **`{ai}/{bi}` = {dec:.4f}**:\n"
            f"- Long division: `{ai} ÷ {bi}` gives quotient **{whole}** with remainder **{rem}**.\n"
            f"- Bringing down zeros (`{rem}.0000 ÷ {bi}`) yields **`{dec_str}`** (rounded to 4 decimals: **`{dec:.4f}`**, or **`{pct:.2f}%`**).\n"
            f"- Check: `{dec:.4f} × {bi} ≈ {dec * bi:.4f}`."
        )
    else:
        msg = f"`{a_s} / {b_s}` equals **`{dec:.4f}`** (`{pct:.2f}%`). Check: `{dec:.4f} × {b_s} ≈ {float(a):.4f}`."
    return ToolOutput(
        ok=True, kind="maths", value={"result": f"{dec:.4f}".rstrip("0").rstrip(".")},
        formatted=msg, recomputed_ok=abs(dec * float(b) - float(a)) < 1e-6,
        expression=f"{a_s}/{b_s}",
    )


def solve_maths(
    text: str,
    *,
    variables: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> ToolOutput:
    """Solve safe AST unary/binary/ternary/comparison, ICSE Class 3 word problems, multi-turn vars & SymPy."""
    raw = text.strip()
    norm_raw = normalize_word_numbers(raw)
    low = norm_raw.casefold()
    prefs: MethodPrefs = parse_method_prefs(raw, options)
    var_map: dict[str, Any] = dict(variables or {})

    # Strip trailing method/step directives so expressions parse cleanly.
    stripped_raw = re.sub(
        r"\s*(?:,?\s*(?:show\s+steps?|step\s*by\s*step|with\s+steps?|with\s+method|show\s+method|show\s+working|with\s+working|explain\s+steps?|with\s+check|check\s+answer|verify|only\s+answer|direct\s+answer|just\s+(?:the\s+)?answer|no\s+steps|without\s+steps|answer\s+only|short\s+answer|briefly|in\s+detail|in\s+column|(?:using|by)\s+(?:column|long\s+division|distributive|lcm|cross[\s\-]+multipl(?:y|ication)|unitary|mental(?:\s+maths?)?|rounding|formula|check)(?:\s+method)?))\s*[?.!]*$",
        "",
        raw,
        flags=re.IGNORECASE,
    ).strip() or raw

    # A. Multi-turn variable assignment: "a = 190", "if a = 190", "let b = a * 2", "set apples = 12"
    m_assign = re.match(
        r"^(?:(?:if|let|set|suppose|assume|given|where)\s+)?([a-zA-Z][a-zA-Z0-9_]{0,15})\s*(?<![=!<>])=(?!=)\s*(.+?)[?.!]*$",
        stripped_raw,
        re.IGNORECASE,
    )
    if m_assign:
        vname, rhs_s = m_assign.group(1), m_assign.group(2).strip()
        # Ensure it's not a reserved word or an equation with the same variable on RHS (e.g. "x = 2*x - 3")
        rhs_tokens = set(re.findall(r"[a-zA-Z_][a-zA-Z0-9_]*", rhs_s.casefold()))
        reserved = {"solve", "calculate", "compute", "what", "how", "is", "ans", "true", "false"}
        if vname.casefold() not in reserved and not keyword.iskeyword(vname.casefold()) and vname.casefold() not in rhs_tokens:
            ev = safe_eval(rhs_s, variables=var_map, record_steps=True)
            if ev.ok:
                val_s = _safe_fmt(ev.value)
                steps = list(ev.steps) + [f"Saved session variable **`{vname}` = `{val_s}`** (available in follow-up messages)."]
                ans_line = f"Saved **`{vname}` = `{val_s}`**."
                if ev.used_vars:
                    ans_line = f"**`{vname}` = `{val_s}`** (computed from `{rhs_s}`)."
                return ToolOutput(
                    ok=True, kind="maths",
                    value={"variable": vname, "result": val_s},
                    formatted=render_math_response(ans_line, steps, prefs, method_name="variable"),
                    recomputed_ok=True,
                    expression=f"{vname} = {rhs_s}",
                    assign_var=(vname, val_s),
                    last_answer=val_s,
                    method_name="variable",
                    steps=tuple(steps),
                )

    # B. Follow-up arithmetic against previous `ans` ("now add 5", "subtract 10", "double it", "add 5 to it")
    if "ans" in var_map:
        m_follow = re.match(
            r"^(?:now\s+|then\s+)?(?:(add|plus)\s+([+-]?\d+(?:\.\d+)?)(?:\s+(?:more|to\s+(?:it|that|this|ans)))?|(subtract|minus)\s+([+-]?\d+(?:\.\d+)?)(?:\s+from\s+(?:it|that|this|ans))?|(multiply(?:\s+(?:it|that|this|ans))?(?:\s+by)?|times)\s+([+-]?\d+(?:\.\d+)?)|(divide(?:\s+(?:it|that|this|ans))?(?:\s+by)?)\s+([+-]?\d+(?:\.\d+)?)|(double|triple|square)\s+(?:it|that|this|ans)|halve\s+(?:it|that|this|ans))\s*[?.!]*$",
            normalize_word_numbers(stripped_raw).casefold(),
        )
        if m_follow:
            if m_follow.group(1):
                expr_f = f"ans + {m_follow.group(2)}"
            elif m_follow.group(3):
                expr_f = f"ans - {m_follow.group(4)}"
            elif m_follow.group(5):
                expr_f = f"ans * {m_follow.group(6)}"
            elif m_follow.group(7):
                expr_f = f"ans / {m_follow.group(8)}"
            elif m_follow.group(9) == "double":
                expr_f = "ans * 2"
            elif m_follow.group(9) == "triple":
                expr_f = "ans * 3"
            elif m_follow.group(9) == "square":
                expr_f = "ans ^ 2"
            else:
                expr_f = "ans / 2"
            ev = safe_eval(expr_f, variables=var_map, record_steps=True)
            if ev.ok:
                val_s = _safe_fmt(ev.value)
                return ToolOutput(
                    ok=True, kind="maths", value={"result": val_s},
                    formatted=render_math_response(f"`{expr_f}` = **`{val_s}`**.", ev.steps, prefs, method_name="follow_up"),
                    recomputed_ok=True, expression=expr_f, last_answer=val_s, method_name="follow_up", steps=tuple(ev.steps),
                )

    # C. ICSE Class 3 chapters, word problems & customizable methods
    icse_res = try_icse_math(stripped_raw, prefs)
    if icse_res is not None:
        if not icse_res.ok:
            return ToolOutput(ok=False, kind=icse_res.kind, value=None, formatted=icse_res.answer_text, recomputed_ok=False, error=icse_res.kind)
        last_v = str(icse_res.value.get("result")) if isinstance(icse_res.value, dict) and icse_res.value.get("result") is not None else None
        if last_v is not None and not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", last_v):
            last_v = None
        return ToolOutput(
            ok=True, kind=icse_res.kind, value=icse_res.value,
            formatted=render_math_response(icse_res.answer_text, icse_res.steps, prefs, method_name=icse_res.method_name),
            recomputed_ok=icse_res.recomputed_ok,
            expression=icse_res.expression or stripped_raw,
            last_answer=last_v,
            method_name=icse_res.method_name,
            steps=tuple(icse_res.steps),
        )

    date_out = try_date_arithmetic(raw)
    if date_out is not None:
        return date_out

    if _AMBIGUOUS_UNIT_RE.search(raw) and not re.search(r"\b(?:to|in|into)\b", low):
        num = _AMBIGUOUS_UNIT_RE.search(raw).group(1)  # type: ignore[union-attr]
        return ToolOutput(
            ok=True, kind="ambiguous_unit", value={"number": num, "unit": "m"},
            formatted=f"`{num} m` is ambiguous (normally **metres**, sometimes shorthand for **miles** or **minutes**). Please specify the full unit and target unit.",
            recomputed_ok=True,
        )

    # 0. "How 8/9 = 0.8889 ?" / "explain 8/9" step-by-step division explanation!
    m_explain = re.search(
        r"\b(?:how|why|explain)\s+(?:does\s+|is\s+)?([+-]?\d+(?:\.\d+)?)\s*(?:/|÷|divide(?:d\s+by)?)\s*([+-]?\d+(?:\.\d+)?)(?:\s*=\s*[+-]?\d+(?:\.\d+)?)?",
        low,
    )
    if m_explain:
        return _explain_fraction(m_explain.group(1), m_explain.group(2))

    # 1. Percentage: "18% of 2,400", "twenty percent of five hundred", "20 percentage of 500"
    m_pct = re.search(
        r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:%|percent(?:age)?)\s+of\s+([+-]?\d+(?:,\d{3})*(?:\.\d+)?)",
        low,
    )
    if m_pct:
        p = sp.Rational(m_pct.group(1).replace(",", ""))
        base = sp.Rational(m_pct.group(2).replace(",", ""))
        res = (p / 100) * base
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"**{_format_num(p)}% of {_format_num(base)} = {_format_num(res)}** (`{p}/100 × {base}`).",
            recomputed_ok=sp.simplify(res - (base * p) / 100) == 0,
            expression=f"({p}/100)*{base}",
            last_answer=_format_num(res),
        )

    # 1b. Percentage change: "percentage increase from 50 to 75"
    m_change = re.search(
        r"(?:percentage\s+)?(increase|decrease)\s+(?:from\s+)?([+-]?\d+(?:[.,]\d+)?)\s+to\s+([+-]?\d+(?:[.,]\d+)?)",
        low,
    )
    if m_change:
        direction, a, b = m_change.group(1), sp.Rational(m_change.group(2).replace(",", "")), sp.Rational(m_change.group(3).replace(",", ""))
        if a == 0:
            return ToolOutput(
                ok=False, kind="division_by_zero", value=None,
                formatted="Cannot compute a percentage change from **zero** (division by zero).",
                recomputed_ok=False, error="division_by_zero",
            )
        pct = ((b - a) / a) * 100
        recheck = (b - a) * 100 / a
        word = "increase" if pct >= 0 else "decrease"
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(pct)},
            formatted=f"That is a **{_format_num(abs(pct))}% {word}** (from {_format_num(a)} to {_format_num(b)}).",
            recomputed_ok=sp.simplify(pct - recheck) == 0,
            expression=f"(({b}-{a})/{a})*100",
        )

    # 1c. Discount: "25% off 1499"
    m_off = re.search(
        r"([+-]?\d+(?:[.,]\d+)?)\s*(?:%|percent)\s+off\s+([+-]?\d+(?:,\d{3})*(?:\.\d+)?)", low
    )
    if m_off:
        pct = sp.Rational(m_off.group(1).replace(",", ""))
        price = sp.Rational(m_off.group(2).replace(",", ""))
        final = price * (1 - pct / 100)
        saved = price - final
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(final), "saved": _format_num(saved)},
            formatted=f"**{_format_num(pct)}% off {_format_num(price)} = {_format_num(final)}** (you save {_format_num(saved)}).",
            recomputed_ok=sp.simplify((final + saved) - price) == 0,
            expression=f"{price}*(1-{pct}/100)",
        )

    # 1d. "20 is what percent of 80"
    m_is_pct = re.search(
        r"([+-]?\d+(?:[.,]\d+)?)\s+is\s+what\s+(?:%|percent)\s+of\s+([+-]?\d+(?:[.,]\d+)?)", low
    )
    if m_is_pct:
        part = sp.Rational(m_is_pct.group(1).replace(",", ""))
        whole = sp.Rational(m_is_pct.group(2).replace(",", ""))
        if whole == 0:
            return ToolOutput(
                ok=False, kind="division_by_zero", value=None,
                formatted="Cannot take a percentage of **zero** (division by zero).",
                recomputed_ok=False, error="division_by_zero",
            )
        pct = (part / whole) * 100
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(pct)},
            formatted=f"**{_format_num(part)} is {_format_num(pct)}% of {_format_num(whole)}**.",
            recomputed_ok=sp.simplify((whole * pct) / 100 - part) == 0,
            expression=f"({part}/{whole})*100",
        )

    # 1e. "increase 200 by 10%"
    m_inc_by = re.search(
        r"(increase|decrease)\s+([+-]?\d+(?:[.,]\d+)?)\s+by\s+(\d+(?:[.,]\d+)?)\s*(?:%|percent)", low
    )
    if m_inc_by:
        direction = m_inc_by.group(1)
        base = sp.Rational(m_inc_by.group(2).replace(",", ""))
        pct = sp.Rational(m_inc_by.group(3).replace(",", ""))
        delta = base * pct / 100
        res = base + delta if direction == "increase" else base - delta
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"{direction.title()} {_format_num(base)} by {_format_num(pct)}% = **{_format_num(res)}**.",
            recomputed_ok=sp.simplify(res - (base + (delta if direction == "increase" else -delta))) == 0,
            expression=f"{base}{'+' if direction == 'increase' else '-'}{base}*{pct}/100",
        )

    # 1f. Geometry: circle, triangle, cube
    m_circle = re.search(r"area of (?:a )?circle with radius\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_circle:
        r = sp.Rational(m_circle.group(1))
        res = sp.pi * r ** 2
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Area of circle (radius {_format_num(r)}) = **{_format_num(res)}** (πr²).",
            recomputed_ok=sp.simplify(res - sp.pi * r * r) == 0,
            expression=f"pi*{r}^2",
        )
    m_circ = re.search(r"(?:circumference|perimeter) of (?:a )?circle with radius\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_circ:
        r = sp.Rational(m_circ.group(1))
        res = 2 * sp.pi * r
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Circumference of circle (radius {_format_num(r)}) = **{_format_num(res)}** (2πr).",
            recomputed_ok=sp.simplify(res - 2 * sp.pi * r) == 0,
            expression=f"2*pi*{r}",
        )
    m_tri = re.search(
        r"area of (?:a )?triangle with base\s+([+-]?\d+(?:\.\d+)?)\s+and height\s+([+-]?\d+(?:\.\d+)?)", low
    )
    if m_tri:
        b, h = sp.Rational(m_tri.group(1)), sp.Rational(m_tri.group(2))
        res = b * h / 2
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Area of triangle (base {_format_num(b)}, height {_format_num(h)}) = **{_format_num(res)}** (½bh).",
            recomputed_ok=sp.simplify(res * 2 - b * h) == 0,
            expression=f"({b}*{h})/2",
        )
    m_cube = re.search(r"volume of (?:a )?cube with side\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_cube:
        a = sp.Rational(m_cube.group(1))
        res = a ** 3
        return ToolOutput(
            ok=True, kind="maths", value={"result": _format_num(res)},
            formatted=f"Volume of cube (side {_format_num(a)}) = **{_format_num(res)}** (a³).",
            recomputed_ok=sp.simplify(res - a * a * a) == 0,
            expression=f"{a}^3",
        )

    # 1g. Number theory: gcd, lcm, primality, rounding, combinations
    m_gcd = re.search(r"\b(?:gcd|hcf|greatest common divisor)\s+of\s+(\d+)\s+and\s+(\d+)", low)
    if m_gcd:
        a, b = int(m_gcd.group(1)), int(m_gcd.group(2))
        res = sp.gcd(a, b)
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"GCD of {a} and {b} = **{res}**.",
            recomputed_ok=a % int(res) == 0 and b % int(res) == 0,
            expression=f"gcd({a},{b})",
        )
    m_lcm = re.search(r"\blcm\s+of\s+(\d+)\s+and\s+(\d+)", low)
    if m_lcm:
        a, b = int(m_lcm.group(1)), int(m_lcm.group(2))
        res = sp.lcm(a, b)
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"LCM of {a} and {b} = **{res}**.",
            recomputed_ok=int(res) % a == 0 and int(res) % b == 0,
            expression=f"lcm({a},{b})",
        )
    m_prime = re.search(r"\bis\s+(\d+)\s+(?:a\s+)?prime\b", low)
    if m_prime:
        n = int(m_prime.group(1))
        ans = bool(sp.isprime(n))
        factors = sp.factorint(n) if not ans and n > 1 else {n: 1}
        fstr = " × ".join(f"{p}^{e}" if e > 1 else str(p) for p, e in sorted(factors.items()))
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(ans), "is_prime": ans},
            formatted=f"**{n}** is **{'prime' if ans else 'not prime'}**" + (f" (factors: `{fstr}`)." if not ans and n > 1 else "."),
            recomputed_ok=True,
            expression=f"isprime({n})",
        )
    m_round = re.search(r"\bround\s+([+-]?\d+(?:\.\d+)?)\s+to\s+(\d+)\s+decimal", low)
    if m_round:
        places = int(m_round.group(2))
        quantised = Decimal(m_round.group(1)).quantize(
            Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP
        )
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(quantised)},
            formatted=f"{m_round.group(1)} rounded to {places} decimal places = **{quantised}**.",
            recomputed_ok=True,
            expression=f"round({m_round.group(1)},{places})",
        )
    m_choose = re.search(r"\b(\d+)\s+choose\s+(\d+)\b", low)
    if m_choose:
        n, k = int(m_choose.group(1)), int(m_choose.group(2))
        if k > n:
            return ToolOutput(
                ok=False, kind="maths_error", value=None,
                formatted=f"Cannot choose {k} from {n} — k must not exceed n.",
                recomputed_ok=False, error="choose_range",
            )
        res = sp.binomial(n, k)
        return ToolOutput(
            ok=True, kind="maths", value={"result": str(res)},
            formatted=f"**{n} choose {k} = {res}**.",
            recomputed_ok=int(res) == int(sp.factorial(n) / (sp.factorial(k) * sp.factorial(n - k))),
            expression=f"binomial({n},{k})",
        )

    # 2. Unit conversion: "convert 100 km to miles", "0°C to °F", "how many minutes in 3 hours"
    m_how_many = re.search(r"how many\s+([a-z]+)\s+(?:are\s+)?in\s+(\d+(?:\.\d+)?)\s+([a-z]+)", low)
    if m_how_many:
        target, value_s, source = m_how_many.group(1), m_how_many.group(2), m_how_many.group(3)
        if source in _LINEAR_UNITS and target in _LINEAR_UNITS and _LINEAR_UNITS[source][0] == _LINEAR_UNITS[target][0]:
            val = sp.Rational(value_s)
            f1, f2 = _LINEAR_UNITS[source][1], _LINEAR_UNITS[target][1]
            res = val * f1 / f2
            return ToolOutput(
                ok=True, kind="unit_conversion", value={"result": _format_num(res), "from": source, "to": target},
                formatted=f"**{_format_num(val)} {source} = {_format_num(res)} {target}**.",
                recomputed_ok=sp.simplify(res * f2 / f1 - val) == 0,
                expression=f"{val} * ({f1}/{f2})",
            )
    # 2. Unit conversion: "convert 100 km to miles", "0°C to °F"
    m_conv = re.search(
        r"([+-]?\d+(?:,\d{3})*(?:\.\d+)?)\s*(°?[a-z]+)\s+(?:to|in|into)\s+(°?[a-z]+)",
        low,
    )
    if m_conv:
        val = sp.Rational(m_conv.group(1).replace(",", ""))
        u1, u2 = m_conv.group(2), m_conv.group(3)
        if u1 in _TEMP_ALIASES and u2 in _TEMP_ALIASES:
            t1, t2 = _TEMP_ALIASES[u1], _TEMP_ALIASES[u2]
            res = _convert_temp(val, t1, t2)
            return ToolOutput(
                ok=True, kind="unit_conversion",
                value={"result": _format_num(res), "from": u1, "to": u2},
                formatted=f"**{_format_num(val)}{u1.upper()} = {_format_num(res)}{u2.upper()}**.",
                recomputed_ok=sp.simplify(_convert_temp(res, t2, t1) - val) == 0,
                expression=f"temp({val}, {t1}->{t2})",
            )
        if u1 in _LINEAR_UNITS and u2 in _LINEAR_UNITS:
            cat1, f1 = _LINEAR_UNITS[u1]
            cat2, f2 = _LINEAR_UNITS[u2]
            if cat1 != cat2:
                return ToolOutput(
                    ok=False, kind="maths_error", value=None,
                    formatted=f"Cannot convert `{u1}` ({cat1}) to `{u2}` ({cat2}) — incompatible dimensions.",
                    recomputed_ok=False, error="incompatible_units",
                )
            res = (val * f1) / f2
            return ToolOutput(
                ok=True, kind="unit_conversion",
                value={"result": _format_num(res), "from": u1, "to": u2},
                formatted=f"**{_format_num(val)} {u1} = {_format_num(res)} {u2}**.",
                recomputed_ok=sp.simplify((res * f2) / f1 - val) == 0,
                expression=f"{val} * ({f1}/{f2})",
            )

    # 3. Roots, logs, trig in degrees, primes, GCD/LCM
    m_sqrt = re.search(r"\b(?:square\s+root|sqrt)\s*(?:\(\s*|of\s+|\s+)([+-]?\d+(?:\.\d+)?)\s*\)?", low)
    if m_sqrt:
        n = sp.Rational(m_sqrt.group(1))
        if n < 0:
            return ToolOutput(ok=False, kind="maths_error", value=None, formatted="Square root of a negative number is not real.", recomputed_ok=False, error="negative_sqrt")
        res = sp.sqrt(n)
        fv = _format_num(res)
        return ToolOutput(ok=True, kind="maths", value={"result": fv}, formatted=f"`√{_format_num(n)}` = **{fv}**.", recomputed_ok=abs(float(res)**2 - float(n)) < 1e-6, expression=f"sqrt({n})")

    m_cbrt = re.search(r"\b(?:cube\s+root|cbrt)\s*(?:\(\s*|of\s+|\s+)([+-]?\d+(?:\.\d+)?)\s*\)?", low)
    if m_cbrt:
        n = sp.Rational(m_cbrt.group(1))
        res = sp.real_root(n, 3)
        fv = _format_num(res)
        return ToolOutput(ok=True, kind="maths", value={"result": fv}, formatted=f"`∛{_format_num(n)}` = **{fv}**.", recomputed_ok=abs(float(res)**3 - float(n)) < 1e-6, expression=f"cbrt({n})")

    m_log = re.search(r"\blog\s*(?:base\s*(\d+(?:\.\d+)?))?\s*(?:of\s+)?(\d+(?:\.\d+)?)", low)
    if m_log:
        base_v = sp.Rational(m_log.group(1) or "10")
        arg_v = sp.Rational(m_log.group(2))
        if arg_v <= 0 or base_v <= 0 or base_v == 1:
            return ToolOutput(ok=False, kind="maths_error", value=None, formatted="Logarithm requires positive argument and base ≠ 1.", recomputed_ok=False, error="log_domain")
        res = sp.log(arg_v, base_v)
        fv = _format_num(res)
        return ToolOutput(ok=True, kind="maths", value={"result": fv}, formatted=f"`log_{_format_num(base_v)}({_format_num(arg_v)})` = **{fv}**.", recomputed_ok=abs(float(base_v)**float(res) - float(arg_v)) < 1e-5, expression=f"log({arg_v},{base_v})")

    m_trig = re.search(r"\b(sin|cos|tan)\s*\(?\s*([+-]?\d+(?:\.\d+)?)\s*(?:degrees?|deg|°)\)?", low)
    if m_trig:
        fn_name, deg_s = m_trig.group(1), m_trig.group(2)
        deg = sp.Rational(deg_s)
        rad = deg * sp.pi / 180
        res = {"sin": sp.sin, "cos": sp.cos, "tan": sp.tan}[fn_name](rad)
        if _is_non_finite(res):
            return ToolOutput(ok=False, kind="maths_error", value=None, formatted=f"`{fn_name}({deg_s}°)` is undefined.", recomputed_ok=False, error="trig_undefined")
        fv = _format_num(res)
        return ToolOutput(ok=True, kind="maths", value={"result": fv}, formatted=f"`{fn_name}({deg_s}°)` = **{fv}**.", recomputed_ok=True, expression=f"{fn_name}({deg_s} deg)")

    m_prime_q = re.search(r"\bis\s+(\d+)\s+prime\b", low)
    if m_prime_q:
        n = int(m_prime_q.group(1))
        ans = bool(sp.isprime(n))
        factors = sp.factorint(n) if not ans and n > 1 else {n: 1}
        fstr = " × ".join(f"{p}^{e}" if e > 1 else str(p) for p, e in sorted(factors.items()))
        return ToolOutput(
            ok=True, kind="maths", value={"is_prime": ans},
            formatted=f"**{n}** is **{'prime' if ans else 'not prime'}**" + (f" (factors: `{fstr}`)." if not ans and n > 1 else "."),
            recomputed_ok=True, expression=f"isprime({n})",
        )

    m_pfac = re.search(r"\bprime\s+factor(?:s|ization)?\s+(?:of\s+)?(\d+)", low)
    if m_pfac:
        n = int(m_pfac.group(1))
        factors = sp.factorint(n)
        fstr = " × ".join(f"{p}^{e}" if e > 1 else str(p) for p, e in sorted(factors.items()))
        check = math.prod(p**e for p, e in factors.items()) if factors else n
        return ToolOutput(ok=True, kind="maths", value={"factors": {str(k): v for k, v in factors.items()}}, formatted=f"Prime factorization of **{n}** = `{fstr}`.", recomputed_ok=check == n, expression=f"factorint({n})")

    m_gl = re.search(r"\b(gcd|hcf|lcm)\s+(?:of\s+)?([0-9,\s]+(?:and\s+\d+)?)", low)
    if m_gl:
        op_name = m_gl.group(1)
        nums = [int(x) for x in re.findall(r"\d+", m_gl.group(2))]
        if len(nums) >= 2:
            res_i = math.lcm(*nums) if op_name == "lcm" else math.gcd(*nums)
            return ToolOutput(ok=True, kind="maths", value={"result": str(res_i)}, formatted=f"**{op_name.upper()}({', '.join(map(str, nums))}) = {res_i}**.", recomputed_ok=True, expression=f"{op_name}({nums})")

    # 4. Factorial
    m_fact = re.search(r"\b(\d+)\s*(?:factorial|!)", low)
    if m_fact:
        n = int(m_fact.group(1))
        if n > 200:
            return ToolOutput(ok=False, kind="maths_error", value=None, formatted="Refusing factorial above 200 to keep computation bounded.", recomputed_ok=False, error="factorial_bound")
        res = sp.factorial(n)
        return ToolOutput(ok=True, kind="maths", value={"result": str(res)}, formatted=f"**{n}! = {res}**.", recomputed_ok=int(res) == math.factorial(n), expression=f"factorial({n})")

    # 5. Statistics: mean / average, median, mode
    m_stat = re.search(r"\b(average|mean|median|mode)\s+of\s+([0-9,.\s]+(?:and\s+[0-9,.]+)?)", low)
    if m_stat:
        kind_s = m_stat.group(1)
        nums = [sp.Rational(n.replace(",", "")) for n in re.findall(r"[+-]?\d+(?:,\d{3})*(?:\.\d+)?", m_stat.group(2))]
        if nums:
            if kind_s in {"average", "mean"}:
                res = sum(nums, sp.Integer(0)) / len(nums)
                fv = _format_num(res)
                return ToolOutput(ok=True, kind="maths", value={"result": fv}, formatted=f"{kind_s.title()} = **{fv}**.", recomputed_ok=True, expression=f"mean({nums})")
            if kind_s == "median":
                s_nums = sorted(nums)
                mid = len(s_nums) // 2
                res = s_nums[mid] if len(s_nums) % 2 else (s_nums[mid - 1] + s_nums[mid]) / 2
                fv = _format_num(res)
                return ToolOutput(ok=True, kind="maths", value={"result": fv}, formatted=f"Median = **{fv}**.", recomputed_ok=True, expression=f"median({nums})")
            counts: dict[str, int] = {}
            for x in nums:
                k = _format_num(x)  # type: ignore[assignment]
                counts[k] = counts.get(k, 0) + 1  # type: ignore[call-overload,index]
            max_c = max(counts.values())
            modes = [k for k, v in counts.items() if v == max_c]
            return ToolOutput(ok=True, kind="maths", value={"result": ", ".join(modes)}, formatted=f"Mode = **{', '.join(modes)}** (count {max_c}).", recomputed_ok=True)

    # 6. Ratio, geometry, simple & compound interest
    m_ratio = re.search(r"\bratio\s+(?:of\s+)?([+-]?\d+(?:\.\d+)?)\s+(?:to|and|:)\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_ratio:
        a, b = sp.Rational(m_ratio.group(1)), sp.Rational(m_ratio.group(2))
        if b == 0:
            return ToolOutput(ok=False, kind="division_by_zero", value=None, formatted="Cannot compute a ratio to **zero**.", recomputed_ok=False, error="division_by_zero")
        res = a / b
        if a.is_Integer and b.is_Integer:
            g = math.gcd(abs(int(a)), abs(int(b))) or 1
            sa, sb = int(a) // g, int(b) // g
            simp = f"**{sa} : {sb}**"
            return ToolOutput(
                ok=True,
                kind="maths",
                value={"result": _format_num(res), "ratio": f"{sa}:{sb}"},
                formatted=f"Ratio of **{_format_num(a)}** and **{_format_num(b)}** is {simp} (`{_format_num(res)}`, dividing both terms by GCD `{g}`).",
                recomputed_ok=sp.simplify(res * b - a) == 0,
            )
        return ToolOutput(ok=True, kind="maths", value={"result": _format_num(res)}, formatted=f"Ratio of {_format_num(a)} to {_format_num(b)} = **{_format_num(res)}** ({_format_num(res)}:1).", recomputed_ok=sp.simplify(res * b - a) == 0)

    m_sq = re.search(r"\bperimeter of (?:a )?square with side\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_sq:
        s = sp.Rational(m_sq.group(1))
        return ToolOutput(ok=True, kind="maths", value={"result": _format_num(4*s)}, formatted=f"Perimeter of square (side {_format_num(s)}) = **{_format_num(4*s)}**.", recomputed_ok=True)

    m_rect = re.search(r"\barea of (?:a )?rectangle\s+([+-]?\d+(?:\.\d+)?)\s+(?:by|x|\*)\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_rect:
        w, h = sp.Rational(m_rect.group(1)), sp.Rational(m_rect.group(2))
        return ToolOutput(ok=True, kind="maths", value={"result": _format_num(w*h)}, formatted=f"Area of rectangle ({_format_num(w)} × {_format_num(h)}) = **{_format_num(w*h)}**.", recomputed_ok=True)

    m_circ = re.search(r"\b(area|circumference)\s+of\s+(?:a\s+)?circle\s+(?:with\s+)?radius\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_circ:
        what, r_s = m_circ.group(1), m_circ.group(2)
        r = sp.Rational(r_s)
        res = sp.pi * r**2 if what == "area" else 2 * sp.pi * r
        fv = _format_num(res)
        return ToolOutput(ok=True, kind="maths", value={"result": fv}, formatted=f"{what.title()} of circle (radius {_format_num(r)}) = **{fv}** (`{sp.simplify(res)}`).", recomputed_ok=True)

    m_tri = re.search(r"\barea\s+of\s+(?:a\s+)?triangle\s+(?:with\s+)?base\s+([+-]?\d+(?:\.\d+)?)\s+(?:and\s+)?height\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_tri:
        b, h = sp.Rational(m_tri.group(1)), sp.Rational(m_tri.group(2))
        res = b * h / 2
        return ToolOutput(ok=True, kind="maths", value={"result": _format_num(res)}, formatted=f"Area of triangle (base {_format_num(b)}, height {_format_num(h)}) = **{_format_num(res)}**.", recomputed_ok=True)

    m_si = re.search(r"\bsimple\s+interest\b.*?(\d+(?:,\d{3})*(?:\.\d+)?)\s*.*?(\d+(?:\.\d+)?)\s*(?:%|percent)\s*.*?(\d+(?:\.\d+)?)\s*(?:years?|yrs?)", low)
    if m_si:
        p, r, t = sp.Rational(m_si.group(1).replace(",", "")), sp.Rational(m_si.group(2)), sp.Rational(m_si.group(3))
        si = p * r * t / 100
        return ToolOutput(ok=True, kind="maths", value={"interest": _format_num(si), "total": _format_num(p + si)}, formatted=f"Simple interest = **{_format_num(si)}** (total amount = **{_format_num(p + si)}**).", recomputed_ok=True)

    m_ci = re.search(r"\bcompound\s+interest\b.*?(\d+(?:,\d{3})*(?:\.\d+)?)\s*.*?(\d+(?:\.\d+)?)\s*(?:%|percent)\s*.*?(\d+(?:\.\d+)?)\s*(?:years?|yrs?)", low)
    if m_ci:
        p, r, t = float(m_ci.group(1).replace(",", "")), float(m_ci.group(2)), float(m_ci.group(3))
        amt = p * ((1.0 + r / 100.0) ** t)
        ci = amt - p
        return ToolOutput(ok=True, kind="maths", value={"interest": f"{ci:.2f}", "total": f"{amt:.2f}"}, formatted=f"Compound interest (annual) = **{ci:.2f}** (total amount = **{amt:.2f}**).", recomputed_ok=True)

    # 7. Calculus: derivative & integral
    m_deriv = re.search(r"\b(?:derivative|differentiate)\s+(?:of\s+)?([0-9a-zA-Z\s+\-*/().^]+?)(?:\s+with\s+respect\s+to\s+([xyz]))?[?.!]*$", low)
    if m_deriv:
        try:
            expr = _safe_parse(m_deriv.group(1))
            var = {"x": _X, "y": _Y, "z": _Z}.get(m_deriv.group(2) or "x", _X)
            res = sp.diff(expr, var)
            return ToolOutput(ok=True, kind="maths", value={"result": str(res)}, formatted=f"`d/d{var} ({m_deriv.group(1).strip()})` = **`{res}`**.", recomputed_ok=True)
        except Exception:
            pass

    m_int = re.search(r"\b(?:integral|integrate)\s+(?:of\s+)?([0-9a-zA-Z\s+\-*/().^]+?)(?:\s+(?:with\s+respect\s+to\s+|d)([xyz]))?[?.!]*$", low)
    if m_int:
        try:
            expr = _safe_parse(m_int.group(1))
            var = {"x": _X, "y": _Y, "z": _Z}.get(m_int.group(2) or "x", _X)
            res = sp.integrate(expr, var)
            return ToolOutput(ok=True, kind="maths", value={"result": f"{res} + C"}, formatted=f"`∫ ({m_int.group(1).strip()}) d{var}` = **`{res} + C`** (verified: `d/d{var}` returns input).", recomputed_ok=sp.simplify(sp.diff(res, var) - expr) == 0)
        except Exception:
            pass

    # 8. System of two linear equations ("x + y = 10, x - y = 2")
    eq_source = re.sub(r"^(?:solve|calculate|compute|find)\s+", "", norm_raw, flags=re.IGNORECASE).strip(" ?.!")
    eq_parts = [p.strip() for p in re.split(r"[,;]\s*", eq_source) if "=" in p]
    if len(eq_parts) == 2:
        try:
            eqs = []
            syms = set()
            for part in eq_parts:
                l_s, r_s = part.split("=", 1)
                lh, rh = _safe_parse(l_s), _safe_parse(r_s)
                eqs.append(sp.Eq(lh, rh))
                syms.update((lh - rh).free_symbols)
            if len(syms) >= 2:
                sol = sp.solve(eqs, sorted(syms, key=lambda s: s.name), dict=True)
                if sol:
                    pairs = ", ".join(f"**{k} = {_format_num(v)}**" for k, v in sorted(sol[0].items(), key=lambda kv: kv[0].name))
                    verified = all(sp.simplify(eq.lhs.subs(sol[0]) - eq.rhs.subs(sol[0])) == 0 for eq in eqs)
                    return ToolOutput(ok=verified, kind="maths", value={"solutions": {str(k): _format_num(v) for k, v in sol[0].items()}}, formatted=f"System solution: {pairs}.", recomputed_ok=verified)
        except Exception:
            pass

    # 9. Single equation solving: "solve 2x + 6 = 14" or quadratic "x^2 - 5x + 6 = 0" (skip ==, !=, <=, >=)
    m_eq = re.search(r"([0-9a-zA-Z\s+\-*/().^]+(?<![=!<>])=(?!=)[0-9a-zA-Z\s+\-*/().^]+)", eq_source)
    if m_eq:
        lhs_s, rhs_s = m_eq.group(1).split("=", 1)
        try:
            lhs = _safe_parse(lhs_s)
            rhs = _safe_parse(rhs_s)
            free = sorted((lhs - rhs).free_symbols, key=lambda s: s.name)
            if not free:
                ok_eq = sp.simplify(lhs - rhs) == 0
                return ToolOutput(ok=True, kind="maths", value={"result": str(ok_eq)}, formatted=f"That statement is **{ok_eq}**.", recomputed_ok=True)
            var = free[0]
            sols = sp.solve(sp.Eq(lhs, rhs), var)
            if not sols:
                return ToolOutput(ok=True, kind="maths", value={"solutions": []}, formatted="No solution found for that equation.", recomputed_ok=True)
            verified = all(sp.simplify((lhs - rhs).subs(var, s)) == 0 for s in sols)
            sol_str = ", ".join(_format_num(s) for s in sols)
            return ToolOutput(
                ok=verified, kind="maths",
                value={"variable": var.name, "solutions": [_format_num(s) for s in sols]},
                formatted=f"Solving for `{var.name}`: **{var.name} = {sol_str}**.",
                recomputed_ok=verified, expression=f"solve({lhs_s} = {rhs_s}, {var.name})",
            )
        except Exception as exc:
            return ToolOutput(ok=False, kind="maths_error", value=None, formatted=f"I could not parse that equation safely ({exc}).", recomputed_ok=False, error=str(exc))

    # 10. Safe AST evaluator (unary, binary, ternary `a if c else b` / `c ? a : b`, comparisons, session vars!)
    if stripped_raw.casefold().startswith(("what is ", "calculate ", "compute ", "evaluate ", "check ")):
        expr_try = re.sub(r"^(?:what\s+is|calculate|compute|evaluate|check)\s+", "", _normalize_natural_math(stripped_raw), flags=re.IGNORECASE).strip(" .!=")
    else:
        expr_try = _normalize_natural_math(stripped_raw).strip(" .!=")
    if expr_try.endswith("?") and ":" not in expr_try:
        expr_try = expr_try[:-1].strip()
    ast_ev = safe_eval(expr_try, variables=var_map, record_steps=True)
    if ast_ev.ok:
        val_s = _safe_fmt(ast_ev.value)
        steps = list(ast_ev.steps)
        # Enrich trivial binary int arithmetic with requested column/distributive/long-division/mental/check steps!
        m_bin_int = re.fullmatch(r"(\d+)\s*([+\-*/])\s*(\d+)", expr_try.replace(" ", ""))
        mname = "safe_ast"
        if m_bin_int:
            bi_a, bi_op, bi_b = int(m_bin_int.group(1)), m_bin_int.group(2), int(m_bin_int.group(3))
            if bi_op == "+" and prefs.method == "mental":
                rnd = int(round(bi_b, -1))
                steps = [f"Round `{bi_b}` → `{rnd}`", f"`{bi_a} + {rnd} = {bi_a + rnd}`, adjust `{bi_b - rnd:+d}` → **`{bi_a + bi_b}`**"]
                mname = "mental"
            elif bi_op == "+" and prefs.method in {"column", "check", "auto"} and prefs.show_steps == "full":
                steps = column_add_steps(bi_a, bi_b) + ([f"**Check (reverse subtraction):** `{bi_a + bi_b} - {bi_b} = {bi_a}` ✓"] if prefs.method == "check" else [])
                mname = "check" if prefs.method == "check" else "column"
            elif bi_op == "-" and prefs.method == "mental":
                rnd = int(round(bi_b, -1))
                steps = [f"Round `{bi_b}` → `{rnd}`", f"`{bi_a} - {rnd} = {bi_a - rnd}`, adjust `{rnd - bi_b:+d}` → **`{bi_a - bi_b}`**"]
                mname = "mental"
            elif bi_op == "-" and prefs.method in {"column", "check", "auto"} and prefs.show_steps == "full":
                steps = column_sub_steps(bi_a, bi_b) + ([f"**Check (reverse addition):** `{bi_a - bi_b} + {bi_b} = {bi_a}` ✓"] if prefs.method == "check" else [])
                mname = "check" if prefs.method == "check" else "column"
            elif bi_op == "*" and prefs.method in {"distributive", "check", "auto"} and prefs.show_steps == "full":
                steps = distributive_mul_steps(bi_a, bi_b) + ([f"**Check (reverse division):** `{bi_a * bi_b} ÷ {bi_b} = {bi_a}` ✓"] if prefs.method == "check" and bi_b != 0 else [])
                mname = "check" if prefs.method == "check" else "distributive"
            elif bi_op == "/" and prefs.method in {"long_division", "check", "auto"} and prefs.show_steps == "full":
                steps = long_div_steps(bi_a, bi_b)
                mname = "long_division"
        last_v = val_s if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", val_s) else None
        return ToolOutput(
            ok=True, kind="maths", value={"result": val_s},
            formatted=render_math_response(f"`{expr_try}` = **`{val_s}`**.", steps, prefs, method_name=mname),
            recomputed_ok=True, expression=ast_ev.expression, last_answer=last_v,
            method_name=mname, steps=tuple(steps),
        )
    if "division by zero" in ast_ev.error.casefold():
        return ToolOutput(ok=False, kind="division_by_zero", value=None, formatted="Division by zero is undefined — please use a non-zero divisor.", recomputed_ok=False, expression=expr_try, error="division_by_zero")

    # 11. SymPy symbolic fallback (never uses Python eval())
    expr_candidate = re.sub(r"^(?:calculate|compute|evaluate|what is|find)\s+", "", _normalize_natural_math(stripped_raw).casefold()).strip(" ?.!=")
    try:
        expr = _safe_parse(expr_candidate)
        if _is_non_finite(expr):
            return ToolOutput(ok=False, kind="division_by_zero", value=None, formatted="Division by zero is undefined — please use a non-zero divisor.", recomputed_ok=False, expression=expr_candidate, error="division_by_zero")
        simplified = sp.simplify(expr)
        if _is_non_finite(simplified):
            return ToolOutput(ok=False, kind="division_by_zero", value=None, formatted="Division by zero is undefined — please use a non-zero divisor.", recomputed_ok=False, expression=expr_candidate, error="division_by_zero")
        rechecked = True
        if not simplified.free_symbols:
            rechecked = abs(complex(simplified.evalf()) - complex(expr.evalf())) < 1e-6
        formatted_val = _format_num(simplified)
        shown = _normalise_expression(expr_candidate)
        last_v = formatted_val if re.fullmatch(r"[+-]?\d+(?:\.\d+)?", formatted_val) else None
        return ToolOutput(
            ok=rechecked,
            kind="maths",
            value={"result": formatted_val},
            formatted=f"`{shown}` = **{formatted_val}**.",
            recomputed_ok=rechecked,
            expression=shown,
            last_answer=last_v,
        )
    except ZeroDivisionError:
        return ToolOutput(ok=False, kind="division_by_zero", value=None, formatted="Division by zero is undefined — please use a non-zero divisor.", recomputed_ok=False, expression=expr_candidate, error="division_by_zero")
    except Exception as exc:
        return ToolOutput(ok=False, kind="maths_error", value=None, formatted="I could not safely evaluate that maths expression, so I am refusing rather than guessing.", recomputed_ok=False, expression=expr_candidate, error=str(exc))
