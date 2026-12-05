"""Parser, análise de smells/métricas/TD, refactoring e injeção de smells em SDVM.

Uso (a partir de src, com o venv ativo):
  python main.py <ficheiro> [<ficheiro> ...]   imprime a AST de cada ficheiro
  python main.py --all                         testa todos os exemplos da spec (OK/FALHA)
  python main.py --pretty <ficheiro>           imprime o código a partir da AST
  python main.py --analyze <ficheiro> ...      métricas, smells e Technical Debt
  python main.py --refactor <ficheiro>         código depois dos refactorings automáticos
  python main.py --inject N [--seed S] <fich.> código com N smells injetados ao acaso
  python main.py --compare [--inject N] [--seed S] [--readability] <ficheiro>
                                               tabela original / injetado / refatorado
  python main.py --run <ficheiro> [--stdin "1 2"]   executa o programa (mini-interpretador)
  python main.py --verify [--inject N] [--seed S] [--stdin "1 2"] [--readability] <ficheiro>
                                               confirma que original / injetado / refatorado
                                               imprimem o mesmo
  python main.py --refactor --readability <f>  junta os refactorings opcionais: Rename (SI), Name the
                                               Constant (MN), Decompose Conditional (CX), Extract Function (DUP)
  python main.py --analyze --salary 48000 <f>  TD em euros com outro salário bruto anual
"""

import argparse
import random
import sys
from dataclasses import fields, is_dataclass
from pathlib import Path

from parsy import ParseError

from interpreter import SDVMRuntimeError, SDVMTypeError, outcome, run
from metrics import ANNUAL_GROSS_SALARY, analyze, format_report
from parser_sdvm import program
from pretty_printer import pretty
from smells import BY_CODE, inject, refactor

# ALTERADO (23/10/2026): era `parents[2]` quando o ficheiro estava numa subpasta de src.
# Agora está em src, por isso `parents[1]` já é a raiz do repositório.
EXAMPLES = Path(__file__).resolve().parents[1] / "spec" / "examples"


def show(node, indent=0):
    """Representação da AST com um nó por linha, indentada pela profundidade."""
    pad = "  " * indent
    if isinstance(node, list):
        return "\n".join(show(item, indent) for item in node)
    if not is_dataclass(node):
        return pad + repr(node)

    name = type(node).__name__
    # a linha (`line`) não faz parte da estrutura: não se mostra
    values = [(f.name, getattr(node, f.name)) for f in fields(node) if f.name != "line"]

    # Nós sem filhos ficam numa linha só: Var('x'), IntLit(3), Break
    if all(not is_dataclass(v) and not isinstance(v, list) for _, v in values):
        args = ", ".join(repr(v) for _, v in values)
        return f"{pad}{name}({args})" if values else pad + name

    lines = [pad + name]
    for field, value in values:
        if is_dataclass(value) or (isinstance(value, list) and value):
            lines.append(f"{pad}  {field}:")
            lines.append(show(value, indent + 2))
        else:
            lines.append(f"{pad}  {field}: {value!r}")
    return "\n".join(lines)


def parse_file(path):
    return program.parse(Path(path).read_text(encoding="utf-8"))


def print_ast(path):
    try:
        ast = parse_file(path)
    except ParseError as e:
        print(f"=== {path}: erro de sintaxe\n{e}")
        return False

    # ALTERADO (19/10/2026): antes, um ficheiro inexistente fazia o programa
    # terminar com o erro técnico do Python (FileNotFoundError). Agora mostra uma
    # mensagem clara e continua com os outros ficheiros (ideia da versão do Maia).
    except FileNotFoundError:
        print(f"=== {path}: o ficheiro não existe")
        return False

    print(f"=== {path}")
    print(show(ast))
    return True


def check_examples():
    files = sorted(p for p in EXAMPLES.iterdir() if p.is_file())
    ok = 0
    for path in files:
        try:
            parse_file(path)
        except ParseError as e:
            print(f"FALHA  {path.name}: {e}")
        else:
            print(f"OK     {path.name}")
            ok += 1
    print(f"\n{ok}/{len(files)} exemplos reconhecidos")
    return ok == len(files)


def load(path):
    """(AST, texto) ou None com mensagem de erro."""
    try:
        text = Path(path).read_text(encoding="utf-8")
        return program.parse(text), text
    except FileNotFoundError:
        print(f"=== {path}: o ficheiro não existe")
    except ParseError as e:
        print(f"=== {path}: erro de sintaxe\n{e}")
    return None


def injected(ast, n, seed):
    rng = random.Random(seed)
    new, log = inject(ast, n, rng)
    header = f"// {len(log)} smells injetados (seed {seed}): " + ", ".join(
        f"{c} ({BY_CODE[c].name})" for c in log)
    return new, log, header


def compare(ast, text, n, seed, readability=False, salary=ANNUAL_GROSS_SALARY):
    rows = [("original", analyze(ast, text, salary))]
    if n:
        ast, log, _ = injected(ast, n, seed)
        rows.append((f"injetado ({len(log)})", analyze(ast, salary=salary)))
    rows.append(("refatorado", analyze(refactor(ast), salary=salary)))
    if readability:
        rows.append(("refat. + legib.", analyze(refactor(ast, readability=True), salary=salary)))

    print(f"{'versão':<16}{'NCLOC':>6}{'CC':>5}{'smells':>8}{'TD (min)':>10}{'TD (€)':>9}"
          f"{'ratio':>8}{'rating':>8}")
    for name, r in rows:
        cc = sum(f.cc for f in r.functions)
        print(f"{name:<16}{r.ncloc:>6}{cc:>5}{len(r.findings):>8}{r.td.principal:>10}"
              f"{r.td.principal_eur:>9.2f}{r.td.ratio:>8.1%}{r.td.rating:>8}")
    print()
    for name, r in rows:
        smells = ", ".join(f"{c}x{k}" for c, k in sorted(r.smells.items())) or "-"
        print(f"{name:<16}{smells}")


def run_program(ast, stdin):
    """Executa e mostra o output. Devolve True se o programa correu até ao fim."""
    try:
        result = run(ast, stdin)
    except SDVMTypeError as e:
        print(f"erros de tipos (o programa não foi executado):\n{e}")
        return False
    except SDVMRuntimeError as e:
        print(f"erro de execução: {e}")
        return False
    print(result.text, end="")
    print(f"// main devolveu {result.exit_code}")
    return True


def verify(ast, n, seed, stdin, readability):
    """Compara o que cada versão imprime. Devolve True se forem todas iguais."""
    versions = [("original", ast)]
    if n:
        ast, log, _ = injected(ast, n, seed)
        versions.append((f"injetado ({len(log)})", ast))
    versions.append(("refatorado", refactor(ast)))
    if readability:
        versions.append(("refatorado + legibilidade", refactor(ast, readability=True)))
    results = [(name, outcome(v, stdin)) for name, v in versions]
    expected = results[0][1]
    for name, r in results:
        shown = f"{len(r[1])} linhas impressas, main devolveu {r[2]}" if r[0] == "ok" else f"erro ({r[1]})"
        print(f"{name:<26}{'igual' if r == expected else 'DIFERENTE':<10}{shown}")
    if expected[0] == "erro":
        print(f"AVISO: a versão original terminou com erro ({expected[1]}); verifique --stdin.")
    return all(r == expected for _, r in results)


def main(argv):
    # o terminal do Windows não é UTF-8 por omissão
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--all", action="store_true", help="testa todos os exemplos da spec")
    mode.add_argument("--pretty", action="store_true", help="imprime o código a partir da AST")
    mode.add_argument("--analyze", action="store_true", help="métricas, smells e Technical Debt")
    mode.add_argument("--refactor", action="store_true", help="aplica os refactorings automáticos")
    mode.add_argument("--compare", action="store_true", help="original / injetado / refatorado")
    mode.add_argument("--run", action="store_true", help="executa o programa")
    mode.add_argument("--verify", action="store_true", help="confirma que o comportamento se mantém")
    ap.add_argument("--stdin", default="", help="input do programa (palavras separadas por espaços)")
    ap.add_argument("--readability", action="store_true",
                    help="com --refactor/--compare/--verify: junta o Rename (SI), o Name the Constant (MN), "
                         "o Decompose Conditional (CX) e o Extract Function (DUP)")
    ap.add_argument("--inject", type=int, metavar="N", help="injeta N smells aleatórios")
    ap.add_argument("--seed", type=int, default=0, help="semente da injeção (reprodutível)")
    ap.add_argument("--salary", type=float, default=ANNUAL_GROSS_SALARY, metavar="EUR",
                    help=f"salário bruto anual para o TD em euros (por omissão {ANNUAL_GROSS_SALARY})")
    ap.add_argument("files", nargs="*")
    args = ap.parse_args(argv)

    if args.salary <= 0:
        ap.error("--salary exige um valor positivo")
    if args.inject is not None:
        if args.inject < 0:
            ap.error("--inject exige um número não negativo")
        if args.all or args.pretty or args.analyze or args.refactor or args.run:
            ap.error("--inject só pode ser usado isoladamente ou com --compare / --verify")

    if args.all:
        return 0 if check_examples() else 1
    if not args.files:
        ap.print_help()
        return 2

    ok = True
    for path in args.files:
        loaded = load(path)
        if loaded is None:
            ok = False
            continue
        ast, text = loaded
        if args.analyze:
            print(f"=== {path}")
            print(format_report(analyze(ast, text, args.salary)))
        elif args.refactor:
            new = refactor(ast, readability=args.readability)
            print(pretty(new), end="")
            before = analyze(ast, text, args.salary).td
            after = analyze(new, salary=args.salary).td
            print(f"// TD: {before.principal} -> {after.principal} min, "
                  f"{before.principal_eur:.2f} -> {after.principal_eur:.2f} € "
                  f"(rating {before.rating} -> {after.rating})")
        elif args.run:
            ok = run_program(ast, args.stdin) and ok
        elif args.verify:
            print(f"=== {path}")
            ok = verify(ast, args.inject or 0, args.seed, args.stdin, args.readability) and ok
        elif args.compare:
            print(f"=== {path}")
            compare(ast, text, args.inject or 0, args.seed, args.readability, args.salary)
        elif args.inject is not None:
            new, _, header = injected(ast, args.inject, args.seed)
            print(header)
            print(pretty(new), end="")
        elif args.pretty:
            print(pretty(ast), end="")
        else:
            ok = print_ast(path) and ok
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))