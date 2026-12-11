import math
import warnings

import pytest

from deepseek_wrapper.tools import CalculatorTool


@pytest.fixture
def calc():
    return CalculatorTool()


@pytest.mark.parametrize(
    "expression, expected",
    [
        ("2 + 2", 4),
        ("2 * (3 + 4)", 14),
        ("-5 + +3", -2),
        ("10 / 4", 2.5),
        ("2 ** 10", 1024),
        ("sqrt(16)", 4.0),
        ("factorial(5)", 120),
        ("factorial(5.0)", 120),
        ("round(pi, 2)", 3.14),
    ],
)
def test_valid_expressions(calc, expression, expected):
    result = calc.run(expression=expression)

    assert result.success, result.error
    assert result.content["result"] == pytest.approx(expected)


@pytest.mark.parametrize(
    "expression, message",
    [
        ("1 / 0", "Division by zero"),
        ("unknown(3)", "not supported"),
        ("2 ** 5000", "Exponent too large"),
        ("factorial(5000)", "too large"),
        ("'text' + 1", "Unsupported constant"),
        ("True + 1", "Unsupported constant"),
        ("2 +", "Invalid expression"),
        ("__import__('os')", "not supported"),
    ],
)
def test_errors_are_reported_as_failures(calc, expression, message):
    result = calc.run(expression=expression)

    assert not result.success
    assert message in result.error


def test_failed_results_are_not_cached(calc):
    calc.run(expression="1 / 0")

    assert len(calc.cache) == 0


def test_no_deprecated_ast_nodes_are_used(calc):
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        assert calc.run(expression="1 + 2.5").content["result"] == 3.5


def test_constants(calc):
    assert calc.run(expression="tau / 2").content["result"] == pytest.approx(math.pi)
