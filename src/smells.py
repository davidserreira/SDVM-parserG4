"""Catálogo de smells: deteção (TU), refactoring (TP com `innermost`) e injeção
(`once_randomTP`). Ver o catálogo no relatório (§4).

Smells automáticos: a deteção é "as posições onde o refactoring se aplica", por isso
detetar e eliminar ficam sempre coerentes ("TD removal = refactorings", TechnicalDebt
slide 19), e cada injeção é exatamente desfeita pelo refactoring correspondente.
Smells estruturais: deteção (entram no diagnóstico e no TD); quatro deles (SI, MN, CX, DUP)
têm um refactoring opcional, que só se aplica com `readability=True`.

Regra de ouro: um refactoring não muda o comportamento. Em caso de dúvida sobre tipos
ou efeitos, a regra não se aplica (ver analysis.py).
"""

import copy
import random
import re
from collections import Counter
from dataclasses import dataclass
from typing import Callable

from analysis import Context, is_pure
from ast_sdvm import *
from pretty_printer import dangles, pretty
from pyztrategic.strategy import StrategicError, full_tdTP, innermost
from strategies_ext import (
    ancestors, apply_tp, collect, fail, first_of, once_randomTP, parent,
    to_sdvm_zipper, tp, tpz, try_tp, tu, tuz,
)

# Limiares (CodeSmells, slides 17–25: função > ~40–50 linhas, >= 4 parâmetros,
# indentação > 3–4 níveis). Ficam aqui para serem fáceis de discutir/afinar.
LONG_FUNCTION_NCLOC = 40
LONG_PARAMETER_LIST = 4
DEEP_NESTING = 3
COMPLEX_CONDITION_OPS = 3          # nº de && / || numa condição
MAGIC_NUMBER_ALLOWED = {0, 1}
DUPLICATE_WINDOW = 3               # nº de instruções seguidas iguais

STMTS = (Block, VarDecl, ArrayDecl, Assign, IndexAssign, If, While, For,
         Return, Print, Read, Break, Continue, CallStmt)
EXPS = (IntLit, FloatLit, CharLit, StringLit, BoolLit, Var, Index, Call, Cast,
        Pos, Neg, Not, Or, And, Eq, Neq, Lt, Le, Gt, Ge, Add, Sub, Mul, Div, Mod)
CONTROL = (If, While, For)
JUMPS = (Return, Break, Continue)


@dataclass
class Finding:
    code: str
    function: str | None
    detail: str
    gap: int = 0                                # unidades acima do limiar (custos lineares)
    line: int | None = None                     # linha no ficheiro (None em nós criados pelas transformações)


@dataclass
class Smell:
    code: str
    name: str
    group: str
    # Minutos de remediação (principal do TD): o tempo da regra equivalente do SonarQube
    # (`sonar`), consultado no servidor (api/rules/show). Ver relatório §4.5.
    cost: int
    detect: Callable[[Context], list[Finding]]
    refactor: Callable | None = None            # ctx -> worker(node, z)
    inject: Callable | None = None              # (ctx, rng) -> worker(node, z)
    # Refactorings opcionais, "de legibilidade" (SI, MN, CX, DUP): não fazem parte do `refactor()`
    # por omissão, porque inventam nomes (variáveis, constantes, funções) e por isso
    # não desfazem as injeções. Pedem-se com `refactor(p, readability=True)` ou `codes=`.
    opt_in: bool = False
    sonar: str = ""                             # regra equivalente do SonarQube
    # Custo linear, como nas regras "linear with offset" do SonarQube:
    # custo = cost + cost_per_gap × finding.gap
    cost_per_gap: int = 0
    gap_unit: str = ""


# --------------------------------------------------------------------- utilitários

def short(node, width=70):
    lines = pretty(node).strip().splitlines()
    s = lines[0] + (" ..." if len(lines) > 1 else "")
    return s if len(s) <= width else s[:width - 3] + "..."


def line_at(z):
    """Linha da instrução (ou função) mais próxima que contém a posição `z`: as expressões
    não guardam linha, ficam com a da instrução onde estão."""
    u = z
    while u is not None:
        if (line := getattr(u.node(), "line", None)) is not None:
            return line
        u = u.up()
    return None


def stmt_position(z):
    """True se o nó em `z` está numa posição de instrução: elemento de um bloco ou
    corpo de if/while/for (exclui p.ex. o `init`/`update` do for e o corpo da função)."""
    node = z.node()
    if not isinstance(node, STMTS):
        return False
    up = z.up()
    if up is None:
        return False
    p = up.node()
    if isinstance(p, list):
        gp = up.up()
        return gp is not None and isinstance(gp.node(), Block)
    match p:
        case If():
            return node is p.then or node is p.orelse
        case While() | For():
            return node is p.body
    return False


def functions(ctx):
    return list(ctx.functions.values())


def detect_by_refactor(code, refactor):
    """Deteção = posições onde o worker de refactoring se aplica."""
    def detect(ctx):
        worker = refactor(ctx)

        def finder(node, z):
            worker(node, z)                     # StrategicError se não se aplica
            return [Finding(code, ctx.function_at(z), short(node), line=line_at(z))]
        return collect(tuz(finder), ctx.program)
    return detect


# ===================================================================== Smells automáticos

# --- RB: Redundant Boolean ------------------------------------------------------------

def _returned_bool(s):
    match s:
        case Return(BoolLit(b)) | Block([Return(BoolLit(b))]):
            return b
    return None


def rb_refactor(ctx):
    def redundant_boolean(node, z):
        if not isinstance(node, (Eq, Neq, Not, And, Or, If)):
            fail()
        env = ctx.env_at(z)

        def is_bool(e):
            return ctx.type_of(e, env) == "bool"

        match node:
            case (Eq(e, BoolLit(True)) | Eq(BoolLit(True), e)
                  | Neq(e, BoolLit(False)) | Neq(BoolLit(False), e)) if is_bool(e):
                return e
            case (Eq(e, BoolLit(False)) | Eq(BoolLit(False), e)
                  | Neq(e, BoolLit(True)) | Neq(BoolLit(True), e)) if is_bool(e):
                return Not(e)
            case Not(Not(e)) if is_bool(e):
                return e
            case (And(e, BoolLit(True)) | And(BoolLit(True), e)
                  | Or(e, BoolLit(False)) | Or(BoolLit(False), e)) if is_bool(e):
                return e
            case If(c, then, orelse) if orelse is not None and is_bool(c):
                # if (c) return true; else return false;  ->  return c;
                b1, b2 = _returned_bool(then), _returned_bool(orelse)
                if b1 is not None and b2 is not None and b1 != b2:
                    return Return(c if b1 else Not(c))
        fail()
    return redundant_boolean


def rb_inject(ctx, rng):
    def add_redundant_boolean(node, z):
        if not isinstance(node, EXPS) or isinstance(node, BoolLit):
            fail()
        if isinstance(node, (Eq, Neq)) and (isinstance(node.left, BoolLit) or isinstance(node.right, BoolLit)):
            fail()
        if isinstance(parent(z), Not) or (isinstance(node, Not) and isinstance(node.operand, Not)):
            fail()                              # evita `!!!!e`: não acumula sobre si próprio
        if ctx.type_of(node, ctx.env_at(z)) != "bool":
            fail()
        return Eq(node, BoolLit(True)) if rng.random() < 0.5 else Not(Not(node))
    return add_redundant_boolean


# --- RA: Redundant Arithmetic ---------------------------------------------------------

def ra_refactor(ctx):
    def redundant_arithmetic(node, z):
        if not isinstance(node, (Add, Sub, Mul, Div)):
            fail()
        env = ctx.env_at(z)

        def t(e):
            return ctx.type_of(e, env)

        match node:
            # char/bool ficam de fora: `c + 0` é int, `c` é char (o print muda)
            case (Add(e, IntLit(0)) | Add(IntLit(0), e) | Sub(e, IntLit(0))
                  | Mul(e, IntLit(1)) | Mul(IntLit(1), e) | Div(e, IntLit(1))) if t(e) in ("int", "double"):
                return e
            case (Add(e, FloatLit(0.0)) | Add(FloatLit(0.0), e) | Sub(e, FloatLit(0.0))
                  | Mul(e, FloatLit(1.0)) | Mul(FloatLit(1.0), e) | Div(e, FloatLit(1.0))) if t(e) == "double":
                return e
            # só int (com double, 0.0 != 0) e só sem chamadas (senão perdiam-se efeitos)
            case (Mul(e, IntLit(0)) | Mul(IntLit(0), e)) if t(e) == "int" and is_pure(e):
                return IntLit(0)
        fail()
    return redundant_arithmetic


def ra_inject(ctx, rng):
    def add_redundant_arithmetic(node, z):
        if not isinstance(node, EXPS):
            fail()
        if isinstance(node, (IntLit, FloatLit)) and node.value in (0, 1):
            fail()                              # evita injetar sobre o que já injetou
        if ctx.type_of(node, ctx.env_at(z)) not in ("int", "double"):
            fail()
        return Add(node, IntLit(0)) if rng.random() < 0.5 else Mul(node, IntLit(1))
    return add_redundant_arithmetic


# --- SA: Self-Assignment --------------------------------------------------------------

def _self_assign(s):
    return isinstance(s, Assign) and s.value == Var(s.name)


def sa_detect(ctx):
    def finder(node, z):
        if isinstance(node, Block):
            return [Finding("SA", ctx.function_at(z), short(s), line=s.line)
                    for s in node.stmts if _self_assign(s)]
        if _self_assign(node) and stmt_position(z) and not isinstance(parent(z), Block):
            return [Finding("SA", ctx.function_at(z), short(node), line=line_at(z))]
        fail()
    return collect(tuz(finder), ctx.program)


def sa_refactor(ctx):
    def remove_self_assignment(node, z):
        if isinstance(node, Block) and any(_self_assign(s) for s in node.stmts):
            return Block([s for s in node.stmts if not _self_assign(s)])
        if _self_assign(node) and stmt_position(z) and not isinstance(parent(z), Block):
            return Block([])
        fail()
    return remove_self_assignment


def sa_inject(ctx, rng):
    def add_self_assignment(node, z):
        if not isinstance(node, Block):
            fail()
        idx = [i for i, s in enumerate(node.stmts) if isinstance(s, Assign) and not _self_assign(s)]
        if not idx:
            fail()
        i = rng.choice(idx)
        name = node.stmts[i].name
        return Block(node.stmts[:i + 1] + [Assign(name, Var(name))] + node.stmts[i + 1:])
    return add_self_assignment


# --- DC: Dead Code --------------------------------------------------------------------

def _dead_stmt(s):
    """Descrição de uma instrução isolada com condição constante."""
    match s:
        case If(BoolLit(b), _, _):
            return f"if ({'true' if b else 'false'})"
        case While(BoolLit(False), _):
            return "while (false)"
    return None


def _dead_in_block(stmts):
    """[(descrição, linha)] do código morto num bloco: if/while com condição constante e
    instruções depois de return/break/continue (a linha é a da primeira inalcançável)."""
    found = []
    for i, s in enumerate(stmts):
        if (d := _dead_stmt(s)) is not None:
            found.append((d, s.line))
        if isinstance(s, JUMPS) and i < len(stmts) - 1:
            found.append((f"{len(stmts) - i - 1} instrução(ões) depois de {short(s)}", stmts[i + 1].line))
            break
    return found


def dc_detect(ctx):
    def finder(node, z):
        if isinstance(node, Block):
            return [Finding("DC", ctx.function_at(z), d, line=line)
                    for d, line in _dead_in_block(node.stmts)]
        if not isinstance(parent(z), Block) and (d := _dead_stmt(node)) is not None:
            return [Finding("DC", ctx.function_at(z), d, line=line_at(z))]
        fail()
    return collect(tuz(finder), ctx.program)


def dc_refactor(ctx):
    def remove_dead_code(node, z):
        if isinstance(node, Block) and _dead_in_block(node.stmts):
            new = []
            for s in node.stmts:
                match s:
                    case If(BoolLit(True), then, _):
                        new.append(then)
                    case If(BoolLit(False), _, orelse):
                        if orelse is not None:
                            new.append(orelse)
                    case While(BoolLit(False), _):
                        pass
                    case _:
                        new.append(s)
                if isinstance(s, JUMPS):
                    break                           # o resto do bloco é inalcançável
            return Block(new)
        if not isinstance(parent(z), Block):
            match node:
                case If(BoolLit(True), then, _):
                    return then
                case If(BoolLit(False), _, orelse):
                    return orelse if orelse is not None else Block([])
                case While(BoolLit(False), _):
                    return Block([])
        fail()
    return remove_dead_code


def dc_inject(ctx, rng):
    def add_dead_code(node, z):
        if not isinstance(node, Block):
            fail()
        stmts = node.stmts
        pool = [i for i, s in enumerate(stmts) if isinstance(s, (Assign, IndexAssign, Print, CallStmt))]
        if not pool:
            fail()
        i = rng.choice(pool)
        if stmts and isinstance(stmts[-1], JUMPS) and rng.random() < 0.5:
            # cópia de uma instrução depois do return/break/continue final
            return Block(stmts + [copy.deepcopy(stmts[i])])
        dead = If(BoolLit(False), Block([copy.deepcopy(stmts[i])]), None)
        return Block(stmts[:i + 1] + [dead] + stmts[i + 1:])
    return add_dead_code


# --- IB: Identical Branches -----------------------------------------------------------

def _unwrap(s):
    """Desembrulha `{ s }` para comparar ramos com e sem chavetas (nunca declarações,
    porque retirar as chavetas alteraria o âmbito da variável)."""
    match s:
        case Block([inner]) if not isinstance(inner, (VarDecl, ArrayDecl)):
            return inner
    return s


def _unwrap_dangling(s):
    """`{ s }` em que as chavetas só existem para evitar o dangling else (ver ib_inject)."""
    match s:
        case Block([inner]) if dangles(inner):
            return inner
    return s


def ib_refactor(ctx):
    def merge_identical_branches(node, z):
        match node:
            case If(c, a, b) if b is not None and is_pure(c):
                if a == b:
                    return _unwrap_dangling(a)
                if _unwrap(a) == _unwrap(b):
                    return _unwrap(a)
        fail()
    return merge_identical_branches


def _defined_ints_in_scope(ctx, z):
    """Variáveis `int` visíveis em `z` e com valor definido (ler uma variável local sem valor
    é indefinido em C): parâmetros, globais declaradas antes da função (em C começam a 0),
    declarações com inicializador que aparecem antes nos blocos que contêm `z`, e o contador
    de um `for` que contém `z`. Só nomes com tipo `int` sem ambiguidade na função."""
    env = ctx.env_at(z)
    fname = ctx.function_at(z)
    names = set()
    for d in ctx.program.decls:
        if isinstance(d, FuncDef) and d.name == fname:
            names |= {p.name for p in d.params}
            break
        if isinstance(d, VarDecl):
            names.add(d.name)
    prev = z
    for u in ancestors(z):
        n = u.node()
        if isinstance(n, list):                 # irmãos à esquerda, no mesmo bloco
            s = prev.left()
            while s is not None:
                d = s.node()
                if isinstance(d, VarDecl) and d.init is not None:
                    names.add(d.name)
                s = s.left()
        elif isinstance(n, For) and n.body is prev.node() and isinstance(n.init, VarDecl) \
                and n.init.init is not None:
            names.add(n.init.name)
        prev = u
    return sorted(n for n in names if env.get(n) == "int")


def ib_inject(ctx, rng):
    def duplicate_into_branches(node, z):
        # declarações nunca: dentro do if passariam a ter âmbito de bloco
        if isinstance(node, (VarDecl, ArrayDecl)) or not stmt_position(z):
            fail()
        # o valor da condição não interessa (os ramos são iguais): só tem de ser válida e pura
        ints = _defined_ints_in_scope(ctx, z)
        if not ints:
            fail()
        # condição pura e não constante (`if (true)` seria também Dead Code)
        cond = Gt(Var(rng.choice(ints)), IntLit(0))
        if dangles(node):
            # `if (c) if (d) s; else ...` faria o else colar-se ao if interior
            return If(cond, Block([node]), Block([copy.deepcopy(node)]))
        return If(cond, node, copy.deepcopy(node))
    return duplicate_into_branches


# --- NB: Nested Block -----------------------------------------------------------------

def _plain_block(s):
    """Bloco sem declarações próprias: tirar-lhe as chavetas não muda nenhum âmbito."""
    return isinstance(s, Block) and not any(isinstance(x, (VarDecl, ArrayDecl)) for x in s.stmts)


def nb_detect(ctx):
    def finder(node, z):
        if not isinstance(node, Block):
            fail()
        return [Finding("NB", ctx.function_at(z), short(s), line=s.line)
                for s in node.stmts if _plain_block(s)]
    return collect(tuz(finder), ctx.program)


def nb_refactor(ctx):
    """`{ a; { b; c } d; }` -> `{ a; b; c; d; }` (SonarQube S1199). Aparece sobretudo
    depois de outros refactorings: `if (c) { s } else { s }` -> `{ s }` (IB) ou
    `if (true) { s }` -> `{ s }` (DC)."""
    def flatten_nested_blocks(node, z):
        if not isinstance(node, Block) or not any(_plain_block(s) for s in node.stmts):
            fail()
        stmts = []
        for s in node.stmts:
            stmts.extend(s.stmts if _plain_block(s) else [s])
        return Block(stmts)
    return flatten_nested_blocks


# --- CI: Collapsible If ---------------------------------------------------------------

def ci_refactor(ctx):
    def collapse_if(node, z):
        match node:
            case If(a, If(b, s, None), None) | If(a, Block([If(b, s, None)]), None):
                return If(And(a, b), s, None)
        fail()
    return collapse_if


def ci_inject(ctx, rng):
    def split_if(node, z):
        match node:
            case If(And(a, b), s, None):
                return If(a, Block([If(b, s, None)]), None)
        fail()
    return split_if


# --- UV: Unused Variable --------------------------------------------------------------

def _usage(f):
    """Contagens de leituras e escritas de cada nome dentro da função `f`."""
    def use(node):
        match node:
            case Var(name):
                return [("read", name)]
            case Assign(name, _) | IndexAssign(name, _, _) | Read(name):
                return [("write", name)]
        fail()
    uses = collect(tu(use), f)
    return Counter(n for k, n in uses if k == "read"), Counter(n for k, n in uses if k == "write")


def _block_decls(f):
    """Declarações locais em blocos (as do `for` ficam de fora)."""
    def decl(node, z):
        if isinstance(node, (VarDecl, ArrayDecl)) and isinstance(parent(z), Block):
            return [node]
        fail()
    return collect(tuz(decl), f.body)


def unused_locals(ctx, f):
    """[(declaração, removível)] das variáveis locais nunca lidas.
    Conservador: ignora nomes declarados mais de uma vez ou iguais a parâmetros/globais."""
    reads, writes = _usage(f)
    decls = _block_decls(f)
    count = Counter(d.name for d in decls)
    params = {p.name for p in f.params}
    result = []
    for d in decls:
        if count[d.name] > 1 or d.name in params or d.name in ctx.globals or reads[d.name]:
            continue
        inits = [] if d.init is None else (d.init if isinstance(d, ArrayDecl) else [d.init])
        removable = not writes[d.name] and all(is_pure(e) for e in inits)
        result.append((d, removable))
    return result


def uv_detect(ctx):
    return [Finding("UV", f.name, f"'{d.name}' declarada e nunca lida" + ("" if ok else " (só reportada)"),
                    line=d.line)
            for f in functions(ctx) for d, ok in unused_locals(ctx, f)]


def uv_refactor(ctx):
    def remove_unused_variables(node, z):
        if not isinstance(node, FuncDef):
            fail()
        names = {d.name for d, ok in unused_locals(ctx, node) if ok}
        if not names:
            fail()

        def drop(b):
            if not isinstance(b, Block):
                fail()
            return Block([s for s in b.stmts
                          if not (isinstance(s, (VarDecl, ArrayDecl)) and s.name in names)])
        return apply_tp(full_tdTP, try_tp(tp(drop)), node)
    return remove_unused_variables


def uv_inject(ctx, rng):
    name = ctx.fresh("temp")                    # um nome por passo de injeção

    def add_unused_variable(node, z):
        if not isinstance(node, FuncDef):
            fail()
        body = Block([VarDecl("int", name, IntLit(0))] + node.body.stmts)
        return FuncDef(node.return_type, node.name, node.params, body)
    return add_unused_variable


# ===================================================================== Smells estruturais

def ncloc(text):
    return sum(1 for line in text.splitlines() if line.strip())


def lf_detect(ctx):
    return [Finding("LF", f.name, f"{n} linhas (limiar {LONG_FUNCTION_NCLOC})", line=f.line)
            for f in functions(ctx) if (n := ncloc(pretty(f))) > LONG_FUNCTION_NCLOC]


def lp_detect(ctx):
    return [Finding("LP", f.name, f"{len(f.params)} parâmetros", line=f.line)
            for f in functions(ctx) if len(f.params) >= LONG_PARAMETER_LIST]


def nesting_depths(f):
    """Profundidade de cada if/while/for da função (um `else if` não conta como
    mais um nível, como no SonarQube)."""
    return [d for d, _ in _nesting(f)]


def _nesting(f):
    """[(profundidade, linha)] de cada if/while/for da função."""
    def depth(node, z):
        if not isinstance(node, CONTROL):
            fail()
        d, prev = 1, node
        for u in ancestors(z):
            n = u.node()
            if isinstance(n, CONTROL) and not (isinstance(n, If) and n.orelse is prev and isinstance(prev, If)):
                d += 1
            prev = n
        return [(d, node.line)]
    return collect(tuz(depth), f.body)


def dn_detect(ctx):
    out = []
    for f in functions(ctx):
        d, line = max(_nesting(f), key=lambda dl: dl[0], default=(0, None))
        if d > DEEP_NESTING:                    # a linha é a do primeiro nó mais fundo
            out.append(Finding("DN", f.name, f"profundidade {d} (limiar {DEEP_NESTING})", line=line))
    return out


def _write_lines(f):
    """{nome: linha da primeira escrita} dentro da função `f`."""
    def write(node, z):
        match node:
            case Assign(name, _) | IndexAssign(name, _, _) | Read(name):
                return [(name, line_at(z))]
        fail()
    first = {}
    for name, line in collect(tuz(write), f):
        first.setdefault(name, line)
    return first


def gm_detect(ctx):
    out = []
    for f in functions(ctx):
        writes = _write_lines(f)
        local = {p.name for p in f.params} | {d.name for d in collect(
            tu(lambda n: [n] if isinstance(n, (VarDecl, ArrayDecl)) else fail()), f.body)}
        for name in sorted(writes):
            if name in ctx.globals and name not in local:
                out.append(Finding("GM", f.name, f"escreve na global '{name}'", line=writes[name]))
    return out


def _in_decl_init(z):
    """True se `z` é o valor (eventualmente com sinal `+`/`-`) que inicializa uma declaração."""
    for u in ancestors(z):
        n = u.node()
        if isinstance(n, (list, Pos, Neg)):
            continue
        return isinstance(n, (VarDecl, ArrayDecl))
    return False


def is_magic_number(node, z):
    """Literal numérico fora de {0, 1} que não está a ser usado para dar nome a um valor
    (`int max = 100;` ou `int min = -100;` já dá nome ao valor)."""
    return (isinstance(node, (IntLit, FloatLit)) and node.value not in MAGIC_NUMBER_ALLOWED
            and not _in_decl_init(z))


def mn_detect(ctx):
    def magic(node, z):
        if not is_magic_number(node, z):
            fail()
        return [Finding("MN", ctx.function_at(z), short(node), line=line_at(z))]
    return collect(tuz(magic), ctx.program)


def mn_refactor(ctx):
    """Name the Constant: cada valor mágico passa a ser uma variável global com nome.
    Um valor, um nome (`CONST_100`): a ferramenta não sabe o que o número significa, por isso
    o nome é mecânico e convém trocá-lo à mão (`rename_identifier`). Só números: a linguagem
    não tem tipo `string`, logo as strings repetidas (MS) não se podem pôr numa variável."""
    def name_the_constants(node, z):
        if not isinstance(node, Program):
            fail()
        found = collect(tuz(lambda n, zz: [n] if is_magic_number(n, zz) else fail()), node)
        if not found:
            fail()
        names, decls = {}, []
        for lit in found:                       # ordem de aparição: o resultado é estável
            key = (type(lit), lit.value)
            if key in names:
                continue
            name = "CONST_" + re.sub(r"[^A-Za-z0-9]", "_", repr(lit.value))
            while name in ctx.names:
                name += "_"
            ctx.names.add(name)
            names[key] = name
            decls.append(VarDecl("int" if isinstance(lit, IntLit) else "double", name, lit))

        def use_constant(n, zz):
            if is_magic_number(n, zz):
                return Var(names[(type(n), n.value)])
            fail()
        new = apply_tp(full_tdTP, try_tp(tpz(use_constant)), node)
        return Program(decls + new.decls)       # as constantes vêm primeiro: já existem quando se usam
    return name_the_constants


def ms_detect(ctx):
    strings = collect(tuz(lambda n, z: [(n.value, line_at(z))] if isinstance(n, StringLit) else fail()),
                      ctx.program)
    first = {}
    for value, line in strings:
        first.setdefault(value, line)
    return [Finding("MS", None, f'"{s}" repetida {k} vezes', gap=k - 1, line=first[s])
            for s, k in Counter(v for v, _ in strings).items() if k >= 2]


def si_detect(ctx):
    def short_name(node, z):
        match node:
            case FuncDef(_, name, _, _) | Param(_, name):
                pass
            case VarDecl(_, name, _) | ArrayDecl(_, name, _, _) if not isinstance(parent(z), For):
                pass                            # contadores do for são aceites
            case _:
                fail()
        if len(name) > 1:
            fail()
        return [Finding("SI", ctx.function_at(z), f"'{name}'", line=line_at(z))]
    return collect(tuz(short_name), ctx.program)


# --- SI: Rename -----------------------------------------------------------------------

def _rename_worker(old, new):
    def rename(node):
        match node:
            case Var(n) if n == old:
                return Var(new)
            case Assign(n, v) if n == old:
                return Assign(new, v)
            case IndexAssign(n, i, v) if n == old:
                return IndexAssign(new, i, v)
            case Read(n) if n == old:
                return Read(new)
            case VarDecl(t, n, i) if n == old:
                return VarDecl(t, new, i)
            case ArrayDecl(t, n, size, i) if n == old:
                return ArrayDecl(t, new, size, i)
            case Param(t, n) if n == old:
                return Param(t, new)
            case FuncDef(r, n, ps, b) if n == old:
                return FuncDef(r, new, ps, b)
        fail()
    return rename


def rename_identifier(node, old, new):
    """Renomeia `old` para `new` em todo o `node` (declaração e usos): o `renameDefs` +
    `renameUses` da teórica, numa só passagem. Não verifica âmbitos nem colisões: quem
    chama garante que `new` é um nome novo e que `old` não tem outro significado (shadowing)."""
    return apply_tp(full_tdTP, try_tp(tp(_rename_worker(old, new))), node)


_NAME_BASE = {"int": "number", "double": "decimal", "char": "letter", "bool": "flag"}


def _name_base(t):
    return "values" if t.endswith("[]") else _NAME_BASE[t]


def _fresh_name(ctx, base):
    """`base`, ou `base1`, `base2`, ... se já existir (e regista-o como usado)."""
    name, i = base, 0
    while name in ctx.names:
        i += 1
        name = f"{base}{i}"
    ctx.names.add(name)
    return name


def _declared_names(f):
    """[(nome, tipo, é contador do for)] de tudo o que a função `f` declara."""
    out = [(p.name, p.param_type, False) for p in f.params]

    def decl(node, z):
        if isinstance(node, (VarDecl, ArrayDecl)):
            return [(node.name, _decl_t(node), isinstance(parent(z), For))]
        fail()
    return out + collect(tuz(decl), f.body)


def _decl_t(d):
    return f"{d.elem_type}[]" if isinstance(d, ArrayDecl) else d.var_type


def si_refactor(ctx):
    """Rename dos identificadores de uma letra, só quando é seguro:
      * locais e parâmetros: o nome é declarado uma única vez na função e não é global
        nem função (senão haveria shadowing e não se sabe que usos pertencem a quem);
      * globais e funções: nenhuma função declara um local/parâmetro com esse nome.
    Os contadores do `for` ficam como estão (como na deteção). O novo nome vem do tipo
    (`number`, `decimal`, `letter`, `flag`, `values`, `function`), mecânico: convém trocá-lo."""
    def rename_short_identifiers(node, z):
        match node:
            case FuncDef():
                declared = _declared_names(node)
                count = Counter(n for n, _, _ in declared)
                todo = [(n, t) for n, t, counter in declared
                        if len(n) == 1 and count[n] == 1 and not counter
                        and n not in ctx.globals and n not in ctx.functions]
                if not todo:
                    fail()
                for old, t in todo:
                    node = rename_identifier(node, old, _fresh_name(ctx, _name_base(t)))
                return node
            case Program():
                local = {n for f in node.decls if isinstance(f, FuncDef)
                         for n, _, _ in _declared_names(f)}
                top = Counter(d.name for d in node.decls)
                todo = []
                for d in node.decls:
                    if len(d.name) == 1 and top[d.name] == 1 and d.name not in local:
                        todo.append((d.name, "function" if isinstance(d, FuncDef) else _name_base(_decl_t(d))))
                if not todo:
                    fail()
                for old, base in todo:
                    node = rename_identifier(node, old, _fresh_name(ctx, base))
                return node
        fail()
    return rename_short_identifiers


def _logical_ops(e):
    """Número de operadores `&&`/`||` em `e`."""
    return len(collect(tu(lambda n: [n] if isinstance(n, (And, Or)) else fail()), e))


def cx_detect(ctx):
    def complex_condition(node, z):
        if not isinstance(node, CONTROL) or node.cond is None:
            fail()
        ops = _logical_ops(node.cond)
        if ops < COMPLEX_CONDITION_OPS:
            fail()
        return [Finding("CX", ctx.function_at(z), f"{ops} operadores lógicos: {short(node.cond)}",
                        gap=ops - (COMPLEX_CONDITION_OPS - 1), line=node.line)]
    return collect(tuz(complex_condition), ctx.program)


# --- CX: Decompose Conditional (NOVO, 05/12/2026) ------------------------------------

def _eager_safe(e):
    """Avaliar `e` mais cedo do que no original não muda nada: não tem chamadas (efeitos) nem
    nada que possa dar erro de execução (índices, divisões, restos, casts)."""
    return not collect(tu(lambda n: [n] if isinstance(n, (Call, Index, Div, Mod, Cast)) else fail()), e)


def _decompose(e, fresh):
    """Parte a condição `e` em ([declarações `bool condN = ...;`], condição nova), com menos de
    COMPLEX_CONDITION_OPS operadores em cada parte, ou None se não for seguro.

    O curto-circuito manda: em `L && R` (ou `L || R`), `L` é sempre avaliado primeiro e uma
    única vez, por isso passá-lo para uma declaração imediatamente antes do `if` não muda nada,
    mesmo com chamadas. `R` só é avaliado às vezes (`i < n && v[i] > 0`): só se tira se for
    `_eager_safe`."""
    if _logical_ops(e) < COMPLEX_CONDITION_OPS:
        return [], e
    if not isinstance(e, (And, Or)):
        return None                             # p.ex. `!(a && b && c)`: fica só reportado
    left = _decompose(e.left, fresh)
    if left is None:
        return None
    decls, l = left
    if _logical_ops(l) > 0:
        name = fresh()
        decls = decls + [VarDecl("bool", name, l)]
        l = Var(name)
    r = e.right
    if _logical_ops(r) + 1 >= COMPLEX_CONDITION_OPS:
        if not _eager_safe(r):
            return None
        right = _decompose(r, fresh)
        if right is None:
            return None
        decls = decls + right[0]
        r = right[1]
        if _logical_ops(r) > 0:
            name = fresh()
            decls = decls + [VarDecl("bool", name, r)]
            r = Var(name)
    return decls, type(e)(l, r)


def cx_refactor(ctx):
    """Decompose Conditional: `if (a && b && c && d) s` -> `bool cond1 = a && b && c;
    if (cond1 && d) s`. Só em `if`: num `while`/`for` a condição volta a ser avaliada em cada
    iteração, e a declaração antes do ciclo só seria avaliada uma vez. Em `bool`, porque os
    operandos de `&&`/`||` só contam como verdadeiro/falso. Os nomes (`cond1`, ...) são
    mecânicos, como os do Name the Constant."""
    def split(s):
        if not isinstance(s, If) or _logical_ops(s.cond) < COMPLEX_CONDITION_OPS:
            return None
        used = []

        def fresh():
            i = 1
            while f"cond{i}" in ctx.names or f"cond{i}" in used:
                i += 1
            used.append(f"cond{i}")
            return used[-1]
        result = _decompose(s.cond, fresh)
        if result is None:
            return None
        ctx.names.update(used)                  # só agora: se falhar, os nomes não se gastam
        decls, cond = result
        return decls + [If(cond, s.then, s.orelse, s.line)]

    def decompose_conditional(node, z):
        if isinstance(node, Block):
            out, changed = [], False
            for s in node.stmts:
                new = split(s)
                out.extend(new or [s])
                changed = changed or new is not None
            if changed:
                return Block(out, node.line)
        elif isinstance(node, If) and stmt_position(z) and not isinstance(parent(z), Block):
            # corpo de if/while/for ou `else if`: as declarações precisam de um bloco
            if (new := split(node)) is not None:
                return Block(new)
        fail()
    return decompose_conditional


# --- DUP: Duplicated Code e Extract Function (NOVO, 05/12/2026) ----------------------

def _dup_groups(ctx):
    """[(chave, [(função, bloco, índice)])]: janelas de DUPLICATE_WINDOW instruções seguidas
    iguais, sem contar duas vezes ocorrências que se sobrepõem (entre si ou a um grupo anterior)."""
    k = DUPLICATE_WINDOW

    def windows(node, z):
        if not isinstance(node, Block):
            fail()
        fn = ctx.function_at(z)
        return [(pretty(Block(node.stmts[i:i + k])), fn, node, i)
                for i in range(len(node.stmts) - k + 1)]

    occurrences = {}
    for key, fn, block, i in collect(tuz(windows), ctx.program):
        occurrences.setdefault(key, []).append((fn, block, i))

    covered, groups = set(), []
    for key, occs in occurrences.items():
        if len(occs) < 2:
            continue
        fresh, local_covered = [], set()
        for fn, block, i in occs:
            span = {(id(block), j) for j in range(i, i + k)}
            if not (span & covered) and not (span & local_covered):
                fresh.append((fn, block, i))
                local_covered |= span
        if len(fresh) < 2:
            continue
        covered |= local_covered
        groups.append((key, fresh))
    return groups


def dup_detect(ctx):
    out = []
    for key, occs in _dup_groups(ctx):
        first = key.strip().splitlines()[1].strip()
        lines = [block.stmts[i].line for _, block, i in occs]
        where = ", ".join(str(n) for n in lines if n is not None)
        out.append(Finding(
            "DUP", occs[0][0],
            f"{len(occs)} ocorrências de {DUPLICATE_WINDOW} instruções a começar em `{first}`"
            + (f" (linhas {where})" if where else ""),
            line=lines[0],
        ))
    return out


SCALARS = ("int", "double", "char", "bool")


def _decls_in(node):
    return collect(tu(lambda n: [n] if isinstance(n, (VarDecl, ArrayDecl)) else fail()), node)


def _names_in(stmts):
    """(lidos, escritos, chamados, declarados) nas instruções `stmts` (também dentro dos
    blocos interiores). O nome de uma função chamada não conta como leitura."""
    def use(node, z):
        match node:
            case Var(name):
                p = parent(z)
                return [("call" if isinstance(p, Call) and p.function is node else "read", name)]
            case Assign(name, _) | IndexAssign(name, _, _) | Read(name):
                return [("write", name)]
            case VarDecl(_, name, _) | ArrayDecl(_, name, _, _):
                return [("decl", name)]
        fail()
    uses = collect(tuz(use), Block(stmts))
    return tuple({n for k, n in uses if k == kind} for kind in ("read", "write", "call", "decl"))


def _extend(occs):
    """Estende as ocorrências enquanto as instruções seguintes forem iguais em todas (o grupo
    foi encontrado com janelas de tamanho fixo). Devolve o comprimento final."""
    n = DUPLICATE_WINDOW
    while True:
        nxt = [block.stmts[i + n] if i + n < len(block.stmts) else None for _, block, i in occs]
        if any(s is None for s in nxt) or len({pretty(s) for s in nxt}) != 1:
            return n
        starts = sorted((id(block), i) for _, block, i in occs)
        if any(b1 == b2 and i2 < i1 + n + 1 for (b1, i1), (b2, i2) in zip(starts, starts[1:])):
            return n                            # deixariam de ser disjuntas
        n += 1


def _extraction_plan(ctx, occs):
    """Como extrair as ocorrências `occs` para uma função, ou None se não for seguro:
    (comprimento, parâmetros [(nome, tipo)], variável devolvida ou None, tipo devolvido).

    Condições (conservadoras):
      * nada de return/break/continue: mudariam de significado dentro da função nova;
      * as variáveis locais que o código lê passam como parâmetros (por valor), por isso têm de
        ser escalares (a linguagem não tem parâmetros array) e ter o mesmo tipo em todas as
        ocorrências;
      * no máximo uma variável local é escrita: passa a ser devolvida (`x = extracted1(x, ...)`);
      * as globais e as funções usam-se diretamente (não podem estar escondidas por locais);
      * o que o código declara não pode ser usado depois dele no mesmo bloco, nem ter o nome
        de um parâmetro, de uma global, de uma função ou de outra declaração da função."""
    n = _extend(occs)
    _, block0, i0 = occs[0]
    stmts = block0.stmts[i0:i0 + n]
    if collect(tu(lambda x: [x] if isinstance(x, JUMPS) else fail()), Block(stmts)):
        return None
    reads, writes, called, declared = _names_in(stmts)
    window_decls = Counter(d.name for d in _decls_in(Block(stmts)))
    per_function = Counter(fn for fn, _, _ in occs)
    plans = set()
    for fn, block, i in occs:
        f = ctx.functions.get(fn)
        if f is None:
            return None
        env = ctx.envs[fn]
        params = {p.name for p in f.params}
        decls = Counter(d.name for d in _decls_in(f.body))
        local = params | set(decls)
        rest = block.stmts[i + n:]
        after = set().union(*_names_in(rest)) if rest else set()
        for d in declared:
            if (d in params or d in ctx.globals or d in ctx.functions or d in after
                    or decls[d] != per_function[fn] * window_decls[d]):
                return None
        if any(c in local or c not in ctx.functions for c in called):
            return None
        args, ret = [], None
        for name in sorted((reads | writes) - declared):
            if name in local:
                if env.get(name) not in SCALARS:
                    return None
                args.append((name, env[name]))
                if name in writes:
                    if ret is not None:
                        return None             # duas variáveis locais escritas
                    ret = name
            elif name not in ctx.globals:
                return None
        plans.add((tuple(args), ret, env[ret] if ret else "void"))
    if len(plans) != 1:
        return None                             # as ocorrências não se extraem da mesma forma
    args, ret, ret_type = plans.pop()
    return n, list(args), ret, ret_type


def ef_refactor(ctx):
    """Extract Function sobre o código duplicado (DUP): as instruções repetidas passam para
    `void extracted1(...)` (ou `T extracted1(...)` se escreverem numa variável local, que é
    devolvida) e cada ocorrência passa a ser uma chamada. A função nova fica antes da primeira
    função que a usa. O nome é mecânico, como o do Name the Constant (`rename_identifier`)."""
    def extract_function(node, z):
        if not isinstance(node, Program):
            fail()
        local = Context(node)                   # o programa pode já ter mudado nesta ronda
        for _, occs in _dup_groups(local):
            plan = _extraction_plan(local, occs)
            if plan is not None:
                break
        else:
            fail()
        n, args, ret, ret_type = plan
        ctx.names |= local.names
        name = ctx.fresh("extracted")           # extracted1, extracted2, ...
        _, block0, i0 = occs[0]
        body = copy.deepcopy(block0.stmts[i0:i0 + n]) + ([Return(Var(ret))] if ret else [])
        new_fn = FuncDef(ret_type, name, [Param(t, a) for a, t in args], Block(body))

        def call():
            c = Call(Var(name), [Var(a) for a, _ in args])
            return Assign(ret, c) if ret else CallStmt(c)

        targets = {}
        for _, block, i in occs:
            targets.setdefault(id(block), []).append(i)

        def replace_occurrences(b):
            if not isinstance(b, Block) or id(b) not in targets:
                fail()
            out, j = [], 0
            for i in sorted(targets[id(b)]):
                out += b.stmts[j:i] + [call()]
                j = i + n
            return Block(out + b.stmts[j:], b.line)

        new = apply_tp(full_tdTP, try_tp(tp(replace_occurrences)), node)
        users = {fn for fn, _, _ in occs}
        first = min(k for k, d in enumerate(new.decls) if isinstance(d, FuncDef) and d.name in users)
        return Program(new.decls[:first] + [new_fn] + new.decls[first:])
    return extract_function


# ===================================================================== Catálogo

# Custos = tempos de remediação das regras equivalentes do SonarQube (Java/Python, que têm a
# sintaxe mais próxima). RA não tem regra equivalente: usa o tempo do RB (S1125), que é o
# mesmo tipo de correção. O SonarQube já não cria issues de duplicação (só a mede): para DUP
# usa-se S4144 (funções com implementações idênticas), que se corrige da mesma maneira.
SMELLS = [
    Smell("RB", "Redundant Boolean", "Lógicos / Controlo", 5,
          detect_by_refactor("RB", rb_refactor), rb_refactor, rb_inject, sonar="S1125"),
    Smell("CI", "Collapsible Nested If", "Lógicos / Controlo", 5,
          detect_by_refactor("CI", ci_refactor), ci_refactor, ci_inject, sonar="S1066"),
    Smell("DC", "Dead Code", "Lógicos / Controlo", 5, dc_detect, dc_refactor, dc_inject,
          sonar="S1763"),
    Smell("IB", "Identical Branches", "Lógicos / Controlo", 15,
          detect_by_refactor("IB", ib_refactor), ib_refactor, ib_inject, sonar="S3923"),
    Smell("NB", "Nested Block", "Lógicos / Controlo", 10, nb_detect, nb_refactor, sonar="S1199"),
    Smell("RA", "Redundant Arithmetic", "Expressões", 5,
          detect_by_refactor("RA", ra_refactor), ra_refactor, ra_inject),
    Smell("SA", "Self-Assignment", "Variáveis", 3, sa_detect, sa_refactor, sa_inject,
          sonar="S1656"),
    Smell("UV", "Unused Variable", "Variáveis", 5, uv_detect, uv_refactor, uv_inject,
          sonar="S1481"),
    Smell("LF", "Long Function", "Estruturais", 20, lf_detect, sonar="S138"),
    Smell("LP", "Long Parameter List", "Estruturais", 20, lp_detect, sonar="S107"),
    Smell("DN", "Deep Nesting", "Estruturais", 10, dn_detect, sonar="S134"),
    Smell("GM", "Global Mutable State", "Estruturais", 20, gm_detect, sonar="S2696"),
    Smell("MN", "Magic Number", "Estruturais", 5, mn_detect, mn_refactor, opt_in=True,
          sonar="S109"),
    Smell("MS", "Magic String", "Estruturais", 2, ms_detect, sonar="S1192",
          cost_per_gap=2, gap_unit="repetição"),
    Smell("SI", "Short Identifier", "Estruturais", 2, si_detect, si_refactor, opt_in=True,
          sonar="S117"),
    Smell("CX", "Complex Conditional", "Estruturais", 5, cx_detect, cx_refactor, opt_in=True,
          sonar="S1067", cost_per_gap=1, gap_unit="operador a mais"),
    Smell("DUP", "Duplicated Code", "Estruturais", 15, dup_detect, ef_refactor, opt_in=True,
          sonar="S4144"),
]
BY_CODE = {s.code: s for s in SMELLS}


def finding_cost(f):
    """Minutos de remediação de um finding (constante, ou linear como no SonarQube)."""
    s = BY_CODE[f.code]
    return s.cost + s.cost_per_gap * f.gap


def cost_label(s):
    if s.cost_per_gap:
        return f"{s.cost} min + {s.cost_per_gap} por {s.gap_unit}"
    return f"{s.cost} min cada"


def detect(prog, codes=None):
    ctx = Context(prog)
    return [f for s in SMELLS if codes is None or s.code in codes for f in s.detect(ctx)]


def _selected(s, codes, readability):
    if not s.refactor:
        return False
    if codes is not None:
        return s.code in codes
    return readability or not s.opt_in


def refactor(prog, codes=None, readability=False, max_rounds=10):
    """Aplica os refactorings automáticos com um único `innermost` (as regras
    ativam-se umas às outras), repetido até ao ponto fixo (o contexto de tipos é
    recalculado em cada ronda). Por omissão, os 8 automáticos (os 7 injetáveis, cujas
    injeções desfaz, e o NB);
    `readability=True` junta os opcionais: Rename (SI), Name the Constant (MN), Decompose
    Conditional (CX) e Extract Function (DUP); `codes` escolhe
    smells à mão."""
    for _ in range(max_rounds):
        ctx = Context(prog)
        workers = [tpz(s.refactor(ctx)) for s in SMELLS if _selected(s, codes, readability)]
        new = apply_tp(innermost, first_of(*workers), prog)
        if new == prog:
            break
        prog = new
    return prog


def inject(prog, n, rng=None, codes=None):
    """Injeta até `n` smells. Em cada passo escolhe um tipo ao acaso (entre os que têm
    posições candidatas) e uma posição ao acaso com `once_randomTP`.
    Devolve (programa, lista de códigos injetados)."""
    rng = rng or random.Random()
    log = []
    for _ in range(n):
        ctx = Context(prog)
        kinds = [s for s in SMELLS if s.inject and (codes is None or s.code in codes)]
        rng.shuffle(kinds)
        for s in kinds:
            try:
                prog = once_randomTP(tpz(s.inject(ctx, rng)), to_sdvm_zipper(prog), rng).node()
            except StrategicError:
                continue
            log.append(s.code)
            break
        else:
            break                               # nenhum tipo tem candidatos
    return prog, log