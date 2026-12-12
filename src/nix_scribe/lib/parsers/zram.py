import ast
from dataclasses import dataclass


@dataclass(frozen=True)
class ZramSize:
    """Parsed components of a zram-generator.conf zram-size expression."""

    ram_fraction: float | None = None
    max_mib: float | None = None


def _eval_linear(node: ast.AST) -> tuple[float, float] | None:
    """Evaluate an AST node as an affine expression (ram_coeff, const_mib)."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if isinstance(node.value, bool):
            return None
        return (0.0, float(node.value))

    if isinstance(node, ast.Name) and node.id == "ram":
        return (1.0, 0.0)

    if isinstance(node, ast.UnaryOp):
        inner = _eval_linear(node.operand)
        if inner is None:
            return None
        if isinstance(node.op, ast.UAdd):
            return inner
        if isinstance(node.op, ast.USub):
            return (-inner[0], -inner[1])
        return None

    if isinstance(node, ast.BinOp):
        left = _eval_linear(node.left)
        right = _eval_linear(node.right)
        if left is None or right is None:
            return None

        a1, b1 = left
        a2, b2 = right
        if isinstance(node.op, ast.Add):
            return (a1 + a2, b1 + b2)
        if isinstance(node.op, ast.Sub):
            return (a1 - a2, b1 - b2)
        if isinstance(node.op, ast.Mult):
            if a1 == 0.0:
                return (b1 * a2, b1 * b2)
            if a2 == 0.0:
                return (a1 * b2, b1 * b2)
            return None
        if isinstance(node.op, ast.Div):
            if a2 == 0.0 and b2 != 0.0:
                return (a1 / b2, b1 / b2)
            return None

    return None


def parse_zram_size(expr: str) -> ZramSize | None:
    """Parse a zram-generator.conf zram-size expression into ram fraction and/or MiB cap."""
    text = expr.strip()
    if not text:
        return None

    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None

    body = tree.body

    if (
        isinstance(body, ast.Call)
        and isinstance(body.func, ast.Name)
        and body.func.id == "min"
        and len(body.args) == 2
        and not body.keywords
    ):
        first = _eval_linear(body.args[0])
        second = _eval_linear(body.args[1])
        if first is None or second is None:
            return None

        if first[0] > 0.0 and first[1] == 0.0 and second[0] == 0.0 and second[1] > 0.0:
            return ZramSize(ram_fraction=first[0], max_mib=second[1])
        if second[0] > 0.0 and second[1] == 0.0 and first[0] == 0.0 and first[1] > 0.0:
            return ZramSize(ram_fraction=second[0], max_mib=first[1])
        return None

    linear = _eval_linear(body)
    if linear is None:
        return None

    ram_coeff, const_mib = linear
    if ram_coeff > 0.0 and const_mib == 0.0:
        return ZramSize(ram_fraction=ram_coeff)
    if ram_coeff == 0.0 and const_mib > 0.0:
        return ZramSize(max_mib=const_mib)

    return None
