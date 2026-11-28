"""Análise semântica leve: tipos das expressões e pureza.

Um refactoring não pode alterar o comportamento (ProgramRefactoring, slide 5) e a spec
manda seguir a semântica de C. Por isso várias regras só são seguras com informação extra:
  * `x == true -> x` só se `x` for bool (em C, `2 == true` é falso mas `2` é verdadeiro);
  * `e + 0 -> e` não se `e` for char (`print(c + 0)` imprime 97, `print(c)` imprime 'a');
  * `e * 0 -> 0` e `if (c) A else A -> A` só se a expressão não tiver chamadas (efeitos).

Simplificação assumida: o ambiente de uma função junta globais, parâmetros e todas as
variáveis locais da função (ignora o âmbito por bloco). Um nome declarado com tipos
diferentes na mesma função fica com tipo desconhecido (None), e as regras que precisam
do tipo não se aplicam: em caso de dúvida, não se transforma.
"""

from ast_sdvm import *
from strategies_ext import collect, fail, tu

COMPARISONS = (Eq, Neq, Lt, Le, Gt, Ge)
LOGICAL = (And, Or)
ARITH = (Add, Sub, Mul, Div)


def _decl_type(d):
    return f"{d.elem_type}[]" if isinstance(d, ArrayDecl) else d.var_type


def _merge(env, name, t):
    env[name] = t if env.get(name, t) == t else None


class Context:
    """Informação global do programa: globais, assinaturas e ambiente de cada função."""

    def __init__(self, prog):
        self.program = prog
        self.functions = {d.name: d for d in prog.decls if isinstance(d, FuncDef)}
        self.globals = {}
        for d in prog.decls:
            if isinstance(d, (VarDecl, ArrayDecl)):
                _merge(self.globals, d.name, _decl_type(d))
        self.envs = {name: self._env(f) for name, f in self.functions.items()}
        self.names = set(self.globals) | set(self.functions) | {
            n for env in self.envs.values() for n in env}

    def _env(self, f):
        env = dict(self.globals)
        local = {}
        for p in f.params:
            _merge(local, p.name, p.param_type)
        for d in collect(tu(lambda n: [n] if isinstance(n, (VarDecl, ArrayDecl)) else fail()), f.body):
            _merge(local, d.name, _decl_type(d))
        env.update(local)
        return env

    # ----------------------------------------------------------------- contexto de um nó

    def function_at(self, z):
        """Nome da função que contém a posição `z` (None fora de funções)."""
        u = z
        while u is not None:
            if isinstance(u.node(), FuncDef):
                return u.node().name
            u = u.up()
        return None

    def env_at(self, z):
        return self.envs.get(self.function_at(z), self.globals)

    def fresh(self, base):
        """Nome que não existe no programa (identificadores não podem começar por `_`)."""
        i = 1
        while f"{base}{i}" in self.names:
            i += 1
        self.names.add(f"{base}{i}")
        return f"{base}{i}"

    # ----------------------------------------------------------------- tipos

    def type_of(self, e, env):
        """"int", "double", "char", "bool", "string", "int[]", ... ou None (desconhecido)."""
        match e:
            case IntLit():
                return "int"
            case FloatLit():
                return "double"
            case CharLit():
                return "char"
            case StringLit():
                return "string"
            case BoolLit():
                return "bool"
            case Var(name):
                return env.get(name)
            case Index(array, _):
                t = self.type_of(array, env)
                return t[:-2] if t and t.endswith("[]") else None
            case Call(Var(name), _) if name in self.functions:
                return self.functions[name].return_type
            case Cast(target, _):
                return target
            case Not() | And() | Or() | Eq() | Neq() | Lt() | Le() | Gt() | Ge():
                return "bool"
            case Pos(o) | Neg(o):
                return _promote(self.type_of(o, env))
            case Mod():
                return "int"
            case Add(l, r) | Sub(l, r) | Mul(l, r) | Div(l, r):
                tl, tr = _promote(self.type_of(l, env)), _promote(self.type_of(r, env))
                if tl is None or tr is None:
                    return None
                return "double" if "double" in (tl, tr) else "int"
        return None


def _promote(t):
    """Promoção aritmética de C: char e bool passam a int."""
    if t in ("int", "char", "bool"):
        return "int"
    return t if t == "double" else None


def calls(e):
    return collect(tu(lambda n: [n] if isinstance(n, Call) else fail()), e)


def is_pure(e):
    """Sem chamadas de função: avaliar `e` não tem efeitos (print/read dentro de funções)."""
    return not calls(e)
