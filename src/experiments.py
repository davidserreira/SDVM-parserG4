"""Experiências do relatório: resultados reprodutíveis (seeds fixas), em tabelas Markdown.

Uso (a partir de src):
  python experiments.py                   # todas as experiências, 10 seeds por programa
  python experiments.py --seeds 20        # mais casos (mais lento)
  python experiments.py --only injection  # só uma: metrics, handwritten, salaries, injection,
                                          # per_smell, timeline
"""

import argparse
import random
import sys
from collections import Counter
from pathlib import Path

from interpreter import outcome
from metrics import analyze, employer_cost, hourly_cost
from parser_sdvm import program
from smells import BY_CODE, SMELLS, detect, inject, refactor

ROOT = Path(__file__).resolve().parents[1]
SPEC_EXAMPLES = sorted(p for p in (ROOT / "spec" / "examples").iterdir() if p.is_file())
OUR_EXAMPLES = sorted((ROOT / "examples").glob("*.sdvm"))

# Input dos programas que leem do teclado (os outros não precisam).
INPUTS = {"even_or_odd": "7", "factorial": "5", "io_and_void": "42", "leap_year": "2024",
          "prime_check": "13", "reverse_number": "1234"}

INJECTIONS = (0, 2, 4, 6, 8, 10)

# Salários brutos anuais de referência em Portugal, 2026 (fontes no relatório, §6.3).
SALARIES = (("júnior", 24_000), ("mediana", 34_000), ("sénior (7+ anos)", 48_000),
            ("média do setor tech", 53_671))


def eur(x):
    return f"{x:.2f}"


def stdin_for(path):
    return INPUTS.get(path.stem, "")


def load(path):
    return program.parse(path.read_text(encoding="utf-8"))


def md_table(headers, rows):
    lines = ["| " + " | ".join(headers) + " |", "|" + "|".join(" --- " for _ in headers) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def pct(k, n):
    return f"{100 * k / n:.0f}%" if n else "—"


def smells_summary(counter):
    return ", ".join(f"{c}×{k}" for c, k in sorted(counter.items())) or "—"


def count(code, prog):
    return sum(1 for f in detect(prog) if f.code == code)


# --------------------------------------------------------------------- 1. métricas

def exp_metrics(paths):
    """Métricas, smells e TD de cada programa, tal como está."""
    rows = []
    for p in paths:
        r = analyze(load(p), p.read_text(encoding="utf-8"))
        fs = r.functions
        rows.append([
            p.stem, r.loc, r.ncloc, len(fs),
            sum(f.ifs for f in fs), sum(f.loops for f in fs),
            sum(f.cc for f in fs), max((f.cc for f in fs), default=0),
            max((f.max_nesting for f in fs), default=0), r.halstead["volume"],
            smells_summary(r.smells), r.td.principal, eur(r.td.principal_eur),
            f"{r.td.ratio:.1%}", r.td.rating,
        ])
    return md_table(["programa", "LOC", "NCLOC", "funções", "ifs", "ciclos", "CC total",
                     "CC máx", "aninh. máx", "Halstead V", "smells", "TD (min)", "TD (€)",
                     "TD ratio", "rating"], rows)


# --------------------------------------------------------------------- 2. injeção

def exp_injection(paths, seeds, ns=INJECTIONS):
    """Para cada N: injetar N smells (seeds 0..seeds-1) em cada programa, medir e refatorar.
    Verifica que o refactoring desfaz exatamente a injeção e que o output nunca muda."""
    base = {}
    for p in paths:
        ast = load(p)
        base[p] = (ast, outcome(ast, stdin_for(p)))
    rows = []
    for n in ns:
        cases = injected = smells = td = undone = same = 0
        ratio = td_eur = 0.0
        ratings = Counter()
        for p in paths:
            ast, expected = base[p]
            for seed in range(seeds):
                smelly, log = inject(ast, n, random.Random(seed))
                r = analyze(smelly)
                fixed = refactor(smelly)
                cases += 1
                injected += len(log)
                smells += len(r.findings)
                td += r.td.principal
                td_eur += r.td.principal_eur
                ratio += r.td.ratio
                ratings[r.td.rating] += 1
                undone += fixed == ast
                same += outcome(smelly, stdin_for(p)) == expected == outcome(fixed, stdin_for(p))
        rows.append([n, cases, f"{injected / cases:.1f}", f"{smells / cases:.1f}",
                     f"{td / cases:.0f}", eur(td_eur / cases), f"{ratio / cases:.1%}",
                     " ".join(f"{k}:{ratings[k]}" for k in "ABCDE" if ratings[k]),
                     pct(undone, cases), pct(same, cases)])
    return md_table(["N pedido", "casos", "injetados (média)", "smells (média)",
                     "TD médio (min)", "TD médio (€)", "TD ratio médio", "ratings",
                     "refactor(inject(p)) == p", "output igual (3 versões)"], rows)


# --------------------------------------------------------------------- 3. por smell

def exp_per_smell(paths, seeds):
    """Injeta 1 smell de cada tipo e verifica deteção, eliminação e comportamento."""
    rows = []
    programs = [(p, load(p)) for p in paths]
    for s in (s for s in SMELLS if s.inject):
        with_candidates = cases = detected = removed = same = 0
        for p, ast in programs:
            before = count(s.code, ast)
            expected = outcome(ast, stdin_for(p))
            for seed in range(seeds):
                smelly, log = inject(ast, 1, random.Random(seed), codes={s.code})
                if not log:
                    break                       # o programa não tem posições candidatas
                if seed == 0:
                    with_candidates += 1
                cases += 1
                fixed = refactor(smelly)
                detected += count(s.code, smelly) > before
                removed += count(s.code, fixed) == before
                same += outcome(smelly, stdin_for(p)) == expected == outcome(fixed, stdin_for(p))
        rows.append([s.code, s.name, f"{with_candidates}/{len(paths)}", cases,
                     pct(detected, cases), pct(removed, cases), pct(same, cases)])
    return md_table(["código", "smell", "programas com candidatos", "casos", "detetado",
                     "eliminado", "output igual"], rows)


# --------------------------------------------------------------------- 4. evolução

def exp_timeline(path, seed=1, n=10):
    """Monitorização do TD de um programa: injeções sucessivas e, no fim, o refactoring."""
    ast = load(path)
    rng = random.Random(seed)

    def row(label, smell, prog):
        r = analyze(prog)
        return [label, smell, len(r.findings), r.td.principal, eur(r.td.principal_eur),
                f"{r.td.ratio:.1%}", r.td.rating]

    rows = [row("original", "—", ast)]
    current = ast
    for i in range(1, n + 1):
        current, log = inject(current, 1, rng)
        if not log:
            break
        rows.append(row(f"+{i}", f"{log[0]} ({BY_CODE[log[0]].name})", current))
    fixed = refactor(current)
    rows.append(row("refatorado", "—", fixed))
    same = outcome(ast, stdin_for(path)) == outcome(current, stdin_for(path)) == outcome(fixed, stdin_for(path))
    table = md_table(["passo", "smell injetado", "smells", "TD (min)", "TD (€)", "TD ratio",
                      "rating"], rows)
    return table + f"\n\nPrograma `{path.stem}`, seed {seed}. Output igual nas três versões: {'sim' if same else 'NÃO'}; refatorado == original: {'sim' if fixed == ast else 'não'}."


# --------------------------------------------------------------------- 5. exemplos nossos

def exp_handwritten(paths):
    """Programas escritos com smells de propósito: antes e depois dos refactorings."""
    rows = []
    for p in paths:
        ast = load(p)
        expected = outcome(ast, stdin_for(p))
        for label, prog in (("original", ast), ("refatorado", refactor(ast)),
                            ("+ legibilidade", refactor(ast, readability=True))):
            r = analyze(prog)
            rows.append([p.stem, label, len(r.findings), smells_summary(r.smells),
                         r.td.principal, eur(r.td.principal_eur), f"{r.td.ratio:.1%}", r.td.rating,
                         "sim" if outcome(prog, stdin_for(p)) == expected else "NÃO"])
    return md_table(["programa", "versão", "smells", "por tipo", "TD (min)", "TD (€)",
                     "TD ratio", "rating", "output igual"], rows)


# --------------------------------------------------------------------- 6. euros

def exp_salaries(paths):
    """Quanto custa a dívida em euros, conforme o salário de quem a paga."""
    tds = [(p.stem, analyze(load(p)).td.principal) for p in paths]
    rows = []
    for label, salary in SALARIES:
        per_hour = hourly_cost(salary)
        rows.append([label, f"{salary:,}".replace(",", " "), f"{employer_cost(salary):,.0f}".replace(",", " "),
                     eur(per_hour), eur(per_hour / 2)]
                    + [eur(minutes / 60 * per_hour) for _, minutes in tds])
    return md_table(["perfil", "salário bruto anual (€)", "custo anual para a empresa (€)",
                     "€ / hora", "1 linha de código (30 min, €)"]
                    + [f"TD de {name} ({minutes} min, €)" for name, minutes in tds], rows)


# --------------------------------------------------------------------- CLI

def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--seeds", type=int, default=10, help="seeds por programa (por omissão 10)")
    ap.add_argument("--only", choices=["metrics", "handwritten", "salaries", "injection", "per_smell",
                                       "timeline"])
    args = ap.parse_args(argv)

    sections = {
        "metrics": ("Métricas dos exemplos da spec", lambda: exp_metrics(SPEC_EXAMPLES)),
        "handwritten": ("Exemplos com smells escritos por nós", lambda: exp_handwritten(OUR_EXAMPLES)),
        "salaries": ("TD em euros por perfil salarial", lambda: exp_salaries(OUR_EXAMPLES)),
        "injection": (f"Injeção de N smells ({len(SPEC_EXAMPLES)} programas × {args.seeds} seeds)",
                      lambda: exp_injection(SPEC_EXAMPLES, args.seeds)),
        "per_smell": (f"Por tipo de smell (1 injeção, {args.seeds} seeds por programa)",
                      lambda: exp_per_smell(SPEC_EXAMPLES, args.seeds)),
        "timeline": ("Evolução do TD de um programa",
                     lambda: exp_timeline(ROOT / "spec" / "examples" / "prime_check")),
    }
    for key, (title, run) in sections.items():
        if args.only in (None, key):
            print(f"## {title}\n\n{run()}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
