"""Extensões ao pyztrategic para a AST SDVM (sem alterar a biblioteca).

Problemas do pyztrategic com esta AST (verificados com testes, ver relatório §3.2):
  * `noPrimitive(None)` é True, por isso `None` (campos opcionais: `orelse`, `init`,
    `cond`, `update`) é tratado como ramo e `tup(None)` rebenta. -> `to_sdvm_zipper`.
  * `adhocTP`/`adhocTU` apanham `AttributeError`/`ValueError`/`TypeError`: um bug
    dentro de um worker passa por "não se aplica" sem aviso. -> `tp`/`tpz`/`tu`/`tuz`
    convertem esses erros em `WorkerError`, que as travessias não apanham.
  * `once_tdTP`/`once_buTP` falham sempre com esta AST (nas folhas `str`, `down()`
    devolve None e o erro não é apanhado). Não usar.
  * `once_randomTP` não existe (só no Ztrategic em Haskell). -> implementado aqui.

Convenção dos workers (como na teórica): recebem o nó (e, nas versões `z`, o zipper)
e devolvem o nó novo, ou lançam `StrategicError` quando não se aplicam. Um `match`
deve acabar sempre em `case _: fail()`.
"""

import random

from pyztrategic.strategy import StrategicError, full_tdTU
from pyztrategic.zipper import mkNode, noPrimitive, tup, zipper


class WorkerError(Exception):
    """Bug dentro de um worker (não é StrategicError, logo as travessias não o apanham)."""


def fail():
    raise StrategicError


def to_sdvm_zipper(ast):
    """Como `obj(ast)` do pyztrategic, mas `None` é uma folha."""
    return zipper(ast, lambda o: o is not None and noPrimitive(o), tup, mkNode)


# --------------------------------------------------------------------- Workers

def _call(worker, *args):
    try:
        result = worker(*args)
    except StrategicError:
        raise
    except Exception as e:
        raise WorkerError(f"{worker.__name__} rebentou em {type(args[0]).__name__}: {e!r}") from e
    return result


def tp(worker):
    """worker(node) -> node  ==>  transformação TP sobre zippers."""
    def f(z):
        node = z.node()                       # z None (folha) -> AttributeError, tratado pela travessia
        new = _call(worker, node)
        if new is None:
            raise WorkerError(f"{worker.__name__} devolveu None (falta `case _: fail()`?)")
        return z.replace(new)
    return f


def tpz(worker):
    """worker(node, z) -> node: versão com acesso ao contexto (pais, função, ...)."""
    def f(z):
        node = z.node()
        new = _call(worker, node, z)
        if new is None:
            raise WorkerError(f"{worker.__name__} devolveu None (falta `case _: fail()`?)")
        return z.replace(new)
    return f


def tu(worker):
    """worker(node) -> list  ==>  função TU (devolve [] onde não se aplica)."""
    def f(z):
        node = z.node()
        try:
            return _call(worker, node)
        except StrategicError:
            return []
    return f


def tuz(worker):
    """worker(node, z) -> list."""
    def f(z):
        node = z.node()
        try:
            return _call(worker, node, z)
        except StrategicError:
            return []
    return f


def try_tp(f):
    """`tryTP`: onde `f` falha, fica igual. `full_tdTP`/`full_buTP` precisam disto
    (equivale ao `adhocTP(idTP, worker, z)` da teórica); `innermost` e `once_randomTP`
    precisam do `f` original, que falha (equivale ao `adhocTP(failTP, worker, z)`)."""
    def g(z):
        try:
            return f(z)
        except StrategicError:
            return z
    return g


def first_of(*fs):
    """Escolha entre transformações TP: aplica a primeira que tiver sucesso."""
    def f(z):
        for g in fs:
            try:
                return g(z)
            except StrategicError:
                pass
        raise StrategicError
    return f


# --------------------------------------------------------------------- Atalhos sobre ASTs

def apply_tp(strategy, f, ast):
    """Aplica uma estratégia TP (full_tdTP, full_buTP, innermost, ...) e devolve a AST."""
    return strategy(f, to_sdvm_zipper(ast)).root()


def collect(f, ast, strategy=full_tdTU):
    """Aplica uma estratégia TU e devolve a lista recolhida."""
    return strategy(f, to_sdvm_zipper(ast))


def ancestors(z):
    """Zippers dos antepassados de `z`, do pai até à raiz."""
    u = z.up()
    while u is not None:
        yield u
        u = u.up()


def parent(z):
    """Nó pai, saltando as listas (o pai de uma instrução de um bloco é o `Block`)."""
    for u in ancestors(z):
        if not isinstance(u.node(), list):
            return u.node()
    return None


# --------------------------------------------------------------------- once_randomTP

def positions(z, path=()):
    """Todas as posições da árvore (pré-ordem), como tuplos de índices de filho."""
    yield path, z
    child = z.down() if z.branch() else None
    i = 0
    while child is not None:
        yield from positions(child, path + (i,))
        child = child.right()
        i += 1


def goto(z, path):
    for i in path:
        z = z.down()
        for _ in range(i):
            z = z.right()
    return z


def candidates(f, z):
    """Posições onde a transformação `f` tem sucesso."""
    result = []
    for path, zp in positions(z):
        try:
            f(zp)
        except StrategicError:
            continue
        result.append(path)
    return result


def once_randomTP(f, z, rng=random):
    """Aplica `f` numa única posição, escolhida uniformemente entre as posições
    onde `f` tem sucesso (como o `once_randomTP` do Ztrategic, usado em mutation
    testing). Lança `StrategicError` se não houver nenhuma. Devolve o zipper na raiz.
    `rng` deve ser um `random.Random(seed)` para as experiências serem reproduzíveis."""
    cs = candidates(f, z)
    if not cs:
        raise StrategicError
    return f(goto(z, rng.choice(cs))).top()


def n_randomTP(f, z, n, rng=random):
    """Até `n` aplicações aleatórias (os candidatos são recalculados a cada passo)."""
    for _ in range(n):
        try:
            z = once_randomTP(f, z, rng)
        except StrategicError:
            break
    return z
