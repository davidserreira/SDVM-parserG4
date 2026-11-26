# Projeto SDVM — Análise Técnica, Arquitetura e Catálogo de Smells

## 1. Análise Técnica do `pyztrategic` face à AST (`ast_sdvm.py`)

A análise aos ficheiros `strategy.py` e `zipper.py` da biblioteca `pyztrategic` revelou quatro detalhes técnicos importantes a ter em conta na integração com a vossa `ast_sdvm.py`:

* **`once_randomTP` não está implementado em `strategy.py`:** O ficheiro inclui `full_tdTP`, `full_buTP`, `once_tdTP`, `once_buTP`, `innermost`, `outermost`, `full_tdTU` e `full_buTU`, mas não inclui `once_randomTP`. Terá de ser implementado num módulo auxiliar, recolhendo as posições válidas com o *zipper* e aplicando a transformação numa posição escolhida uniformemente ao acaso.
* **Tratamento de `None` em `zipper.py`:** A função `noPrimitive` apenas exclui `(int, float, bool, str)`. Como a AST utiliza vários campos opcionais (`orelse: Stmt | None`, `init: Exp | None`, etc.), chamar `tup(None)` lança `AttributeError`. Nas estratégias `allTPdown`/`allTUdown` essa exceção é capturada, mas em métodos como `preorder_iter()` ou navegação direta provoca erro. A solução limpa passa por criar um construtor `to_sdvm_zipper(ast)` que trata `None` como folha, sem precisar de alterar os ficheiros originais da biblioteca.
* **Compatibilidade com a AST:** O `zipper.py` suporta listas (`list[Stmt]`, `list[Decl]`) e reconstrói instâncias de `dataclass` via `type(node)(*children)`, o que encaixa diretamente em todas as classes de `ast_sdvm.py` (incluindo `Break` e `Continue`).
* **Regra para `innermost`:** Quando um *worker* não transforma um nó, tem de lançar `StrategicError` (e ser envolvido com `adhocTP(failTP, worker, z)`), caso contrário `innermost` entra em recursão infinita.

---

## 2. Proposta de Arquitetura (em `src/`)

Para manter o repositório organizado e modular, o trabalho pode ser dividido em 5 módulos novos integrados no `main.py` existente:

1. **`pretty_printer.py`** — Converte qualquer `Program` (AST) de volta para código SDVM válido e indentado, permitindo inspecionar e voltar a fazer *parsing* do código após *refactorings* e injeção de *smells*.
2. **`strategies_ext.py`** — *Wrapper* seguro `to_sdvm_zipper` (à prova de `None`) e implementação de `once_randomTP` (e `n_randomTP` para injetar $k$ *smells* aleatórios).
3. **`smells.py`** — Catálogo de *smells*, deteção com estratégias `TU` (`full_tdTU`), eliminação/*refactoring* com estratégias `TP` (`innermost` / `full_buTP`) e injeção inversa de *smells* com `once_randomTP`.
4. **`metrics.py`** — Cálculo de métricas de código fonte (LOCs, número de funções, `if`s, ciclos, profundidade máxima de aninhamento, complexidade ciclomática de McCabe, contagem de *smells* por tipo) e modelo de cálculo de **Technical Debt (TD)**.
5. **`main.py` (extensão da CLI)** — Novos comandos sobre os exemplos da `spec` ou ficheiros individuais:
   * `--analyze`: analisa o ficheiro e lista *smells*, métricas e TD.
   * `--refactor`: aplica os *refactorings* automáticos e imprime/exporta o código limpo.
   * `--inject N`: injeta $N$ *smells* aleatórios no programa.
   * `--compare`: gera um relatório comparativo (antes vs. depois) evidenciando a redução de *smells* e de *Technical Debt*.

---

## 3. Catálogo de Smells Proposto

Dividir o catálogo em dois grupos garante a cobertura tanto dos *refactorings* automáticos/injetáveis (ao estilo *AutoRefactor* / *hlint* / *Ztrategic*) como dos *smells* estruturais de linguagens procedurais abordados nas aulas:

| Grupo | Smell | Deteção (`TU`) | Refactoring (`TP`) | Injeção (`once_randomTP`) | Custo TD (min) |
| :--- | :--- | :---: | :--- | :--- | :---: |
| **Lógicos / Controlo** | **Redundant Boolean** (`x == true`, `!!e`, `e && true`, `if (c) return true; else return false;`) | Sim | Simplifica para `x`, `e`, `return c;` | `e` $\to$ `e == true` ou `!!e` | 5 |
| **Lógicos / Controlo** | **Collapsible Nested `if`** (`if (a) { if (b) { s } }`) | Sim | Funde para `if (a && b) { s }` | `if (a && b) { s }` $\to$ `if (a) { if (b) { s } }` | 10 |
| **Lógicos / Controlo** | **Dead Code** (instruções após `return`/`break`/`continue`; `if (false)`; `while (false)`) | Sim | Remove código inalcançável / simplifica ramo constante | Insere `if (false) { ... }` ou código após `return` | 10 |
| **Lógicos / Controlo** | **Redundant `if` / Identical Branches** (`if (c) { A } else { A }`) | Sim | Substitui por `A` | `s` $\to$ `if (true) { s } else { s }` | 10 |
| **Expressões** | **Redundant Arithmetic / Constant Folding** (`e + 0`, `e * 1`, `e * 0`, `2 + 3`) | Sim | Simplifica expressão / avalia constantes | `e` $\to$ `e + 0` ou `e * 1` | 5 |
| **Variáveis** | **Self-Assignment** (`x = x;`) | Sim | Remove atribuição redundante | Insere `x = x;` após atribuição a `x` | 5 |
| **Variáveis** | **Unused Variable** (variável local declarada e nunca lida) | Sim | Remove declaração não usada (se inicializador sem efeitos secundários) | Insere `int _unused = 0;` num bloco | 10 |
| **Estruturais (Non-OO)** | **Long Function** (> 30 LOCs / instruções) | Sim | *Reportado no diagnóstico* | — | 30 |
| **Estruturais (Non-OO)** | **Long Parameter List** ($\ge 4$ parâmetros) | Sim | *Reportado no diagnóstico* | — | 20 |
| **Estruturais (Non-OO)** | **Deep Nesting** (aninhamento > 3 níveis) | Sim | *Reportado no diagnóstico* | — | 20 |
| **Estruturais (Non-OO)** | **Global Mutable State** (variável global modificada em funções) | Sim | *Reportado no diagnóstico* | — | 25 |
| **Estruturais (Non-OO)** | **Magic Numbers** (literais numéricos fora de `{0, 1, -1}` em expressões) | Sim | *Reportado no diagnóstico* | — | 5 |
| **Estruturais (Non-OO)** | **Short Identifier Names** (variáveis/funções de 1 carácter fora de contadores de `for`) | Sim | *Reportado no diagnóstico* | — | 5 |
| **Estruturais (Non-OO)** | **Duplicated Code** (blocos/sequências de instruções idênticas repetidas) | Sim | *Reportado no diagnóstico* | — | 25 |

---

## 4. Modelo de Cálculo de Technical Debt (TD)

O *Technical Debt* é calculado ao estilo **SQALE / SonarQube**:

* **Esforço de Remediação (em minutos):** Soma do custo estimado de correção de todos os *smells* detetados no programa, acrescido de uma penalização por complexidade ciclomática acima do limiar definido por função.
* **TD Ratio:** Relação entre o esforço total de remediação e o custo estimado de desenvolvimento do programa com base no seu tamanho em LOCs, permitindo comparar objetivamente a qualidade do código antes e depois da refatoração.