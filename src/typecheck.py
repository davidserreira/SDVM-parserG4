"""Verificação de tipos e das regras semânticas da spec (NOVO, 05/12/2026).

A gramática aceita programas que um compilador de C rejeitaria, e a spec (secção 3, "Semantic
rules") manda seguir as regras de C. Antes, o interpretador só dava erro quando chegava a uma
instrução mal tipada (se ela nunca corresse, o programa passava). Agora `check` percorre o
programa todo antes de o executar e devolve a lista de erros, com a linha.

O que se verifica:
  * nomes: variáveis e funções declaradas antes de serem usadas (como em C, que não tem
    protótipos nesta linguagem), sem declarar duas vezes o mesmo nome no mesmo âmbito;
  * tipos: as contas, comparações, condições e atribuições só aceitam valores escalares
    (`int`, `double`, `char`, `bool`, que se convertem entre si como em C); um texto só pode
    ir para o `print`; um array só se indexa (não se atribui nem se imprime inteiro); o
    índice e o `%` só aceitam inteiros; não se usa o valor de uma função `void`;
  * chamadas: a função existe e recebe o número certo de argumentos;
  * as regras da spec: arrays de tamanho 0 ou com inicializador maior que o tamanho,
    `break`/`continue` fora de um ciclo e `return` com valor numa função `void`.

Não se verifica (em C também não é erro de compilação): chegar ao fim de uma função não
`void` sem `return`, ler uma variável sem valor e índices fora do array (estes dois são
erros de execução do interpretador).
"""

from ast_sdvm import *

SCALARS = ("int", "double", "char", "bool")
INTEGRAL = ("int", "char", "bool")


def describe(t):
    if t == "string":
        return "um texto"
    if t == "void":
        return "o resultado de uma função void"
    if t.endswith("[]"):
        return f"um array de {t[:-2]}"
    return t


class Checker:
    def __init__(self):
        self.errors = []
        self.functions = {}                     # só as que já foram definidas (ordem do texto)
        self.line = None                        # linha da instrução atual (as expressões não têm)

    def error(self, msg):
        self.errors.append(f"linha {self.line}: {msg}" if self.line is not None else msg)

    # ---------------------------------------------------------------- âmbitos

    def lookup(self, name, scopes):
        for scope in reversed(scopes):
            if name in scope:
                return scope[name]
        if name in self.functions:
            self.error(f"'{name}' é uma função e está a ser usada como variável")
        else:
            self.error(f"variável não declarada: '{name}'")
        return None

    def declare(self, name, t, scopes, globals_=False):
        if name in scopes[-1]:
            self.error(f"'{name}' já foi declarada neste âmbito")
        if globals_ and name in self.functions:
            self.error(f"'{name}' já é o nome de uma função")
        scopes[-1][name] = t

    # ---------------------------------------------------------------- programa

    def program(self, prog):
        globals_ = {}
        for d in prog.decls:
            self.line = d.line
            if isinstance(d, FuncDef):
                if d.name in self.functions or d.name in globals_:
                    self.error(f"'{d.name}' já foi declarado")
                self.functions[d.name] = d      # antes do corpo: pode ser recursiva
                self.function(d, globals_)
            else:
                self.decl(d, [globals_], globals_=True)
        return self.errors

    def function(self, f, globals_):
        # os parâmetros e o bloco do corpo são o mesmo âmbito (como em C)
        scopes = [dict(globals_), {}]           # cópia: só vê as globais declaradas antes
        for p in f.params:
            self.declare(p.name, p.param_type, scopes)
        for s in f.body.stmts:
            self.stmt(s, scopes, f, in_loop=False)

    # ---------------------------------------------------------------- instruções

    def decl(self, d, scopes, globals_=False):
        match d:
            case VarDecl(t, name, init):
                if init is not None:
                    self.scalar(init, scopes, f"o valor inicial de '{name}'")
                self.declare(name, t, scopes, globals_)
            case ArrayDecl(t, name, size, init):
                if size == 0:
                    self.error(f"o array '{name}' tem tamanho 0")
                if init is not None:
                    if len(init) > size:
                        self.error(f"o inicializador de '{name}' tem {len(init)} elementos para tamanho {size}")
                    for e in init:
                        self.scalar(e, scopes, f"um elemento de '{name}'")
                self.declare(name, f"{t}[]", scopes, globals_)

    def scoped(self, s, scopes, f, in_loop):
        """Corpo de if/while/for: tem âmbito próprio, mesmo sem chavetas."""
        self.stmt(s, scopes + [{}], f, in_loop)

    def stmt(self, s, scopes, f, in_loop):
        if s.line is not None:
            self.line = s.line
        match s:
            case Block(stmts):
                inner = scopes + [{}]
                for x in stmts:
                    self.stmt(x, inner, f, in_loop)
            case VarDecl() | ArrayDecl():
                self.decl(s, scopes)
            case Assign(name, value):
                t = self.lookup(name, scopes)
                if t is not None and t not in SCALARS:
                    self.error(f"não se pode atribuir a {describe(t)} ('{name}')")
                self.scalar(value, scopes, f"o valor atribuído a '{name}'")
            case IndexAssign(name, index, value):
                t = self.lookup(name, scopes)
                if t is not None and not t.endswith("[]"):
                    self.error(f"'{name}' não é um array")
                self.integral(index, scopes, f"o índice de '{name}'")
                self.scalar(value, scopes, f"o valor atribuído a '{name}[...]'")
            case If(cond, then, orelse):
                self.scalar(cond, scopes, "a condição do if")
                self.scoped(then, scopes, f, in_loop)
                if orelse is not None:
                    self.scoped(orelse, scopes, f, in_loop)
            case While(cond, body):
                self.scalar(cond, scopes, "a condição do while")
                self.scoped(body, scopes, f, in_loop=True)
            case For(init, cond, update, body):
                inner = scopes + [{}]
                if init is not None:
                    self.stmt(init, inner, f, in_loop)
                if cond is not None:
                    self.scalar(cond, inner, "a condição do for")
                if isinstance(update, (Assign, IndexAssign)):
                    self.stmt(update, inner, f, in_loop)
                elif update is not None:
                    self.exp(update, inner)
                self.scoped(body, inner, f, in_loop=True)
            case Return(value):
                if f.return_type == "void":
                    self.error(f"return com valor na função void '{f.name}'")
                    self.exp(value, scopes)
                else:
                    self.scalar(value, scopes, f"o valor devolvido por '{f.name}'")
            case Print(value):
                t = self.exp(value, scopes)
                if t is not None and t not in SCALARS and t != "string":
                    self.error(f"não se pode imprimir {describe(t)}")
            case Read(name):
                t = self.lookup(name, scopes)
                if t is not None and t not in SCALARS:
                    self.error(f"read só lê variáveis escalares, '{name}' é {describe(t)}")
            case Break() | Continue():
                if not in_loop:
                    self.error(f"{'break' if isinstance(s, Break) else 'continue'} fora de um ciclo")
            case CallStmt(call):
                self.exp(call, scopes)          # aqui o resultado pode ser void

    # ---------------------------------------------------------------- expressões

    def scalar(self, e, scopes, what):
        t = self.exp(e, scopes)
        if t is not None and t not in SCALARS:
            self.error(f"{what} é {describe(t)}, mas tem de ser int, double, char ou bool")
            return None
        return t

    def integral(self, e, scopes, what):
        t = self.scalar(e, scopes, what)
        if t == "double":
            self.error(f"{what} é double, mas tem de ser inteiro")
        return t

    def exp(self, e, scopes):
        """Tipo de `e` ("int", "string", "int[]", "void", ...), ou None se já houve um erro
        (para não repetir o mesmo erro em cascata)."""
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
                return self.lookup(name, scopes)
            case Index(array, index):
                t = self.exp(array, scopes)
                self.integral(index, scopes, "o índice")
                if t is None:
                    return None
                if not t.endswith("[]"):
                    self.error(f"só se indexam arrays, e isto é {describe(t)}")
                    return None
                return t[:-2]
            case Call(Var(name), args):
                f = self.functions.get(name)
                for a in args:
                    self.scalar(a, scopes, f"um argumento de '{name}'")
                if f is None:
                    self.error(f"função não declarada (ou definida mais abaixo): '{name}'")
                    return None
                if len(args) != len(f.params):
                    self.error(f"'{name}' recebe {len(f.params)} argumento(s), não {len(args)}")
                return f.return_type
            case Call():
                self.error("só se podem chamar funções pelo nome")
                return None
            case Cast(target, operand):
                self.scalar(operand, scopes, f"o operando do cast para {target}")
                return target
            case Not(o):
                self.scalar(o, scopes, "o operando de !")
                return "bool"
            case Pos(o) | Neg(o):
                t = self.scalar(o, scopes, "o operando do sinal")
                return None if t is None else ("double" if t == "double" else "int")
            case And(l, r) | Or(l, r) | Eq(l, r) | Neq(l, r) | Lt(l, r) | Le(l, r) | Gt(l, r) | Ge(l, r):
                self.scalar(l, scopes, "um operando")
                self.scalar(r, scopes, "um operando")
                return "bool"
            case Mod(l, r):
                self.integral(l, scopes, "um operando de %")
                self.integral(r, scopes, "um operando de %")
                return "int"
            case Add(l, r) | Sub(l, r) | Mul(l, r) | Div(l, r):
                tl = self.scalar(l, scopes, "um operando")
                tr = self.scalar(r, scopes, "um operando")
                if tl is None or tr is None:
                    return None
                return "double" if "double" in (tl, tr) else "int"
        self.error(f"expressão desconhecida: {e!r}")
        return None


def check(prog):
    """Lista de erros de tipos e semânticos do programa (vazia se estiver bem)."""
    return Checker().program(prog)
