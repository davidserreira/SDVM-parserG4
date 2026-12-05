"""Mini-interpretador SDVM (percorre a AST e executa o programa).

Para que serve: validar os refactorings. Um refactoring não pode mudar o comportamento
(ProgramRefactoring, slide 5), e a forma mais forte de o verificar é executar o programa
original, o injetado e o refatorado e comparar o que cada um imprime (`same_behaviour`).

Semântica (a spec manda seguir a de C; as escolhas onde a spec não diz nada estão marcadas
com [escolha] e documentadas no relatório, §7.2):
  * `int` tem 32 bits com sinal e dá a volta no overflow [escolha: em C é indefinido];
  * `/` entre inteiros trunca para zero (`-7 / 2 == -3`) e `%` tem o sinal do dividendo
    (`-7 % 2 == -1`); dividir por zero é um erro de execução;
  * `char` e `bool` passam a `int` nas contas (promoção de C); `char` tem 8 bits;
  * `&&` e `||` são curto-circuito e dão `bool`;
  * variáveis sem valor inicial começam a 0 [escolha: em C seria lixo];
  * `print(x)` escreve uma linha: inteiros em decimal, `double` como o `repr` do Python
    (`2.5`, `10.0`), `char` como o carácter, `bool` como `true`/`false`, texto tal como está;
  * `read(x)` lê o próximo "token" (palavra separada por espaços) do input e converte-o
    para o tipo de `x`; sem input suficiente é um erro de execução;
  * há um limite de passos, para um programa que não acaba não bloquear os testes.

ALTERADO (05/12/2026): antes de executar, `run` verifica os tipos e as regras semânticas da
spec (`typecheck.check`). Um programa mal tipado já não corre: dá `SDVMTypeError`, com a
lista dos erros e as linhas, mesmo que o erro esteja num sítio que nunca seria executado.
"""

import math
import sys
from dataclasses import dataclass, field

from ast_sdvm import *
from typecheck import check

INT_MIN, INT_MAX = -(2 ** 31), 2 ** 31 - 1


class SDVMRuntimeError(Exception):
    """Erro de execução do programa SDVM (divisão por zero, índice fora do array, ...)."""


class SDVMTypeError(SDVMRuntimeError):
    """O programa não passa na verificação de tipos (não chega a ser executado)."""


class StepLimitExceeded(SDVMRuntimeError):
    """O programa excedeu o limite de passos (provavelmente não termina)."""


class Char(int):
    """Um `char`: é um inteiro (o código), mas imprime-se como carácter."""
    __slots__ = ()


# Sinais internos de controlo de fluxo (não são erros).
class _Break(Exception):
    pass


class _Continue(Exception):
    pass


class _Return(Exception):
    def __init__(self, value):
        self.value = value


@dataclass
class Result:
    output: list[str] = field(default_factory=list)    # uma entrada por `print`
    exit_code: int = 0                                  # o que `main` devolveu

    @property
    def text(self):
        return "".join(line + "\n" for line in self.output)


# --------------------------------------------------------------------- valores

def wrap_int(n):
    """Overflow de 32 bits com sinal (complemento para dois)."""
    return (n + 2 ** 31) % 2 ** 32 - 2 ** 31


def coerce(value, t):
    """Conversão implícita/explícita de `value` para o tipo `t` ("int", "double", ...)."""
    if isinstance(value, (str, list)):
        raise SDVMRuntimeError(f"não se pode converter {value!r} para {t}")
    if isinstance(value, float) and t in ("int", "char") and not math.isfinite(value):
        # em C, converter inf/nan para inteiro é comportamento indefinido
        raise SDVMRuntimeError(f"não se pode converter {value!r} para {t}")
    match t:
        case "int":
            return wrap_int(int(value))                 # double -> int trunca para zero
        case "double":
            return float(value)
        case "char":
            return Char(int(value) % 256)
        case "bool":
            return bool(value)
    raise SDVMRuntimeError(f"tipo desconhecido: {t}")


def zero(t):
    return coerce(0, t)


def promote(v):
    """Promoção aritmética: bool/char -> int."""
    if isinstance(v, (str, list)):
        raise SDVMRuntimeError(f"operação aritmética sobre {v!r}")
    return float(v) if isinstance(v, float) else int(v)


def show(v):
    """Texto de um valor, como o `print` o escreve."""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, Char):
        return chr(v)
    if isinstance(v, list):
        raise SDVMRuntimeError("não se pode imprimir um array inteiro")
    return str(v) if isinstance(v, (int, str)) else repr(v)


def c_div(a, b):
    if isinstance(a, float) or isinstance(b, float):
        if b == 0:
            raise SDVMRuntimeError("divisão por zero")
        return a / b
    if b == 0:
        raise SDVMRuntimeError("divisão por zero")
    q = abs(a) // abs(b)
    return wrap_int(q if (a >= 0) == (b >= 0) else -q)


def c_mod(a, b):
    if isinstance(a, float) or isinstance(b, float):
        raise SDVMRuntimeError("`%` só aceita inteiros")
    if b == 0:
        raise SDVMRuntimeError("divisão por zero")
    r = abs(a) % abs(b)
    return wrap_int(-r if a < 0 else r)                  # o resto tem o sinal de `a`


# --------------------------------------------------------------------- interpretador

class Interpreter:
    def __init__(self, prog, stdin="", max_steps=1_000_000):
        self.functions = {d.name: d for d in prog.decls if isinstance(d, FuncDef)}
        self.prog = prog
        self.tokens = stdin.split()
        self.max_steps = max_steps
        self.steps = 0
        self.out = []
        # `var_types` guarda o tipo declarado de cada variável (para as conversões)
        self.globals = {}
        self.global_types = {}
        self.scopes = [self.globals]            # pilha de âmbitos; o último é o mais interno
        self.var_types = [self.global_types]    # tipos declarados, em paralelo com `scopes`

    # ---- infraestrutura

    def tick(self):
        self.steps += 1
        if self.steps > self.max_steps:
            raise StepLimitExceeded(f"mais de {self.max_steps} passos")

    def lookup(self, name):
        for env, types in zip(reversed(self.scopes), reversed(self.var_types)):
            if name in env:
                return env, types
        raise SDVMRuntimeError(f"variável não declarada: {name}")

    def declare(self, name, t, value):
        self.scopes[-1][name] = value
        self.var_types[-1][name] = t

    # ---- execução

    def run(self):
        for d in self.prog.decls:
            if isinstance(d, (VarDecl, ArrayDecl)):
                self.exec_decl(d)
        if "main" not in self.functions:
            raise SDVMRuntimeError("o programa não tem `main`")
        code = self.call("main", [])
        return Result(self.out, int(code) if code is not None else 0)

    def call(self, name, args):
        f = self.functions.get(name)
        if f is None:
            raise SDVMRuntimeError(f"função não declarada: {name}")
        if len(args) != len(f.params):
            raise SDVMRuntimeError(f"{name} espera {len(f.params)} argumentos, recebeu {len(args)}")
        # a função só vê as globais e os seus parâmetros (não o âmbito de quem chama)
        saved = self.scopes, self.var_types
        frame = {p.name: coerce(a, p.param_type) for p, a in zip(f.params, args)}
        self.scopes = [self.globals, frame]
        self.var_types = [self.global_types, {p.name: p.param_type for p in f.params}]
        try:
            self.exec_block(f.body, new_scope=False)
        except _Return as r:
            result = r.value
        except (_Break, _Continue) as e:
            # um break/continue não pode atravessar a chamada e sair num ciclo de quem chamou
            # (em C nem compila); sem isto, a exceção interna escapava do interpretador
            kind = "break" if isinstance(e, _Break) else "continue"
            raise SDVMRuntimeError(f"`{kind}` fora de um ciclo (em {name})") from None
        else:
            result = None
        finally:
            self.scopes, self.var_types = saved
        if f.return_type == "void":
            return None
        return coerce(result if result is not None else 0, f.return_type)

    def exec_block(self, b, new_scope=True):
        if new_scope:
            self.scopes.append({})
            self.var_types.append({})
        try:
            for s in b.stmts:
                self.exec(s)
        finally:
            if new_scope:
                self.scopes.pop()
                self.var_types.pop()

    def exec_decl(self, d):
        match d:
            case VarDecl(t, name, init):
                self.declare(name, t, zero(t) if init is None else coerce(self.eval(init), t))
            case ArrayDecl(t, name, size, init):
                items = [self.eval(e) for e in (init or [])]
                if len(items) > size:
                    raise SDVMRuntimeError(f"inicializador de {name} tem mais de {size} elementos")
                arr = [coerce(v, t) for v in items] + [zero(t)] * (size - len(items))
                self.declare(name, f"{t}[]", arr)

    def exec(self, s):
        self.tick()
        match s:
            case Block():
                self.exec_block(s)
            case VarDecl() | ArrayDecl():
                self.exec_decl(s)
            case Assign(name, value):
                self.assign(name, self.eval(value))
            case IndexAssign(name, index, value):
                env, types = self.lookup(name)
                arr, i = env[name], self.index(env[name], self.eval(index))
                arr[i] = coerce(self.eval(value), types[name][:-2])
            case If(cond, then, orelse):
                if self.eval(cond):
                    self.exec_scoped(then)
                elif orelse is not None:
                    self.exec_scoped(orelse)
            case While(cond, body):
                while self.eval(cond):
                    self.tick()
                    try:
                        self.exec_scoped(body)
                    except _Break:
                        break
                    except _Continue:
                        continue
            case For(init, cond, update, body):
                self.scopes.append({})
                self.var_types.append({})
                try:
                    if init is not None:
                        self.exec(init)
                    while cond is None or self.eval(cond):
                        self.tick()
                        try:
                            self.exec_scoped(body)
                        except _Break:
                            break
                        except _Continue:
                            pass
                        if update is not None:
                            self.exec_update(update)
                finally:
                    self.scopes.pop()
                    self.var_types.pop()
            case Return(value):
                raise _Return(self.eval(value))
            case Print(value):
                self.out.append(show(self.eval(value)))
            case Read(name):
                self.read(name)
            case Break():
                raise _Break
            case Continue():
                raise _Continue
            case CallStmt(call):
                self.eval(call)
            case _:
                raise SDVMRuntimeError(f"instrução desconhecida: {s!r}")

    def exec_scoped(self, s):
        """Corpo de if/while/for: uma instrução simples também tem âmbito próprio."""
        if isinstance(s, Block):
            self.exec_block(s)
        else:
            self.scopes.append({})
            self.var_types.append({})
            try:
                self.exec(s)
            finally:
                self.scopes.pop()
                self.var_types.pop()

    def exec_update(self, u):
        if isinstance(u, (Assign, IndexAssign)):
            self.exec(u)
        else:
            self.eval(u)

    def assign(self, name, value):
        env, types = self.lookup(name)
        t = types[name]
        if t.endswith("[]"):
            raise SDVMRuntimeError(f"não se pode atribuir a um array inteiro ({name})")
        env[name] = coerce(value, t)

    def read(self, name):
        env, types = self.lookup(name)
        if not self.tokens:
            raise SDVMRuntimeError("read: não há mais input")
        tok = self.tokens.pop(0)
        t = types[name]
        try:
            match t:
                case "int":
                    v = int(tok)
                case "double":
                    v = float(tok)
                case "char":
                    v = ord(tok[0])
                case "bool":
                    v = tok.lower() in ("true", "1")
                case _:
                    raise SDVMRuntimeError(f"read: tipo não suportado ({t})")
        except ValueError:
            raise SDVMRuntimeError(f"read: {tok!r} não é um {t}") from None
        env[name] = coerce(v, t)

    def index(self, arr, i):
        if not isinstance(arr, list):
            raise SDVMRuntimeError("indexação de algo que não é um array")
        i = promote(i)
        if isinstance(i, float) or not 0 <= i < len(arr):
            raise SDVMRuntimeError(f"índice {i} fora do array (tamanho {len(arr)})")
        return i

    # ---- expressões

    def eval(self, e):
        self.tick()
        match e:
            case IntLit(v):
                return wrap_int(v)
            case FloatLit(v):
                return float(v)
            case CharLit(v):
                return Char(ord(v))
            case StringLit(v):
                return v
            case BoolLit(v):
                return v
            case Var(name):
                env, _ = self.lookup(name)
                return env[name]
            case Index(array, index):
                arr = self.eval(array)
                return arr[self.index(arr, self.eval(index))]
            case Call(Var(name), args):
                return self.call(name, [self.eval(a) for a in args])
            case Call():
                raise SDVMRuntimeError("só se podem chamar funções pelo nome")
            case Cast(t, operand):
                return coerce(self.eval(operand), t)
            case Pos(o):
                return promote(self.eval(o))
            case Neg(o):
                v = promote(self.eval(o))
                return wrap_int(-v) if isinstance(v, int) else -v
            case Not(o):
                return not self.eval(o)
            case And(l, r):
                return bool(self.eval(l)) and bool(self.eval(r))
            case Or(l, r):
                return bool(self.eval(l)) or bool(self.eval(r))
            case Eq(l, r) | Neq(l, r) | Lt(l, r) | Le(l, r) | Gt(l, r) | Ge(l, r):
                a, b = self.eval(l), self.eval(r)
                if not (isinstance(a, str) and isinstance(b, str)):
                    a, b = promote(a), promote(b)
                return {Eq: a == b, Neq: a != b, Lt: a < b, Le: a <= b,
                        Gt: a > b, Ge: a >= b}[type(e)]
            case Add(l, r) | Sub(l, r) | Mul(l, r) | Div(l, r) | Mod(l, r):
                a, b = promote(self.eval(l)), promote(self.eval(r))
                match e:
                    case Add():
                        v = a + b
                    case Sub():
                        v = a - b
                    case Mul():
                        v = a * b
                    case Div():
                        return c_div(a, b)
                    case Mod():
                        return c_mod(a, b)
                return wrap_int(v) if isinstance(v, int) else v
        raise SDVMRuntimeError(f"expressão desconhecida: {e!r}")


def run(prog, stdin="", max_steps=1_000_000):
    """Verifica os tipos, executa o programa e devolve um `Result` (output, exit_code).
    Lança `SDVMTypeError` se o programa estiver mal tipado e `SDVMRuntimeError` se
    falhar a meio."""
    errors = check(prog)
    if errors:
        raise SDVMTypeError("\n".join(errors))
    sys.setrecursionlimit(max(sys.getrecursionlimit(), 20_000))
    return Interpreter(prog, stdin, max_steps).run()


def outcome(prog, stdin="", max_steps=1_000_000):
    """Como `run`, mas um erro de execução também conta como resultado: devolve
    ("ok", output, exit_code) ou ("erro", tipo do erro, None) — sempre 3 elementos.
    Serve para comparar programas."""
    try:
        r = run(prog, stdin, max_steps)
    except SDVMRuntimeError as e:
        return ("erro", type(e).__name__, None)
    except RecursionError:
        return ("erro", "RecursionError", None)
    return ("ok", tuple(r.output), r.exit_code)


def same_behaviour(p1, p2, stdin="", max_steps=1_000_000):
    """True se os dois programas, com o mesmo input, imprimem o mesmo e terminam da
    mesma forma (incluindo falharem do mesmo modo)."""
    return outcome(p1, stdin, max_steps) == outcome(p2, stdin, max_steps)