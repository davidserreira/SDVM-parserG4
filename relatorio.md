# SDVM: smells, refactoring, injeção, métricas e Technical Debt

**Manutenção e Evolução de Software** · Mestrado em Engenharia Informática · Universidade do Minho · 2026/27

**Grupo 4** (`SDVM-parserG4`): David Serreira (pg65403), Francisco Maia (pg65408), Alexandre Correia (pg63919)

Apresentação: [`docs/apresentacao.html`](docs/apresentacao.html)

Entrega: 14/12/2026

---

## Resumo

Desenvolvemos em Python 3.12 uma ferramenta de manutenção para a linguagem SDVM, a linguagem do tipo C definida pela
turma. A ferramenta inclui:

- parser e AST, com a linha de cada instrução;
- um catálogo de **17 smells** com os respetivos refactorings;
- a **eliminação automática** de 8 desses smells, e mais **4 refactorings opcionais** (Rename, Name the Constant,
  Decompose Conditional e Extract Function);
- a **injeção aleatória e reprodutível** de 7, com um `once_randomTP` que implementámos sobre a `pyztrategic`;
- **métricas** de código (LOC, NCLOC, ifs, ciclos, complexidade ciclomática, aninhamento, Halstead, número de smells);
- o cálculo do **Technical Debt** segundo o modelo do SonarQube: o custo de eliminar cada smell é o tempo de
  remediação da regra equivalente do SonarQube, e o TD é dado em minutos e em **euros** (o custo, para a empresa, do
  tempo de um engenheiro de software em Portugal).

Escrevemos também uma **verificação de tipos** com as regras semânticas de C que a spec pede, e um
**mini-interpretador** com a semântica de C, para verificar que os refactorings não mudam o comportamento dos programas.

Nas experiências injetámos smells nos 15 programas de exemplo da turma, com 10 seeds e 6 níveis de injeção (900
casos). O refactoring desfez sempre exatamente a injeção, e as três versões de cada programa (original, injetada e
refatorada) imprimiram sempre o mesmo e passaram sempre na verificação de tipos.

Por fim, analisámos o código do próprio projeto com o SonarQube. O quality gate passou de ERROR para OK: ficaram
0 issues e a cobertura subiu para 96,3%.

## Índice

1. [Introdução](#1-introdução)
2. [A linguagem SDVM: parser e AST](#2-a-linguagem-sdvm-parser-e-ast)
3. [Arquitetura e programação estratégica](#3-arquitetura-e-programação-estratégica)
4. [Catálogo de smells e refactorings](#4-catálogo-de-smells-e-refactorings)
5. [Eliminação e injeção de smells](#5-eliminação-e-injeção-de-smells)
6. [Métricas e Technical Debt](#6-métricas-e-technical-debt)
7. [Validação: testes e mini-interpretador](#7-validação-testes-e-mini-interpretador)
8. [Resultados experimentais](#8-resultados-experimentais)
9. [SonarQube no código fonte do projeto](#9-sonarqube-no-código-fonte-do-projeto)
10. [Limitações e trabalho futuro](#10-limitações-e-trabalho-futuro)
11. [Como reproduzir](#11-como-reproduzir)

---

## 1. Introdução

O enunciado pedia as tarefas da tabela seguinte. As duas últimas linhas são trabalho nosso, que achámos necessário para
validar as outras.

| Tarefa | Secção | Código (`src/`) |
| :--- | :---: | :--- |
| Parser + AST (já apresentado) | §2 | `parser_sdvm.py`, `ast_sdvm.py`, `pretty_printer.py` |
| Deteção de smells: catálogo de maus cheiros e seus refactorings | §4 | `smells.py` (lista `SMELLS`) |
| Refactoring / eliminação de smells | §5.1 | `smells.refactor` |
| Injeção (aleatória) de smells, com o `once_randomTP` do Ztrategic | §3.2, §5.2 | `strategies_ext.once_randomTP`, `smells.inject` |
| Cálculo de Technical Debt (e como o definir) | §6.2 | `metrics.technical_debt` |
| ↳ indicação da aula: quanto tempo leva um engenheiro a eliminar cada smell (ver no SonarQube) | §4.5 | `smells.SMELLS` (campos `cost` e `sonar`) |
| ↳ indicação da aula: quanto ganha um engenheiro de software em Portugal e quanto custa à empresa | §6.3 | `metrics.hourly_cost`, `--salary` |
| Métricas de código fonte (LOCs, ifs, complexidade ciclomática, nº de smells, TD, …) | §6.1 | `metrics.py` |
| Usar o SonarQube no código fonte do projeto | §9 | `sonar-project.properties`, `.coveragerc` |
| *(nosso)* Verificar que o comportamento se mantém | §7 | `interpreter.py`, `typecheck.py`, `tests/test_sdvm.py` |
| *(nosso)* Experiências reprodutíveis | §8 | `experiments.py`, `examples/` |

A base teórica são os slides da UC: CodeSmells, ProgramRefactoring, TechnicalDebt, SoftwareMetrics e
StrategicProgramming. Citamo-los como, por exemplo, "CodeSmells, slide 16".

**Princípio orientador.** Um refactoring não muda o comportamento observável do programa (ProgramRefactoring,
slide 5). A spec manda seguir a semântica de C. Por isso, quando uma regra depende do tipo ou de efeitos laterais e não
temos a certeza de que é segura, **não a aplicamos**. Este princípio está presente em todo o catálogo (§4), é
verificado pelos testes e pelo interpretador (§7) e é medido nas experiências (§8).

## 2. A linguagem SDVM: parser e AST

A spec (gramática BNF e 15 programas de exemplo) é da turma: repositório
[sooraia/SDVM-lang](https://github.com/sooraia/SDVM-lang), incluído como submódulo em `spec/` e nunca editado. Não
precisámos de nenhuma extensão à gramática.

**A linguagem tem:**

- os tipos `int`, `double`, `char` e `bool`, e `void` como tipo de retorno;
- variáveis globais e locais, e arrays de tamanho fixo com inicializador;
- funções com parâmetros;
- `if`/`else`, `while`, `for` (com as três partes opcionais), `break`, `continue` e `return` (sempre com expressão);
- `print`, `read` e casts `(tipo) e`;
- operadores aritméticos, relacionais e lógicos, com a precedência de C.

**A linguagem não tem** tipo `string` (os textos só aparecem como literais em `print`), nem `const`, `switch`,
`struct` ou módulos. Isto explica algumas escolhas do catálogo (§4.4).

| Componente | Descrição |
| :--- | :--- |
| **Parser** (`parser_sdvm.py`) | Combinadores `parsy`: uma definição por produção da BNF, com a precedência em camadas, como na gramática. Reconhece os 15 exemplos da spec. Guarda em cada instrução e em cada função a linha onde começa (`line_info` do `parsy`). |
| **AST** (`ast_sdvm.py`) | 42 `dataclass`es: 5 literais, `Var`, `Index`, `Call`, `Cast`, 3 operadores unários, 13 binários, 14 instruções, `Param`, `FuncDef` e `Program`. Com dataclasses, a igualdade (`==`) é estrutural, e é com ela que se testa `refactor(inject(p)) == p`. A `pyztrategic` também consegue reconstruir os nós de forma genérica, com `type(node)(*children)`. A linha (`line`) é o último campo das instruções e de `FuncDef`: tem valor por omissão (os nós criados pelas transformações não a têm) e não entra na igualdade. Não pode ser só *keyword*, porque o zipper reconstrói os nós com todos os campos por ordem. |
| **Pretty-printer** (`pretty_printer.py`) | Escreve só os parênteses necessários (pela precedência) e acrescenta chavetas para evitar o *dangling else*. Garante `parse(pretty(p)) == p` (testado nos 15 exemplos). Serve também de *common layout* para medir NCLOC (§6.1). |

## 3. Arquitetura e programação estratégica

### 3.1 Módulos

```
               ┌─────────────┐
  ficheiro ──► │ parser_sdvm │ ──► AST ──┬── smells.detect    (full_tdTU)     ──┐
               └─────────────┘           ├── smells.refactor  (innermost)       ├──► metrics: métricas, TD
                                         ├── smells.inject    (once_randomTP) ──┘
                                         ├── pretty_printer ──► código SDVM
                                         └── typecheck ──► interpreter ──► output (para comparar versões)
```

| Módulo | Responsabilidade |
| :--- | :--- |
| `ast_sdvm.py`, `parser_sdvm.py`, `pretty_printer.py` | AST, parser e AST → código |
| `strategies_ext.py` | Extensões e correções à `pyztrategic`: `to_sdvm_zipper`, os *wrappers* de workers `tp`/`tpz`/`tu`/`tuz`, `try_tp`, `first_of`, `once_randomTP`, `n_randomTP` |
| `analysis.py` | `Context`: globais, funções, **tipos das expressões**, `is_pure` (expressão sem chamadas) e geração de nomes novos |
| `smells.py` | O catálogo: cada smell tem `detect` (TU), `refactor` (TP) e, se for injetável, `inject` (TP aleatória) |
| `metrics.py` | Métricas, Halstead, Technical Debt e o relatório em texto |
| `typecheck.py` | Verificação de tipos e das regras semânticas da spec, com a linha de cada erro (§7.3) |
| `interpreter.py` | Mini-interpretador com a semântica de C; só executa programas que passam na verificação de tipos |
| `main.py` | Linha de comandos: `--analyze`, `--refactor [--readability]`, `--inject N --seed S`, `--compare`, `--run`, `--verify`, `--pretty`, `--all` |
| `experiments.py` | As experiências da §8 |

Os workers recebem só o nó (`tp`/`tu`) ou o nó e o zipper (`tpz`/`tuz`). O zipper dá acesso ao contexto: a função que
contém o nó, o pai e os antepassados. É assim que se implementam os smells que dependem do contexto, como Unused
Variable, Global Mutable State, os contadores do `for` e a profundidade de aninhamento.

### 3.2 A `pyztrategic` aplicada à nossa AST

Copiámos a biblioteca **sem alterações** da ficha TP7 para `src/pyztrategic/`. Ao testá-la sobre a nossa AST
encontrámos os problemas da tabela seguinte. Todas as correções ficaram em `strategies_ext.py`.

| Problema encontrado | Solução |
| :--- | :--- |
| Não existe `once_randomTP` (só existe no Ztrategic em Haskell) | Implementado (ver abaixo) |
| Os campos opcionais da AST (`else`, partes do `for`) são `None`, e a navegação do zipper rebenta em `None` | `to_sdvm_zipper` trata `None` como folha |
| `once_tdTP` e `once_buTP` falham sempre com esta AST: nas folhas `str`, `down()` devolve `None` e o erro não é apanhado | Não se usam: usamos `once_randomTP` ou `innermost` |
| `innermost` com um worker que nunca falha não termina (`RecursionError`) | Os workers acabam sempre com `case _: fail()` |
| `adhocTP`/`adhocTU` apanham `AttributeError`, `ValueError` e `TypeError`, e assim um bug no worker parece apenas "não se aplica" | Os *wrappers* `tp`/`tpz`/`tu`/`tuz` convertem esses erros em `WorkerError`, que nenhuma travessia apanha |
| Um worker que devolve `None` (por exemplo, um `match` sem `case _`) apaga o programa inteiro | `tp`/`tpz` lançam `WorkerError` nesse caso |

Seguimos a convenção da teórica:

- `full_tdTP` e `full_buTP` precisam de um worker que **nunca falha**: o `adhocTP(idTP, …)` dos slides, aqui `try_tp(tp(w))`;
- `innermost` e `once_randomTP` precisam de um worker que **falha** onde não se aplica: o `adhocTP(failTP, …)`, aqui `tp(w)`.

**`once_randomTP`.** No Ztrategic, esta estratégia aplica uma transformação numa única posição escolhida ao acaso, e
é usada em *mutation testing* (StrategicProgramming, §4.5). A nossa versão:

1. percorre o programa e recolhe as posições (caminhos no zipper) onde o worker tem sucesso;
2. escolhe uma delas de forma uniforme, com um `random.Random(seed)`;
3. aplica o worker nessa posição e volta à raiz.

Com a mesma seed, a injeção é sempre a mesma, o que torna as experiências reprodutíveis.

```python
def once_randomTP(f, z, rng=random):
    cs = candidates(f, z)              # posições onde f tem sucesso
    if not cs:
        raise StrategicError           # como qualquer estratégia que falha
    return f(goto(z, rng.choice(cs))).top()
```

### 3.3 Que estratégia em cada tarefa

| Tarefa | Estratégia | Porquê |
| :--- | :--- | :--- |
| Deteção de smells e métricas | `full_tdTU` com `tu`/`tuz` | Recolher e contar é uma travessia TU: cada worker devolve uma lista de *findings* |
| Eliminação de smells | **um único `innermost`** com todos os workers (`first_of`), repetido até ao ponto fixo | Os refactorings ativam-se uns aos outros (por exemplo, `(x + 0) + 0`, ou IB → NB). Uma única passagem com `full_tdTP` deixava casos por tratar |
| Sub-transformações locais (por exemplo, remover uma declaração) | `full_tdTP` com `try_tp` | Uma passagem chega |
| Injeção | `once_randomTP` com seed | É *mutation testing*, e com a seed é reprodutível |

## 4. Catálogo de smells e refactorings

O catálogo (`SMELLS` em `smells.py`) tem 17 smells, em três grupos:

- **8 automáticos** (§4.1): a deteção é exatamente o conjunto de posições onde o refactoring se aplica
  (`detect_by_refactor`). Assim, deteção, eliminação e TD ficam coerentes entre si ("TD removal = refactorings",
  TechnicalDebt, slide 19). 7 deles também são injetáveis, e cada injeção é a inversa do refactoring correspondente.
- **9 estruturais** (§4.2): são detetados e entram no diagnóstico e no TD, mas o seu refactoring não é automático.
- **4 refactorings opcionais** (§4.3), sobre quatro dos estruturais: Rename (SI), Name the Constant (MN), Decompose
  Conditional (CX) e Extract Function (DUP). Estão implementados, mas só se aplicam quando são pedidos, porque inventam
  nomes.

Cada finding traz a função e a **linha** onde está. As expressões não guardam linha: ficam com a da instrução que as
contém (`line_at`, que sobe pelo zipper até encontrar um nó com linha).

### 4.1 Smells automáticos: deteção, refactoring e injeção

| Código | Smell (base) | Refactoring e **condição de segurança** | Injeção | TD (min) |
| :--- | :--- | :--- | :--- | :---: |
| RB | Redundant Boolean (hlint; "redundant boolean check") | `e == true`, `e != false`, `!!e`, `e && true`, `e \|\| false` → `e`; `e == false` → `!e`; `if (c) return true; else return false;` → `return c;`. **Só se `e`/`c` for `bool`**: em C, `2 == true` é falso | `e` → `e == true` ou `!!e` | 5 |
| CI | Collapsible Nested If (AutoRefactor) | `if (a) { if (b) s }` → `if (a && b) s`. **Só se nenhum dos dois tiver `else`** | a inversa | 5 |
| DC | Dead Code (ProgramRefactoring, slide 10) | Remove instruções depois de `return`/`break`/`continue`; `if (true) A else B` → `A`; `if (false) A else B` → `B`; remove `while (false) …` | cópia de uma instrução dentro de `if (false)` ou depois do `return` final | 5 |
| IB | Identical Branches (AutoRefactor) | `if (c) A else A` → `A`. **Só se `c` não tiver chamadas**, porque a chamada podia ter efeitos | `s` → `if (v > 0) s else s`, com `v` uma variável `int` visível e já com valor. Nunca envolve declarações, porque mudaria o âmbito | 15 |
| NB | Nested Block (SonarQube S1199) | `{ a; { b; c } }` → `{ a; b; c }`. **Só se o bloco interior não declarar variáveis**, pela mesma razão. Aparece sobretudo depois do IB e do DC | — | 10 |
| RA | Redundant Arithmetic (`x + 0`, `x * 1`, ficha de estratégias) | `e + 0`, `e - 0`, `e * 1`, `e / 1` → `e`. **Só se `e` for `int`/`double`**: com `c` do tipo `char`, `print(c + 0)` imprime 97 e `print(c)` imprime `a`. `e * 0` → `0` **só se `e` for `int` e não tiver chamadas** | `e` → `e + 0` ou `e * 1` | 5 |
| SA | Self-Assignment | Remove `x = x;` | `x = x;` a seguir a uma atribuição a `x` | 3 |
| UV | Unused Variable | Remove a variável local que nunca é lida, **desde que nunca seja escrita e o inicializador não tenha chamadas**; nos outros casos só a reporta | `int tempN = 0;` (nome novo) no início de uma função | 5 |

### 4.2 Smells estruturais: deteção e TD

Os limiares vêm dos slides de CodeSmells (slides 16–25, smells em código não orientado a objetos). O refactoring da
teoria fica indicado na tabela; os que estão a negrito estão implementados (§4.3), os outros são trabalho futuro (§10).

| Código | Smell | Regra de deteção | Refactoring (teoria) | TD (min) |
| :--- | :--- | :--- | :--- | :---: |
| LF | Long Function | NCLOC da função > 40 (os slides indicam cerca de 40–50) | Extract Function | 20 |
| LP | Long Parameter List | ≥ 4 parâmetros | Introduce Parameter Object (sem `struct`, só se pode reportar) | 20 |
| DN | Deep Nesting | profundidade de `if`/`while`/`for` > 3 (um `else if` não conta como mais um nível) | Extract Function, *guard clauses* | 10 |
| GM | Global Mutable State | a função escreve numa variável global (atribuição ou `read`) | Replace Global with Parameter | 20 |
| MN | Magic Number | literal numérico fora de {0, 1}; não conta o valor que inicializa uma declaração (`int max = 100;`) | **Name the Constant** (§4.3) | 5 |
| MS | Magic String | o mesmo literal de texto aparece ≥ 2 vezes | Name the Constant, impossível sem tipo `string` (§4.4) | 2 + 2 por repetição |
| SI | Short Identifier | nome com 1 carácter (exceto os contadores do `for`) | **Rename** (§4.3) | 2 |
| CX | Complex Conditional | ≥ 3 operadores `&&`/`\|\|` numa condição (CodeSmells, slide 16) | **Decompose Conditional** (§4.3) | 5 + 1 por operador a mais |
| DUP | Duplicated Code | ≥ 3 instruções seguidas iguais em ≥ 2 sítios (sem contar duas vezes janelas sobrepostas) | **Extract Function** (§4.3) | 15 |

### 4.3 Refactorings opcionais: Rename, Name the Constant, Decompose Conditional e Extract Function

Estes quatro refactorings inventam nomes (`number`, `CONST_100`, `cond1`, `extracted1`), por isso mudam o texto do
programa de forma mais subjetiva. **Não fazem parte do `refactor()` por omissão**: pedem-se com
`refactor(p, readability=True)` ou `--refactor --readability`. Também não desfazem injeções, porque não há smells
destes tipos injetados.

| Refactoring | O que faz | Quando não se aplica |
| :--- | :--- | :--- |
| **Rename** (SI) | Renomeia a declaração e todos os usos (`Var`, `Assign`, `IndexAssign`, `Read`, chamadas), segundo o padrão `renameDefs`/`renameUses` da teórica. O nome novo vem do tipo (`number`, `decimal`, `letter`, `flag`, `values`, `function`) e nunca colide com um nome que já exista | Contadores do `for`; nomes declarados mais do que uma vez na função ou que também sejam globais (*shadowing*) |
| **Name the Constant** (MN) | `n * 100` → `n * CONST_100`, com `int CONST_100 = 100;` no topo do programa. Um valor dá uma constante (também para `double`: `CONST_2_5`) | 0 e 1, e valores que já inicializam uma declaração |
| **Decompose Conditional** (CX) | `if (a && b && c && d) s` → `bool cond1 = a && b && c; if (cond1 && d) s`, até cada parte ter menos de 3 operadores. Num `else if`, as declarações ficam num bloco novo | Em `while`/`for` (a condição repete-se em cada iteração); quando o operando direito de um `&&`/`\|\|` teria de sair do curto-circuito e tem chamadas, índices, divisões ou casts; em `!(...)` |
| **Extract Function** (DUP) | As instruções repetidas (estendidas enquanto continuam iguais) passam para uma função nova, antes da primeira que as usa, e cada ocorrência passa a ser uma chamada. As variáveis locais lidas passam a parâmetros (por valor); se uma for escrita, é devolvida: `s = extracted1(n, s);` | Com `return`/`break`/`continue`; com arrays locais (não há parâmetros array); se escrever em mais de uma variável local; se uma variável declarada no código repetido for usada depois dele; se as ocorrências não se extraírem da mesma forma (por exemplo, a mesma variável com tipos diferentes) |

Os nomes gerados são mecânicos: a ferramenta não sabe o que `100` significa. Um programador trocaria `CONST_100` por
`MAX_ITEMS`, o que se faz com `rename_identifier(prog, "CONST_100", "MAX_ITEMS")`. As constantes são globais, porque a
linguagem não tem `const`; como só são lidas, não contam como Global Mutable State.

**Porque é que o Decompose Conditional é seguro.** Em `L && R`, o `L` é sempre avaliado primeiro e uma única vez. Por
isso, avaliá-lo numa declaração imediatamente antes do `if` não muda nada, mesmo que tenha chamadas. O `R` só é
avaliado às vezes: em `i < n && v[i] > 0`, ler `v[i]` antes do `if` daria um erro quando `i >= n`. Por isso o `R` só
sai do curto-circuito se não puder falhar nem ter efeitos. A variável nova é `bool` porque os operandos de `&&` e `||`
só contam como verdadeiro ou falso.

**Porque é que o Extract Function é seguro.** A linguagem só tem passagem por valor e não tem parâmetros array. Uma
variável local que o código só lê pode passar como parâmetro sem mudar nada. Se o código escrever numa variável local,
a função devolve o valor final e quem chama atribui-o (`s = extracted1(n, s)`); com duas, não há forma de devolver as
duas, e o smell fica só reportado. As globais e as outras funções usam-se diretamente, como no código original. Um
`return` dentro do código extraído passaria a sair da função nova e não da original, por isso também não se extrai.

O exemplo `examples/inventory.sdvm` mostra os dois (§8.2):

```c
int price(int code, int qty, int discount, int tax, bool member) {
    ...
    bool cond1 = member && qty > CONST_10;
    if (cond1 || discount > 0 && tax < CONST_30) {
        value = value - value * discount / CONST_100;
    }
    ...
}

void extracted1() {                 // estas 4 instruções apareciam duas vezes em main
    alerts = alerts + 1;
    print("----------");
    print(total);
    print(alerts);
}
```

### 4.4 Smells que não se aplicam ou que ficam só como diagnóstico

- **Feature Envy** e **Switch Statements** não se aplicam ao SDVM, porque não há módulos nem `switch`.
- **Comments** e **Long Lines** precisariam do texto original: a AST não guarda comentários, e de cada instrução só
  guarda a linha onde começa.
- **Magic String** não tem refactoring: o Name the Constant precisaria de uma variável de texto, e não existe tipo
  `string`.

### 4.5 Quanto tempo leva a eliminar cada smell: os tempos do SonarQube

Na aula ficou a pergunta: "como é que eu sei quanto tempo um engenheiro de software leva a resolver o smell?". Usamos
a resposta do SonarQube. Cada regra do SonarQube tem um **tempo de remediação** definido pela SonarSource, e o TD de
um projeto é a soma desses tempos. Para cada smell do catálogo procurámos a regra equivalente e usámos o tempo dela.

Lemos os valores no nosso servidor (SonarQube Community Build, `api/rules/show`). Esta edição não analisa C, por isso
usámos as regras de Java e de Python, as linguagens disponíveis mais próximas do SDVM. Quando a regra existe nas duas,
o tempo é o mesmo. Os nomes são os das regras de Java; a S1763 só existe em Python neste servidor.

| Smell | Regra | Nome da regra no SonarQube | Tempo |
| :--- | :--- | :--- | :--- |
| RB | S1125 | Boolean literals should not be redundant | 5 min |
| CI | S1066 | Mergeable "if" statements should be combined | 5 min |
| DC | S1763 | All code should be reachable | 5 min |
| IB | S3923 | All branches in a conditional structure should not have exactly the same implementation | 15 min |
| NB | S1199 | Nested code blocks should not be used | 10 min |
| RA | — | *sem regra equivalente: usamos o tempo da S1125, que é o mesmo tipo de correção* | 5 min |
| SA | S1656 | Variables should not be self-assigned | 3 min |
| UV | S1481 | Unused local variables should be removed | 5 min |
| LF | S138 | Methods should not have too many lines | 20 min |
| LP | S107 | Methods should not have too many parameters | 20 min |
| DN | S134 | Control flow statements … should not be nested too deeply | 10 min |
| GM | S2696 | Instance methods should not write to "static" fields | 20 min |
| MN | S109 | Magic numbers should not be used | 5 min |
| MS | S1192 | String literals should not be duplicated | 2 min + 2 min por repetição |
| SI | S117 | Local variable and method parameter names should comply with a naming convention | 2 min |
| CX | S1067 | Expressions should not be too complex | 5 min + 1 min por operador a mais |
| DUP | S4144 | Methods should not have identical implementations | 15 min |
| CC > 10 | S1541 | Methods should not be too complex | 10 min + 1 min por ponto acima de 10 |

- **Os tempos vêm do SonarQube, mas os limiares são nossos** (dos slides, §4.2). Por exemplo, a S138 do Java só
  reporta funções com mais de 75 linhas, e nós usamos 40; a S107 só reporta mais de 7 parâmetros, e nós usamos 4.
- **Três custos são lineares**, como as regras *linear with offset* do SonarQube: crescem com o tamanho do
  problema.
  - MS: uma string repetida k vezes custa 2 + 2 × (k − 1) min.
  - CX: uma condição com n operadores custa 5 + (n − 2) min (o máximo aceite são 2).
  - Complexidade: uma função com CC > 10 custa 10 + (CC − 10) min.
- **RA e DUP são aproximações.** Não há regra para `x + 0` ou `x * 1`. Quanto ao código duplicado, o SonarQube atual
  mede-o mas já não lhe atribui tempo de remediação. Para DUP usamos a S4144, que se corrige da mesma maneira
  (extraindo uma função).

## 5. Eliminação e injeção de smells

### 5.1 Eliminação

O `refactor(p)` junta os workers de todos os smells automáticos num só (`first_of`) e aplica-o com `innermost`. O
`innermost` repete a transformação até não haver mais nenhuma posição onde se aplique, por isso cobre os casos em que
um refactoring cria a oportunidade para outro (por exemplo, IB deixa um bloco que o NB achata). O contexto de tipos é
recalculado e o processo repete-se até ao ponto fixo.

Com `readability=True`, os refactorings opcionais (§4.3) entram no mesmo `innermost`. O Extract Function é um worker
sobre o `Program` (cria uma função e muda vários blocos ao mesmo tempo); a troca das ocorrências pelas chamadas é uma
sub-transformação com `full_tdTP`.

Exemplo: `examples/statistics.sdvm` (excerto), antes e depois de `--refactor --readability`. TD: 78 → 0 min
(31,67 € → 0 €), rating B → A.

```c
bool is_positive(int value) {                 bool is_positive(int value) {
    if (value > 0 == true) {        // RB         return value > 0;
        return true;                // RB      }
    } else {
        return false;
    }
}

int count_positive() {                        int count_positive() {
    int count = 0;                                int count = 0;
    int unused = 42;                // UV         for (int i = 0; i < CONST_6; i = i + 1) {
    for (int i = 0; i < 6; i = i + 1) {               if (is_positive(data[i]) && data[i] < CONST_100) {
        if (is_positive(data[i])) { // CI                 count = count + 1;
            if (data[i] < 100) {                      }
                count = count + 1;                }
            }                                     return count;
        }                                     }
    }
    return count;
    print(count);                   // DC
}
```

### 5.2 Injeção

O `inject(p, n, rng)` repete `n` vezes:

1. baralha os tipos de smell injetáveis e escolhe o primeiro que tenha posições candidatas;
2. aplica a injeção desse tipo numa posição ao acaso, com `once_randomTP`.

Cada injeção foi desenhada para ser **a inversa do refactoring correspondente** e para respeitar as mesmas condições
de segurança. A propriedade central do projeto é, por isso:

> para qualquer programa `p` sem smells automáticos e qualquer seed: `refactor(inject(p)) == p`, e as três versões
> imprimem o mesmo.

Exemplo real: `python main.py --inject 3 --seed 3 ../spec/examples/factorial`

```c
// 3 smells injetados (seed 3): RB (Redundant Boolean), RA (Redundant Arithmetic), DC (Dead Code)
int factorial(int n) {
    if (!!(n * 1 <= 1)) {
        return 1;
    }
    return n * factorial(n - 1);
}

int main() {
    int value;
    read(value);
    print(factorial(value));
    return 0;
    print(factorial(value));
}
```

## 6. Métricas e Technical Debt

### 6.1 Métricas de código fonte

| Métrica | Definição |
| :--- | :--- |
| **LOC** | linhas físicas do ficheiro |
| **NCLOC** | linhas não vazias do código *pretty-printed*. É o *common layout* dos slides de SoftwareMetrics: assim o NCLOC não depende do estilo de quem escreveu, e antes e depois de um refactoring são comparáveis |
| Contagens | funções, globais, parâmetros, **ifs**, ciclos (`while` + `for`), returns |
| **CC** (McCabe) | por função, `CC = 1 + nº de if/while/for + nº de &&/\|\|`. Equivale a `E − N + 2P` no grafo de controlo, e conta o curto-circuito como o SonarQube |
| Aninhamento | profundidade máxima de `if`/`while`/`for` |
| **Halstead** | operadores: símbolos de operação, `=`, `[]`, chamadas, casts e palavras-chave das instruções; operandos: identificadores e literais. `V = N log₂ n`, `D = (n1/2)·(N2/n2)`, `E = D·V` |
| Nº de smells | por tipo (§4) |
| **TD** | §6.2 |

Exemplo: `python main.py --analyze ../spec/examples/prime_check`

```
Tamanho: LOC 31, NCLOC 23, 2 funções, 0 globais
Halstead: n1=14 n2=7 N1=22 N2=24 V=202.0 D=24.0 E=4849.1

função               NCLOC  par  ifs  ciclos   CC  aninh       V
is_prime                13    1    2       1    4      2   121.1
main                    10    0    1       0    2      1    53.8

Smells (1):
  MN  Magic Number x1 = 5 min (5 min cada, SonarQube S109)
        linha 6   [is_prime] 2

Technical Debt: 5 min (0.1 h, 2.03 €) = 5 smells + 0 complexidade | TD ratio 0.7% | rating A
  (a 24.36 €/h, custo para a empresa de uma hora de um engenheiro de software)
```

### 6.2 Technical Debt

Nos slides (TechnicalDebt, slides 3–7), o **principal** é o esforço para pagar a dívida (os refactorings) e o
**juro** é o esforço extra de manutenção enquanto a dívida não é paga. Para o cálculo concreto seguimos o modelo do
SonarQube (SQALE simplificado):

```
Principal   P   = Σ custo(smell)  +  Σ_{funções com CC > 10} (10 + (CC(f) − 10)) min
Custo dev   C   = NCLOC × 30 min                          (valor por omissão do SonarQube)
TD ratio    TDR = P / C
Rating          A ≤ 5% < B ≤ 10% < C ≤ 20% < D ≤ 50% < E
Em euros        P ÷ 60 × custo de uma hora de trabalho para a empresa        (§6.3)
```

- **Custos dos smells**: os tempos de remediação das regras equivalentes do SonarQube (§4.5). A parcela da
  complexidade segue a regra S1541: uma função com CC acima de 10 (o limiar clássico de McCabe) custa 10 min, mais
  1 min por cada ponto acima de 10, independentemente dos smells.
- **Porque um rácio.** O valor absoluto (minutos) não compara programas de tamanhos diferentes. O rácio diz que
  parte do custo de reescrever o programa é dívida. Por exemplo, o `prime_check` tem 5 min de dívida (2,03 €) em
  23 × 30 = 690 min de desenvolvimento, ou seja 0,7%, rating A.
- **Coerência.** Como a deteção dos smells automáticos é exatamente o conjunto de posições onde o refactoring se
  aplica, o TD que o `refactor` elimina é exatamente o que foi detetado.
- **O juro não se consegue medir estaticamente**: depende de quantas vezes o código vai ser mudado no futuro. Uma
  aproximação possível seria pesar o custo de cada smell pelo número de chamadas à função onde está (*fan-in*). Fica
  como trabalho futuro.

### 6.3 De minutos para euros

O TD em minutos diz quanto tempo de trabalho custa pagar a dívida. Para saber quanto custa à empresa, multiplicamos
esse tempo pelo custo de uma hora de trabalho de um engenheiro de software em Portugal (`metrics.hourly_cost`):

```
TD (€)            = TD (min) ÷ 60 × custo de uma hora
custo de uma hora = custo anual para a empresa ÷ horas de trabalho por ano
```

**Quanto ganha um engenheiro de software em Portugal.** Não há um valor oficial único, e as fontes variam bastante:

| Fonte (2026) | Valor |
| :--- | :--- |
| [NettoCalc](https://nettocalc.com/pt/engenheiro-software) | mediana de 34 000 € brutos por ano; júnior ≈ 24 000 €; sénior (mais de 7 anos) ≈ 48 000 € |
| [Indeed Portugal](https://pt.indeed.com/career/software-engineer/salaries) | média de 2 583 € por mês, calculada a partir de anúncios (amostra pequena) |
| [Tech Talent Trends Report 2026](https://campaign.landing.jobs/tttr-2026) (Landing.Jobs e Damia; [resumo](https://hrportugal.sapo.pt/?p=461563)) | média de 53 671 € por ano (3 834 € × 14) para todo o setor tecnológico; 72 012 € em regime totalmente remoto |

Por omissão usamos a **mediana de 34 000 €**, que é o valor mais próximo de um engenheiro "típico". A média do
setor é puxada para cima pelos cargos de gestão e pelo trabalho remoto. Com `--salary` usa-se outro valor.

**Quanto custa à empresa.** Ao salário bruto, a empresa soma:

| Parcela | Valor (2026) | Para 34 000 € |
| :--- | :--- | ---: |
| Salário bruto anual (14 meses) | — | 34 000 € |
| TSU da entidade empregadora | [23,75%](https://simula.pt/noticias/tsu-taxas-contribuicao-2026/) do salário | 8 075 € |
| Seguro de acidentes de trabalho (obrigatório) | cerca de 1% do salário (estimativa nossa: o prémio depende da seguradora e do risco) | 340 € |
| Subsídio de refeição em cartão | [10,46 € por dia útil](https://www.idealista.pt/news/node/73552) (limite isento de IRS em 2026) × 230 dias | 2 406 € |
| **Custo anual para a empresa** | | **44 821 €** |

As horas de trabalho em 2026 são 261 dias úteis, menos 22 dias de férias, menos 9 feriados nacionais que calham em
dias úteis: 230 dias × 8 h = **1 840 h**.

O custo de uma hora fica em 44 821 € ÷ 1 840 h ≈ **24,36 €/h**, ou seja cerca de 0,41 € por minuto de dívida.
Uma linha de código (30 min, o custo de desenvolvimento do SonarQube) custa cerca de 12,18 €.

**Sensibilidade ao salário** (`python experiments.py --only salaries`), para os nossos dois programas com smells:

| perfil | salário bruto anual (€) | custo anual para a empresa (€) | € / hora | 1 linha de código (30 min, €) | TD de inventory (309 min, €) | TD de statistics (78 min, €) |
| --- | --- | --- | --- | --- | --- | --- |
| júnior | 24 000 | 32 346 | 17.58 | 8.79 | 90.53 | 22.85 |
| mediana | 34 000 | 44 821 | 24.36 | 12.18 | 125.45 | 31.67 |
| sénior (7+ anos) | 48 000 | 62 286 | 33.85 | 16.93 | 174.33 | 44.01 |
| média do setor tech | 53 671 | 69 360 | 37.70 | 18.85 | 194.13 | 49.00 |

O mesmo TD custa mais do dobro quando é pago por um sénior em vez de um júnior. Mas o rácio e o rating **não
dependem do salário**: o custo de desenvolvimento (o denominador) também é medido em tempo do mesmo engenheiro.

**Limitações deste cálculo.**

- É um **limite inferior**. Não inclui custos indiretos (equipamento, licenças, espaço, gestão, formação), e nem
  todas as 1 840 h são de trabalho efetivo (há reuniões e revisões). O custo real de uma hora produtiva é maior.
- O subsídio de refeição não é obrigatório no setor privado, mas é prática comum. Sem ele, o custo de uma hora desce
  para cerca de 23,05 €.

## 7. Validação: testes e mini-interpretador

### 7.1 Testes

`tests/test_sdvm.py` tem **86 testes** (`unittest`, sem dependências além do `parsy`) e cobre **96%** do código de
`src/` (medido com `coverage.py`, sem contar a `pyztrategic`). Corre em cerca de 1 min.

| Classe | Testes | O que verifica |
| :--- | :---: | :--- |
| `PrettyPrinter` | 3 | `parse(pretty(p)) == p` nos 15 exemplos, *dangling else*, parênteses mínimos |
| `Strategies` | 3 | bugs nos workers não são engolidos; `once_randomTP` é reprodutível |
| `Smells` | 13 | cada smell é detetado (incluindo casos difíceis: DC/SA fora de blocos, IB com chavetas assimétricas, NB, DUP sem sobreposição) e, se for automático, eliminado |
| `SemanticSafety` | 5 | `x == true` com `x` int, `c + 0` com `c` char, `f() * 0` e `if (f() > 0) A else A` **não** são transformados |
| `InjectionAndRefactoring` | 4 | **para cada exemplo e cada seed**, o código injetado é válido, tem mais TD e `refactor(inject(p)) == p` |
| `Metrics` | 6 | CC, Halstead e TD em casos calculados à mão; custos do SonarQube (incluindo os lineares) e TD em euros |
| `Interpreter` | 14 | o output esperado dos 15 exemplos e a semântica de C (divisão e resto, overflow de 32 bits, curto-circuito, âmbitos, erros de execução) |
| `PreservesBehaviour` | 2 | **original, injetado, refatorado e refatorado com legibilidade imprimem o mesmo**, para cada exemplo e cada seed |
| `ReadabilityRefactorings` | 11 | Rename e Name the Constant: quando se aplicam, quando não se aplicam (*shadowing*, colisões) e idempotência |
| `HandwrittenExamples` | 3 | os programas de `examples/` têm os smells esperados e o comportamento mantém-se |
| `LineNumbers` | 3 | cada finding aponta para a linha certa; a linha não entra na igualdade |
| `TypeCheck` | 4 | os exemplos e as suas versões injetadas e refatoradas estão bem tipados; cada regra dá o erro certo, com a linha; *shadowing* e âmbitos aceites; um programa mal tipado não corre |
| `DecomposeConditional` | 5 | o operando esquerdo é nomeado; o curto-circuito é respeitado; ciclos e `!(...)` ficam só reportados; `else if` |
| `ExtractFunction` | 3 | função `void` só com globais; parâmetros e variável devolvida; os casos inseguros ficam só reportados |
| `Experiments` | 2 | as tabelas da §8 geram-se e a linha de comandos de `experiments.py` funciona |
| `CLI` | 5 | todos os modos de `main.py` (incluindo `--salary`) e os erros (ficheiro inexistente, erro de sintaxe, falta de input, salário inválido) |

### 7.2 Mini-interpretador

A propriedade `refactor(inject(p)) == p` mostra que o refactoring desfaz a injeção. Falta mostrar que **nenhuma** das
transformações muda o que o programa faz. Para isso escrevemos um interpretador (`interpreter.py`) que executa a AST
com a semântica de C:

- `int` de 32 bits com overflow que dá a volta;
- divisão e resto de C (`-7 / 2 == -3`, `-7 % 2 == -1`);
- curto-circuito em `&&` e `||`;
- âmbitos por bloco;
- `char` e `bool` promovidos a `int` nas contas.

Assim podemos comparar o output de duas versões de um programa (`outcome`, `--verify`).

Onde a spec é omissa, escolhemos comportamentos **determinísticos**, para que duas versões sejam comparáveis:

| Situação | Escolha |
| :--- | :--- |
| Variável sem valor inicial | começa a 0 |
| `char` | sem sinal (0–255) |
| Divisão de `double` por zero, `inf`/`nan` convertido para `int` | erro de execução |
| `break`/`continue` fora de um ciclo (em C nem compila) | erro de execução |
| Programa que não termina | erro ao fim de 1 000 000 passos |

Antes de executar, o interpretador corre a verificação de tipos (§7.3). Um programa mal tipado não chega a correr
(`SDVMTypeError`), mesmo que o erro esteja num ramo que nunca seria executado.

### 7.3 Verificação de tipos

A gramática aceita programas que um compilador de C rejeitaria, e a spec (secção 3, "Semantic rules") manda seguir as
regras de C. `typecheck.py` percorre o programa com uma pilha de âmbitos, como o interpretador, mas sem o executar, e
devolve a lista de erros com a linha de cada um.

| Regra | Exemplo rejeitado |
| :--- | :--- |
| Nomes declarados antes de serem usados (variáveis e funções: a linguagem não tem protótipos) | `print(total);` sem `total` declarado |
| Um nome declarado uma só vez por âmbito (*shadowing* noutro âmbito é aceite) | `int x = 1; int x = 2;` |
| Contas, comparações, condições e atribuições só com escalares (`int`, `double`, `char`, `bool`, que se convertem entre si como em C) | `int label = "negative";` |
| Um texto só vai para o `print` | `print(1 > "a");` |
| Um array só se indexa: não se atribui, imprime nem lê inteiro | `v = 3;`, `print(v);`, `read(v);` |
| Índices e `%` só com inteiros | `v[1.5]`, `count % 2.5` |
| O valor de uma função `void` não se usa | `int x = greet();` |
| Chamadas com o número certo de argumentos | `f()` com `int f(int a)` |
| Regras da spec: arrays de tamanho 0 ou com inicializador maior que o tamanho, `break`/`continue` fora de um ciclo, `return` com valor numa função `void` | `int sizes[0];`, `break;` em `main` |

Fica de fora o que em C também não é erro de compilação: chegar ao fim de uma função não `void` sem `return` e ler uma
variável sem valor. Os índices fora do array só se detetam a correr.

`examples/invalid/type_errors.sdvm` tem seis destes erros e o `--run` lista-os todos. A verificação foi também uma
validação dos refactorings: os 15 exemplos da spec, os nossos 2 e as versões injetadas e refatoradas de todas as
experiências (§8) passam nela, ou seja, nenhuma transformação produz um programa que um compilador de C rejeitasse.

## 8. Resultados experimentais

Todas as tabelas desta secção foram geradas por `python experiments.py` (a partir de `src/`, cerca de 3 minutos),
com seeds fixas. Correr de novo dá exatamente os mesmos números. Os programas que leem do teclado recebem um input
fixo (por exemplo, `factorial` recebe 5 e `prime_check` recebe 13).

### 8.1 Métricas dos exemplos da spec

| programa | LOC | NCLOC | funções | ifs | ciclos | CC total | CC máx | aninh. máx | Halstead V | smells | TD (min) | TD (€) | TD ratio | rating |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| array_maximum | 17 | 13 | 1 | 1 | 1 | 3 | 3 | 2 | 175.7 | MN×1, SI×1 | 7 | 2.84 | 1.8% | A |
| arrays_and_sum | 13 | 9 | 1 | 0 | 1 | 2 | 2 | 1 | 137.6 | MN×1 | 5 | 2.03 | 1.9% | A |
| control_flow | 28 | 20 | 1 | 3 | 1 | 7 | 7 | 2 | 236.8 | MN×6 | 30 | 12.18 | 5.0% | A |
| even_or_odd | 14 | 10 | 1 | 1 | 0 | 2 | 2 | 1 | 57.4 | MN×1 | 5 | 2.03 | 1.7% | A |
| factorial | 16 | 12 | 2 | 1 | 0 | 3 | 2 | 1 | 78.9 | SI×1 | 2 | 0.81 | 0.6% | A |
| fibonacci | 18 | 14 | 1 | 0 | 1 | 2 | 2 | 1 | 125.8 | MN×1 | 5 | 2.03 | 1.2% | A |
| greatest_common_divisor | 18 | 13 | 2 | 0 | 1 | 3 | 2 | 1 | 96.2 | MN×2 | 10 | 4.06 | 2.6% | A |
| io_and_void | 15 | 11 | 2 | 0 | 0 | 2 | 1 | 0 | 36.0 | — | 0 | 0.00 | 0.0% | A |
| leap_year | 21 | 16 | 1 | 1 | 0 | 4 | 4 | 1 | 180.1 | MN×3 | 15 | 6.09 | 3.1% | A |
| multiplication_table | 12 | 8 | 1 | 0 | 1 | 2 | 2 | 1 | 77.7 | MN×1 | 5 | 2.03 | 2.1% | A |
| prime_check | 31 | 23 | 2 | 3 | 1 | 6 | 4 | 2 | 202.0 | MN×1 | 5 | 2.03 | 0.7% | A |
| rectangle_area | 18 | 13 | 3 | 0 | 0 | 3 | 1 | 0 | 111.0 | MN×1 | 5 | 2.03 | 1.3% | A |
| reverse_number | 18 | 13 | 1 | 0 | 1 | 2 | 2 | 1 | 125.0 | MN×3 | 15 | 6.09 | 3.8% | A |
| temperature_conversion | 11 | 8 | 2 | 0 | 0 | 2 | 1 | 0 | 64.7 | MN×3 | 15 | 6.09 | 6.2% | B |
| types_and_casts | 14 | 11 | 1 | 0 | 0 | 1 | 1 | 0 | 113.3 | — | 0 | 0.00 | 0.0% | A |

- Os programas da spec são pequenos (8 a 23 NCLOC) e estão bem escritos. **Nenhum tem smells automáticos**, que é
  a pré-condição da propriedade `refactor(inject(p)) == p`. A CC máxima é 7 (`control_flow`), abaixo do limiar de 10,
  por isso a parcela de complexidade do TD é sempre 0.
- Os 26 smells encontrados são 24 Magic Numbers e 2 Short Identifiers. A dívida dos 15 programas soma 124 min,
  cerca de 50 €.
- 14 programas têm rating A. A exceção mostra o efeito do rácio: `temperature_conversion` tem rating B com 15 min de
  dívida, e `control_flow`, com o dobro (30 min), tem A. O mesmo smell pesa mais num programa mais pequeno (8 contra
  20 NCLOC). É o que se pretende, porque a dívida é relativa ao custo de reescrever o programa. Mas também quer dizer
  que, em programas muito pequenos, um único smell pode mudar o rating.

### 8.2 Programas com smells escritos por nós

Os exemplos da spec quase não têm smells, por isso escrevemos dois programas em `examples/`. `statistics.sdvm` tem os
7 smells automáticos, escritos como um programador descuidado os escreveria. `inventory.sdvm` tem sobretudo smells
estruturais: função longa (LF), muitos parâmetros (LP), aninhamento profundo (DN), estado global (GM), condição
complexa (CX), código duplicado (DUP), *magic strings* (MS) e nomes curtos (SI).

| programa | versão | smells | por tipo | TD (min) | TD (€) | TD ratio | rating | output igual |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| inventory | original | 44 | CI×1, CX×1, DN×1, DUP×1, GM×4, LF×1, LP×1, MN×27, MS×2, SI×5 | 309 | 125.45 | 12.4% | C | sim |
| inventory | refatorado | 43 | CX×1, DN×1, DUP×1, GM×4, LF×1, LP×1, MN×27, MS×2, SI×5 | 304 | 123.42 | 12.5% | C | sim |
| inventory | + legibilidade | 7 | DN×1, GM×4, LP×1, MS×1 | 114 | 46.28 | 4.0% | A | sim |
| statistics | original | 14 | CI×1, DC×1, IB×1, MN×4, RA×2, RB×3, SA×1, UV×1 | 78 | 31.67 | 6.0% | B | sim |
| statistics | refatorado | 3 | MN×3 | 15 | 6.09 | 1.7% | A | sim |
| statistics | + legibilidade | 0 | — | 0 | 0.00 | 0.0% | A | sim |

- **`statistics`**: o refactoring automático elimina os 10 smells automáticos (78 → 15 min, 31,67 € → 6,09 €,
  B → A). Ao eliminar o IB desaparece também um número mágico (o `3` de `if (positives > 3)`), por isso ficam 3 MN e
  não 4. Com `--readability`, o Name the Constant trata dos 3 que restam, e o TD fica em 0.
- **`inventory`**: a dívida é quase toda estrutural. O refactoring automático só elimina o CI (309 → 304 min). Os
  refactorings opcionais eliminam os 27 MN e os 5 SI, decompõem a condição complexa (CX) e extraem o código duplicado
  para `extracted1()` (DUP). Com a extração, o `main` fica com menos de 40 linhas (deixa de ser LF) e uma das
  *magic strings* passa a aparecer uma só vez. São 190 min a menos, e o rating passa de C a A. Os 114 min (46,28 €)
  que ficam são GM 4 × 20 + LP 20 + DN 10 + MS 4. Só se pagam com decisões de desenho: passar as globais como
  parâmetros mudaria o programa (não há passagem por referência), e os parâmetros de `price` só se agrupam com um
  `struct`, que a linguagem não tem. É aqui que está a fronteira entre o que conseguimos automatizar com segurança e o
  que fica para o programador.
- O output é igual ao do original em todas as versões.

### 8.3 Injeção de N smells

Para cada N, injetámos N smells em cada um dos 15 programas com 10 seeds (150 casos por linha). Depois medimos o
resultado e aplicámos o refactoring.

| N pedido | casos | injetados (média) | smells (média) | TD médio (min) | TD médio (€) | TD ratio médio | ratings | refactor(inject(p)) == p | output igual (3 versões) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | 150 | 0.0 | 1.7 | 8 | 3.36 | 2.1% | A:140 B:10 | 100% | 100% |
| 2 | 150 | 2.0 | 4.0 | 20 | 8.31 | 4.6% | A:102 B:47 C:1 | 100% | 100% |
| 4 | 150 | 4.0 | 6.2 | 35 | 14.30 | 6.4% | A:38 B:104 C:8 | 100% | 100% |
| 6 | 150 | 6.0 | 8.4 | 50 | 20.35 | 7.8% | A:13 B:112 C:25 | 100% | 100% |
| 8 | 150 | 8.0 | 10.8 | 66 | 26.66 | 8.8% | A:4 B:105 C:41 | 100% | 100% |
| 10 | 150 | 10.0 | 13.6 | 84 | 34.10 | 9.6% | A:1 B:95 C:54 | 100% | 100% |

- **As duas propriedades valeram nos 900 casos.** O refactoring desfez sempre exatamente a injeção, e o original, o
  injetado e o refatorado imprimiram sempre o mesmo.
- Foi sempre possível injetar os N smells pedidos.
- O número de smells cresce um pouco mais depressa do que N: com N = 10 há 13,6 em média, quando se esperariam
  1,7 + 10 = 11,7. Isto acontece porque algumas injeções criam smells estruturais por arrasto. Um DC que copia
  `print("prime")` cria também uma Magic String, e um IB que aninha mais um `if` pode criar Deep Nesting (§8.5).
- O TD cresce quase linearmente, cerca de 7,6 min (3 €) por smell injetado: de 8 para 84 min, ou de 3,36 € para
  34,10 €. O rácio cresce mais devagar (de 2,1% para 9,6%), porque as injeções também aumentam o NCLOC, que é o
  denominador.
- Os ratings degradam-se depressa nestes programas pequenos. Com 4 smells, 112 dos 150 casos já saíram do A; com 10,
  só um continua em A.

### 8.4 Por tipo de smell

Aqui injetámos **um** smell de cada tipo, com 10 seeds por programa. Verificámos se é detetado, se é eliminado e se
o output se mantém.

| código | smell | programas com candidatos | casos | detetado | eliminado | output igual |
| --- | --- | --- | --- | --- | --- | --- |
| RB | Redundant Boolean | 12/15 | 120 | 100% | 100% | 100% |
| CI | Collapsible Nested If | 1/15 | 10 | 100% | 100% | 100% |
| DC | Dead Code | 15/15 | 150 | 100% | 100% | 100% |
| IB | Identical Branches | 10/15 | 100 | 100% | 100% | 100% |
| RA | Redundant Arithmetic | 15/15 | 150 | 100% | 100% | 100% |
| SA | Self-Assignment | 8/15 | 80 | 100% | 100% | 100% |
| UV | Unused Variable | 15/15 | 150 | 100% | 100% | 100% |

- Nos 760 casos, cada smell injetado foi detetado e eliminado, e o output manteve-se.
- A coluna "programas com candidatos" mostra o que cada injeção precisa para se poder aplicar:

  | Smell | Precisa de | Programas |
  | :--- | :--- | :---: |
  | DC, RA, UV | nada em especial | 15/15 |
  | RB | uma expressão `bool` | 12/15 |
  | IB | uma variável `int` visível e já com valor | 10/15 |
  | SA | uma atribuição | 8/15 |
  | CI | um `if` com `&&` e sem `else` | 1/15 |

- No IB eram só 3/15 enquanto usávamos apenas parâmetros `int`. Passámos a aceitar também globais, declarações
  anteriores com inicializador e contadores do `for`.
- A CI é a injeção mais restrita, porque é a inversa exata do refactoring (§10).

### 8.5 Evolução do TD de um programa

Esta experiência mostra a monitorização do TD ao longo do tempo. Injetámos um smell de cada vez no `prime_check`
(seed 1), como se o programa fosse sendo degradado por várias mudanças, e no fim aplicámos o refactoring.

| passo | smell injetado | smells | TD (min) | TD (€) | TD ratio | rating |
| --- | --- | --- | --- | --- | --- | --- |
| original | — | 1 | 5 | 2.03 | 0.7% | A |
| +1 | IB (Identical Branches) | 2 | 20 | 8.12 | 2.6% | A |
| +2 | DC (Dead Code) | 4 | 29 | 11.77 | 3.3% | A |
| +3 | RA (Redundant Arithmetic) | 5 | 34 | 13.80 | 3.9% | A |
| +4 | RB (Redundant Boolean) | 6 | 39 | 15.83 | 4.5% | A |
| +5 | IB (Identical Branches) | 7 | 49 | 19.89 | 5.1% | B |
| +6 | UV (Unused Variable) | 8 | 54 | 21.92 | 5.5% | B |
| +7 | SA (Self-Assignment) | 9 | 57 | 23.14 | 5.6% | B |
| +8 | RB (Redundant Boolean) | 10 | 62 | 25.17 | 6.1% | B |
| +9 | DC (Dead Code) | 12 | 71 | 28.82 | 6.4% | B |
| +10 | RA (Redundant Arithmetic) | 13 | 76 | 30.85 | 6.8% | B |
| refatorado | — | 1 | 5 | 2.03 | 0.7% | A |

Output igual nas três versões (original, depois das 10 injeções, refatorado): sim. Refatorado == original: sim.

O TD sobe de 5 para 76 min (de 2,03 € para 30,85 €), e o rating passa de A a B no 5.º smell. O refactoring devolve
**exatamente** o programa original (5 min, A).

Em três passos, o TD não sobe exatamente o custo do smell injetado. Mostram que os smells interagem:

- **+2 e +9 (sobe mais)**: o DC (5 min) copia `print("prime")` para dentro de um `if (false)`. O texto repetido
  conta também como Magic String (+4 min), por isso o TD sobe 9 min.
- **+5 (sobe menos)**: o segundo IB foi injetado **dentro de um ramo do primeiro**:

  ```c
  if (number % divisor == 0) {
      if (number > 0 == true)     // IB do passo +1, com o RB do passo +4 na condição
          if (divisor > 0)        // IB do passo +5
              return 0;
          else
              return 0;
      else
          return 0;
  }
  ```

  Os dois ramos do IB exterior deixaram de ser iguais, por isso esse IB deixou de ser detetado. O número de IB ficou
  igual (sai um, entra outro), mas o novo nível de aninhamento criou Deep Nesting. O TD sobe 10 min (o DN), menos do
  que os 15 min de um IB.

Mesmo assim, o refactoring chega ao original. O `innermost` elimina primeiro o IB interior, e com isso os ramos do
exterior voltam a ser iguais. Na volta seguinte elimina o IB exterior, e com ele o RB da sua condição. É por casos
como este que a eliminação usa `innermost` até ao ponto fixo, e não uma única passagem (§3.3).

## 9. SonarQube no código fonte do projeto

### 9.1 Porquê e como

O SonarQube não tem analisador para SDVM, por isso não pode medir os programas SDVM. O enunciado pedia que fosse usado
**no código fonte do projeto**, e foi o que fizemos: analisámos o nosso código Python. Isto também nos permitiu
comparar o modelo de TD que implementámos com o do próprio SonarQube.

| Item | Configuração |
| :--- | :--- |
| Servidor | SonarQube Community Build em Docker (`sonarqube:community`), na porta 9001 |
| Scanner | `sonarsource/sonar-scanner-cli` em Docker |
| Projeto | `sonar-project.properties`: `sonar.sources=src`, `sonar.tests=tests`, Python 3.12. Exclui `src/pyztrategic/**`, que é código da UC copiado sem alterações |
| Cobertura | `coverage.py` (`.coveragerc`) → `coverage.xml`, lido pelo SonarQube (`sonar.python.coverage.reportPaths`) |
| Regras | perfil *Sonar way* para Python e quality gate *Sonar way* (sobre o código novo: cobertura ≥ 80%, duplicação ≤ 3%, 0 issues novas) |
| Token | passado na variável de ambiente `SONAR_TOKEN`, nunca escrito no repositório |

### 9.2 Resultados: antes e depois

"Antes" é o código do `main` depois de juntarmos o trabalho de todos. "Depois" é a versão entregue, analisada de novo
depois de acrescentarmos a verificação de tipos, as linhas dos findings, o Decompose Conditional e o Extract Function.

| Medida (SonarQube) | Antes | Depois |
| :--- | :---: | :---: |
| **Quality gate** | **ERROR** (2 issues novas) | **OK** |
| Bugs | 1 | 0 |
| Code smells | 1 | 0 |
| Vulnerabilidades / Security hotspots | 0 / 0 | 0 / 0 |
| Reliability rating | C | **A** |
| Security rating | A | A |
| Maintainability rating (SQALE) | A | A |
| Technical Debt (`sqale_index`) | 10 min | **0 min** |
| TD ratio (`sqale_debt_ratio`) | 0,0% | 0,0% |
| Cobertura | 90,4% | **96,3%** |
| Linhas duplicadas | 0,0% | 0,0% |
| Ficheiros / funções | 9 / 198 | 11 / 264 |
| NCLOC | 1976 | 2682 |
| Complexidade ciclomática (total) | 557 | 802 |
| Complexidade cognitiva (total) | 525 | 821 |
| Densidade de comentários | 15,5% | 16,7% |

### 9.3 Issues encontradas e correções

| Regra | Tipo | Onde | Problema | Correção |
| :--- | :--- | :--- | :--- | :--- |
| `python:S8495` | Code smell (10 min) | `interpreter.py`, `outcome` | A função devolvia tuplos de tamanhos diferentes (`("erro", nome)` e `("ok", output, exit_code)`), o que obriga quem a chama a tratar dois formatos | Devolve sempre 3 elementos: `("erro", nome, None)` |
| `python:S5863` | Bug (5 min) | `tests/test_sdvm.py`, teste de reprodutibilidade da injeção | A asserção comparava a mesma expressão dos dois lados, por isso nunca podia falhar | Calcular as duas injeções em separado (`first`, `second`) e compará-las |

A segunda issue é um bom exemplo do valor de uma ferramenta destas: era um **teste que não testava nada**, e os 68
testes passavam na mesma.

Na mesma revisão corrigimos também dois problemas do interpretador que encontrámos ao rever o código. O SonarQube
não os podia ver, porque dependem da semântica do SDVM:

- `break`/`continue` fora de um ciclo atravessavam as chamadas de funções;
- converter `inf`/`nan` para `int` rebentava com um erro interno do Python, em vez de dar um erro de execução.

Os testes novos (de 58 para 70) fizeram subir a cobertura.

### 9.4 Por ficheiro (versão entregue)

| Ficheiro | NCLOC | Complexidade | Cognitiva | Cobertura |
| :--- | ---: | ---: | ---: | ---: |
| `smells.py` | 866 | 379 | 375 | 97,5% |
| `interpreter.py` | 332 | 86 | 94 | 89,8% |
| `typecheck.py` | 201 | 66 | 89 | 98,0% |
| `metrics.py` | 198 | 37 | 42 | 98,8% |
| `ast_sdvm.py` | 197 | 1 | 0 | 100% |
| `main.py` | 190 | 55 | 66 | 92,7% |
| `experiments.py` | 173 | 43 | 41 | 97,8% |
| `pretty_printer.py` | 165 | 45 | 52 | 95,6% |
| `parser_sdvm.py` | 162 | 22 | 5 | 100% |
| `strategies_ext.py` | 113 | 38 | 34 | 92,9% |
| `analysis.py` | 85 | 30 | 23 | 98,8% |
| **Total** | **2682** | **802** | **821** | **96,3%** |

O `smells.py` concentra 32% do código e 47% da complexidade, o que é natural: é o catálogo, com um worker de deteção,
um de refactoring e um de injeção por smell, cada um com um `match` de vários casos. Mesmo assim, nenhuma função
ultrapassa os limiares das regras do perfil *Sonar way* (incluindo o de complexidade cognitiva por função). O
`interpreter.py` tem a cobertura mais baixa (89,8%): faltam sobretudo caminhos de erro de execução.

### 9.5 O SonarQube e o nosso modelo de TD

O nosso cálculo de TD (§6.2) usa o mesmo modelo **e os mesmos tempos** que o SonarQube:

- soma dos tempos de remediação, em que o custo de cada smell é o da regra equivalente (§4.5);
- custo de desenvolvimento de 30 min por linha;
- a mesma grelha de ratings A–E.

A diferença está no que se mede. O SonarQube aplica centenas de regras genéricas de Python; nós aplicamos um catálogo
de 17 smells pensado para o SDVM, com condições de segurança semânticas.

Em ambos os casos, o TD só baixa pagando a dívida com refactorings. No nosso código bastaram 2 correções: 15 min de
esforço estimado pelo SonarQube (10 de dívida de manutenção e 5 do bug), cerca de 6 € a 24,36 €/h (§6.3). Nos
programas SDVM é o `refactor` que o faz (§8).

## 10. Limitações e trabalho futuro

- **Refactorings estruturais por implementar**: Extract Function numa função longa (LF) ou muito aninhada (DN), em
  que é preciso decidir que parte extrair; Replace Global with Parameter (GM), que sem passagem por referência mudaria
  o programa; Introduce Parameter Object (LP), sem `struct`.
- **O Extract Function e o Decompose Conditional são conservadores** (§4.3): código duplicado com
  `return`/`break`/`continue`, arrays locais ou mais de uma variável local escrita, e condições complexas em ciclos,
  ficam só reportados.
- **O juro do TD não é medido** (§6.2). Exigiria o histórico de alterações de cada programa.
- **Os tempos de remediação são os do SonarQube para Java e Python** (§4.5), não para SDVM, e os limiares são do
  grupo. Ambos deviam ser calibrados com dados reais de manutenção.
- **O custo em euros é um limite inferior** (§6.3): não tem custos indiretos e assume que todas as horas são
  produtivas.
- **Injeção de CI rara**: só há candidatos quando já existe um `&&` num `if` sem `else` (1 dos 15 exemplos).
- **O ambiente de tipos é por função** e conservador. Um ambiente com âmbito por bloco permitiria aplicar mais
  refactorings com *shadowing*.
- **Constant folding** com a semântica de C (divisão inteira, resto com o sinal do dividendo, nunca dobrar divisões
  por zero).
- **A verificação de tipos** (§7.3) não vê o fim de uma função não `void` sem `return` (em C também não é erro de
  compilação).
- A AST perde os comentários, por isso não se detetam smells sobre comentários.

Na versão anterior deste relatório, também eram limitações: os findings não tinham linha, o interpretador não verificava
tipos, e o Decompose Conditional e o Extract Function sobre código duplicado não estavam implementados.

## 11. Como reproduzir

Requer Python ≥ 3.12 e `parsy` (`pip install -r requirements.txt`). A `pyztrategic` já vem em `src/`.

```bash
git clone --recurse-submodules https://github.com/davidserreira/SDVM-parserG4.git
cd SDVM-parserG4/src
python main.py --analyze ../spec/examples/prime_check                 # métricas, smells e TD (min e €)
python main.py --analyze --salary 48000 ../examples/inventory.sdvm    # TD em euros com outro salário
python main.py --refactor --readability ../examples/statistics.sdvm   # eliminação
python main.py --inject 3 --seed 3 ../spec/examples/factorial         # injeção (reprodutível)
python main.py --verify --inject 6 --seed 3 --stdin 5 ../spec/examples/factorial
python main.py --run ../examples/invalid/type_errors.sdvm             # verificação de tipos (§7.3)
python experiments.py                                                 # tabelas da §6.3 e da §8 (~3 min)
cd ..
python -m unittest discover tests -v                                  # 86 testes
```

Para a análise com o SonarQube (§9), ver a secção "SonarQube no código do projeto" do [`README.md`](README.md).
