"""Structured Maths, Word-Problem Solver & Customizable Methods/Steps.

Covers:
1. Place value, face value, expanded/standard form, number words, successor/predecessor,
   odd/even, rounding (10/100/1000), skip counting, ordering, largest/smallest from digits.
2. Roman numerals (I..MMMCMXCIX <-> integer, plus Roman arithmetic).
3. Addition/Subtraction/Multiplication/Division verbs & multi-step word problems
   ("add", "subtract", "what left", "how many apples", "share equally", unitary method).
4. Fractions (add/sub, compare via LCM or cross-multiply, simplify, equivalent, fraction of N,
   numerator/denominator).
5. Money (rupees/paise conversion, addition, subtraction, change left, cost of N items).
6. Time & Calendar (hours/minutes/seconds, AM/PM clock arithmetic & duration, days/weeks/months/years, leap year).
7. Measurement compound units (km/m/cm/mm, kg/g, L/ml).
8. Geometry, 2D/3D shape properties (sides/corners/faces/edges/vertices) & arithmetic number patterns.
9. Comparisons & sorting (`is 15 greater than 12`, `which is bigger`, `smallest/largest`).
10. Customizable methods: `column`, `long_division`, `distributive`, `lcm`, `cross_multiply`,
    `unitary`, `formula`, `mental`, `check`, plus `show_steps="full"|"none"|"auto"`.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from assistant.nlp.numbers import normalize_word_numbers

_ONES = ("", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
         "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
         "seventeen", "eighteen", "nineteen")
_TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")

_ROMAN_VALS = (("M", 1000), ("CM", 900), ("D", 500), ("CD", 400), ("C", 100), ("XC", 90),
               ("L", 50), ("XL", 40), ("X", 10), ("IX", 9), ("V", 5), ("IV", 4), ("I", 1))
_ROMAN_MAP = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}

_SHAPES_2D: dict[str, dict[str, int | str]] = {
    "triangle": {"sides": 3, "corners": 3, "note": "3 straight sides and 3 corners (vertices)"},
    "square": {"sides": 4, "corners": 4, "note": "4 equal sides and 4 right-angle corners"},
    "rectangle": {"sides": 4, "corners": 4, "note": "4 sides (opposite sides equal) and 4 right-angle corners"},
    "pentagon": {"sides": 5, "corners": 5, "note": "5 sides and 5 corners"},
    "hexagon": {"sides": 6, "corners": 6, "note": "6 sides and 6 corners"},
    "heptagon": {"sides": 7, "corners": 7, "note": "7 sides and 7 corners"},
    "octagon": {"sides": 8, "corners": 8, "note": "8 sides and 8 corners"},
    "circle": {"sides": 0, "corners": 0, "note": "1 curved boundary, 0 straight sides, and 0 corners"},
}
_SHAPES_3D: dict[str, dict[str, int]] = {
    "cube": {"faces": 6, "edges": 12, "vertices": 8},
    "cuboid": {"faces": 6, "edges": 12, "vertices": 8},
    "sphere": {"faces": 1, "edges": 0, "vertices": 0},
    "cylinder": {"faces": 3, "edges": 2, "vertices": 0},
    "cone": {"faces": 2, "edges": 1, "vertices": 1},
    "pyramid": {"faces": 5, "edges": 8, "vertices": 5},
    "prism": {"faces": 5, "edges": 9, "vertices": 6},
}


@dataclass(frozen=True)
class MethodPrefs:
    show_steps: str  # "auto", "full", "none"
    method: str  # "auto", "column", "long_division", "distributive", "lcm", "cross_multiply", "unitary", "mental", "formula", "check"


@dataclass(frozen=True)
class MathsResult:
    ok: bool
    kind: str
    value: Any
    answer_text: str
    steps: list[str]
    method_name: str = "standard"
    expression: str = ""
    recomputed_ok: bool = True


def parse_method_prefs(text: str, options: dict[str, Any] | None = None) -> MethodPrefs:
    opts = options or {}
    low = text.casefold()
    show = "auto"
    if opts.get("show_steps") is True:
        show = "full"
    elif opts.get("show_steps") is False:
        show = "none"
    elif re.search(r"\b(?:only\s+answer|direct\s+answer|just\s+(?:the\s+)?answer|no\s+steps|without\s+steps|answer\s+only|short\s+answer)\b", low):
        show = "none"
    elif re.search(r"\b(?:show\s+steps?|step\s*by\s*step|with\s+steps?|show\s+method|with\s+method|explain|working|how\s+to\s+solve|in\s+detail|using\s+(?:column|long\s+division|distributive|lcm|cross|unitary|mental|formula))\b", low):
        show = "full"

    method = str(opts.get("method") or "auto").casefold()
    if method == "auto":
        for name, pat in (
            ("column", r"\b(?:column(?:\s+method)?|vertical(?:\s+method)?|carry|borrow)\b"),
            ("long_division", r"\blong\s+division\b"),
            ("distributive", r"\b(?:distributive|split(?:ting)?|expand(?:ed)?\s+method)\b"),
            ("cross_multiply", r"\bcross[\s\-]+multipl(?:y|ication)\b"),
            ("lcm", r"\b(?:lcm\s+method|common\s+denominator)\b"),
            ("unitary", r"\bunitary(?:\s+method)?\b"),
            ("mental", r"\b(?:mental(?:\s+math(?:s)?|\s+method)?|rounding\s+method)\b"),
            ("formula", r"\bformula(?:\s+method)?\b"),
            ("check", r"\b(?:with\s+check|verify|check\s+answer)\b"),
        ):
            if re.search(pat, low):
                method = name
                if show == "auto":
                    show = "full"
                break
    return MethodPrefs(show_steps=show, method=method)


def render_math_response(answer_text: str, steps: list[str], prefs: MethodPrefs, *, method_name: str = "") -> str:
    if prefs.show_steps == "none" or not steps:
        return answer_text
    if prefs.show_steps == "auto" and len(steps) > 4:
        steps = steps[:4]
    header = f"**Method (`{method_name}`):**" if method_name and method_name != "standard" else "**Steps:**"
    return f"{answer_text}\n\n{header}\n" + "\n".join(f"- {s}" for s in steps)


def number_to_words(n: int) -> str:
    if n < 0:
        return "minus " + number_to_words(-n)
    if n == 0:
        return "zero"
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f" {number_to_words(n % 10)}" if n % 10 else "")
    if n < 1000:
        return f"{_ONES[n // 100]} hundred" + (f" {number_to_words(n % 100)}" if n % 100 else "")
    if n < 100000:
        return f"{number_to_words(n // 1000)} thousand" + (f" {number_to_words(n % 1000)}" if n % 1000 else "")
    if n < 10000000:
        return f"{number_to_words(n // 100000)} lakh" + (f" {number_to_words(n % 100000)}" if n % 100000 else "")
    return str(n)


def int_to_roman(n: int) -> str:
    if not (1 <= n <= 3999):
        raise ValueError("Roman numerals support 1 to 3999.")
    out: list[str] = []
    rem = n
    for sym, val in _ROMAN_VALS:
        cnt, rem = divmod(rem, val)
        out.append(sym * cnt)
    return "".join(out)


def roman_to_int(s: str) -> int | None:
    clean = s.strip().upper()
    if not clean or not re.fullmatch(r"[IVXLCDM]+", clean):
        return None
    total = 0
    prev = 0
    for ch in reversed(clean):
        val = _ROMAN_MAP[ch]
        if val < prev:
            total -= val
        else:
            total += val
            prev = val
    # Reject invalid repetitions like IIII or VX by round-tripping.
    try:
        if int_to_roman(total) != clean:
            return None
    except ValueError:
        return None
    return total


def column_add_steps(a: int, b: int) -> list[str]:
    places = ("ones", "tens", "hundreds", "thousands", "ten-thousands")
    sa, sb = str(a)[::-1], str(b)[::-1]
    max_len = max(len(sa), len(sb))
    carry = 0
    steps = [f"Align `{a}` and `{b}` by place value:"]
    for i in range(max_len):
        da = int(sa[i]) if i < len(sa) else 0
        db = int(sb[i]) if i < len(sb) else 0
        s = da + db + carry
        digit = s % 10
        new_carry = s // 10
        p = places[i] if i < len(places) else f"10^{i}"
        if carry:
            steps.append(f"**{p.title()}**: `{da} + {db} + {carry} (carry)` = `{s}` → write **{digit}**, carry **{new_carry}**")
        else:
            steps.append(f"**{p.title()}**: `{da} + {db}` = `{s}` → write **{digit}**, carry **{new_carry}**")
        carry = new_carry
    if carry:
        steps.append(f"Bring down final carry **{carry}** → result **`{a + b}`**.")
    else:
        steps.append(f"Combine digits → result **`{a + b}`**.")
    return steps


def column_sub_steps(a: int, b: int) -> list[str]:
    if a < b:
        return [f"`{a} < {b}`, so compute `-({b} - {a})` = **`{a - b}`**."]
    places = ("ones", "tens", "hundreds", "thousands", "ten-thousands")
    sa, sb = str(a)[::-1], str(b)[::-1]
    borrow = 0
    steps = [f"Align `{a}` over `{b}` by place value:"]
    for i in range(len(sa)):
        da = int(sa[i]) - borrow
        db = int(sb[i]) if i < len(sb) else 0
        p = places[i] if i < len(places) else f"10^{i}"
        if da < db:
            steps.append(f"**{p.title()}**: borrow 1 from next place → `({da + 10}) - {db}` = **{da + 10 - db}**")
            borrow = 1
        else:
            steps.append(f"**{p.title()}**: `{da} - {db}` = **{da - db}**")
            borrow = 0
    steps.append(f"Combine digits → result **`{a - b}`**.")
    return steps


def distributive_mul_steps(a: int, b: int) -> list[str]:
    # Split the larger 2-digit+ factor into place values.
    big, small = (a, b) if abs(a) >= abs(b) else (b, a)
    if abs(big) < 10:
        return [f"Direct multiplication: `{a} × {b}` = **`{a * b}`**."]
    parts = []
    s_big = str(abs(big))
    for idx, ch in enumerate(s_big):
        d = int(ch)
        if d:
            parts.append(d * (10 ** (len(s_big) - 1 - idx)))
    sign = -1 if big < 0 else 1
    parts_str = " + ".join(str(p) for p in parts)
    prods = [sign * p * small for p in parts]
    prod_str = " + ".join(str(x) for x in prods)
    return [
        f"Split `{big}` = `({parts_str})`",
        f"Multiply each part by `{small}`: `({parts_str}) × {small}`",
        f"Partial products: `{prod_str}` = **`{a * b}`**",
    ]


def long_div_steps(a: int, b: int) -> list[str]:
    if b == 0:
        return ["Division by zero is undefined."]
    q, r = divmod(abs(a), abs(b))
    dec = a / b
    steps = [
        f"`{abs(b)}` goes into `{abs(a)}` **{q}** whole time(s) (`{q} × {abs(b)} = {q * abs(b)}`).",
        f"Remainder: `{abs(a)} - {q * abs(b)}` = **{r}**.",
    ]
    if r != 0:
        steps.append(f"Decimal form: `{a} ÷ {b}` = **`{dec:.4f}".rstrip("0").rstrip(".") + "`**.")
    steps.append(f"Check: `{q} × {abs(b)} + {r} = {abs(a)}`.")
    return steps


def _parse_clock(hhmm: str, ampm: str | None) -> int:
    h_s, m_s = hhmm.split(":") if ":" in hhmm else (hhmm, "0")
    h, m = int(h_s), int(m_s)
    if ampm:
        ap = ampm.casefold().strip()
        if ap == "pm" and h != 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
    return (h % 24) * 60 + (m % 60)


def _fmt_clock(total_mins: int) -> str:
    total_mins %= 1440
    h24, m = divmod(total_mins, 60)
    ap = "AM" if h24 < 12 else "PM"
    h12 = h24 % 12 or 12
    return f"{h12}:{m:02d} {ap}"


def try_maths_word(text: str, prefs: MethodPrefs) -> MathsResult | None:
    """Attempt structured maths & word-problem match; return None to fall through."""
    raw = text.strip()
    norm = normalize_word_numbers(raw)
    low = norm.casefold()

    # 1. Place value & face value ("place value of 7 in 4729", "face value of 7 in 4729")
    m_pv = re.search(r"\b(place|face)\s+value\s+of\s+(\d)\s+in\s+(\d[\d,]*)", low)
    if m_pv:
        kind_pv, digit, num_s = m_pv.group(1), m_pv.group(2), m_pv.group(3).replace(",", "")
        if digit not in num_s:
            return MathsResult(True, "maths", {"digit": digit}, f"Digit `{digit}` does not appear in `{num_s}`.", [f"Digits of `{num_s}` are {', '.join(num_s)}."], "place_value")
        if kind_pv == "face":
            return MathsResult(True, "maths", {"result": digit}, f"The **face value** of `{digit}` in `{num_s}` is **`{digit}`**.", ["Face value is always the digit itself, regardless of position."], "face_value")
        # Report all occurrences if digit repeats.
        places_names = ("ones", "tens", "hundreds", "thousands", "ten-thousands", "lakhs")
        vals = []
        steps = []
        rev = num_s[::-1]
        for idx, ch in enumerate(rev):
            if ch == digit:
                pv = int(digit) * (10 ** idx)
                pname = places_names[idx] if idx < len(places_names) else f"10^{idx}"
                vals.append(pv)
                steps.append(f"`{digit}` is in the **{pname}** place → `{digit} × {10**idx}` = **`{pv}`**.")
        ans = ", ".join(f"**{v}**" for v in vals)
        return MathsResult(True, "maths", {"result": str(vals[0])}, f"The **place value** of `{digit}` in `{num_s}` is {ans}.", steps, "place_value")

    # 2. Expanded form / standard form / number in words
    m_exp = re.search(r"\bexpanded\s+form\s+of\s+(\d[\d,]*)", low)
    if m_exp:
        num_s = m_exp.group(1).replace(",", "")
        parts = [int(ch) * (10 ** (len(num_s) - 1 - i)) for i, ch in enumerate(num_s) if ch != "0"]
        exp_str = " + ".join(str(p) for p in parts) or "0"
        return MathsResult(True, "maths", {"result": exp_str}, f"Expanded form of **`{num_s}`** = **`{exp_str}`**.", [f"Write each non-zero digit multiplied by its place value: `{exp_str}`."], "place_value")

    m_std = re.search(r"\b(?:standard|short|compact)\s+form\s+(?:of\s+)?((?:\d+\s*\+\s*)+\d+)", low)
    if m_std:
        terms = [int(t.strip()) for t in m_std.group(1).split("+")]
        tot = sum(terms)
        return MathsResult(True, "maths", {"result": str(tot)}, f"Standard form = **`{tot}`**.", [f"Add the place values: `{' + '.join(map(str, terms))}` = **`{tot}`**."], "place_value")

    m_words = re.search(r"\b(?:write\s+)?(\d[\d,]*)\s+in\s+(?:number\s+)?words\b|\bnumber\s+name\s+(?:of|for)\s+(\d[\d,]*)", low)
    if m_words:
        num_i = int((m_words.group(1) or m_words.group(2)).replace(",", ""))
        w = number_to_words(num_i)
        return MathsResult(True, "maths", {"result": w}, f"`{num_i}` in words is **`{w.capitalize()}`**.", [f"Read from highest place value down: `{num_i}` → `{w}`."], "place_value")

    # 3. Successor / predecessor / odd or even / rounding
    m_sp = re.search(r"\b(successor|predecessor)\s+(?:of\s+)?([+-]?\d[\d,]*)", low)
    if m_sp:
        which, n = m_sp.group(1), int(m_sp.group(2).replace(",", ""))
        res = n + 1 if which == "successor" else n - 1
        op = "+ 1" if which == "successor" else "- 1"
        return MathsResult(True, "maths", {"result": str(res)}, f"The **{which}** of `{n}` is **`{res}`**.", [f"`{n} {op}` = **`{res}`**."], "number_sense")

    m_oe = re.search(r"\bis\s+([+-]?\d[\d,]*)\s+(?:odd\s+or\s+even|even\s+or\s+odd|even|odd)\b", low)
    if m_oe:
        n = int(m_oe.group(1).replace(",", ""))
        parity = "even" if n % 2 == 0 else "odd"
        return MathsResult(True, "maths", {"result": parity}, f"**`{n}`** is **`{parity}`**.", [f"`{n} ÷ 2` leaves remainder `{n % 2}` → {parity}."], "number_sense")

    m_rnd = re.search(r"\bround\s+(?:off\s+)?([+-]?\d[\d,]*)\s+to\s+(?:the\s+)?nearest\s+(10|100|1000)\b", low)
    if m_rnd:
        n, base = int(m_rnd.group(1).replace(",", "")), int(m_rnd.group(2))
        rem = abs(n) % base
        half = base // 2
        res = (abs(n) - rem + (base if rem >= half else 0)) * (-1 if n < 0 else 1)
        direction = f"≥ {half} → round **up**" if rem >= half else f"< {half} → round **down**"
        return MathsResult(True, "maths", {"result": str(res)}, f"`{n}` rounded to the nearest **{base}** is **`{res}`**.", [f"Remainder mod `{base}` is `{rem}` ({direction})."], "rounding")

    # 4. Skip counting & ordering & largest/smallest number from digits
    m_skip = re.search(r"\bskip\s+count(?:ing)?\s+by\s+(\d+)\s+(?:starting\s+)?from\s+(\d+)", low)
    if m_skip:
        step, start = int(m_skip.group(1)), int(m_skip.group(2))
        seq = [start + i * step for i in range(6)]
        return MathsResult(True, "maths", {"result": ", ".join(map(str, seq))}, f"Skip counting by **{step}** from **{start}**: `{', '.join(map(str, seq))}`", [f"Keep adding `{step}` to the previous number."], "pattern")

    m_ord = re.search(r"\b(?:arrange|sort|order)\s+([0-9,\s]+(?:and\s+\d+)?)\s+(?:in\s+)?(ascending|descending)(?:\s+order)?", low)
    if m_ord:
        nums = [int(x) for x in re.findall(r"[+-]?\d+", m_ord.group(1))]
        direction = m_ord.group(2)
        if len(nums) >= 2:
            s_nums = sorted(nums, reverse=(direction == "descending"))
            return MathsResult(True, "maths", {"result": ", ".join(map(str, s_nums))}, f"**{direction.title()} order:** `{', '.join(map(str, s_nums))}`", [f"Original: `{nums}` → sorted {direction} (`{' < ' if direction=='ascending' else ' > '}` comparison)."], "comparison")

    m_digits = re.search(r"\b(largest|greatest|biggest|smallest)\s+(?:\d+[\s\-]*digit\s+)?number\s+(?:using|from|with)\s+(?:digits?\s+)?([0-9,\s]+(?:and\s+\d)?)", low)
    if m_digits:
        which = m_digits.group(1)
        digs = re.findall(r"\d", m_digits.group(2))
        if len(digs) >= 2:
            if which == "smallest":
                sd = sorted(digs)
                if sd[0] == "0":
                    first_nz = next((i for i, d in enumerate(sd) if d != "0"), None)
                    if first_nz is not None:
                        sd[0], sd[first_nz] = sd[first_nz], sd[0]
                ans = "".join(sd)
                step = "Sort digits ascending, swapping leading `0` with the smallest non-zero digit."  # type: ignore[assignment]
            else:
                ans = "".join(sorted(digs, reverse=True))
                step = "Sort digits descending from highest place value to ones."  # type: ignore[assignment]
            return MathsResult(True, "maths", {"result": ans}, f"The **{which}** number using digits `{', '.join(digs)}` is **`{ans}`**.", [step], "place_value")  # type: ignore[list-item]

    # 5. Roman numerals
    m_r_add = re.search(r"\b([IVXLCDM]{1,12})\s*([+\-])\s*([IVXLCDM]{1,12})(?:\s+in\s+roman)?\b", raw)
    if m_r_add:
        v1, v2 = roman_to_int(m_r_add.group(1)), roman_to_int(m_r_add.group(3))
        if v1 is not None and v2 is not None:
            op = m_r_add.group(2)
            res = v1 + v2 if op == "+" else v1 - v2
            r_res = int_to_roman(res) if 1 <= res <= 3999 else str(res)
            return MathsResult(True, "maths", {"result": r_res, "arabic": str(res)}, f"`{m_r_add.group(1)} {op} {m_r_add.group(3)}` = **`{r_res}`** (**{res}**).", [f"`{m_r_add.group(1)}` = `{v1}`, `{m_r_add.group(3)}` = `{v2}`", f"`{v1} {op} {v2}` = `{res}` → **`{r_res}`**"], "roman")

    m_to_r = re.search(r"\b(?:roman\s+(?:numeral\s+)?(?:for|of)\s+(\d+)|(\d+)\s+(?:in|to)\s+roman(?:\s+numerals?)?)\b", low)
    if m_to_r:
        n = int(m_to_r.group(1) or m_to_r.group(2))
        if 1 <= n <= 3999:
            rn = int_to_roman(n)
            return MathsResult(True, "maths", {"result": rn}, f"`{n}` in Roman numerals is **`{rn}`**.", [f"Decompose `{n}` greedily using M, CM, D, CD, C, XC, L, XL, X, IX, V, IV, I → **`{rn}`**."], "roman")

    m_from_r = re.search(r"\b([IVXLCDM]{1,12})\s+(?:to|in)\s+(?:number|arabic|hindu[\s\-]?arabic|decimal|integer)\b|\bvalue\s+of\s+roman\s+([IVXLCDM]{1,12})\b", raw, re.IGNORECASE)
    if m_from_r:
        tok = (m_from_r.group(1) or m_from_r.group(2)).upper()
        val = roman_to_int(tok)
        if val is not None:
            return MathsResult(True, "maths", {"result": str(val)}, f"Roman numeral `{tok}` = **`{val}`**.", [f"Evaluate left-to-right (subtracting when a smaller symbol precedes a larger one) → **`{val}`**."], "roman")

    # 6. Fractions (compare, simplify, equivalent, numerator/denominator, fraction of N, add/sub)
    m_f_nd = re.search(r"\bnumerator\s+and\s+denominator\s+of\s+(\d+)\s*/\s*(\d+)", low)
    if m_f_nd:
        num, den = m_f_nd.group(1), m_f_nd.group(2)
        return MathsResult(True, "maths", {"numerator": num, "denominator": den}, f"In **`{num}/{den}`**: **numerator** = `{num}`, **denominator** = `{den}`.", ["Top number = numerator (parts taken); bottom number = denominator (equal parts total)."], "fractions")

    m_f_simp = re.search(r"\b(?:simplify|reduce|lowest\s+term(?:s)?\s+of)\s+(\d+)\s*/\s*(\d+)", low)
    if m_f_simp:
        a, b = int(m_f_simp.group(1)), int(m_f_simp.group(2))
        if b == 0:
            return MathsResult(False, "division_by_zero", None, "Denominator cannot be zero.", [], "fractions", recomputed_ok=False)
        g = math.gcd(a, b)
        return MathsResult(True, "maths", {"result": f"{a//g}/{b//g}"}, f"Simplified **`{a}/{b}`** = **`{a//g}/{b//g}`**.", [f"`GCD({a}, {b}) = {g}`", f"Divide top & bottom by `{g}`: `{a}÷{g} / {b}÷{g}` = **`{a//g}/{b//g}`**."], "fractions")

    m_f_of = re.search(r"\b(\d+)\s*/\s*(\d+)\s+of\s+(\d+(?:\.\d+)?)", low)
    if m_f_of:
        a, b = int(m_f_of.group(1)), int(m_f_of.group(2))
        total = Fraction(m_f_of.group(3))
        if b != 0:
            res = Fraction(a, b) * total  # type: ignore[assignment]
            fv = str(int(res)) if res.denominator == 1 else f"{float(res):.4f}".rstrip("0").rstrip(".")
            return MathsResult(True, "maths", {"result": fv}, f"`{a}/{b}` of `{total}` = **`{fv}`**.", [f"Divide `{total}` by `{b}` = `{float(total/b):g}`", f"Multiply by `{a}` → **`{fv}`**."], "fractions")

    m_f_cmp = re.search(r"\b(?:compare|which\s+(?:fraction\s+)?is\s+(?:bigger|larger|greater|smaller)|is)\s+(\d+)\s*/\s*(\d+)\s+(?:and|or|greater\s+than|bigger\s+than|smaller\s+than|less\s+than)\s+(\d+)\s*/\s*(\d+)", low)
    if m_f_cmp:
        a, b, c, d = map(int, m_f_cmp.groups())
        if b != 0 and d != 0:
            f1, f2 = Fraction(a, b), Fraction(c, d)
            sym = ">" if f1 > f2 else ("<" if f1 < f2 else "=")
            if prefs.method == "cross_multiply":
                steps = [f"Cross-multiply: `{a} × {d} = {a*d}` vs `{c} × {b} = {c*b}`.", f"Since `{a*d} {sym} {c*b}`, **`{a}/{b} {sym} {c}/{d}`**."]
                mname = "cross_multiply"
            else:
                lc = math.lcm(b, d)
                na, nc = a * (lc // b), c * (lc // d)
                steps = [f"`LCM({b}, {d}) = {lc}`", f"`{a}/{b} = {na}/{lc}` and `{c}/{d} = {nc}/{lc}`", f"Compare numerators: `{na} {sym} {nc}` → **`{a}/{b} {sym} {c}/{d}`**."]
                mname = "lcm"
            winner = f"{a}/{b}" if f1 > f2 else (f"{c}/{d}" if f2 > f1 else "equal")
            ans = f"**`{a}/{b} {sym} {c}/{d}`**" + (f" (**`{winner}`** is bigger)." if winner != "equal" else " (both are equal).")
            return MathsResult(True, "maths", {"result": winner}, ans, steps, mname)

    m_f_op = re.search(r"^\s*(?:(?:add|sum\s+of)\s+(\d+)\s*/\s*(\d+)\s+(?:and|\+)\s+(\d+)\s*/\s*(\d+)|(?:subtract|take\s+away)\s+(\d+)\s*/\s*(\d+)\s+from\s+(\d+)\s*/\s*(\d+)|multiply\s+(\d+)\s*/\s*(\d+)\s+(?:by|and|\*)\s+(\d+)\s*/\s*(\d+)|(?:calculate|solve)?\s*(\d+)\s*/\s*(\d+)\s*([+\-*])\s*(\d+)\s*/\s*(\d+))\s*[?.!]*$", low)
    if m_f_op:
        if m_f_op.group(1):
            a, b, op, c, d = int(m_f_op.group(1)), int(m_f_op.group(2)), "+", int(m_f_op.group(3)), int(m_f_op.group(4))
        elif m_f_op.group(5):
            # "subtract a/b from c/d" -> c/d - a/b
            c, d, op, a, b = int(m_f_op.group(5)), int(m_f_op.group(6)), "-", int(m_f_op.group(7)), int(m_f_op.group(8))
        elif m_f_op.group(9):
            a, b, op, c, d = int(m_f_op.group(9)), int(m_f_op.group(10)), "*", int(m_f_op.group(11)), int(m_f_op.group(12))
        else:
            a, b, op, c, d = int(m_f_op.group(13)), int(m_f_op.group(14)), m_f_op.group(15), int(m_f_op.group(16)), int(m_f_op.group(17))
        if b == 0 or d == 0:
            return MathsResult(False, "division_by_zero", None, "Denominator cannot be zero.", [], "fractions", recomputed_ok=False)
        f1, f2 = Fraction(a, b), Fraction(c, d)
        res = f1 + f2 if op == "+" else (f1 - f2 if op == "-" else f1 * f2)  # type: ignore[assignment]
        lc = math.lcm(b, d)
        if op in "+-":
            na, nc = a * (lc // b), c * (lc // d)
            nr = na + nc if op == "+" else na - nc
            steps = [f"`LCM({b}, {d}) = {lc}`", f"`{a}/{b} = {na}/{lc}`, `{c}/{d} = {nc}/{lc}`", f"`({na} {op} {nc}) / {lc}` = `{nr}/{lc}` = **`{res}`**"]
        else:
            steps = [f"Multiply numerators & denominators: `({a}×{c})/({b}×{d}) = {a*c}/{b*d}` = **`{res}`**"]
        return MathsResult(True, "maths", {"result": str(res)}, f"`{a}/{b} {op} {c}/{d}` = **`{res}`**.", steps, "lcm" if op in "+-" else "formula")

    # 7. Number pattern ("2, 5, 8, 11, ?" or "20, 17, 14, ?")
    m_pat = re.search(r"((?:-?\d+\s*,\s*){2,}-?\d+)\s*,\s*\?", low)
    if m_pat:
        nums = [int(x) for x in re.findall(r"-?\d+", m_pat.group(1))]
        diffs = [nums[i + 1] - nums[i] for i in range(len(nums) - 1)]
        if len(set(diffs)) == 1:
            d = diffs[0]
            nxt = nums[-1] + d
            return MathsResult(True, "maths", {"result": str(nxt)}, f"Next number in the pattern is **`{nxt}`**.", [f"Constant difference between terms: `{d:+d}`.", f"`{nums[-1]} + ({d})` = **`{nxt}`**."], "pattern")
        ratios = [nums[i + 1] / nums[i] for i in range(len(nums) - 1) if nums[i] != 0]
        if len(ratios) == len(nums) - 1 and len(set(ratios)) == 1:
            r = ratios[0]
            nxt = int(round(nums[-1] * r))
            return MathsResult(True, "maths", {"result": str(nxt)}, f"Next number in the pattern is **`{nxt}`**.", [f"Constant multiplier: `× {r:g}`.", f"`{nums[-1]} × {r:g}` = **`{nxt}`**."], "pattern")

    # 7b. Multiplication table ("table of 7") & missing geometry (perimeter of rectangle, area of square)
    m_tbl = re.search(r"\b(?:multiplication\s+)?table\s+(?:of|for)\s+(\d+)(?:\s+up\s+to\s+(\d+))?\b", low)
    if m_tbl:
        n = int(m_tbl.group(1))
        upto = min(int(m_tbl.group(2) or 10), 20)
        lines = [f"`{n} × {i} = {n * i}`" for i in range(1, upto + 1)]
        return MathsResult(True, "maths", {"result": str(n * upto)}, f"**Table of {n}:** " + ", ".join(lines), lines, "formula")

    m_prect = re.search(r"\bperimeter\s+of\s+(?:a\s+)?rectangle\s+(?:(?:with\s+)?length\s+)?([+-]?\d+(?:\.\d+)?)\s+(?:by|x|\*|and\s+(?:breadth|width))\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_prect:
        l_v, w_v = Fraction(m_prect.group(1)), Fraction(m_prect.group(2))
        per = 2 * (l_v + w_v)
        pv = str(int(per)) if per.denominator == 1 else f"{float(per):g}"
        return MathsResult(True, "maths", {"result": pv}, f"Perimeter of rectangle (`{float(l_v):g} × {float(w_v):g}`) = **`{pv}`**.", [f"Formula: `2 × (length + breadth)` = `2 × ({float(l_v):g} + {float(w_v):g})` = **`{pv}`**."], "formula")

    m_asq = re.search(r"\barea\s+of\s+(?:a\s+)?square\s+(?:with\s+side|of\s+side|side)\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_asq:
        s_v = Fraction(m_asq.group(1))
        ar = s_v * s_v
        av = str(int(ar)) if ar.denominator == 1 else f"{float(ar):g}"
        return MathsResult(True, "maths", {"result": av}, f"Area of square (side `{float(s_v):g}`) = **`{av}`**.", [f"Formula: `side × side` = `{float(s_v):g} × {float(s_v):g}` = **`{av}`**."], "formula")

    # 8. 2D & 3D Shapes
    for shape, info in _SHAPES_2D.items():
        if re.search(rf"\b(?:sides|corners|vertices)\b.*\b{shape}\b|\b{shape}\b.*\b(?:sides|corners|vertices)\b", low):
            return MathsResult(True, "maths", {"sides": info["sides"], "corners": info["corners"]}, f"A **{shape}** has **{info['sides']}** sides and **{info['corners']}** corners.", [str(info["note"])], "geometry")
    for shape, info in _SHAPES_3D.items():  # type: ignore[assignment]
        if re.search(rf"\b(?:faces|edges|vertices|corners)\b.*\b{shape}\b|\b{shape}\b.*\b(?:faces|edges|vertices|corners)\b", low):
            return MathsResult(True, "maths", dict(info), f"A **{shape}** has **{info['faces']} faces**, **{info['edges']} edges**, and **{info['vertices']} vertices**.", ["Count flat/curved surfaces (faces), line segments (edges), and corner points (vertices)."], "geometry")

    # 9. Money (rupees/paise conversion, compound money, add/sub ₹, change left)
    m_crp = re.search(r"\b(?:convert\s+)?(\d+)\s*(?:rupees?|rs\.?)\s+(?:and\s+)?(\d+)\s*paise\s+(?:to|in|into)\s+paise\b", low)
    if m_crp:
        rs_i, p_i = int(m_crp.group(1)), int(m_crp.group(2))
        tot_p = rs_i * 100 + p_i
        return MathsResult(True, "maths", {"result": str(tot_p)}, f"**₹{rs_i}.{p_i:02d}** = **`{tot_p}` paise**.", [f"`{rs_i} × 100 = {rs_i*100}` paise, plus `{p_i}` paise = **`{tot_p}` paise**."], "formula")
    m_rp = re.search(r"\b(?:convert\s+)?(\d+(?:\.\d+)?)\s*(?:rupees?|rs\.?|₹)\s+(?:to|in|into)\s+paise\b", low)
    if m_rp:
        rs = Fraction(m_rp.group(1))
        paise = int(round(float(rs * 100)))
        return MathsResult(True, "maths", {"result": str(paise)}, f"**₹{rs}** = **`{paise}` paise**.", [f"`1 rupee = 100 paise` → `{rs} × 100 = {paise}` paise."], "formula")
    m_pr = re.search(r"\b(?:convert\s+)?(\d+)\s+paise\s+(?:to|in|into)\s+(?:rupees?|rs\.?)\b", low)
    if m_pr:
        p = int(m_pr.group(1))
        return MathsResult(True, "maths", {"result": f"{p/100:.2f}"}, f"**`{p}` paise** = **`₹{p/100:.2f}`**.", [f"`100 paise = ₹1` → `{p} ÷ 100 = ₹{p/100:.2f}`."], "formula")
    m_chg = re.search(r"(?:bought|cost|price|spent).*?(?:₹|rs\.?\s*)(\d+(?:\.\d+)?).*?(?:gave|paid).*?(?:₹|rs\.?\s*)(\d+(?:\.\d+)?).*?(?:change|left|back)", low)
    if m_chg:
        cost, paid = Fraction(m_chg.group(1)), Fraction(m_chg.group(2))
        diff = float(paid - cost)
        return MathsResult(True, "maths", {"result": f"{diff:.2f}".rstrip("0").rstrip(".")}, f"Change left = **`₹{diff:.2f}`**.", [f"Paid `₹{float(paid):.2f}` − Cost `₹{float(cost):.2f}` = **`₹{diff:.2f}`**."], "column")
    m_each = re.search(r"\b(\d+)\s+(?:[a-z]+\s+){0,3}(?:at|for|cost(?:s|ing)?)\s+(?:₹|rs\.?\s*)?(\d+(?:\.\d+)?)\s*(?:rupees?|rs\.?)?\s+each\b", low)
    if m_each:
        qty, price = Fraction(m_each.group(1)), Fraction(m_each.group(2))
        tot = float(qty * price)  # type: ignore[assignment]
        tv = f"{tot:.2f}".rstrip("0").rstrip(".")
        return MathsResult(True, "maths", {"result": tv}, f"Total cost = **`₹{tv}`**.", [f"`{float(qty):g} items × ₹{float(price):g} each` = **`₹{tv}`**."], "formula")

    # 10. Unitary method ("3 pens cost 12, cost of 7 pens?")
    m_uni = re.search(r"\b(\d+)\s+([a-z]+)\s+(?:cost|weigh|hold|have)\s+(?:₹|rs\.?\s*)?(\d+(?:\.\d+)?)\b.*?\b(\d+)\s+\2\b", low)
    if m_uni:
        q1, item, c1, q2 = int(m_uni.group(1)), m_uni.group(2), float(m_uni.group(3)), int(m_uni.group(4))
        if q1 > 0:
            unit = c1 / q1
            total = unit * q2  # type: ignore[assignment]
            tv = f"{total:.4f}".rstrip("0").rstrip(".")
            return MathsResult(True, "maths", {"result": tv}, f"**{q2} {item}** cost **`{tv}`**.", [f"Cost of **1** {item.rstrip('s')}: `{c1:g} ÷ {q1}` = **`{unit:g}`**", f"Cost of **{q2}** {item}: `{unit:g} × {q2}` = **`{tv}`**"], "unitary")

    # 11. Time & Calendar (leap year, conversions, AM/PM)
    m_leap = re.search(r"\bis\s+(\d{3,4})\s+(?:a\s+)?leap\s+year\b", low)
    if m_leap:
        y = int(m_leap.group(1))
        is_lp = (y % 4 == 0 and y % 100 != 0) or (y % 400 == 0)
        reason = f"`{y}` is divisible by `400`" if y % 400 == 0 else (f"`{y}` is divisible by `100` but not `400`" if y % 100 == 0 else (f"`{y}` is divisible by `4`" if y % 4 == 0 else f"`{y}` is not divisible by `4`"))
        return MathsResult(True, "maths", {"result": str(is_lp)}, f"**{y}** is **{'a leap year' if is_lp else 'not a leap year'}**.", [reason + f" → **{is_lp}**."], "formula")

    m_hm = re.search(r"\b(\d+)\s+hours?\s+(\d+)\s+minutes?\s+(?:to|in)\s+minutes?\b", low)
    if m_hm:
        h, m = int(m_hm.group(1)), int(m_hm.group(2))
        tot = h * 60 + m
        return MathsResult(True, "maths", {"result": str(tot)}, f"`{h} hr {m} min` = **`{tot}` minutes**.", [f"`{h} × 60 = {h*60}` minutes", f"`{h*60} + {m}` = **`{tot}` minutes**"], "formula")
    m_m2h = re.search(r"\b(\d+)\s+minutes?\s+(?:to|in)\s+hours?(?:\s+and\s+minutes?)?\b", low)
    if m_m2h:
        mins = int(m_m2h.group(1))
        h, m = divmod(mins, 60)
        return MathsResult(True, "maths", {"result": f"{h}h {m}m"}, f"`{mins}` minutes = **`{h}` hour(s) `{m}` minute(s)**.", [f"`{mins} ÷ 60` = quotient **{h}**, remainder **{m}**."], "long_division")
    m_tconv = re.search(r"\b(?:how\s+many\s+)?(minutes?|seconds?|hours?|days?|weeks?|months?)\s+(?:are\s+there\s+)?in\s+(\d+)\s+(hours?|minutes?|days?|weeks?|years?)\b", low)
    if m_tconv:
        dst, n, src = m_tconv.group(1).rstrip("s"), int(m_tconv.group(2)), m_tconv.group(3).rstrip("s")
        factors = {
            ("hour", "minute"): 60, ("minute", "second"): 60, ("hour", "second"): 3600,
            ("day", "hour"): 24, ("week", "day"): 7, ("year", "month"): 12, ("year", "day"): 365,
        }
        if (src, dst) in factors:
            res = n * factors[(src, dst)]
            return MathsResult(True, "maths", {"result": str(res)}, f"There are **`{res}` {dst}s** in **{n} {src}(s)**.", [f"`1 {src} = {factors[(src, dst)]} {dst}s` → `{n} × {factors[(src, dst)]} = {res}`."], "formula")
        if (dst, src) in factors:
            res = n / factors[(dst, src)]  # type: ignore[assignment]
            rv = f"{res:g}"
            return MathsResult(True, "maths", {"result": rv}, f"There are **`{rv}` {dst}s** in **{n} {src}(s)**.", [f"`{n} ÷ {factors[(dst, src)]}` = **`{rv}`**."], "formula")

    m_after = re.search(r"\b(\d+)\s+hours?(?:\s+(\d+)\s+minutes?)?\s+(after|before)\s+(\d{1,2}(?::\d{2})?)\s*(am|pm)?\b", low)
    if m_after:
        dh, dm, direction, clock_s, ap = int(m_after.group(1)), int(m_after.group(2) or 0), m_after.group(3), m_after.group(4), m_after.group(5)
        base_m = _parse_clock(clock_s, ap)
        delta = dh * 60 + dm
        res_m = base_m + delta if direction == "after" else base_m - delta
        return MathsResult(True, "maths", {"result": _fmt_clock(res_m)}, f"{dh} hr{' ' + str(dm) + ' min' if dm else ''} {direction} `{_fmt_clock(base_m)}` is **`{_fmt_clock(res_m)}`**.", [f"Start at `{_fmt_clock(base_m)}` and {'add' if direction=='after' else 'subtract'} `{delta}` minutes → **`{_fmt_clock(res_m)}`**."], "formula")

    m_dur = re.search(r"\b(?:duration|elapsed\s+time|time\s+elapsed|how\s+long|time)\s+(?:between|from)\s+(\d{1,2}:\d{2})\s*(am|pm)?\s+(?:and|to)\s+(\d{1,2}:\d{2})\s*(am|pm)?\b", low)
    if m_dur:
        t1 = _parse_clock(m_dur.group(1), m_dur.group(2))
        t2 = _parse_clock(m_dur.group(3), m_dur.group(4))
        diff = (t2 - t1) % 1440
        dh, dm = divmod(diff, 60)
        return MathsResult(True, "maths", {"result": f"{dh}h {dm}m"}, f"Duration from `{_fmt_clock(t1)}` to `{_fmt_clock(t2)}` is **`{dh}` hour(s) `{dm}` minute(s)** (`{diff}` min).", [f"`{_fmt_clock(t1)}` = `{t1}` min past midnight; `{_fmt_clock(t2)}` = `{t2}` min.", f"Difference = `{diff}` min = **`{dh} hr {dm} min`**."], "formula")

    # 12. Compound measurement conversions (km+m, m+cm, cm+mm, kg+g, L+ml)
    m_ckm = re.search(r"\b(\d+)\s*km\s+(\d+)\s*m\s+(?:to|in)\s*(?:m|meters?|metres?)\b", low)
    if m_ckm:
        km, m = int(m_ckm.group(1)), int(m_ckm.group(2))
        tot = km * 1000 + m
        return MathsResult(True, "maths", {"result": str(tot)}, f"`{km} km {m} m` = **`{tot}` m**.", [f"`{km} × 1000 = {km*1000} m`, plus `{m} m` = **`{tot} m`**."], "formula")
    m_cm = re.search(r"\b(\d+)\s*(?:m|meters?|metres?)\s+(\d+)\s*cm\s+(?:to|in)\s*(?:cm|centimeters?|centimetres?)\b", low)
    if m_cm:
        m, cm = int(m_cm.group(1)), int(m_cm.group(2))
        tot = m * 100 + cm
        return MathsResult(True, "maths", {"result": str(tot)}, f"`{m} m {cm} cm` = **`{tot}` cm**.", [f"`{m} × 100 = {m*100} cm`, plus `{cm} cm` = **`{tot} cm`**."], "formula")
    m_cmm = re.search(r"\b(\d+)\s*cm\s+(\d+)\s*mm\s+(?:to|in)\s*(?:mm|millimeters?|millimetres?)\b", low)
    if m_cmm:
        cm, mm = int(m_cmm.group(1)), int(m_cmm.group(2))
        tot = cm * 10 + mm
        return MathsResult(True, "maths", {"result": str(tot)}, f"`{cm} cm {mm} mm` = **`{tot}` mm**.", [f"`{cm} × 10 = {cm*10} mm`, plus `{mm} mm` = **`{tot} mm`**."], "formula")
    m_ckg = re.search(r"\b(\d+)\s*kg\s+(\d+)\s*g\s+(?:to|in)\s*(?:g|grams?)\b", low)
    if m_ckg:
        kg, g = int(m_ckg.group(1)), int(m_ckg.group(2))
        tot = kg * 1000 + g
        return MathsResult(True, "maths", {"result": str(tot)}, f"`{kg} kg {g} g` = **`{tot}` g**.", [f"`{kg} × 1000 = {kg*1000} g`, plus `{g} g` = **`{tot} g`**."], "formula")
    m_cl = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:l|litres?|liters?)\s+(?:to|in)\s*(?:ml|millilitres?|milliliters?)\b", low)
    if m_cl:
        lit = float(m_cl.group(1))
        ml = int(round(lit * 1000))
        return MathsResult(True, "maths", {"result": str(ml)}, f"`{lit:g} L` = **`{ml}` ml**.", [f"`1 L = 1000 ml` → `{lit:g} × 1000 = {ml} ml`."], "formula")
    m_ml = re.search(r"\b(\d+)\s*(?:ml|millilitres?|milliliters?)\s+(?:to|in)\s*(?:l|litres?|liters?)\b", low)
    if m_ml:
        ml = int(m_ml.group(1))
        return MathsResult(True, "maths", {"result": f"{ml/1000:g}"}, f"`{ml} ml` = **`{ml/1000:g}` L**.", [f"`1000 ml = 1 L` → `{ml} ÷ 1000 = {ml/1000:g} L`."], "formula")

    # 13. Natural comparison / ordering word questions
    m_cmp_q = re.search(r"\b(?:is|which\s+is\s+(?:bigger|greater|larger|smaller))\s+([+-]?\d+(?:\.\d+)?)\s+(greater\s+than|bigger\s+than|larger\s+than|less\s+than|smaller\s+than|equal\s+to|or)\s+([+-]?\d+(?:\.\d+)?)", low)
    if m_cmp_q:
        a, rel, b = float(m_cmp_q.group(1)), m_cmp_q.group(2), float(m_cmp_q.group(3))  # type: ignore[assignment]
        if rel == "or":
            want_small = "smaller" in low
            res = min(a, b) if want_small else max(a, b)
            rv = f"{res:g}"
            return MathsResult(True, "maths", {"result": rv}, f"**`{rv}`** is {'smaller' if want_small else 'bigger'}.", [f"Compare `{a:g}` and `{b:g}` → **`{a:g} {'<' if a<b else ('>' if a>b else '=')} {b:g}`**."], "comparison")
        ok_rel = (a > b) if any(k in rel for k in ("greater", "bigger", "larger")) else ((a < b) if any(k in rel for k in ("less", "smaller")) else (a == b))
        return MathsResult(True, "maths", {"result": str(ok_rel)}, f"**{'Yes' if ok_rel else 'No'}** (`{a:g} {'<' if a<b else ('>' if a>b else '=')} {b:g}`).", [f"Compare `{a:g}` vs `{b:g}` directly → **{ok_rel}**."], "comparison")

    # 13b. Mental-math keywords ("half of 18", "quarter of 20", "double of 14", "triple of 7")
    m_kw = re.search(r"\b(half|one[\s\-]half|quarter|one[\s\-]fourth|double|twice|triple|thrice)\s+(?:of\s+)?([+-]?\d+(?:\.\d+)?)\b", low)
    if m_kw:
        kw, num_s = m_kw.group(1).replace(" ", "-"), m_kw.group(2)
        num = Fraction(num_s)
        mult_map = {"half": Fraction(1, 2), "one-half": Fraction(1, 2), "quarter": Fraction(1, 4), "one-fourth": Fraction(1, 4), "double": Fraction(2), "twice": Fraction(2), "triple": Fraction(3), "thrice": Fraction(3)}
        res = num * mult_map[kw]  # type: ignore[assignment]
        rv = str(int(res)) if res.denominator == 1 else f"{float(res):.4f}".rstrip("0").rstrip(".")
        op_desc = f"`{num_s} ÷ {mult_map[kw].denominator}`" if mult_map[kw].numerator == 1 else f"`{num_s} × {mult_map[kw].numerator}`"
        return MathsResult(True, "maths", {"result": rv}, f"**{kw.title()} of `{num_s}`** = **`{rv}`**.", [f"{op_desc} = **`{rv}`**."], "mental")

    # 14. Direct arithmetic verbs ("add 25 and 17", "add ₹12.50 and ₹7.75", "subtract 18 from 50", "difference between 42 and 15", "multiply 14 by 6", "share 48 equally among 6")
    m_diff = re.search(r"\b(?:difference\s+between\s+([+-]?\d+(?:\.\d+)?)\s+and\s+([+-]?\d+(?:\.\d+)?)|how\s+many\s+more\s+is\s+([+-]?\d+(?:\.\d+)?)\s+than\s+([+-]?\d+(?:\.\d+)?))\b", low)
    if m_diff:
        a = Fraction(m_diff.group(1) or m_diff.group(3))  # type: ignore[assignment]
        b = Fraction(m_diff.group(2) or m_diff.group(4))  # type: ignore[assignment]
        hi, lo = max(a, b), min(a, b)
        diff = hi - lo
        dv = str(int(diff)) if diff.denominator == 1 else f"{float(diff):g}"
        steps = column_sub_steps(int(hi), int(lo)) if hi.denominator == 1 and lo.denominator == 1 else [f"`{float(hi):g} - {float(lo):g}` = **`{dv}`**"]
        if prefs.method == "check":
            steps.append(f"Check: `{dv} + {float(lo):g} = {float(hi):g}`.")
        return MathsResult(True, "maths", {"result": dv}, f"Difference = **`{dv}`**.", steps, prefs.method if prefs.method != "auto" else "column")

    m_add = re.search(r"\b(?:add|sum\s+of)\s+(₹|rs\.?\s*)?(\d+(?:\.\d+)?)\s+(?:and|to|\+)\s+(?:₹|rs\.?\s*)?(\d+(?:\.\d+)?)\b", low)
    if m_add:
        is_money = bool(m_add.group(1))
        fa, fb = Fraction(m_add.group(2)), Fraction(m_add.group(3))
        res_f = fa + fb
        if fa.denominator == 1 and fb.denominator == 1 and not is_money:
            a, b, res = int(fa), int(fb), int(res_f)
            if prefs.method == "mental":
                rnd = int(round(b, -1))
                steps = [f"Round `{b}` → `{rnd}`", f"`{a} + {rnd} = {a + rnd}`, adjust `{b - rnd:+d}` → **`{res}`**"]
            elif prefs.method == "check":
                steps = column_add_steps(a, b) + [f"**Check (reverse subtraction):** `{res} - {b} = {a}` ✓"]
            else:
                steps = column_add_steps(a, b)
            return MathsResult(True, "maths", {"result": str(res)}, f"`{a} + {b}` = **`{res}`**.", steps, prefs.method if prefs.method != "auto" else "column")
        fmt_v = f"{float(res_f):.2f}" if is_money else f"{float(res_f):g}"
        pref_sym = "₹" if is_money else ""
        return MathsResult(True, "maths", {"result": fmt_v}, f"`{pref_sym}{m_add.group(2)} + {pref_sym}{m_add.group(3)}` = **`{pref_sym}{fmt_v}`**.", [f"Align decimal points and add → **`{pref_sym}{fmt_v}`**."], prefs.method if prefs.method != "auto" else "column")

    m_sub = re.search(r"\b(?:subtract|take\s+away)\s+(₹|rs\.?\s*)?(\d+(?:\.\d+)?)\s+from\s+(?:₹|rs\.?\s*)?(\d+(?:\.\d+)?)\b", low)
    if m_sub:
        is_money = bool(m_sub.group(1))
        fb, fa = Fraction(m_sub.group(2)), Fraction(m_sub.group(3))
        res_f = fa - fb
        if fa.denominator == 1 and fb.denominator == 1 and not is_money:
            a, b, res = int(fa), int(fb), int(res_f)
            if prefs.method == "mental":
                rnd = int(round(b, -1))
                steps = [f"Round `{b}` → `{rnd}`", f"`{a} - {rnd} = {a - rnd}`, adjust `{rnd - b:+d}` → **`{res}`**"]
            elif prefs.method == "check":
                steps = column_sub_steps(a, b) + [f"**Check (reverse addition):** `{res} + {b} = {a}` ✓"]
            else:
                steps = column_sub_steps(a, b)
            return MathsResult(True, "maths", {"result": str(res)}, f"`{a} - {b}` = **`{res}`**.", steps, prefs.method if prefs.method != "auto" else "column")
        fmt_v = f"{float(res_f):.2f}" if is_money else f"{float(res_f):g}"
        pref_sym = "₹" if is_money else ""
        return MathsResult(True, "maths", {"result": fmt_v}, f"`{pref_sym}{m_sub.group(3)} - {pref_sym}{m_sub.group(2)}` = **`{pref_sym}{fmt_v}`**.", [f"Align decimal points and subtract → **`{pref_sym}{fmt_v}`**."], prefs.method if prefs.method != "auto" else "column")

    m_mul = re.search(r"\b(?:multiply|product\s+of)\s+(\d+)\s+(?:by|and|with)\s+(\d+)\b", low)
    if m_mul:
        a, b = int(m_mul.group(1)), int(m_mul.group(2))
        res = a * b
        steps = distributive_mul_steps(a, b)
        if prefs.method == "check" and b != 0:
            steps.append(f"**Check (reverse division):** `{res} ÷ {b} = {a}` ✓")
        return MathsResult(True, "maths", {"result": str(res)}, f"`{a} × {b}` = **`{res}`**.", steps, prefs.method if prefs.method != "auto" else "distributive")

    m_share = re.search(r"\b(?:share|divide|distribute)\s+(\d+)\s+[a-z\s]{0,25}?(?:equally\s+)?(?:among|between|into|by)\s+(\d+)|\b(\d+)\s+[a-z\s]{0,20}?(?:shared|divided|distributed)\s+(?:equally\s+)?(?:among|between|into)\s+(\d+)", low)
    if m_share:
        a = int(m_share.group(1) or m_share.group(3))
        b = int(m_share.group(2) or m_share.group(4))
        if b == 0:
            return MathsResult(False, "division_by_zero", None, "Cannot divide by zero.", [], "long_division", recomputed_ok=False)
        q, r = divmod(a, b)
        ans = f"Each gets **`{q}`**" + (f" (with **`{r}`** left over)." if r else ".")
        return MathsResult(True, "maths", {"result": str(q), "remainder": str(r)}, ans, long_div_steps(a, b), "long_division")

    # 15. General story word problems ("Riya has 15 apples and bought 8 more", "basket had 24 apples, 9 were eaten, how many left?", multi-step!)
    m_boxes = re.search(r"\b(\d+)\s+(?:boxes|packets|bags|groups|rows|baskets|trays|crates)\b.*?\b(\d+)\s+([a-z]+)\s+(?:in\s+)?each(?:\s+(?:box|packet|bag|group|row|basket|tray|crate))?\b", low)
    if m_boxes:
        groups, per, item = int(m_boxes.group(1)), int(m_boxes.group(2)), m_boxes.group(3)  # type: ignore[assignment]
        tot = groups * per  # type: ignore[assignment]
        return MathsResult(True, "maths", {"result": str(tot)}, f"There are **`{tot}` {item}** in total.", distributive_mul_steps(groups, per), "distributive")  # type: ignore[arg-type]

    if re.search(r"\b(?:how\s+(?:many|much)|what(?:'s|\s+is)\s+left|left\s+over|remaining|altogether|in\s+total)\b", low) and re.search(r"\b(?:left|remain|altogether|total|gave|ate|bought|sold|lost|spent|more)\b", low):
        # Extract (number, sign) clauses sequentially across the sentence!
        clauses = re.split(r"[.!?;,]|\band\b|\bthen\b", low)
        ops: list[tuple[str, int, str]] = []
        add_phrases = ("gave me", "gave us", "given to me", "given to us", "gave him", "gave her")
        sub_cues = ("ate", "eaten", "eat", "eats", "sold", "sell", "sells", "gave", "given", "give", "gives", "lost", "lose", "spent", "spend", "broken", "broke", "dropped", "removed", "taken", "subtract", "minus", "flew", "left the", "used", "paid")
        add_cues = ("bought", "buy", "buys", "got", "get", "gets", "found", "find", "added", "add", "received", "receive", "earned", "earn", "picked", "collected", "more", "plus", "arrived", "gifted")
        for cl in clauses:
            cl_s = cl.strip()
            nums = [int(n) for n in re.findall(r"\b\d+\b", cl_s)]
            if not nums:
                continue
            for n in nums:
                if not ops:
                    ops.append(("+", n, cl_s[:40]))
                elif any(p in cl_s for p in add_phrases) and "more" in cl_s:
                    ops.append(("+", n, cl_s[:40]))
                elif any(p in cl_s for p in ("gave me", "gave us", "given to me", "given to us")):
                    ops.append(("+", n, cl_s[:40]))
                elif any(re.search(rf"\b{re.escape(k)}\b", cl_s) if " " not in k else k in cl_s for k in sub_cues):
                    ops.append(("-", n, cl_s[:40]))
                elif any(re.search(rf"\b{re.escape(k)}\b", cl_s) for k in add_cues):
                    ops.append(("+", n, cl_s[:40]))
                elif "left" in low or "remain" in low:
                    ops.append(("-", n, cl_s[:40]))
                else:
                    ops.append(("+", n, cl_s[:40]))
        if len(ops) >= 2:
            total = ops[0][1]  # type: ignore[assignment]
            first_snip = ops[0][2][:1].upper() + ops[0][2][1:]
            steps = [f"Start with **`{total}`** ({first_snip})."]
            for sign, n, snippet in ops[1:]:
                prev = total
                total = total + n if sign == "+" else total - n
                steps.append(f"{'Add' if sign=='+' else 'Subtract'} `{n}` ({snippet}): `{prev} {sign} {n}` = **`{total}`**.")
            return MathsResult(True, "maths", {"result": str(total)}, f"Final answer: **`{total}`**.", steps, prefs.method if prefs.method != "auto" else "word_problem")

    return None
