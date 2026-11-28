"""Pretty-printer: AST (ast_sdvm) -> código SDVM.

Serve para três coisas:
  1. ver o código depois de um refactoring ou de uma injeção de smells;
  2. voltar a fazer parsing do resultado (propriedade testada: parse(pretty(p)) == p);
  3. medir LOC sobre um layout comum (slides de Software Metrics: "before counting
     we consider a common layout"), para que antes/depois sejam comparáveis.

Os parênteses são só os necessários, segundo a tabela de precedências da spec.
"""

from ast_sdvm import *

INDENT = "    "

# Precedência de cada nó (maior = liga mais forte). Tabela da secção
# "Expressions and precedence" da spec, mais um nível para os primários.
BINARY = {
    Or: (1, "||"), And: (2, "&&"),
    Eq: (3, "=="), Neq: (3, "!="),
    Lt: (4, "<"), Le: (4, "<="), Gt: (4, ">"), Ge: (4, ">="),
    Add: (5, "+"), Sub: (5, "-"),
    Mul: (6, "*"), Div: (6, "/"), Mod: (6, "%"),
}
UNARY = {Pos: "+", Neg: "-", Not: "!"}
PREC_UNARY = 7
PREC_POSTFIX = 8
PREC_PRIMARY = 9

ESCAPES = {"\n": "\\n", "\t": "\\t", "\r": "\\r", "\0": "\\0", "\\": "\\\\"}


def _escape(s, quote):
    return "".join(ESCAPES.get(c, "\\" + c if c == quote else c) for c in s)


def _float(value):
    # A gramática exige `[0-9]+\.[0-9]+([eE][+-]?[0-9]+)?`: `1e+20` não é válido.
    s = repr(abs(value))
    mantissa, _, exponent = s.partition("e")
    if "." not in mantissa:
        mantissa += ".0"
    return mantissa + ("e" + exponent if exponent else "")


def precedence(e):
    if type(e) in BINARY:
        return BINARY[type(e)][0]
    if isinstance(e, (Pos, Neg, Not, Cast)):
        return PREC_UNARY
    if isinstance(e, (Index, Call)):
        return PREC_POSTFIX
    # Literais negativos (p.ex. gerados por constant folding) imprimem-se como `-n`.
    if isinstance(e, (IntLit, FloatLit)) and e.value < 0:
        return PREC_UNARY
    return PREC_PRIMARY


def exp(e, min_prec=0):
    """Imprime `e`, pondo parênteses se a sua precedência for menor que `min_prec`."""
    s = _exp(e)
    return f"({s})" if precedence(e) < min_prec else s


def _exp(e):
    match e:
        case IntLit(v):
            return str(v) if v >= 0 else f"-{-v}"
        case FloatLit(v):
            return _float(v) if v >= 0 else "-" + _float(v)
        case CharLit(v):
            return "'" + _escape(v, "'") + "'"
        case StringLit(v):
            return '"' + _escape(v, '"') + '"'
        case BoolLit(v):
            return "true" if v else "false"
        case Var(name):
            return name
        case Index(array, index):
            return f"{exp(array, PREC_PRIMARY)}[{exp(index)}]"
        case Call(function, args):
            return f"{exp(function, PREC_PRIMARY)}({', '.join(exp(a) for a in args)})"
        case Cast(target, operand):
            return f"({target}) {exp(operand, PREC_UNARY)}"
        case Pos(o) | Neg(o) | Not(o):
            inner = exp(o, PREC_UNARY)
            # `- -x` e não `--x`: não há `--` na linguagem, mas fica mais legível
            sep = " " if inner[:1] in "+-" else ""
            return UNARY[type(e)] + sep + inner
        case _ if type(e) in BINARY:
            prec, op = BINARY[type(e)]
            # Associatividade à esquerda: o filho direito com a mesma precedência
            # precisa de parênteses (`a - (b - c)`), o esquerdo não.
            return f"{exp(e.left, prec)} {op} {exp(e.right, prec + 1)}"
    raise TypeError(f"não é uma expressão: {e!r}")


# --------------------------------------------------------------------- Instruções

def decl_core(d):
    """`variable_declaration_core`, sem o `;` (também usado no `for`)."""
    match d:
        case VarDecl(t, name, None):
            return f"{t} {name}"
        case VarDecl(t, name, init):
            return f"{t} {name} = {exp(init)}"
        case ArrayDecl(t, name, size, None):
            return f"{t} {name}[{size}]"
        case ArrayDecl(t, name, size, init):
            return f"{t} {name}[{size}] = {{{', '.join(exp(x) for x in init)}}}"
    raise TypeError(d)


def assign_core(a):
    match a:
        case Assign(name, value):
            return f"{name} = {exp(value)}"
        case IndexAssign(name, index, value):
            return f"{name}[{exp(index)}] = {exp(value)}"
    raise TypeError(a)


def dangles(s):
    """True se `s` acaba num `if` sem `else`: imprimir `if (c) s else ...` faria o
    `else` colar-se a esse `if` interior (dangling else). Nesse caso põe-se `{ }`."""
    match s:
        case If(_, _, None):
            return True
        case If(_, _, orelse):
            return dangles(orelse)
        case While(_, body) | For(_, _, _, body):
            return dangles(body)
    return False


def _body(s, level):
    """Corpo de if/while/for: na mesma linha se for bloco, senão na linha seguinte."""
    if isinstance(s, Block):
        return " " + block(s, level)
    return "\n" + stmt(s, level + 1)


def block(b, level):
    if not b.stmts:
        return "{ }"
    inner = "\n".join(stmt(s, level + 1) for s in b.stmts)
    return "{\n" + inner + "\n" + INDENT * level + "}"


def stmt(s, level=0):
    pad = INDENT * level
    match s:
        case Block():
            return pad + block(s, level)
        case VarDecl() | ArrayDecl():
            return pad + decl_core(s) + ";"
        case Assign() | IndexAssign():
            return pad + assign_core(s) + ";"
        case If(cond, then, orelse):
            if orelse is not None and dangles(then):
                then = Block([then])
            out = f"{pad}if ({exp(cond)})" + _body(then, level)
            if orelse is None:
                return out
            out += ("\n" + pad if not isinstance(then, Block) else " ") + "else"
            if isinstance(orelse, If):
                return out + " " + stmt(orelse, level).lstrip()
            return out + _body(orelse, level)
        case While(cond, body):
            return f"{pad}while ({exp(cond)})" + _body(body, level)
        case For(init, cond, update, body):
            i = "" if init is None else (decl_core(init) if isinstance(init, (VarDecl, ArrayDecl)) else assign_core(init))
            c = "" if cond is None else exp(cond)
            u = "" if update is None else (assign_core(update) if isinstance(update, (Assign, IndexAssign)) else exp(update))
            header = i + ";" + (" " + c if c else "") + ";" + (" " + u if u else "")
            return f"{pad}for ({header})" + _body(body, level)
        case Return(value):
            return f"{pad}return {exp(value)};"
        case Print(value):
            return f"{pad}print({exp(value)});"
        case Read(name):
            return f"{pad}read({name});"
        case Break():
            return pad + "break;"
        case Continue():
            return pad + "continue;"
        case CallStmt(call):
            return pad + exp(call) + ";"
    raise TypeError(f"não é uma instrução: {s!r}")


# --------------------------------------------------------------------- Programa

def decl(d):
    match d:
        case FuncDef(ret, name, params, body):
            ps = ", ".join(f"{p.param_type} {p.name}" for p in params)
            return f"{ret} {name}({ps}) " + block(body, 0)
        case _:
            return stmt(d, 0)


def pretty(node):
    """Imprime um `Program`, uma declaração, uma instrução ou uma expressão."""
    match node:
        case Program(decls):
            parts, prev = [], None
            for d in decls:
                # linha em branco à volta das funções; variáveis globais seguidas ficam juntas
                if prev is not None and (isinstance(d, FuncDef) or isinstance(prev, FuncDef)):
                    parts.append("")
                parts.append(decl(d))
                prev = d
            return "\n".join(parts) + "\n"
        case FuncDef():
            return decl(node)
        case Param(t, name):
            return f"{t} {name}"
        case _ if type(node) in BINARY or isinstance(node, (
                IntLit, FloatLit, CharLit, StringLit, BoolLit, Var, Index, Call, Cast, Pos, Neg, Not)):
            return exp(node)
        case _:
            return stmt(node, 0)
