"""Tests for the upgraded maths handling: word operators, new operations and safety guards."""

from __future__ import annotations

import time
import unittest

from assistant.tools.maths import solve_maths


class TestWordOperators(unittest.TestCase):
    def test_word_operators_do_not_become_symbols(self) -> None:
        self.assertEqual(solve_maths("what is 12 times 4").value["result"], "48")
        self.assertEqual(solve_maths("what is 2 plus 3").value["result"], "5")
        self.assertEqual(solve_maths("10 minus 4").value["result"], "6")
        self.assertEqual(solve_maths("20 divided by 5").value["result"], "4")
        self.assertEqual(solve_maths("2 to the power of 8").value["result"], "256")
        self.assertEqual(solve_maths("what is 3 squared").value["result"], "9")
        self.assertEqual(solve_maths("square root of 144").value["result"], "12")
        self.assertEqual(solve_maths("sqrt of 144").value["result"], "12")

    def test_unknown_words_are_refused_not_multiplied(self) -> None:
        out = solve_maths("what is the meaning of life")
        self.assertFalse(out.ok)
        self.assertEqual(out.kind, "maths_error")


class TestNewOperations(unittest.TestCase):
    def test_percent_family(self) -> None:
        self.assertEqual(solve_maths("percentage increase from 50 to 75").value["result"], "50")
        self.assertEqual(solve_maths("25% off 1499").value["result"], "1124.25")
        self.assertEqual(solve_maths("20 is what percent of 80").value["result"], "25")
        self.assertEqual(solve_maths("increase 200 by 10%").value["result"], "220")
        self.assertEqual(solve_maths("decrease 500 by 20%").value["result"], "400")

    def test_geometry(self) -> None:
        self.assertTrue(solve_maths("area of a circle with radius 5").value["result"].startswith("78.53"))
        self.assertEqual(solve_maths("area of a triangle with base 10 and height 6").value["result"], "30")
        self.assertEqual(solve_maths("volume of a cube with side 3").value["result"], "27")

    def test_number_theory(self) -> None:
        self.assertEqual(solve_maths("gcd of 12 and 18").value["result"], "6")
        self.assertEqual(solve_maths("lcm of 4 and 6").value["result"], "12")
        self.assertEqual(solve_maths("is 17 prime").value["result"], "True")
        self.assertEqual(solve_maths("5 choose 2").value["result"], "10")
        self.assertEqual(solve_maths("round 3.14159 to 2 decimal places").value["result"], "3.14")

    def test_time_units(self) -> None:
        self.assertEqual(solve_maths("convert 2 hours to minutes").value["result"], "120")
        self.assertEqual(solve_maths("how many minutes in 3 hours").value["result"], "180")


class TestMathsSafety(unittest.TestCase):
    def test_chained_powers_refused_quickly(self) -> None:
        start = time.perf_counter()
        out = solve_maths("what is 9^9^9")
        elapsed = time.perf_counter() - start
        self.assertFalse(out.ok)
        self.assertLess(elapsed, 1.0)

    def test_huge_exponent_refused(self) -> None:
        out = solve_maths("2 ^ 100000")
        self.assertFalse(out.ok)

    def test_division_by_zero_and_factorial_bound(self) -> None:
        self.assertEqual(solve_maths("10 / 0").kind, "division_by_zero")
        self.assertFalse(solve_maths("500 factorial").ok)


if __name__ == "__main__":
    unittest.main()
