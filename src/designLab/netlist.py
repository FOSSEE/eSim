"""Read an eSim Ngspice netlist into a form the batch engine can replicate.

eSim writes one flat netlist per project (``<project>.cir.out``): a title
line, element lines, ``.include`` cards for device models, one analysis
card and a ``.control`` block that runs it and prints the results.  Design
Lab needs the same circuit many times over with different part values, so
this module separates what is circuit from what is run harness:

* ``header`` cards stay at the top level of every generated deck
  (includes, models, subcircuit definitions, options);
* ``body`` lines are the circuit itself and go inside one subcircuit;
* the analysis card and the control block are dropped, because the engine
  supplies its own.

Only what can be replicated safely is accepted.  Anything else raises
``NetlistError`` with the line and the reason, before any simulator starts.
Nothing here imports Qt, SciPy or Matplotlib.
"""
import locale
import os
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

# SPICE scale factors.  ``m`` is milli and ``meg`` is mega, in any case;
# letters after the factor are a unit and are ignored ("10uF", "1kOhm").
# They are applied in decimal, so "10u" is exactly the float 1e-05 and not
# 10 * 1e-06 = 9.999999999999999e-06.
_SCALE = {
    't': Decimal('1e12'), 'g': Decimal('1e9'), 'meg': Decimal('1e6'),
    'k': Decimal('1e3'), 'mil': Decimal('25.4e-6'), 'm': Decimal('1e-3'),
    'u': Decimal('1e-6'), 'µ': Decimal('1e-6'), 'μ': Decimal('1e-6'),
    'n': Decimal('1e-9'), 'p': Decimal('1e-12'),
    'f': Decimal('1e-15'), 'a': Decimal('1e-18'),
}
_NUMBER = re.compile(
    r'^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(meg|mil|[tgkmuµμnpfa])?'
    r'[a-zΩΩ]*$', re.IGNORECASE)

# Element letters that may sit inside the replicated cell unchanged.
_BODY_LETTERS = set('rclvidqmjxegfhbkswtz')
# Parts whose value Design Lab may vary, and where that value sits.
_TUNABLE = {'r': 'resistor', 'c': 'capacitor', 'l': 'inductor'}
# Dot cards kept at the top level of every generated deck.
_HEADER_CARDS = ('.include', '.inc', '.lib', '.model', '.param',
                 '.options', '.option', '.temp', '.func')
# Dot cards that belong to the run harness and are replaced by the engine.
_ANALYSIS_CARDS = ('.ac', '.tran', '.dc', '.op', '.noise', '.tf', '.pz',
                   '.sens', '.disto', '.four')
_DROPPED_CARDS = ('.save', '.print', '.plot', '.probe', '.meas',
                  '.measure', '.width', '.ic', '.nodeset', '.title')
# Where a trailing comment starts: ``;`` anywhere, ``$`` and ``//`` after a
# space (``$`` may also follow a comma).  Quoted text is skipped over.
_COMMENT = re.compile(r'"[^"]*"|(?P<comment>;|(?:^|(?<=[\s,]))\$'
                      r'|(?:^|(?<=\s))//)')
# eSim marks the nodes a user probed with comment lines such as
# "* u1  in plot_v1"; the second word is the node.
_PROBE = re.compile(r'^\*\s*u\d+\s+(\S+)\s+plot_(?:v1|db|log|phase)\b',
                    re.IGNORECASE)
_GROUND = {'0', 'gnd'}
# How many leading tokens after the name are nodes, per element letter.
_NODE_COUNT = {'r': 2, 'c': 2, 'l': 2, 'v': 2, 'i': 2, 'd': 2, 'q': 3,
               'j': 3, 'z': 3, 'm': 4, 'e': 4, 'g': 4, 's': 4, 't': 4,
               'f': 2, 'h': 2, 'b': 2, 'w': 2}
# Words that start the value part of a controlled source, so what follows
# the two output nodes is an expression and not two more nodes.
_SOURCE_KEYWORDS = ('value', 'vol', 'cur', 'poly', 'table', 'laplace',
                    'freq', 'pwl', 'and', 'or', 'nand', 'nor')


def _is_number(token: str) -> bool:
    try:
        parse_value(token)
    except ValueError:
        return False
    return True


def line_nodes(line: str) -> List[str]:
    """The node names an element line connects to, lower-cased.

    Only tokens in node positions count: a value such as ``1k`` or a
    model name is never mistaken for a node.
    """
    tokens = re.sub(r'\s*=\s*', '=', line).split()
    letter = tokens[0][0].lower()
    if letter == 'x':
        plain = [t for t in tokens[1:]
                 if '=' not in t and t.lower() != 'params:']
        # The last is the cell name; "x1 (a b) cell" is allowed.
        return [t.strip('()').lower() for t in plain[:-1]]
    count = _NODE_COUNT.get(letter, 0)
    if letter == 'q' and len(tokens) >= 6 and '=' not in tokens[5] \
            and not _is_number(tokens[5]):
        count = 4                 # collector base emitter substrate model
    if letter in 'eg':
        rest = [t.lower() for t in tokens[3:5]]
        if len(rest) < 2 or any(
                t.startswith(_SOURCE_KEYWORDS) or '=' in t or '{' in t
                or '(' in t for t in rest):
            count = 2             # the rest is an expression
    return [t.strip('()').lower() for t in tokens[1:1 + count]]


class NetlistError(ValueError):
    """A netlist Design Lab cannot replicate, with where and why."""

    def __init__(self, reason: str, line_no: Optional[int] = None,
                 line: str = '') -> None:
        self.reason = reason
        self.line_no = line_no
        self.line = line
        where = '' if line_no is None else ' (line %d: %s)' % (
            line_no, line.strip()[:60])
        super().__init__(reason + where)


def parse_value(token: str) -> float:
    """Return a SPICE number such as ``4.7k``, ``10uF`` or ``1e-9``.

    Raises ``ValueError`` when the token is not a plain number, which is how
    expressions and parameter references (``{rload}``) are told apart from
    values that can be varied.
    """
    match = _NUMBER.match(token.strip())
    if not match:
        raise ValueError('not a plain SPICE number: %r' % token)
    scale = match.group(2)
    number = Decimal(match.group(1))
    return float(number * _SCALE[scale.lower()] if scale else number)


def format_value(value: float) -> str:
    """Render a part value so Ngspice reads back the same float."""
    return '%.17g' % float(value)


@dataclass(frozen=True)
class Part:
    """One resistor, capacitor or inductor whose value may be varied."""

    name: str            # as written in the netlist, lower-cased ("r1")
    kind: str            # "resistor", "capacitor" or "inductor"
    value: float         # nominal value in SI units
    body_index: int      # index into Deck.body
    token_index: int     # which whitespace token of that line is the value


@dataclass
class Deck:
    """A parsed eSim netlist, split into circuit and harness."""

    path: str
    title: str
    header: List[str] = field(default_factory=list)
    body: List[str] = field(default_factory=list)
    parts: List[Part] = field(default_factory=list)
    probes: List[str] = field(default_factory=list)
    ac_sources: List[str] = field(default_factory=list)
    analysis: Optional[str] = None
    notes: List[str] = field(default_factory=list)

    def part(self, name: str) -> Part:
        """Return the tunable part called ``name`` (case-insensitive)."""
        wanted = name.lower()
        for part in self.parts:
            if part.name == wanted:
                return part
        raise KeyError('no tunable part named %r; available: %s' % (
            name, ', '.join(p.name for p in self.parts) or 'none'))

    def nodes(self) -> List[str]:
        """Every node the circuit's elements connect to, first seen
        first, without the ground node."""
        seen: Dict[str, None] = {}
        for line in self.body:
            for node in line_nodes(line):
                if node not in _GROUND:
                    seen.setdefault(node, None)
        return list(seen)


def _read_lines(path: str) -> List[str]:
    """The lines of a netlist or library, whatever wrote it.

    eSim writes netlists in the system's own encoding, which on Windows is
    not UTF-8, so a library path such as ``C:/Users/José`` would lose its
    accent (and the file would not be found) if UTF-8 were assumed.
    """
    with open(path, 'rb') as handle:
        blob = handle.read()
    try:
        text = blob.decode('utf-8-sig')
    except UnicodeDecodeError:
        encoding = locale.getpreferredencoding(False)
        if encoding.lower().replace('-', '') == 'utf8':
            encoding = 'cp1252'
        text = blob.decode(encoding, errors='replace')
    return re.split(r'\r\n|\r|\n', text) if text else []


def _strip_comment(line: str) -> str:
    """``line`` without its trailing comment, as Ngspice reads it."""
    is_include = line.lstrip().lower().startswith(('.inc', '.lib'))
    for match in _COMMENT.finditer(line):
        mark = match.group('comment')
        if mark and not (mark == '//' and is_include):   # //server/share
            return line[:match.start()].rstrip()
    return line


def _fold(lines: Sequence[str]) -> List[Tuple[int, str]]:
    """Join ``+`` continuation lines onto the line they continue.

    A continuation attaches to the last line that is neither blank nor a
    comment, as in SPICE, and may be indented.  Trailing comments are
    removed first: left in, one would swallow the continuation.
    """
    folded: List[Tuple[int, str]] = []
    target = None                 # index in `folded` a '+' line extends
    for number, raw in enumerate(lines, start=1):
        line = raw.rstrip('\r\n')
        stripped = line.strip()
        if not stripped.startswith('*'):
            line = _strip_comment(line)
            stripped = line.strip()
        if stripped.startswith('+') and target is not None:
            first, text = folded[target]
            folded[target] = (first, text + ' ' + stripped[1:].strip())
            continue
        folded.append((number, line))
        if stripped and not stripped.startswith('*'):
            target = len(folded) - 1
    return folded


def _include_target(card: str, line_no: Optional[int] = None
                    ) -> Tuple[str, str, str]:
    """Split an include card into (keyword, path, trailing text).

    ``.include`` takes one file name, which may hold spaces with or
    without quotes (eSim writes library paths unquoted).  ``.lib`` may
    name a section after the file.  An unclosed quote is an error.
    """
    pieces = card.split(None, 1)
    keyword = pieces[0]
    rest = pieces[1].strip() if len(pieces) > 1 else ''
    if rest[:1] in ('"', "'"):
        end = rest.find(rest[0], 1)
        if end < 0:
            raise NetlistError('a quoted file name is never closed',
                               line_no, card)
        return keyword, rest[1:end], rest[end + 1:]
    if keyword.lower() == '.lib' and ' ' in rest:
        path, section = rest.rsplit(None, 1)
        return keyword, path, ' ' + section
    return keyword, rest, ''


def _refuse_shared_state(path: str, seen: set) -> None:
    """Refuse an included file that would tie circuit copies together.

    A ``.global`` node is one node for the whole deck, so every copy of
    the circuit would share it and the copies would no longer be
    independent: each row's answer would depend on its neighbours.  The
    check follows nested includes.  A file that cannot be read is left
    for Ngspice to report.
    """
    key = os.path.normcase(os.path.abspath(path))
    if key in seen or not os.path.isfile(path):
        return
    seen.add(key)
    _refuse_unsafe_lines(_fold(_read_lines(path)), os.path.dirname(path),
                         os.path.basename(path), seen)


def _refuse_unsafe_lines(folded, base_dir: str, where: str,
                         seen: set) -> None:
    """Refuse ``.global`` and XSPICE lines; follow nested includes.

    Used for included files and for subcircuit definitions written
    inline, which are copied through to the deck as they are.
    """
    for line_no, line in folded:
        stripped = line.strip()
        words = stripped.lower().split()
        if not words or stripped.startswith('*'):
            continue
        if words[0] == '.global':
            raise NetlistError(
                '%s declares a .global node, which would tie every copy '
                'of the circuit together' % where, line_no, line)
        if words[0][0] == 'a':
            raise NetlistError(
                '%s uses an XSPICE code model (%s), which Design Lab '
                'does not support' % (where, words[0]), line_no, line)
        if words[0] in ('.include', '.inc', '.lib') and len(words) > 1:
            _keyword, nested, _tail = _include_target(stripped, line_no)
            if not os.path.isabs(nested):
                nested = os.path.join(base_dir, nested)
            _refuse_shared_state(nested, seen)


def _absolute_include(card: str, base_dir: str) -> str:
    """Rewrite a relative ``.include``/``.lib`` path against the netlist.

    The engine runs each deck in a private temporary folder, so a bare
    ``.include NPN.lib`` would no longer be found.  Includes nested inside
    the included file keep working: Ngspice resolves those against the
    file that names them.
    """
    if len(card.split(None, 1)) < 2:
        return card
    keyword, target, tail = _include_target(card)
    if not os.path.isabs(target):
        target = os.path.join(base_dir, target)
    _refuse_shared_state(target, set())
    target = os.path.normpath(target).replace('\\', '/')
    return '%s "%s"%s' % (keyword, target, tail)


def read_netlist(path: str) -> Deck:
    """Parse ``path`` (an eSim ``.cir.out``) into a :class:`Deck`."""
    raw_lines = _read_lines(path)
    if not raw_lines:
        raise NetlistError('the netlist is empty')

    base_dir = os.path.dirname(os.path.abspath(path))
    deck = Deck(path=os.path.abspath(path), title=raw_lines[0].strip())
    in_control = False
    subckt_depth = 0

    for line_no, line in _fold(raw_lines[1:]):
        line_no += 1                      # the title was line 1
        stripped = line.strip()
        if not stripped:
            continue
        lower = stripped.lower()
        first_word = lower.split()[0]

        if in_control:
            if first_word == '.endc':
                in_control = False
            continue
        if first_word == '.control':
            in_control = True
            continue
        if first_word == '.end':
            break

        if subckt_depth:
            # Inside a subcircuit definition written in the netlist: it
            # is copied through, so it gets the same checks as an
            # included file, and its own includes are made absolute.
            if stripped[0] != '*':
                _refuse_unsafe_lines([(line_no, stripped)], base_dir,
                                     'a subcircuit definition', set())
            if first_word in ('.include', '.inc', '.lib'):
                stripped = _absolute_include(stripped, base_dir)
            deck.header.append(stripped)
            if first_word == '.subckt':
                subckt_depth += 1
            elif first_word == '.ends':
                subckt_depth -= 1
            continue

        if stripped[0] == '*':
            probe = _PROBE.match(stripped)
            if probe:
                node = probe.group(1).lower()
                if node not in _GROUND and node not in deck.probes:
                    deck.probes.append(node)
            continue

        if stripped[0] == '.':
            if first_word == '.subckt':
                subckt_depth = 1
                deck.header.append(stripped)
            elif first_word in ('.include', '.inc', '.lib'):
                deck.header.append(_absolute_include(stripped, base_dir))
            elif first_word in _HEADER_CARDS:
                deck.header.append(stripped)
            elif first_word in _ANALYSIS_CARDS:
                if deck.analysis is None:
                    deck.analysis = stripped
            elif first_word in _DROPPED_CARDS:
                deck.notes.append('ignored %s' % first_word)
            elif first_word == '.global':
                raise NetlistError(
                    'a .global node would tie every copy of the circuit '
                    'together', line_no, stripped)
            else:
                raise NetlistError(
                    'unsupported card %s' % first_word, line_no, stripped)
            continue

        letter = lower[0]
        if letter == 'a':
            raise NetlistError(
                'XSPICE code models and digital bridges are not supported',
                line_no, stripped)
        if letter not in _BODY_LETTERS:
            raise NetlistError(
                'unrecognised element %r' % stripped.split()[0],
                line_no, stripped)

        tokens = stripped.split()
        if letter in _TUNABLE:
            if len(tokens) < 4:
                raise NetlistError(
                    'a %s needs two nodes and a value' % _TUNABLE[letter],
                    line_no, stripped)
            try:
                value = parse_value(tokens[3])
            except ValueError:
                value = None        # an expression or a model name: fixed
            if value is not None and value > 0:
                deck.parts.append(Part(
                    name=tokens[0].lower(), kind=_TUNABLE[letter],
                    value=value, body_index=len(deck.body), token_index=3))
        elif letter in 'vi' and any(
                word == 'ac' or word.startswith('ac=')
                for word in re.sub(r'\s*=\s*', '=', lower).split()[3:]):
            # Only after the two nodes: a node may itself be called "ac".
            deck.ac_sources.append(tokens[0].lower())
        deck.body.append(stripped)

    if subckt_depth:
        raise NetlistError('a .subckt block is never closed with .ends')
    if not deck.body:
        raise NetlistError('the netlist has no circuit elements')
    names = [part.name for part in deck.parts]
    if len(set(names)) != len(names):
        raise NetlistError('two parts share one name: %s' % ', '.join(
            sorted(n for n in set(names) if names.count(n) > 1)))
    return deck
