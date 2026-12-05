"""Testes do projeto. Correr a partir da raiz do repositório:

    python -m unittest discover tests -v
"""

import contextlib
import io
import random
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import experiments                                         # noqa: E402
from ast_sdvm import *                                     # noqa: E402
from experiments import INPUTS                             # noqa: E402
from interpreter import (                                   # noqa: E402
    SDVMRuntimeError, StepLimitExceeded, outcome, run, same_behaviour,
)
from main import main as cli_main                          # noqa: E402
from metrics import (                                       # noqa: E402
    analyze, complexity_cost, cyclomatic, employer_cost, halstead, hourly_cost,
)
from parser_sdvm import program                             # noqa: E402
from pretty_printer import pretty                           # noqa: E402
from pyztrategic.strategy import StrategicError             # noqa: E402
from smells import (                                        # noqa: E402
    SMELLS, detect, finding_cost, inject, refactor, rename_identifier,
)
from strategies_ext import (                                # noqa: E402
    WorkerError, collect, fail, once_randomTP, to_sdvm_zipper, tp, tu,
)

EXAMPLES = sorted(p for p in (ROOT / "spec" / "examples").iterdir() if p.is_file())
AUTO = {"RB", "CI", "DC", "IB", "RA", "SA", "UV"}

# Output esperado de cada exemplo (o input dos que leem do teclado está em experiments.INPUTS).
EXPECTED = {
    "array_maximum": ["12"], "arrays_and_sum": ["30"], "control_flow": ["42"],
    "even_or_odd": ["odd"], "factorial": ["120"],
    "fibonacci": ["0", "1", "1", "2", "3", "5", "8", "13"],
    "greatest_common_divisor": ["6"],
    "io_and_void": ["Enter a number:", "You entered:", "42"],
    "leap_year": ["leap year"],
    "multiplication_table": [str(7 * k) for k in range(1, 11)],
    "prime_check": ["prime"], "rectangle_area": ["10.0", "13.0"],
    "reverse_number": ["4321"], "temperature_conversion": ["68.0"],
    "types_and_casts": ["0.75", "A", "false"],
}


def parse(src):
    return program.parse(src)


def codes(src):
    return [f.code for f in detect(parse(src))]


def refactored(src):
    return pretty(refactor(parse(src)))


def body(src):
    """Código de `main` depois do refactoring, sem a assinatura (para comparar)."""
    return " ".join(refactored(src).split())


class PrettyPrinter(unittest.TestCase):
    def test_roundtrip_examples(self):
        for path in EXAMPLES:
            with self.subTest(path.name):
                ast = parse(path.read_text(encoding="utf-8"))
                self.assertEqual(parse(pretty(ast)), ast)

    def test_dangling_else_gets_braces(self):
        ast = Program([FuncDef("int", "f", [Param("int", "a")], Block([
            If(Var("a"), If(Var("a"), Print(IntLit(1)), None), Print(IntLit(2)))]))])
        text = pretty(ast)
        self.assertIn("{", text.splitlines()[1])
        # o else continua a pertencer ao if exterior
        self.assertEqual(parse(text).decls[0].body.stmts[0].orelse, Print(IntLit(2)))

    def test_minimal_parentheses(self):
        e = parse("int f() { return (a - (b - c)) * (d + 1) && !(x || y); }").decls[0].body.stmts[0]
        self.assertEqual(pretty(e), "return (a - (b - c)) * (d + 1) && !(x || y);")


class Strategies(unittest.TestCase):
    def test_zipper_handles_none(self):
        ast = parse((ROOT / "spec/examples/control_flow").read_text())   # if sem else
        nodes = list(to_sdvm_zipper(ast).preorder_iter())
        self.assertGreater(len(nodes), 40)

    def test_worker_bug_is_not_swallowed(self):
        def buggy(node):
            if isinstance(node, IntLit):
                return node.missing_field          # AttributeError: o adhocTP engolia-o
            fail()
        with self.assertRaises(WorkerError):
            collect(tu(buggy), parse("int x = 1;"))

    def test_once_random_is_reproducible(self):
        ast = parse("int f(int a) { return a + a + a; }")
        f = tp(lambda n: Neg(n) if isinstance(n, Var) else fail())
        r1 = once_randomTP(f, to_sdvm_zipper(ast), random.Random(7)).node()
        r2 = once_randomTP(f, to_sdvm_zipper(ast), random.Random(7)).node()
        self.assertEqual(r1, r2)
        self.assertEqual(len(collect(tu(lambda n: [n] if isinstance(n, Neg) else fail()), r1)), 1)
        with self.assertRaises(StrategicError):
            once_randomTP(f, to_sdvm_zipper(parse("int x = 1;")), random.Random(0))


class SemanticSafety(unittest.TestCase):
    """Refactorings que NÃO se podem aplicar (mudariam o comportamento em C)."""

    def test_bool_comparison_only_on_bool(self):
        self.assertIn("x == true", refactored("int main() { int x = 2; if (x == true) print(1); return 0; }"))
        self.assertIn("if (b)", refactored("int main() { bool b = true; if (b == true) print(1); return 0; }"))
        self.assertIn("if (!b)", refactored("int main() { bool b = true; if (b == false) print(1); return 0; }"))

    def test_char_plus_zero_is_kept(self):
        self.assertIn("c + 0", refactored("int main() { char c = 'a'; print(c + 0); return 0; }"))
        self.assertIn("print(n);", refactored("int main() { int n = 3; print(n + 0); return 0; }"))

    def test_times_zero_keeps_calls(self):
        src = "int f() { print(1); return 2; } int main() { int n = 1; print(f() * 0); print(n * 0); return 0; }"
        out = refactored(src)
        self.assertIn("f() * 0", out)
        self.assertIn("print(0);", out)

    def test_identical_branches_need_pure_condition(self):
        self.assertIn("if (f() > 0)", refactored(
            "int f() { return 1; } int main() { if (f() > 0) print(1); else print(1); return 0; }"))
        self.assertNotIn("if", body("int main(int a) { if (a > 0) print(1); else print(1); return 0; }"))

    def test_unused_variable_with_call_is_kept(self):
        out = refactored("int f() { print(1); return 2; } int main() { int u = f(); int v = 3; return 0; }")
        self.assertIn("int u = f();", out)
        self.assertNotIn("int v", out)


class Smells(unittest.TestCase):
    def test_automatic_smells(self):
        cases = {
            "RB": "int main() { bool b = true; if (!!b) print(1); return 0; }",
            "CI": "int main(int a, int b) { if (a > 0) { if (b > 0) print(1); } return 0; }",
            "DC": "int main() { return 0; print(1); }",
            "IB": "int main(int a) { if (a > 0) print(1); else print(1); return 0; }",
            "RA": "int main(int a) { return a * 1; }",
            "SA": "int main() { int a = 1; a = a; return a; }",
            "UV": "int main() { int a = 1; return 0; }",
        }
        for code, src in cases.items():
            with self.subTest(code):
                self.assertIn(code, codes(src))
                self.assertNotIn(code, [f.code for f in detect(refactor(parse(src)))])

    def test_collapsible_if(self):
        self.assertIn("if (a > 0 && b > 0)",
                      refactored("int main(int a, int b) { if (a > 0) { if (b > 0) print(1); } return 0; }"))
        # com else não se pode fundir
        self.assertIn("if (a > 0) {", refactored(
            "int main(int a, int b) { if (a > 0) { if (b > 0) print(1); } else print(2); return 0; }"))

    def test_return_boolean_condition(self):
        out = refactored("bool f(int a) { if (a > 0) { return true; } else { return false; } }")
        self.assertIn("return a > 0;", out)

    def test_nested_block(self):
        src = "int main() { int a = 1; { print(a); a = 2; } print(a); return 0; }"
        self.assertIn("NB", codes(src))
        self.assertEqual(body(src), "int main() { int a = 1; print(a); a = 2; print(a); return 0; }")
        self.assertTrue(same_behaviour(parse(src), refactor(parse(src))))
        # um bloco com declarações tem um âmbito próprio: não se mexe
        scoped = "int x = 1; int main() { { int x = 2; print(x); } print(x); return 0; }"
        self.assertNotIn("NB", codes(scoped))
        self.assertEqual(refactor(parse(scoped)), parse(scoped))

    def test_identical_branches_leave_no_nested_block(self):
        out = body("int main() { int n = 4; if (n > 3) { print(n); } else { print(n); } return 0; }")
        self.assertEqual(out, "int main() { int n = 4; print(n); return 0; }")

    def test_dead_code_outside_block(self):
        src = ("int main() { int a = 1; if (a > 0) if (false) print(1); "
               "if (a > 0) while (false) print(2); "
               "if (a > 0) if (true) print(3); else print(4); return 0; }")
        self.assertEqual(codes(src).count("DC"), 3)
        ref = refactor(parse(src))
        self.assertNotIn("DC", [f.code for f in detect(ref)])
        self.assertTrue(same_behaviour(parse(src), ref))

    def test_self_assignment_outside_block(self):
        src = "int main() { int x = 1; if (x > 0) x = x; print(x); return 0; }"
        self.assertIn("SA", codes(src))
        ref = refactor(parse(src))
        self.assertNotIn("SA", [f.code for f in detect(ref)])
        self.assertTrue(same_behaviour(parse(src), ref))

    def test_identical_branches_asymmetric_braces(self):
        src = "int main() { int a = 1; if (a > 0) { print(1); } else print(1); return 0; }"
        self.assertIn("IB", codes(src))
        ref = refactor(parse(src))
        self.assertNotIn("if", pretty(ref))
        self.assertTrue(same_behaviour(parse(src), ref))

    def test_structural_smells(self):
        cases = {
            "LP": "int f(int a, int b, int c, int d) { return a; }",
            "DN": "int f(int a) { if (a) { while (a) { for (;;) { if (a) { break; } } } } return 0; }",
            "GM": "int g = 0; int f() { g = 1; return g; }",
            "MN": "int f(int a) { return a * 42; }",
            "MS": 'int f() { print("x"); print("x"); return 0; }',
            "SI": "int f(int q) { return q; }",
            "CX": "int f(int a) { if (a > 1 && a < 9 || a == 20 && a != 3) return 1; return 0; }",
            "DUP": "int f(int a) { a = 1; print(a); a = 2; print(9); a = 1; print(a); a = 2; return a; }",
        }
        for code, src in cases.items():
            with self.subTest(code):
                self.assertIn(code, codes(src))

    def test_long_function_detected(self):
        stmts = " ".join("print(1);" for _ in range(42))
        self.assertIn("LF", codes(f"int main() {{ {stmts} return 0; }}"))

    def test_duplicated_code_does_not_double_count_overlapping_windows(self):
        src = ("int f(int a) { a = 1; print(a); a = 2; print(a); print(9); "
               "a = 1; print(a); a = 2; print(a); return a; }")
        self.assertEqual(codes(src).count("DUP"), 1)

    def test_for_counters_and_named_constants_are_fine(self):
        found = codes("int main() { int max = 100; for (int i = 0; i < max; i = i + 1) print(i); return 0; }")
        self.assertNotIn("SI", found)
        self.assertNotIn("MN", found)

    def test_negative_literal_in_declaration_is_not_magic_number(self):
        src = "int main() { int min = -100; int arr[2] = {-50, 200}; print(min + arr[0]); return 0; }"
        self.assertNotIn("MN", codes(src))
        self.assertEqual(refactor(parse(src), readability=True), parse(src))


class InjectionAndRefactoring(unittest.TestCase):
    def test_clean_examples_are_unchanged(self):
        for path in EXAMPLES:
            with self.subTest(path.name):
                ast = parse(path.read_text(encoding="utf-8"))
                self.assertEqual(refactor(ast), ast)

    def test_refactor_undoes_injection(self):
        """Propriedade: o código injetado é válido e refactor(inject(p)) == p."""
        for path in EXAMPLES:
            ast = parse(path.read_text(encoding="utf-8"))
            for seed in range(3):
                with self.subTest(path.name, seed=seed):
                    smelly, log = inject(ast, 6, random.Random(seed))
                    self.assertTrue(log)
                    self.assertEqual(parse(pretty(smelly)), smelly)
                    self.assertGreater(analyze(smelly).td.principal, analyze(ast).td.principal)
                    self.assertEqual(refactor(smelly), ast)

    def test_identical_branches_condition_uses_defined_variables(self):
        # `n` só tem valor depois do read (não tem inicializador): não pode ir para a condição
        no_candidate = parse("int main() { int n; read(n); print(n); return 0; }")
        self.assertEqual(inject(no_candidate, 1, random.Random(0), codes={"IB"})[1], [])
        # `total` tem inicializador e é declarada antes: serve
        ok = parse("int main() { int total = 3; print(total); return 0; }")
        smelly, log = inject(ok, 1, random.Random(0), codes={"IB"})
        self.assertEqual(log, ["IB"])
        self.assertIn("if (total > 0)", pretty(smelly))
        self.assertEqual(refactor(smelly), ok)

    def test_injection_is_reproducible(self):
        ast = parse((ROOT / "spec/examples/prime_check").read_text())
        first = inject(ast, 5, random.Random(1))
        second = inject(ast, 5, random.Random(1))
        self.assertEqual(first, second)


class Metrics(unittest.TestCase):
    def test_cyclomatic_complexity(self):
        ast = parse((ROOT / "spec/examples/prime_check").read_text())
        cc = {f.name: cyclomatic(f) for f in ast.decls}
        self.assertEqual(cc, {"is_prime": 4, "main": 2})      # 1 + if + while + if ; 1 + if
        self.assertEqual(cyclomatic(parse("int f(int a) { if (a && a || a) return 1; return 0; }").decls[0]), 4)

    def test_halstead(self):
        h = halstead(parse("int f(int a) { return a + 1; }"))
        self.assertEqual((h["n1"], h["N1"]), (2, 2))            # return, +
        self.assertEqual((h["n2"], h["N2"]), (2, 3))            # a (param, uso), 1

    def test_halstead_index_assign_and_char_vs_string(self):
        h_arr = halstead(parse("int f() { int a[2]; a[0] = 1; return a[0]; }"))
        self.assertEqual((h_arr["n1"], h_arr["N1"]), (3, 4))    # [], =, return (com [] duas vezes)
        h_lit = halstead(parse('int f() { char c = \'a\'; print("a"); return 0; }'))
        self.assertEqual((h_lit["n2"], h_lit["N2"]), (4, 4))    # c, CharLit('a'), StringLit("a"), 0

    def test_technical_debt(self):
        td = analyze(parse("int twice(int value) { return value * 1; }")).td
        self.assertEqual(td.principal, 5)                      # um RA
        self.assertEqual(td.dev_cost, 3 * 30)                  # 3 linhas pretty-printed
        self.assertEqual(td.rating, "B")                       # 5/90 = 5.6%
        self.assertEqual(analyze(parse("int f(int a) { return a * 1; }")).td.principal, 9)   # + 2 SI × 2

    def test_costs_come_from_sonarqube(self):
        """Todos os smells têm a regra equivalente do SonarQube, exceto RA (não existe)."""
        self.assertEqual({s.code for s in SMELLS if not s.sonar}, {"RA"})
        # custos lineares, como as regras "linear with offset" do SonarQube
        ms = [f for f in detect(parse('int main() { print("x"); print("x"); print("x"); return 0; }'))
              if f.code == "MS"]
        self.assertEqual([finding_cost(f) for f in ms], [2 + 2 * 2])          # S1192: 2 repetições
        cx = [f for f in detect(parse("int f(bool a) { if (a && a || a && a || a) return 1; return 0; }"))
              if f.code == "CX"]
        self.assertEqual([finding_cost(f) for f in cx], [5 + 1 * 2])          # S1067: 4 operadores
        self.assertEqual([complexity_cost(cc) for cc in (1, 10, 11, 13)], [0, 0, 11, 13])   # S1541

    def test_technical_debt_in_euros(self):
        # 34 000 € × (1 + 23,75% TSU + 1% seguro) + 10,46 € × 230 dias, ÷ 1840 h
        self.assertAlmostEqual(employer_cost(), 44820.8)
        self.assertAlmostEqual(hourly_cost(), 44820.8 / 1840)
        td = analyze(parse("int twice(int value) { return value * 1; }")).td
        self.assertAlmostEqual(td.principal_eur, 5 / 60 * hourly_cost())
        self.assertAlmostEqual(td.dev_cost_eur, 90 / 60 * hourly_cost())
        td48 = analyze(parse("int twice(int value) { return value * 1; }"), salary=48_000).td
        self.assertGreater(td48.principal_eur, td.principal_eur)
        self.assertEqual(td48.principal, td.principal)                      # os minutos não mudam


def output(src, stdin=""):
    return run(parse(src), stdin).output


class Interpreter(unittest.TestCase):
    """O mini-interpretador segue a semântica de C (ver o docstring de interpreter.py)."""

    def test_examples_give_the_expected_output(self):
        for path in EXAMPLES:
            with self.subTest(path.name):
                r = run(parse(path.read_text(encoding="utf-8")), INPUTS.get(path.name, ""))
                self.assertEqual(r.output, EXPECTED[path.name])
                self.assertEqual(r.exit_code, 0)

    def test_integer_division_and_modulo_follow_c(self):
        self.assertEqual(output("int main() { print(-7 / 2); print(-7 % 2); print(7 % -2); print(7 / -2); return 0; }"),
                         ["-3", "-1", "1", "-3"])

    def test_int_wraps_around_at_32_bits(self):
        self.assertEqual(output("int main() { int a = 2147483647; print(a + 1); return 0; }"), ["-2147483648"])

    def test_int_min_modulo_minus_one(self):
        self.assertEqual(output("int main() { int a = -2147483647 - 1; print(a % -1); return 0; }"), ["0"])

    def test_char_and_bool_promote_to_int(self):
        self.assertEqual(output("int main() { char c = 'a'; print(c); print(c + 0); print(true + true); return 0; }"),
                         ["a", "97", "2"])

    def test_casts(self):
        self.assertEqual(output("int main() { print((int) 3.9); print((int) -3.9); print((double) 1 / 2); return 0; }"),
                         ["3", "-3", "0.5"])

    def test_short_circuit_skips_the_call(self):
        src = "bool f() { print(1); return true; } int main() { if (false && f()) print(2); if (true || f()) print(3); return 0; }"
        self.assertEqual(output(src), ["3"])

    def test_scopes_and_shadowing(self):
        src = "int x = 1; int main() { print(x); { int x = 2; print(x); } print(x); return 0; }"
        self.assertEqual(output(src), ["1", "2", "1"])

    def test_loops_break_continue_and_arrays(self):
        src = """int main() { int a[4] = {1, 2}; int s = 0;
                  for (int i = 0; i < 4; i = i + 1) { if (i == 1) continue; if (i == 3) break; s = s + a[i] + 10; }
                  print(s); return 0; }"""
        self.assertEqual(output(src), ["21"])         # i=0: 1+10, i=2: 0+10 (a[2] ficou a 0)

    def test_read_converts_to_the_variable_type(self):
        self.assertEqual(output("int main() { int n; double d; read(n); read(d); print(n + 1); print(d); return 0; }", "4 2.5"),
                         ["5", "2.5"])

    def test_runtime_errors(self):
        for src in ("int main() { print(1 / 0); return 0; }",
                    "int main() { int a[2]; print(a[2]); return 0; }",
                    "int main() { int n; read(n); return 0; }",
                    # break/continue fora de um ciclo (não podem escapar como exceção interna)
                    "int main() { break; return 0; }",
                    "int main() { continue; return 0; }",
                    # ... nem atravessar uma chamada e interromper o ciclo de quem chamou
                    "void g() { break; } int main() { while (true) { g(); } return 0; }",
                    # converter infinito para int (em C é indefinido)
                    "int main() { double x = 1.0e308; print((int) (x * 10.0)); return 0; }"):
            with self.subTest(src), self.assertRaises(SDVMRuntimeError):
                run(parse(src))

    def test_step_limit_stops_infinite_loops(self):
        with self.assertRaises(StepLimitExceeded):
            run(parse("int main() { while (true) { } return 0; }"), max_steps=1000)

    def test_outcome_compares_errors_too(self):
        a, b = parse("int main() { print(1 / 0); return 0; }"), parse("int main() { print(2 / 0); return 0; }")
        self.assertTrue(same_behaviour(a, b))
        self.assertFalse(same_behaviour(a, parse("int main() { print(1); return 0; }")))


class ReadabilityRefactorings(unittest.TestCase):
    """Rename (SI) e Name the Constant (MN): `refactor(p, readability=True)`."""

    @staticmethod
    def readable(src):
        return pretty(refactor(parse(src), readability=True))

    def test_rename_local_and_parameter(self):
        out = self.readable("int inc(int a) { int x = a + 1; return x; } int main() { print(inc(1)); return 0; }")
        self.assertIn("int inc(int number)", out)
        self.assertIn("int number1 = number + 1;", out)
        self.assertNotIn("SI", codes(out))

    def test_rename_function_updates_the_calls(self):
        out = self.readable("int f(int value) { return value; } int main() { print(f(1)); return 0; }")
        self.assertIn("int function(int value)", out)
        self.assertIn("print(function(1));", out)

    def test_rename_keeps_for_counters(self):
        out = self.readable("int main() { for (int i = 0; i < 3; i = i + 1) { print(i); } return 0; }")
        self.assertIn("for (int i = 0;", out)

    def test_rename_does_not_touch_shadowed_names(self):
        # `x` é global e local ao mesmo tempo: não se sabe a que `x` pertence cada uso, não se mexe
        src = "int x = 1; int main() { int x = 2; print(x); return 0; }"
        self.assertEqual(refactor(parse(src), readability=True), parse(src))

    def test_rename_avoids_name_collisions(self):
        out = self.readable("int number = 5; int f(int a) { return a + number; } int main() { print(f(1)); return 0; }")
        self.assertIn("int function(int number1)", out)
        self.assertIn("return number1 + number;", out)

    def test_rename_identifier_by_hand(self):
        ast = parse("int total = 0; int main() { total = total + 1; print(total); return 0; }")
        out = pretty(rename_identifier(ast, "total", "sum"))
        self.assertNotIn("total", out)
        self.assertIn("sum = sum + 1;", out)

    def test_name_the_constant(self):
        out = self.readable("int f(int n) { return n * 100 + 100 + 7; }")
        self.assertIn("int CONST_100 = 100;", out)
        self.assertIn("int CONST_7 = 7;", out)
        self.assertEqual(out.count("int CONST_100"), 1)          # um valor, uma constante
        self.assertIn("return number * CONST_100 + CONST_100 + CONST_7;", out)

    def test_name_the_constant_double_and_declarations_are_left_alone(self):
        out = self.readable("double area(double r) { double pi = 3.14; return pi * r * 2.5; }")
        self.assertIn("double CONST_2_5 = 2.5;", out)
        self.assertIn("double pi = 3.14;", out)                  # já tem nome: não é smell
        self.assertNotIn("CONST_3_14", out)

    def test_magic_strings_cannot_be_named(self):
        # a linguagem não tem tipo string: MS continua a ser só um diagnóstico
        src = 'int main() { print("x"); print("x"); return 0; }'
        self.assertEqual(refactor(parse(src), readability=True), parse(src))

    def test_not_part_of_the_default_refactoring(self):
        src = "int f(int a) { return a * 42; }"
        self.assertEqual(refactor(parse(src)), parse(src))

    def test_examples_lose_their_si_and_mn(self):
        for path in EXAMPLES:
            with self.subTest(path.name):
                new = refactor(parse(path.read_text(encoding="utf-8")), readability=True)
                self.assertEqual(parse(pretty(new)), new)
                self.assertFalse({f.code for f in detect(new)} & {"SI", "MN"})
                self.assertEqual(refactor(new, readability=True), new)       # idempotente


class PreservesBehaviour(unittest.TestCase):
    """A validação mais forte: o programa faz o mesmo antes e depois de cada transformação."""

    def test_refactoring_keeps_the_output(self):
        for path in EXAMPLES:
            ast, stdin = parse(path.read_text(encoding="utf-8")), INPUTS.get(path.name, "")
            for seed in range(4):
                with self.subTest(path.name, seed=seed):
                    smelly, _ = inject(ast, 6, random.Random(seed))
                    expected = outcome(ast, stdin)
                    self.assertEqual(expected[0], "ok")
                    self.assertEqual(outcome(smelly, stdin), expected)                       # injeção
                    self.assertEqual(outcome(refactor(smelly), stdin), expected)             # limpeza
                    self.assertEqual(outcome(refactor(smelly, readability=True), stdin), expected)

    def test_unsafe_rewrites_are_really_not_applied(self):
        # cada programa mudaria de comportamento se o refactoring ingénuo fosse aplicado
        for src in (
            "int main() { int x = 2; if (x == true) print(1); else print(0); return 0; }",
            "int main() { char c = 'a'; print(c + 0); return 0; }",
            "int f() { print(1); return 2; } int main() { print(f() * 0); return 0; }",
            "int f() { print(1); return 1; } int main() { if (f() > 0) print(2); else print(2); return 0; }",
        ):
            with self.subTest(src):
                ast = parse(src)
                self.assertTrue(same_behaviour(ast, refactor(ast, readability=True)))


class HandwrittenExamples(unittest.TestCase):
    """examples/: programas escritos com smells de propósito (para a demonstração)."""

    def test_inventory_has_every_structural_smell(self):
        found = {f.code for f in detect(experiments.load(ROOT / "examples" / "inventory.sdvm"))}
        self.assertLessEqual({"LF", "LP", "DN", "GM", "MN", "MS", "SI", "CX", "DUP"}, found)

    def test_statistics_has_every_automatic_smell_and_gets_clean(self):
        ast = experiments.load(ROOT / "examples" / "statistics.sdvm")
        self.assertLessEqual(AUTO, {f.code for f in detect(ast)})
        clean = refactor(ast, readability=True)
        self.assertEqual(detect(clean), [])
        self.assertTrue(same_behaviour(ast, clean))

    def test_refactoring_keeps_the_output(self):
        for path in experiments.OUR_EXAMPLES:
            with self.subTest(path.name):
                ast = experiments.load(path)
                self.assertEqual(outcome(ast)[0], "ok")
                self.assertTrue(same_behaviour(ast, refactor(ast)))
                self.assertTrue(same_behaviour(ast, refactor(ast, readability=True)))


class Experiments(unittest.TestCase):
    """As experiências do relatório correm (versão pequena: 2 programas, 1 seed)."""

    def test_tables(self):
        few = experiments.SPEC_EXAMPLES[:2]
        self.assertIn("| array_maximum |", experiments.exp_metrics(few))
        injection = experiments.exp_injection(few, seeds=1, ns=(0, 3))
        self.assertEqual(injection.count("| 100% | 100% |"), 2)
        self.assertIn("| UV | Unused Variable |", experiments.exp_per_smell(few, seeds=1))
        self.assertIn("refatorado == original: sim", experiments.exp_timeline(few[0], n=3))
        self.assertIn("| statistics | + legibilidade | 0 |", experiments.exp_handwritten(experiments.OUR_EXAMPLES))
        self.assertIn("| mediana | 34 000 | 44 821 | 24.36 | 12.18 |",
                      experiments.exp_salaries(experiments.OUR_EXAMPLES))

    def test_cli(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = experiments.main(["--only", "metrics"])
        self.assertEqual(rc, 0)
        self.assertIn("## Métricas dos exemplos da spec", buf.getvalue())


class CLI(unittest.TestCase):
    def test_inject_with_incompatible_mode_errors(self):
        sample = str(EXAMPLES[0])
        for argv in (
            ["--analyze", "--inject", "2", sample],
            ["--refactor", "--inject", "2", sample],
            ["--run", "--inject", "2", sample],
            ["--pretty", "--inject", "2", sample],
            ["--all", "--inject", "2"],
            ["--inject", "-1", sample],
        ):
            with self.subTest(argv), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as cm:
                    cli_main(argv)
                self.assertEqual(cm.exception.code, 2)

    def test_verify_warns_when_original_errors(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cli_main(["--verify", str(ROOT / "spec/examples/even_or_odd")])
        self.assertIn("AVISO:", buf.getvalue())

    def test_compare_with_readability(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(["--compare", "--readability", str(ROOT / "spec/examples/prime_check")])
        self.assertEqual(rc, 0)
        self.assertIn("refat. + legib.", buf.getvalue())

    @staticmethod
    def run_cli(*argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_main(list(argv))
        return rc, buf.getvalue()

    def test_every_mode(self):
        stats = str(ROOT / "examples" / "statistics.sdvm")
        cases = [
            (["--analyze", stats], "Technical Debt: 78 min (1.3 h, 31.67 €)"),
            (["--analyze", "--salary", "48000", stats], "Technical Debt: 78 min (1.3 h, 44.01 €)"),
            (["--refactor", stats], "// TD: 78 -> 15 min, 31.67 -> 6.09 € (rating B -> A)"),
            (["--refactor", "--readability", stats], "// TD: 78 -> 0 min"),
            (["--compare", stats], "TD (€)"),
            (["--inject", "2", "--seed", "1", stats], "// 2 smells injetados (seed 1)"),
            (["--pretty", stats], "bool is_positive(int value) {"),
            (["--run", str(ROOT / "spec/examples/factorial"), "--stdin", "5"], "// main devolveu 0"),
            (["--verify", "--inject", "3", stats], "refatorado"),
            ([str(ROOT / "spec/examples/factorial")], "FuncDef"),          # imprime a AST
            (["--all"], "15/15 exemplos reconhecidos"),
        ]
        for argv, expected in cases:
            with self.subTest(argv[0]):
                rc, out = self.run_cli(*argv)
                self.assertEqual(rc, 0)
                self.assertIn(expected, out)

    def test_errors(self):
        rc, out = self.run_cli("--analyze", str(ROOT / "nao_existe.sdvm"))
        self.assertEqual((rc, "o ficheiro não existe" in out), (1, True))
        bad = Path(__file__).resolve().parent / "_sintaxe_errada.sdvm"
        bad.write_text("int main( { return 0; }", encoding="utf-8")
        try:
            rc, out = self.run_cli("--analyze", str(bad))
            self.assertEqual((rc, "erro de sintaxe" in out), (1, True))
        finally:
            bad.unlink()
        rc, out = self.run_cli("--run", str(ROOT / "spec/examples/factorial"))     # falta o input
        self.assertEqual((rc, "erro de execução" in out), (1, True))
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(cli_main([]), 2)                                       # sem ficheiros
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            cli_main(["--analyze", "--salary", "0", str(EXAMPLES[0])])               # salário inválido


if __name__ == "__main__":
    unittest.main()