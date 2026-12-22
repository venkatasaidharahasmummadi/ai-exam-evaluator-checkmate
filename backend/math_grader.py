"""Deterministic Numerical Grader using Python's `ast` module.

ZERO AI arithmetic and ZERO unsafe `eval()` calls.
Supports +, -, *, /, ^ / **, parentheses, unary +/-, and safe functions:
sqrt(), abs(), round().
"""
from __future__ import annotations

import ast
import math
import operator
import re
from typing import Any, Dict, List, Optional, Tuple


_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS = {
    "sqrt": math.sqrt,
    "abs": abs,
    "round": round,
}


def safe_eval_math(expression: str, variables: Optional[Dict[str, float]] = None) -> float:
    """Safely evaluate a mathematical formula with variable substitution via AST."""
    expr = str(expression or "").replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**")
    vars_map = {k: float(v) for k, v in (variables or {}).items()}
    tree = ast.parse(expr, mode="eval")

    def _eval(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.Name):
            if node.id not in vars_map:
                raise ValueError(f"Unknown variable '{node.id}'")
            return vars_map[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left = _eval(node.left)
            right = _eval(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise ZeroDivisionError("Division by zero in formula")
            return float(_BIN_OPS[type(node.op)](left, right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return float(_UNARY_OPS[type(node.op)](_eval(node.operand)))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            fn = node.func.id.lower()
            if fn not in _SAFE_FUNCS:
                raise ValueError(f"Function '{fn}' is not allowed")
            args = [_eval(a) for a in node.args]
            return float(_SAFE_FUNCS[fn](*args))
        raise ValueError(f"Unsupported syntax element: {type(node).__name__}")

    result = _eval(tree)
    if not math.isfinite(result):
        raise ValueError("Formula evaluated to non-finite number")
    return result


def parse_student_numeric(text: str) -> Tuple[Optional[float], str]:
    """Extract final numeric answer and unit (handles =, em-dash —, en-dash –, and OCR quirks)."""
    cleaned = str(text or "").replace(",", "").replace("—", "=").replace("–", "=")
    eq_matches = re.findall(r"=\s*(-?\d+(?:\.\d+)?)\s*(sq\.?\s*[a-zA-Z]+|[a-zA-Z0/%°^0-9]+)?", cleaned, re.I)
    if eq_matches:
        val_str, unit = eq_matches[-1]
        return float(val_str), (unit or "").strip()
    fallback = re.search(r"(-?\d+(?:\.\d+)?)\s*(sq\.?\s*[a-zA-Z]+|[a-zA-Z/%°^0-9]*)", cleaned, re.I)
    if fallback:
        return float(fallback.group(1)), (fallback.group(2) or "").strip()
    return None, ""


def _norm_unit(u: str) -> str:
    s = (
        str(u or "")
        .lower()
        .replace(" ", "")
        .replace(".", "")
        .replace("b00ks", "book")
        .replace("0", "o")
        .replace("ohms", "ohm")
        .replace("rs", "inr")
        .replace("₹", "inr")
    )
    # Normalize common singular/plural exam units
    for pl, sg in (
        ("minutes", "minute"), ("mins", "minute"), ("min", "minute"),
        ("hours", "hour"), ("hrs", "hour"), ("hr", "hour"),
        ("books", "book"), ("apples", "apple"), ("grams", "g"),
        ("kilograms", "kg"), ("sqcm", "sqcm"), ("sqm", "sqm"),
    ):
        if s == pl:
            return sg
    return s


def evaluate_numerical(
    student_text: str,
    spec: Dict[str, Any],
    ocr_pending_count: int = 0,
) -> Dict[str, Any]:
    """Grade a numerical answer deterministically with step trace, unit check & method partial credit."""
    expected = safe_eval_math(spec["formula"], spec.get("variables", {}))
    max_marks = float(spec["max_marks"])
    tol_pct = float(spec.get("tolerance_pct", 1.0))
    tol_abs = max(0.001, abs(expected) * (tol_pct / 100.0))
    expected_unit = str(spec.get("unit", "") or "")

    extracted_val, extracted_unit = parse_student_numeric(student_text)
    exp_u = _norm_unit(expected_unit)
    stu_u = _norm_unit(extracted_unit)
    unit_ok = (exp_u == stu_u) if (not exp_u or not stu_u) else (stu_u == exp_u or stu_u.startswith(exp_u))

    compact = re.sub(r"\s+", "", str(student_text or "").lower())
    hints = spec.get("method_hints", [])
    formula_shown = any(re.sub(r"\s+", "", h.lower()) in compact for h in hints)

    var_str = ", ".join(f"{k} = {v}" for k, v in spec.get("variables", {}).items())
    steps: List[str] = [
        f"Given: {var_str}",
        f"Formula: {spec['formula']}",
        f"Exact Python AST Result: {round(expected, 4)} {expected_unit}".strip(),
    ]

    confidence = 0.96
    if extracted_val is None:
        score = round(max_marks * 0.25, 2) if formula_shown else 0.0
        status = "needs_review"
        confidence = 0.35
        steps.append("Student Answer: Could not extract a final numeric value.")
        feedback = "No clear final number detected; routed to teacher review."
    else:
        diff = abs(extracted_val - expected)
        val_ok = diff <= tol_abs
        # Catch classic OCR dropped decimal dot (e.g. "39943" for "399.43" or "25kg" for "2.5kg")
        ocr_decimal_drop = (
            not val_ok
            and expected != 0
            and (
                abs((extracted_val / 100.0) - expected) <= tol_abs
                or abs((extracted_val / 10.0) - expected) <= tol_abs
            )
        )
        steps.append(
            f"Extracted Student Value: {extracted_val} {extracted_unit} "
            f"(Δ = {round(diff, 4)}, tol ±{round(tol_abs, 4)})"
        )
        if val_ok and unit_ok:
            score = max_marks
            status = "correct"
            steps.append("Result: Exact deterministic match + correct unit.")
            feedback = f"Exact numerical match ({round(expected, 2)} {expected_unit}). Full {max_marks:g}/{max_marks:g} awarded via deterministic AST calculator."
        elif val_ok and not unit_ok:
            penalty = min(1.0, round(max_marks * 0.2, 2))
            score = round(max_marks - penalty, 2)
            status = "partial"
            steps.append(f'Result: Numeric value exact, unit mismatch/missing (expected "{expected_unit}", got "{extracted_unit or "none"}").')
            feedback = f"Numeric value ({extracted_val}) is exact, but check unit ({expected_unit}). Partial credit: {score:g}/{max_marks:g}."
        elif ocr_decimal_drop:
            score = max_marks
            status = "needs_review"
            confidence = 0.52
            steps.append(f"OCR Alert: Decimal point likely dropped ({extracted_val} → {round(expected, 4)}). Routed to teacher to verify original sheet.")
            feedback = f"Likely OCR dropped decimal point ({extracted_val} vs exact {round(expected, 2)}). Tentatively awarding {max_marks:g}/{max_marks:g} pending quick teacher confirmation."
        elif formula_shown:
            score = round(max_marks * 0.4, 2)
            status = "partial"
            steps.append("Result: Arithmetic error in final value — partial method credit awarded.")
            feedback = f"Good formula setup, but arithmetic differs (expected {round(expected, 2)} {expected_unit}, got {extracted_val}). Method credit: {score:g}/{max_marks:g}."
        else:
            score = 0.0
            status = "wrong"
            steps.append("Result: Value outside tolerance and no valid method detected.")
            feedback = f"Expected {round(expected, 2)} {expected_unit} from {spec['formula']}. Please review substitution and calculation steps."

    if ocr_pending_count > 0:
        confidence = min(confidence, 0.58)

    return {
        "mode": "numerical",
        "expected": round(expected, 4),
        "expected_unit": expected_unit,
        "extracted_value": extracted_val,
        "extracted_unit": extracted_unit,
        "unit_ok": unit_ok,
        "formula_shown": formula_shown,
        "score": score,
        "max_marks": max_marks,
        "status": status,
        "confidence": round(confidence, 2),
        "steps": steps,
        "highlights": [],
        "feedback": feedback,
    }
