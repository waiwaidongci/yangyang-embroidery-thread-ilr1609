"""Convert thread coverage into three interpretable orthonormal balances."""
from math import exp, fsum, log, sqrt


COLORS = ("scarlet", "ochre", "indigo", "jade")
AXES = ("warm_cool_balance", "scarlet_ochre_balance", "indigo_jade_balance")
_BASIS = (
    (0.5, 0.5, -0.5, -0.5),
    (1 / sqrt(2), -1 / sqrt(2), 0.0, 0.0),
    (0.0, 0.0, 1 / sqrt(2), -1 / sqrt(2)),
)


def composition(counts):
    total = sum(counts)
    if total < 40:
        raise ValueError("Color coverage needs at least 40 sampled stitch points.")
    zeros = sum(count == 0 for count in counts)
    replacement = 0.5 / total
    return [count / total * (1 - zeros * replacement) if count else replacement for count in counts]


def encode(shares):
    logs = [log(value) for value in shares]
    return [fsum(weight * value for weight, value in zip(axis, logs)) for axis in _BASIS]


def decode(coords):
    clr = [fsum(weight * coord for weight, coord in zip(pole, coords)) for pole in zip(*_BASIS)]
    scaled = [exp(value - max(clr)) for value in clr]
    return [value / fsum(scaled) for value in scaled]
