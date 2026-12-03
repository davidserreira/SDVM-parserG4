"""Métricas de código fonte e Technical Debt (ver plano §4 e §5).

Métricas por função e por programa (todas calculadas com estratégias TU sobre a AST):
  * LOC (linhas físicas do ficheiro original) e NCLOC (linhas não vazias do código
    pretty-printed: layout comum, por isso comparável antes/depois do refactoring);
  * nº de funções, parâmetros, ifs, ciclos, returns;
  * complexidade ciclomática de McCabe: CC = nº de decisões + 1, contando if, while,
    for e cada && / || (curto-circuito também cria caminhos, como no SonarQube);
  * profundidade máxima de aninhamento;
  * Halstead (n1, n2, N1, N2, vocabulário, comprimento, volume, dificuldade, esforço);
  * nº de smells por tipo e Technical Debt.
"""

import math
from collections import Counter
from dataclasses import dataclass, field

from analysis import Context
from ast_sdvm import *
from pretty_printer import BINARY, UNARY, pretty
from smells import BY_CODE, SMELLS, Finding, detect, ncloc, nesting_depths
from strategies_ext import collect, fail, parent, tu, tuz

# --------------------------------------------------------------------- TD (plano §4)

CC_THRESHOLD = 10           # CC por função acima disto paga penalização (SonarQube: 10–15)
CC_COST_PER_POINT = 1       # minutos por ponto acima do limiar
DEV_COST_PER_LINE = 30      # minutos para escrever uma linha (valor por omissão do SonarQube)
RATINGS = [(0.05, "A"), (0.10, "B"), (0.20, "C"), (0.50, "D")]   # acima: E


def count(cls, node):
    return len(collect(tu(lambda n: [n] if isinstance(n, cls) else fail()), node))


def cyclomatic(f):
    return 1 + count((If, While, For, And, Or), f.body)


# --------------------------------------------------------------------- Halstead

def halstead_tokens(node):
    """Operadores e operandos (definição adotada, documentada no plano):
    operadores = símbolos de operação, `=`, `[]`, chamadas (`nome()`), casts e
    palavras-chave das instruções; operandos = identificadores e literais."""
    def tok(n, z):
        match n:
            case IntLit(v) | FloatLit(v) | CharLit(v) | StringLit(v) | BoolLit(v):
                # inclui o tipo do nó para distinguir CharLit('a') de StringLit("a")
                return [("opd", f"{type(n).__name__}:{v!r}")]
            case Var(name):
                p = parent(z)
                if isinstance(p, Call) and p.function is n:
                    fail()                      # o nome da função já conta no operador `f()`
                return [("opd", name)]
            case Index():
                return [("op", "[]")]
            case Call(Var(name), _):
                return [("op", name + "()")]
            case Call():
                return [("op", "()")]
            case Cast(t, _):
                return [("op", f"({t})")]
            case _ if type(n) in BINARY:
                return [("op", BINARY[type(n)][1])]
            case Pos() | Neg() | Not():
                return [("op", "u" + UNARY[type(n)])]
            case VarDecl(_, name, init) | ArrayDecl(_, name, _, init):
                return [("opd", name)] + ([("op", "=")] if init is not None else [])
            case Assign(name, _):
                return [("opd", name), ("op", "=")]
            case IndexAssign(name, _, _):
                return [("opd", name), ("op", "[]"), ("op", "=")]
            case Read(name):
                return [("op", "read"), ("opd", name)]
            case If(_, _, orelse):
                return [("op", "if")] + ([("op", "else")] if orelse is not None else [])
            case While():
                return [("op", "while")]
            case For():
                return [("op", "for")]
            case Return():
                return [("op", "return")]
            case Print():
                return [("op", "print")]
            case Break():
                return [("op", "break")]
            case Continue():
                return [("op", "continue")]
            case Param(_, name):
                return [("opd", name)]
        fail()
    return collect(tuz(tok), node)


def halstead(node):
    toks = halstead_tokens(node)
    ops = [t for k, t in toks if k == "op"]
    opds = [t for k, t in toks if k == "opd"]
    n1, n2, N1, N2 = len(set(ops)), len(set(opds)), len(ops), len(opds)
    n, N = n1 + n2, N1 + N2
    volume = N * math.log2(n) if n > 1 else 0.0
    difficulty = (n1 / 2) * (N2 / n2) if n2 else 0.0
    return {"n1": n1, "n2": n2, "N1": N1, "N2": N2, "vocabulary": n, "length": N,
            "volume": round(volume, 1), "difficulty": round(difficulty, 1),
            "effort": round(volume * difficulty, 1)}


# --------------------------------------------------------------------- Relatório

@dataclass
class FunctionMetrics:
    name: str
    ncloc: int
    params: int
    ifs: int
    loops: int
    returns: int
    cc: int
    max_nesting: int
    halstead: dict


@dataclass
class TechnicalDebt:
    smells_minutes: int
    complexity_minutes: int
    principal: int              # minutos de remediação
    dev_cost: int               # minutos estimados para escrever o programa
    ratio: float
    rating: str


@dataclass
class Report:
    loc: int | None
    ncloc: int
    globals: int
    functions: list[FunctionMetrics]
    halstead: dict
    findings: list[Finding]
    smells: Counter = field(default_factory=Counter)
    td: TechnicalDebt | None = None


def function_metrics(f):
    return FunctionMetrics(
        name=f.name,
        ncloc=ncloc(pretty(f)),
        params=len(f.params),
        ifs=count(If, f.body),
        loops=count((While, For), f.body),
        returns=count(Return, f.body),
        cc=cyclomatic(f),
        max_nesting=max(nesting_depths(f), default=0),
        halstead=halstead(f),
    )


def technical_debt(findings, funcs, ncloc_total):
    """Principal = Σ custo(smell) + Σ_funções max(0, CC − 10) × 1 min
    TD ratio  = principal / (NCLOC × 30 min);  rating A ≤ 5% < B ≤ 10% < C ≤ 20% < D ≤ 50% < E.
    O juro (esforço extra de manutenção) não é mensurável estaticamente."""
    smells_min = sum(BY_CODE[f.code].cost for f in findings)
    cc_min = sum(max(0, fm.cc - CC_THRESHOLD) * CC_COST_PER_POINT for fm in funcs)
    principal = smells_min + cc_min
    dev = max(1, ncloc_total * DEV_COST_PER_LINE)
    ratio = principal / dev
    rating = next((r for limit, r in RATINGS if ratio <= limit), "E")
    return TechnicalDebt(smells_min, cc_min, principal, dev, ratio, rating)


def analyze(prog, source=None):
    ctx = Context(prog)
    funcs = [function_metrics(f) for f in ctx.functions.values()]
    findings = detect(prog)
    nc = ncloc(pretty(prog))
    report = Report(
        loc=len(source.splitlines()) if source is not None else None,
        ncloc=nc,
        globals=len(ctx.globals),
        functions=funcs,
        halstead=halstead(prog),
        findings=findings,
        smells=Counter(f.code for f in findings),
        td=technical_debt(findings, funcs, nc),
    )
    return report


# --------------------------------------------------------------------- Texto

def format_td(td):
    hours = td.principal / 60
    return (f"{td.principal} min ({hours:.1f} h) = {td.smells_minutes} smells + "
            f"{td.complexity_minutes} complexidade | TD ratio {td.ratio:.1%} | rating {td.rating}")


def format_report(r):
    lines = []
    loc = f"LOC {r.loc}, " if r.loc is not None else ""
    lines.append(f"Tamanho: {loc}NCLOC {r.ncloc}, {len(r.functions)} funções, {r.globals} globais")
    h = r.halstead
    lines.append(f"Halstead: n1={h['n1']} n2={h['n2']} N1={h['N1']} N2={h['N2']} "
                 f"V={h['volume']} D={h['difficulty']} E={h['effort']}")
    lines.append("")
    lines.append(f"{'função':<20}{'NCLOC':>6}{'par':>5}{'ifs':>5}{'ciclos':>8}{'CC':>5}{'aninh':>7}{'V':>8}")
    for f in r.functions:
        lines.append(f"{f.name:<20}{f.ncloc:>6}{f.params:>5}{f.ifs:>5}{f.loops:>8}{f.cc:>5}"
                     f"{f.max_nesting:>7}{f.halstead['volume']:>8}")
    lines.append("")
    if r.findings:
        lines.append(f"Smells ({len(r.findings)}):")
        for s in SMELLS:
            fs = [f for f in r.findings if f.code == s.code]
            if fs:
                lines.append(f"  {s.code:<4}{s.name} x{len(fs)} ({s.cost} min cada)")
                for f in fs:
                    where = f"[{f.function}] " if f.function else ""
                    lines.append(f"        {where}{f.detail}")
    else:
        lines.append("Smells: nenhum")
    lines.append("")
    lines.append("Technical Debt: " + format_td(r.td))
    return "\n".join(lines)