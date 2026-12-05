"""Métricas de código fonte e Technical Debt (ver relatório §6).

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
from smells import SMELLS, Finding, cost_label, detect, finding_cost, ncloc, nesting_depths
from strategies_ext import collect, fail, parent, tu, tuz

# --------------------------------------------------------------------- TD (relatório §6.2 e §6.3)

# Complexidade: como a regra S1541 do SonarQube ("linear with offset"), uma função com
# CC > 10 custa 10 min + 1 min por cada ponto acima de 10.
CC_THRESHOLD = 10
CC_COST_OFFSET = 10         # minutos fixos por função acima do limiar
CC_COST_PER_POINT = 1       # minutos por ponto acima do limiar
DEV_COST_PER_LINE = 30      # minutos para escrever uma linha (valor por omissão do SonarQube)
RATINGS = [(0.05, "A"), (0.10, "B"), (0.20, "C"), (0.50, "D")]   # acima: E

# --------------------------------------------------------------------- TD em euros (relatório §6.3)
# Custo, para a empresa, de uma hora de trabalho de um engenheiro de software em Portugal (2026).
ANNUAL_GROSS_SALARY = 34_000    # € brutos por ano (14 meses): mediana nacional (§6.3)
EMPLOYER_SSC = 0.2375           # TSU paga pela entidade empregadora
ACCIDENT_INSURANCE = 0.01       # seguro de acidentes de trabalho (estimativa: ~1% da massa salarial)
MEAL_ALLOWANCE = 10.46          # € por dia útil: subsídio de refeição em cartão (limite isento 2026)
WORKING_DAYS = 230              # 261 dias úteis − 22 de férias − 9 feriados nacionais em dia útil
HOURS_PER_DAY = 8


def employer_cost(salary=ANNUAL_GROSS_SALARY):
    """Custo anual para a empresa: salário + TSU + seguro + subsídio de refeição."""
    return salary * (1 + EMPLOYER_SSC + ACCIDENT_INSURANCE) + MEAL_ALLOWANCE * WORKING_DAYS


def hourly_cost(salary=ANNUAL_GROSS_SALARY):
    """€ por hora de trabalho (custo para a empresa ÷ horas trabalhadas por ano)."""
    return employer_cost(salary) / (WORKING_DAYS * HOURS_PER_DAY)


def count(cls, node):
    return len(collect(tu(lambda n: [n] if isinstance(n, cls) else fail()), node))


def cyclomatic(f):
    return 1 + count((If, While, For, And, Or), f.body)


# --------------------------------------------------------------------- Halstead

def halstead_tokens(node):
    """Operadores e operandos (definição adotada, documentada no relatório, §6.1):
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
    eur_per_hour: float = field(default_factory=hourly_cost)

    @property
    def principal_eur(self):
        return self.principal / 60 * self.eur_per_hour

    @property
    def dev_cost_eur(self):
        return self.dev_cost / 60 * self.eur_per_hour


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


def complexity_cost(cc):
    """S1541: 10 min + 1 min por ponto acima de 10 (0 se CC ≤ 10)."""
    if cc <= CC_THRESHOLD:
        return 0
    return CC_COST_OFFSET + (cc - CC_THRESHOLD) * CC_COST_PER_POINT


def technical_debt(findings, funcs, ncloc_total, salary=ANNUAL_GROSS_SALARY):
    """Principal = Σ custo(finding) + Σ_funções custo(CC)        (minutos, tempos do SonarQube)
    TD ratio  = principal / (NCLOC × 30 min);  rating A ≤ 5% < B ≤ 10% < C ≤ 20% < D ≤ 50% < E.
    Em euros: minutos ÷ 60 × custo de uma hora de trabalho para a empresa (`hourly_cost`).
    O juro (esforço extra de manutenção) não é mensurável estaticamente."""
    smells_min = sum(finding_cost(f) for f in findings)
    cc_min = sum(complexity_cost(fm.cc) for fm in funcs)
    principal = smells_min + cc_min
    dev = max(1, ncloc_total * DEV_COST_PER_LINE)
    ratio = principal / dev
    rating = next((r for limit, r in RATINGS if ratio <= limit), "E")
    return TechnicalDebt(smells_min, cc_min, principal, dev, ratio, rating, hourly_cost(salary))


def analyze(prog, source=None, salary=ANNUAL_GROSS_SALARY):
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
        td=technical_debt(findings, funcs, nc, salary),
    )
    return report


# --------------------------------------------------------------------- Texto

def format_td(td):
    hours = td.principal / 60
    return (f"{td.principal} min ({hours:.1f} h, {td.principal_eur:.2f} €) = "
            f"{td.smells_minutes} smells + {td.complexity_minutes} complexidade | "
            f"TD ratio {td.ratio:.1%} | rating {td.rating}\n"
            f"  (a {td.eur_per_hour:.2f} €/h, custo para a empresa de uma hora de um engenheiro de software)")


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
                rule = f", SonarQube {s.sonar}" if s.sonar else ""
                lines.append(f"  {s.code:<4}{s.name} x{len(fs)} = {sum(map(finding_cost, fs))} min "
                             f"({cost_label(s)}{rule})")
                for f in fs:
                    # ALTERADO (05/12/2026): também a linha, agora que o parser a guarda
                    line = f"linha {f.line:<4}" if f.line is not None else " " * 10
                    where = f"[{f.function}] " if f.function else ""
                    lines.append(f"        {line}{where}{f.detail}")
    else:
        lines.append("Smells: nenhum")
    lines.append("")
    lines.append("Technical Debt: " + format_td(r.td))
    return "\n".join(lines)