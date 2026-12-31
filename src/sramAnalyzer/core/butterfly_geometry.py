"""Bounded monotone PWL geometry; derived square sizes are not validated SNM.

Coordinates are volts. No smoothing, sorting, extrapolation or plateau removal.
Vertical chain edges use right/left limits for the lower/upper square
constraint.
"""

from bisect import bisect_left
from dataclasses import dataclass
import math

EPS = 1e-12


class GeometryError(ValueError):
    """The curves do not form a supported butterfly plot."""


def finite(value):
    """Return the value as a finite float or raise GeometryError."""
    try:
        result = float(value)
    except (ValueError, TypeError, OverflowError) as exc:
        raise GeometryError('Non-numeric coordinate') from exc
    if not math.isfinite(result):
        raise GeometryError('Nonfinite coordinate')
    return result


class Chain:
    """Ordered x-nondecreasing, y-nonincreasing polygonal boundary."""

    def __init__(self, points):
        try:
            self.points = tuple((finite(x), finite(y)) for x, y in points)
        except (TypeError, ValueError) as exc:
            raise GeometryError('Malformed boundary coordinates') from exc
        if len(self.points) < 2:
            raise GeometryError('At least two boundary points required')
        for a, b in zip(self.points, self.points[1:]):
            if b[0] < a[0] or b[1] > a[1] or a == b:
                raise GeometryError(
                    'Unsupported order, increasing boundary or duplicate point'
                )
        if self.points[0][0] >= self.points[-1][0]:
            raise GeometryError('Boundary has no horizontal coverage')
        if not all(
            math.isfinite(self.points[-1][j] - self.points[0][j])
            for j in (0, 1)
        ):
            raise GeometryError('Boundary extent exceeds numerical range')
        groups = []
        for x, y in self.points:
            if groups and groups[-1][0] == x:
                groups[-1][2] = y
            else:
                groups.append([x, y, y])
        self.xs = tuple(g[0] for g in groups)
        self.high = tuple(g[1] for g in groups)
        self.low = tuple(g[2] for g in groups)

    def at(self, x, side='right'):
        """Return y at x, taking the left or right limit on vertical edges."""
        if side not in ('left', 'right'):
            raise GeometryError('Unknown one-sided boundary selection')
        if x < self.xs[0] or x > self.xs[-1]:
            raise GeometryError('Boundary coverage missing; no extrapolation')
        i = bisect_left(self.xs, x)
        if i < len(self.xs) and self.xs[i] == x:
            return (self.high if side == 'left' else self.low)[i]
        a, b = i - 1, i
        u = (x - self.xs[a]) / (self.xs[b] - self.xs[a])
        return self.low[a] + u * (self.high[b] - self.low[a])

    def clipped(self, start, end):
        """Return the part of the chain between two of its points."""
        a, ya = start
        b, yb = end
        if not a < b:
            raise GeometryError('Collapsed intersection interval')
        for point in (start, end):
            # Vertical residual is ill-conditioned on near-vertical inverse
            # segments. Check coordinate-space distance to the actual segment.
            if not any(
                on_segment(point, p, q)
                for p, q in zip(self.points, self.points[1:])
            ):
                raise GeometryError('Intersection is not on chain')
        middle = [
            (x, y)
            for x, y in self.points
            if a < x < b or (x == a and y < ya) or (x == b and y > yb)
        ]
        points = [start, *middle, end]
        return Chain(
            [p for i, p in enumerate(points) if i == 0 or p != points[i - 1]]
        )


def intersections(first, second):
    """Return the points where two chains cross, ordered by x."""
    a = max(first.xs[0], second.xs[0])
    b = min(first.xs[-1], second.xs[-1])
    if not a < b:
        raise GeometryError('Curves have no shared x coverage')
    xs = sorted({a, b, *[x for x in first.xs + second.xs if a < x < b]})
    roots = []
    for x in xs:
        low = max(first.at(x, 'right'), second.at(x, 'right'))
        high = min(first.at(x, 'left'), second.at(x, 'left'))
        if high - low > EPS:
            raise GeometryError(
                'Overlapping vertical boundaries are ambiguous'
            )
        if low <= high + EPS:
            roots.append((x, (low + high) / 2))
    for x, z in zip(xs, xs[1:]):
        f0 = first.at(x, 'right') - second.at(x, 'right')
        f1 = first.at(z, 'left') - second.at(z, 'left')
        if abs(f0) <= EPS and abs(f1) <= EPS:
            raise GeometryError(
                'Coincident or numerically unresolved boundary segment'
            )
        if f0 * f1 < 0:
            fraction = (-f0) / (f1 - f0)
            root = x + (z - x) * fraction
            # Evaluate y on the flatter segment to avoid amplifying the
            # rounded x coordinate through a steep inverse segment.
            ends = [
                (chain.at(x, 'right'), chain.at(z, 'left'))
                for chain in (first, second)
            ]
            y0, y1 = min(ends, key=lambda pair: abs(pair[1] - pair[0]))
            roots.append((root, y0 + fraction * (y1 - y0)))
    roots.sort()
    unique = []
    for p in roots:
        if unique and max(abs(p[j] - unique[-1][j]) for j in (0, 1)) <= EPS:
            continue
        unique.append(p)
    return unique


class Lobe:
    """Closed area between an upper and a lower chain."""

    def __init__(self, upper, lower):
        self.upper, self.lower = upper, lower
        if (upper.xs[0], upper.xs[-1]) != (lower.xs[0], lower.xs[-1]):
            raise GeometryError('Lobe boundaries have mismatched coverage')
        self.a, self.b = upper.xs[0], upper.xs[-1]
        xs = sorted(set(upper.xs + lower.xs))
        for x in xs:
            for side in ('left', 'right'):
                if upper.at(x, side) < lower.at(x, side) - EPS:
                    raise GeometryError('Lobe boundaries cross')
        self.area = sum(
            (z - x)
            * (
                (upper.at(x, 'right') - lower.at(x, 'right'))
                + (upper.at(z, 'left') - lower.at(z, 'left'))
            )
            / 2
            for x, z in zip(xs, xs[1:])
        )
        if not math.isfinite(self.area) or self.area <= 0:
            raise GeometryError('Zero-area or unresolved lobe')
        points = [*upper.points, *reversed(lower.points)]
        self.polygon = [
            p for i, p in enumerate(points) if i == 0 or p != points[i - 1]
        ]
        if self.polygon[-1] == self.polygon[0]:
            self.polygon.pop()


def butterfly_lobes(first, second):
    """Return the three crossings and the two lobes of a butterfly plot."""
    roots = intersections(first, second)
    if len(roots) != 3:
        raise GeometryError(
            f'Expected three isolated intersections; found {len(roots)}'
        )
    lobes, signs = [], []
    for a, b in zip(roots, roots[1:]):
        ca, cb = first.clipped(a, b), second.clipped(a, b)
        x = (a[0] + b[0]) / 2
        d = ca.at(x) - cb.at(x)
        if abs(d) <= EPS:
            raise GeometryError('Tangency or unresolved lobe ordering')
        signs.append(d > 0)
        lobes.append(Lobe(ca, cb) if d > 0 else Lobe(cb, ca))
    if signs[0] == signs[1]:
        raise GeometryError(
            'Tangency does not form the supported two crossing lobes'
        )
    return roots, lobes


def cross(a, b):
    """Return the 2-D cross product of two vectors."""
    return a[0] * b[1] - a[1] * b[0]


def sub(a, b):
    """Return the vector from point b to point a."""
    return (a[0] - b[0], a[1] - b[1])


def on_segment(p, a, b):
    """Return True if p lies on the segment from a to b."""
    length = math.dist(a, b)
    if length == 0:
        return math.dist(p, a) <= EPS
    return (
        abs(cross(sub(p, a), sub(b, a))) <= EPS * length
        and min(a[0], b[0]) - EPS <= p[0] <= max(a[0], b[0]) + EPS
        and min(a[1], b[1]) - EPS <= p[1] <= max(a[1], b[1]) + EPS
    )


def point_in_polygon(p, polygon):
    """Return True if p is inside the polygon or on its edge."""
    inside = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if on_segment(p, a, b):
            return True
        if (a[1] > p[1]) != (b[1] > p[1]):
            x = a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if x > p[0]:
                inside = not inside
    return inside


def edge_cuts(a, b, c, d):
    """Return where segment c-d meets a-b, as fractions along a-b."""
    r, s = sub(b, a), sub(d, c)
    den = cross(r, s)
    q = sub(c, a)
    # Exact zero detects parallel segments; locations use a tolerance.
    if den != 0:
        t, u = cross(q, s) / den, cross(q, r) / den
        return (
            [max(0, min(1, t))]
            if -EPS <= t <= 1 + EPS and -EPS <= u <= 1 + EPS
            else []
        )
    if abs(cross(q, r)) > EPS * math.dist(a, b):
        return []
    axis = 0 if abs(r[0]) >= abs(r[1]) else 1
    if r[axis] == 0:
        return []
    return [
        max(0, min(1, (p[axis] - a[axis]) / r[axis]))
        for p in (c, d)
        if -EPS <= (p[axis] - a[axis]) / r[axis] <= 1 + EPS
    ]


def square_contained(vertices, polygon):
    """Whole boundary test, independently of the monotone-envelope formula."""
    for a, b in zip(vertices, vertices[1:] + vertices[:1]):
        cuts = {0.0, 1.0}
        for c, d in zip(polygon, polygon[1:] + polygon[:1]):
            cuts.update(edge_cuts(a, b, c, d))
        cuts = sorted(cuts)
        samples = cuts + [(x + y) / 2 for x, y in zip(cuts, cuts[1:])]
        if not all(
            point_in_polygon(
                (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), polygon
            )
            for t in samples
        ):
            return False
    return True


def best_position(lobe, size):
    """Return the largest vertical gap for a square of this size, and x."""
    if size < 0 or size > lobe.b - lobe.a:
        return -math.inf, None
    # size already passed the width check. Subtracting a rounded full width
    # can put the computed endpoint just outside the closed interval.
    end = max(lobe.a, lobe.b - size)
    candidates = {lobe.a, end}
    candidates.update(x for x in lobe.lower.xs if lobe.a <= x <= end)
    candidates.update(
        x - size for x in lobe.upper.xs if lobe.a <= x - size <= end
    )
    best = (-math.inf, None)
    for t in sorted(candidates):
        right = min(
            lobe.b, t + size
        )  # arithmetic roundoff at the closed endpoint
        gap = lobe.upper.at(right, 'left') - lobe.lower.at(t, 'right') - size
        if gap > best[0]:
            best = (gap, t)
    return best


def largest_square(lobe, tolerance=1e-7):
    """Find the largest square in a lobe by bisection."""
    tolerance = finite(tolerance)
    if not 0 < tolerance <= 1e-6:
        raise GeometryError('Size bracket target must be in (0, 1 microvolt]')
    low = 0.0
    high = min(lobe.b - lobe.a, lobe.upper.high[0] - lobe.lower.low[-1])
    if high <= 0:
        raise GeometryError('Nonpositive lobe extent')
    iterations = 0
    if best_position(lobe, high)[0] >= 0:
        low = high
    else:
        while high - low > tolerance:
            middle = (low + high) / 2
            if middle == low or middle == high:
                raise GeometryError(
                    'Requested bracket below floating resolution'
                )
            if best_position(lobe, middle)[0] >= 0:
                low = middle
            else:
                high = middle
            iterations += 1
    if low <= 0:
        raise GeometryError('No positive resolved lower size bound')
    gap, x = best_position(lobe, low)
    y = lobe.lower.at(x, 'right')
    vertices = [(x, y), (x + low, y), (x + low, y + low), (x, y + low)]
    if gap < 0 or not square_contained(vertices, lobe.polygon):
        raise GeometryError('Independent whole-boundary containment failed')
    return {
        'side_lower_v': low,
        'side_upper_v': high,
        'algorithm_bracket_v': high - low,
        'lower_left_v': [x, y],
        'vertices_v': vertices,
        'boundary_contained': True,
        'iterations': iterations,
        'area_v2': lobe.area,
        'snm_v': None,
    }


@dataclass
class VTC:
    """One measured voltage transfer curve and its expected sweep grid."""

    sweep: list
    output: list
    run_id: str
    conditions: dict
    expected_start: float
    expected_step: float
    expected_count: int
    unit: str = 'V'

    def checked(self):
        """Return the sweep and output after checking grid and order."""
        if (
            self.unit != 'V'
            or not isinstance(self.run_id, str)
            or not self.run_id
            or not isinstance(self.conditions, dict)
            or not self.conditions
        ):
            raise GeometryError(
                'Voltage units and run/condition identity required'
            )
        if not isinstance(self.sweep, (list, tuple)) or not isinstance(
            self.output, (list, tuple)
        ):
            raise GeometryError(
                'VTC samples must be explicit ordered sequences'
            )
        start, step = finite(self.expected_start), finite(self.expected_step)
        if (
            step <= 0
            or type(self.expected_count) is not int
            or self.expected_count < 2
        ):
            raise GeometryError('Invalid expected sweep grid')
        if (
            len(self.sweep) != self.expected_count
            or len(self.output) != self.expected_count
        ):
            raise GeometryError('Incomplete VTC coverage')
        x, y = [finite(v) for v in self.sweep], [
            finite(v) for v in self.output
        ]
        if any(b <= a for a, b in zip(x, x[1:])):
            raise GeometryError(
                'Sweep must increase strictly; no implicit reversal'
            )
        if max(abs(v - (start + i * step)) for i, v in enumerate(x)) > 1e-9:
            raise GeometryError('Sweep does not match frozen grid')
        if any(b > a for a, b in zip(y, y[1:])):
            raise GeometryError('Nonmonotone output unsupported; no smoothing')
        return x, y


def extract_vtcs(fq, fqb, tolerance=1e-7):
    """Return the butterfly geometry from two transfer curves."""
    if fq.run_id == fqb.run_id or fq.conditions != fqb.conditions:
        raise GeometryError(
            'Independent runs with identical conditions required'
        )
    x, q = fq.checked()
    sweep, qb = fqb.checked()
    first = Chain(list(zip(x, q)))
    second = Chain(list(reversed(list(zip(qb, sweep)))))
    roots, lobes = butterfly_lobes(first, second)
    results = [largest_square(lobe, tolerance) for lobe in lobes]
    # x=QB, y=Q: lower-x lobe represents the high-Q side.
    for result, label in zip(results, ('q_high', 'q_low')):
        result['state_side'] = label
    return {
        'status': 'exploratory_geometry_only',
        'snm_v': None,
        'intersections_v': roots,
        'lobes': results,
        'limiting_lower_v': min(r['side_lower_v'] for r in results),
        'limiting_upper_v': min(r['side_upper_v'] for r in results),
        'limiting_state_candidates': [
            r['state_side']
            for r in results
            if r['side_lower_v'] <= min(s['side_upper_v'] for s in results)
        ],
        'transformations': [
            'Fqb mapped to (QB,Q) and traversal reversed; no data smoothing'
        ],
        'sampling_uncertainty_v': None,
        'independent_electrical_validation': 'not_performed',
    }
