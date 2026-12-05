# Projeto SDVM: plano e arquitetura (versão revista)

Esta versão revê o plano anterior com base em duas coisas:

- testes reais do `pyztrategic` sobre a nossa AST;
- os slides da cadeira (`teoricas/BLACKBOARD`: CodeSmells, ProgramRefactoring, TechnicalDebt, SoftwareMetrics, StrategicProgramming).

Já existe um **primeiro esboço** que implementa o plano. Os módulos estão em `src/` e os testes em `tests/`. As decisões marcadas com 🗳️ são para o grupo discutir.

## 0. Tarefas e o que as cobre

| Tarefa (enunciado) | Onde | Estado do esboço |
| :--- | :--- | :--- |
| Parser + AST | `parser_sdvm.py`, `ast_sdvm.py` | feito (15/15 exemplos) |
| Catálogo de smells e refactorings | `smells.py` (`SMELLS`), §3 | 17 smells |
| Refactoring / eliminação de smells | `smells.refactor` (`innermost`) | 8 smells automáticos (7 injetáveis + NB) + 2 de legibilidade (SI: Rename, MN: Name the Constant), ver §3.3 |
| Injeção aleatória de smells (`once_randomTP`) | `strategies_ext.once_randomTP`, `smells.inject` | 7 smells injetáveis |
| Cálculo de Technical Debt | `metrics.technical_debt`, §4 | feito: custos das regras do SonarQube, em minutos e em euros |
| Métricas (LOC, ifs, CC, nº de smells, TD, ...) | `metrics.py`, §5 | feito, com Halstead |
| Mini-interpretador SDVM (validar que o refactoring não muda o comportamento) | `interpreter.py`, §7 | feito (`--run`, `--verify`) |
| Validação (teste de software, tema da cadeira) | `tests/test_sdvm.py`, §7 | 70 testes, cobertura 96% |
| Experiências para o relatório | `experiments.py`, `examples/` | feito (`relatorio.md` §8) |
| SonarQube no código fonte do projeto | `sonar-project.properties`, `.coveragerc` | feito: quality gate OK, 0 issues (`relatorio.md` §9) |

## 1. O `pyztrategic` aplicado à nossa AST (verificado com testes)

A biblioteca foi copiada **sem alterações** de `praticas/TP7` para `src/pyztrategic/`, para que o repositório funcione sozinho. Requer Python ≥ 3.12. Todas as correções estão em `src/strategies_ext.py`.

| Problema | Verificação | Solução no esboço |
| :--- | :--- | :--- |
| Não existe `once_randomTP` (só existe no Ztrategic em Haskell) | confirmado | implementado: recolhe as posições onde o worker tem sucesso e aplica-o numa delas, escolhida uniformemente com um `random.Random(seed)` |
| `noPrimitive(None)` é True, por isso `tup(None)` rebenta (`orelse`, `init`, `cond`, `update` opcionais) | `preorder_iter()` e a navegação direta rebentam; as estratégias `full_*` e `innermost` funcionam porque apanham o erro | `to_sdvm_zipper(ast)` trata `None` como folha |
| **`once_tdTP` e `once_buTP` falham sempre** com esta AST (nas folhas `str`, `down()` devolve None e o erro não é apanhado) | confirmado, mesmo em programas sem `None` | **não usar**; usar `once_randomTP` ou `innermost` |
| `innermost` com um worker que não falha não termina | `RecursionError` | os workers acabam sempre em `case _: fail()` |
| `adhocTP` e `adhocTU` **engolem** `AttributeError`, `ValueError` e `TypeError`, por isso um bug no worker parece "não se aplica" | confirmado | os wrappers `tp`/`tpz`/`tu`/`tuz` convertem esses erros em `WorkerError`, que nenhuma travessia apanha |
| Um worker que devolve `None`, por exemplo um `match` sem `case _`, transforma o programa inteiro em `None` | confirmado | `tp`/`tpz` lançam `WorkerError` |
| `mkNode` reconstrói as dataclasses com `type(node)(*children)` | funciona com todas as classes da AST, listas, `Break` e `Continue` | — |

Convenções:
- `full_tdTP`/`full_buTP` precisam de um worker que nunca falha. É o `adhocTP(idTP, …)` da teórica, aqui `try_tp(tp(w))`.
- `innermost` e `once_randomTP` precisam de um worker que falha. É o `adhocTP(failTP, …)`, aqui `tp(w)`.

## 2. Arquitetura (`src/`)

| Módulo | Responsabilidade |
| :--- | :--- |
| `ast_sdvm.py`, `parser_sdvm.py` | AST e parser (parsy) |
| `pretty_printer.py` | AST → código, com os parênteses mínimos e chavetas contra o dangling else. Garante `parse(pretty(p)) == p` |
| `strategies_ext.py` | `to_sdvm_zipper`, os wrappers `tp`/`tpz`/`tu`/`tuz`, `try_tp`, `first_of`, `once_randomTP`, `n_randomTP`, `ancestors`, `parent` |
| `analysis.py` | `Context`: globais, funções, **tipos** das expressões, `is_pure` (sem chamadas), nomes novos |
| `smells.py` | Catálogo (`SMELLS`) com `detect` (TU), `refactor` (TP) e `inject` (TP aleatória). Funções `detect(p)`, `refactor(p)` e `inject(p, n, rng)` |
| `metrics.py` | Métricas, Halstead, TD e o relatório em texto |
| `interpreter.py` | Mini-interpretador: executa um programa SDVM com a semântica de C. Serve para comparar o que o original, o injetado e o refatorado imprimem |
| `main.py` | CLI (ver abaixo) |

O worker recebe só o nó (`tp`/`tu`) ou o nó e o zipper (`tpz`/`tuz`). O zipper dá acesso ao contexto: a função que contém o nó, o pai, os antepassados. Os smells que dependem de contexto usam a versão com zipper (Unused Variable, Global Mutable State, contadores do `for`, profundidade de aninhamento, tipos).

```
python main.py --all                              # parse dos exemplos da spec
python main.py --pretty   <ficheiro>
python main.py --analyze  <ficheiro> ...          # métricas + smells + TD
python main.py --refactor <ficheiro>              # código limpo + TD antes/depois
python main.py --inject 5 --seed 3 <ficheiro>     # código com 5 smells (reprodutível)
python main.py --compare --inject 6 --seed 3 [--readability] <ficheiro>
                                                  # original / injetado / refatorado
python main.py --run <ficheiro> --stdin "5"       # executa o programa (input = palavras separadas por espaços)
python main.py --verify --inject 6 --seed 3 --readability <ficheiro>   # as versões imprimem o mesmo?
python main.py --refactor --readability <ficheiro> # inclui Rename (SI) e Name the Constant (MN)
python -m unittest discover tests -v              # a partir da raiz do repositório
```

## 3. Catálogo de smells

**Princípio:** um refactoring não muda o comportamento (ProgramRefactoring, slide 5), e a spec manda usar a semântica de C. Por isso, quando a regra depende do tipo ou de efeitos e não há certeza, **não se aplica**.

**Smells automáticos:** a deteção é exatamente "as posições onde o refactoring se aplica". Assim, deteção, eliminação e TD ficam coerentes ("TD removal = refactorings", TechnicalDebt, slide 19), e cada injeção é desfeita pelo refactoring correspondente.

### 3.1 Automáticos (deteção + refactoring + injeção)

| Código | Smell (base teórica) | Refactoring e condição de segurança | Injeção | TD (min, regra SonarQube) |
| :--- | :--- | :--- | :--- | :---: |
| RB | **Redundant Boolean** (hlint, Stinky "redundant boolean check") | `e == true`, `e != false`, `!!e`, `e && true`, `e \|\| false` → `e`; `e == false` → `!e`; `if (c) return true; else return false;` → `return c;`. **Só se `e`/`c` for `bool`** (em C, `2 == true` é falso) | `e` bool → `e == true` ou `!!e` | 5 (S1125) |
| CI | **Collapsible Nested If** (AutoRefactor CollapseIfStatements) | `if (a) { if (b) s }` → `if (a && b) s`. **Só sem `else`** em nenhum dos dois; o printer põe parênteses quando há `\|\|` | `if (a && b) s` → `if (a) { if (b) s }` | 5 (S1066) |
| DC | **Dead Code** (ProgramRefactoring, slide 10; AutoRefactor `if(false)`) | remove instruções depois de `return`/`break`/`continue` num bloco; `if (true) A else B` → `A`; `if (false) A else B` → `B`; remove `while (false)` (dentro ou fora de blocos) | cópia de uma instrução dentro de `if (false) { }` ou depois do `return` final | 5 (S1763) |
| IB | **Identical Branches** (AutoRefactor CommonCodeInIfElse) | `if (c) A else A` (mesmo com chavetas assimétricas `{ A } else A`) → `A`. **Só se `c` não tiver chamadas** | `s` → `if (v > 0) s else s`, com `v` uma variável `int` visível e com valor definido (parâmetro, global declarada antes, declaração com inicializador anterior no bloco, contador do `for`). Nunca envolve declarações (mudaria o âmbito) e não usa `if (true)` (seria também DC) | 15 (S3923) |
| NB | **Nested Block** (SonarQube S1199) | `{ a; { b; c } }` → `{ a; b; c }`, **só se o bloco interior não declarar variáveis** (senão mudava o âmbito). Aparece sobretudo como passo intermédio do IB e do DC | — (não injetável) | 10 (S1199) |
| RA | **Redundant Arithmetic** (Let.hs / ficha de estratégias: `x+0`, `x*1`) | `e + 0`, `e - 0`, `e * 1`, `e / 1` → `e`. **Só se `e` for int/double** (`c + 0` com `c` char imprime 97). `e * 0` → `0` **só com `e` int e sem chamadas** | `e` → `e + 0` ou `e * 1` | 5 (sem regra; como S1125) |
| SA | **Self-Assignment** (variante de dead code; regra comum no SonarQube) | remove `x = x;` (dentro ou fora de blocos) | `x = x;` depois de uma atribuição a `x` | 3 (S1656) |
| UV | **Unused Variable** (variante de dead code) | remove a declaração local nunca lida, **se nunca for escrita e o inicializador não tiver chamadas**; nos outros casos só a reporta. Conservador com shadowing | `int tempN = 0;` no início de uma função (nome novo; os identificadores não podem começar por `_`) | 5 (S1481) |

### 3.2 Estruturais (deteção, entram no diagnóstico e no TD)

Os limiares vêm dos slides de CodeSmells 17–25 (smells em código não-OO). Estão em `smells.py`. 🗳️

| Código | Smell | Regra no esboço | Refactoring da teoria (trabalho futuro) | TD (min, regra SonarQube) |
| :--- | :--- | :--- | :--- | :---: |
| LF | Long Function | NCLOC (pretty) > **40** (slides: ~40–50; o plano antigo usava 30) | Extract Function | 20 (S138) |
| LP | Long Parameter List | ≥ 4 parâmetros | Introduce Parameter Object (não há structs: só reportar) | 20 (S107) |
| DN | Deep Nesting | profundidade de if/while/for > 3 (`else if` não conta como mais um nível) | Extract Function / guard clauses | 10 (S134) |
| GM | Global Mutable State | função escreve numa global (atribuição ou `read`) | Replace Global with Parameter | 20 (S2696) |
| MN | Magic Number | literal fora de {0, 1}; não conta o valor (positivo ou negativo) que inicializa uma declaração (`int max = 100;`, `int min = -100;`) | Name the Constant — **implementado, ver §3.3** | 5 (S109) |
| MS | Magic String | **novo**: a mesma string aparece ≥ 2 vezes | Name the Constant — **impossível**: a linguagem não tem tipo `string`, ver §3.3 | 2 + 2 por repetição (S1192) |
| SI | Short Identifier | nomes de 1 carácter (exceto os contadores do `for`) | **Rename** (padrão `renameDefs`/`renameUses` da teórica) — **implementado, ver §3.3** | 2 (S117) |
| CX | Complex Conditional | **novo** (CodeSmells, slide 16): ≥ 3 operadores `&&`/`\|\|` numa condição | Decompose Conditional | 5 + 1 por operador a mais (S1067) |
| DUP | Duplicated Code | ≥ 3 instruções seguidas iguais em ≥ 2 sítios (sem dupla contagem de janelas sobrepostas) | Extract Function | 15 (S4144) |

Não se aplicam ao SDVM: Feature Envy e Switch Statements, porque não há módulos nem `switch`. Comments e Long Lines precisariam do texto original, porque a AST perde os comentários.

### 3.3 Refactorings de legibilidade: Rename (SI) e Name the Constant (MN)

Implementados em `smells.py` (`si_refactor`, `mn_refactor`). Ao contrário dos 8 automáticos (§3.1), **não fazem parte do `refactor()` por omissão** (`opt_in=True`): mudam o texto do programa de forma mais subjetiva (nomes e constantes) e, por isso, não desfazem as injeções (a propriedade `refactor(inject(p)) == p` continua a valer para os 7 injetáveis). Pedem-se com `refactor(p, readability=True)`, `refactor(p, codes={"SI"})` ou, na linha de comandos, `--refactor --readability`.

| Refactoring | O que faz | Quando **não** se aplica (cautela) |
| :--- | :--- | :--- |
| **Rename** (SI) | `int f(int a) { int x = a + 1; ... }` → `int function(int number) { int number1 = number + 1; ... }`. Renomeia a declaração e todos os usos (`Var`, `Assign`, `IndexAssign`, `Read`, chamadas). O nome novo vem do tipo (`number`, `decimal`, `letter`, `flag`, `values`, `function`) e é sempre um nome que ainda não existe no programa | Contadores do `for` (como na deteção). Local/parâmetro: se o nome é declarado mais de uma vez na função, ou é também global ou função (shadowing). Global/função: se alguma função declara um local ou parâmetro com esse nome |
| **Name the Constant** (MN) | `n * 100` → `n * CONST_100`, com `int CONST_100 = 100;` no topo do programa. Um valor, uma constante (também para `double`: `CONST_2_5`) | Valores (positivos ou negativos) que já inicializam uma declaração (`int max = 100;`, `int min = -100;`) e 0 e 1 |

Limitações, para dizer no relatório:
- Os nomes são **mecânicos**: a ferramenta não sabe o que `100` significa. Num projeto a sério, o programador troca `CONST_100` por `MAX_ITEMS`, o que se faz com `rename_identifier(prog, "CONST_100", "MAX_ITEMS")`.
- **Magic String (MS) não tem refactoring**: o Name the Constant precisaria de uma variável de texto e a linguagem não tem tipo `string` (os tipos são `int`, `double`, `char` e `bool`). Fica só como diagnóstico.
- As constantes são variáveis globais, porque a linguagem não tem `const`. Como só são lidas, não criam Global Mutable State (GM).
- Os testes confirmam com o interpretador que o programa imprime o mesmo antes e depois (§7).

## 4. Technical Debt

Teoria (TechnicalDebt, slides 3–7): **principal** = esforço para refazer (refactoring); **juro** = esforço extra de manutenção enquanto a dívida não é paga. O cálculo concreto segue o SonarQube (o modelo SQALE simplificado):

```
Principal  P   = Σ custo(finding)  +  Σ_{funções com CC > 10} (10 + (CC(f) − 10) × 1) min
Custo dev  C   = NCLOC × 30 min                      (valor por omissão do SonarQube)
TD ratio   TDR = P / C
Rating         A ≤ 5% < B ≤ 10% < C ≤ 20% < D ≤ 50% < E
Em euros       P (min) ÷ 60 × custo de uma hora de trabalho para a empresa (≈ 24,36 €/h)
```

- O NCLOC é medido sobre o código **pretty-printed** (solução "common layout" dos slides de métricas), por isso antes e depois são comparáveis.
- O **juro não é mensurável estaticamente**. Isto deve ser dito no relatório. Uma hipótese de proxy é pesar o custo de cada smell pelo número de chamadas à função onde está (fan-in). 🗳️
- **Os custos por smell são os tempos de remediação das regras equivalentes do SonarQube** (coluna TD em §3.1 e §3.2), lidos no nosso servidor com `api/rules/show`. MS e CX são lineares, como no SonarQube ("linear with offset"); a complexidade segue a regra S1541. RA não tem regra equivalente e usa o tempo do RB; o SonarQube já não cria issues de duplicação, por isso o DUP usa a S4144.
- **Euros** (`metrics.hourly_cost`): salário bruto anual de 34 000 € (mediana de um engenheiro de software em Portugal, 2026) × (1 + 23,75% de TSU + 1% de seguro de acidentes de trabalho) + subsídio de refeição de 10,46 €/dia × 230 dias = 44 821 €/ano, a dividir por 1840 h de trabalho. O salário muda-se com `--salary`. Fontes e sensibilidade no relatório (§6.3).

## 5. Métricas (`metrics.py`)

| Métrica | Definição adotada |
| :--- | :--- |
| LOC / NCLOC | linhas físicas do ficheiro / linhas não vazias do código pretty-printed |
| Contagens | funções, globais, parâmetros, ifs, ciclos (while + for), returns |
| **CC (McCabe)** | `CC = 1 + nº de if/while/for + nº de &&/\|\|` por função. Equivale a `E − N + 2P` no grafo de controlo; conta o curto-circuito, como o SonarQube 🗳️ |
| Aninhamento | profundidade máxima de if/while/for |
| **Halstead** | operadores = símbolos de operação, `=`, `[]` (em leitura e escrita `IndexAssign`), chamadas `f()`, casts e palavras-chave das instruções; operandos = identificadores e literais (distinguindo `CharLit` de `StringLit`). `V = N log₂ n`, `D = (n1/2)·(N2/n2)`, `E = D·V` |
| Smells e TD | contagem por tipo; §4 |

## 6. Estratégias usadas em cada tarefa

| Tarefa | Estratégia | Porquê |
| :--- | :--- | :--- |
| Deteção de smells, métricas | `full_tdTU` + `tu`/`tuz` | recolher e contar é TU; cada worker devolve uma lista |
| Eliminação de smells | **um único `innermost`** com todos os workers (`first_of`), repetido até ao ponto fixo | as regras ativam-se umas às outras (p.ex. `(1+0)+0`, ou IB → DC); uma só passagem com `full_tdTP` deixava casos por tratar |
| Sub-transformações locais (p.ex. remover declarações) | `full_tdTP` + `try_tp` | uma passagem chega |
| Injeção | `once_randomTP` com seed; em cada passo escolhe-se primeiro o tipo de smell (entre os que têm candidatos), depois a posição | mutation testing (StrategicProgramming §4.5); reprodutível |

## 7. Validação

`tests/test_sdvm.py` (unittest, 70 testes, sem dependências extra):

- `parse(pretty(p)) == p` para todos os exemplos, mais o dangling else e os parênteses;
- os bugs nos workers não são engolidos; o `once_randomTP` é reprodutível;
- **salvaguardas de semântica**: `x == true` com `x` int, `c + 0` com `c` char, `f() * 0` e `if (f() > 0) A else A` não são transformados;
- cada smell é detetado (incluindo `DC`/`SA` fora de blocos, `IB` com chavetas assimétricas, `LF`, `DUP` sem sobreposição de janelas e `MN` com literais negativos) e, se for automático, eliminado;
- **propriedade principal**: para cada exemplo e cada seed, o código injetado é válido, tem mais TD que o original e `refactor(inject(p)) == p`. Também verificado à parte com 300 casos (15 exemplos × 20 seeds × 8 injeções), sem falhas;
- CC (`is_prime` = 4, `main` = 2), Halstead (incluindo `IndexAssign` e distinção `char`/`string`) e TD em casos calculados à mão;
- **interpretador** (`Interpreter`): o output esperado dos 15 exemplos e a semântica de C (`-7/2 == -3`, `-7%2 == -1`, overflow de 32 bits incluindo `INT_MIN % -1 == 0`, `char`/`bool` como `int`, curto-circuito, âmbitos, erros de execução, limite de passos);
- **o programa faz o mesmo** (`PreservesBehaviour`): para cada exemplo e cada seed, o original, o injetado, o refatorado e o refatorado com legibilidade imprimem exatamente o mesmo. Verificado também à parte com 900 casos (15 exemplos × 20 seeds × 3 versões, 8 injeções), sem falhas. Os programas "perigosos" (`x == true` com `x` int, `c + 0` com `c` char, `f() * 0`, `if (f() > 0) A else A`) confirmam que as salvaguardas existem por boas razões;
- Rename e Name the Constant (`ReadabilityRefactorings`): casos de aplicação, de não aplicação (shadowing, colisão de nomes, literais negativos em declarações) e idempotência nos 15 exemplos;
- **CLI** (`CLI`): validação de flags incompatíveis com `--inject`, aviso em `--verify` quando a versão original falha e saída de `--compare --readability`.

### 7.1 Escolhas do interpretador (a spec não as define) 🗳️

| Assunto | Escolha | Porquê |
| :--- | :--- | :--- |
| Overflow de `int` | dá a volta nos 32 bits | em C é comportamento indefinido; assim é determinístico |
| Variável sem valor inicial | começa a 0 | em C seria lixo; assim é determinístico |
| `print` | `int` em decimal, `double` como `repr` do Python (`10.0`, `0.75`), `char` como carácter, `bool` como `true`/`false` | a spec não diz o formato; só precisa de ser igual nas versões que se comparam |
| `read` | lê a próxima palavra do input e converte para o tipo da variável | idem |
| `char` | 8 bits, promovido a `int` nas contas | semântica de C |
| Programa que não acaba | erro `StepLimitExceeded` ao fim de 1 000 000 passos | para os testes não bloquearem |
| `char` com ou sem sinal | sem sinal (0–255): `(char) -1 + 0` dá 255 | em C depende do compilador (na maioria tem sinal) |
| Divisão de `double` por zero | erro de execução | em C (IEEE 754) daria `inf`/`nan`; assim o resultado é o mesmo que nos inteiros |
| `break`/`continue` fora de um ciclo | erro de execução (não atravessa chamadas de funções) | em C nem compila |
| Converter `inf`/`nan` para `int`/`char` | erro de execução | em C é indefinido |
| Recursão muito profunda (milhares de chamadas) | erro (`RecursionError`) | limite do Python; não acontece nos exemplos |

Limitação: o interpretador não verifica tipos (não é um compilador). Um programa mal tipado pode correr mesmo que o C o rejeitasse.

## 8. Próximos passos

1. 🗳️ Rever os limiares em grupo. ~~Custos de TD~~ **feitos**: são os tempos das regras equivalentes do SonarQube, e o TD também é dado em euros (§4).
2. ~~**Mini-interpretador SDVM**~~ **feito** (`interpreter.py`, §7), e usado nas experiências do relatório.
3. ~~Refactorings **Rename** (SI) e **Name the Constant** (MN)~~ **feitos** (§3.3). MS é impossível (sem tipo `string`). Faltam os outros refactorings estruturais da teoria: Extract Function (LF, DUP), Decompose Conditional (CX), Replace Global with Parameter (GM).
4. Constant folding com a semântica de C (`-7/2 == -3`, `%` com o sinal do dividendo, nunca dobrar divisões por zero).
5. Ambiente de tipos com âmbito por bloco (hoje é por função e conservador).
6. Linhas nos findings: o parser não guarda posições. Com o parsy dá para usar `.mark()`.
7. ~~Experiências para o relatório~~ **feitas** (`experiments.py`, `relatorio.md` §8). O SonarQube não analisa SDVM, por isso foi usado no código Python do projeto (`relatorio.md` §9).
8. Afinar a injeção: a CI só tem candidatos quando já existe um `&&` sem `else` (1/15 exemplos). ~~O IB só tinha candidatos com parâmetros `int`~~ (melhorado: 10/15).

## 9. Registo de alterações

Para o grupo saber o que mudou em cada contribuição. Mais recente primeiro.

### 2026-12-05 (fecho do trabalho: SonarQube, experiências, relatório)

| Ficheiro | Alteração |
| :--- | :--- |
| `relatorio.md` | **novo**: relatório final |
| `docs/apresentacao.html` | **nova**: apresentação final (17 diapositivos, 15 min, 5 por elemento; notas do orador e vista do apresentador) |
| `sonar-project.properties`, `.coveragerc`, `.gitignore` | **novos**: análise do código do projeto com o SonarQube (com cobertura); a `pyztrategic` fica excluída (código de terceiros) |
| `src/interpreter.py` | **corrigido** (encontrado na revisão e pelo SonarQube): `break`/`continue` fora de um ciclo escapavam como exceção interna do Python e podiam atravessar uma chamada e interromper o ciclo de quem chamou; converter `inf`/`nan` para `int` dava `OverflowError`; `outcome` devolve sempre 3 elementos (code smell S8495 do SonarQube) |
| `src/smells.py` | **novo** smell NB (Nested Block): achata blocos sem declarações, que o IB e o DC deixavam (`{ print(x); }`); a injeção de IB passa a usar qualquer variável `int` com valor definido visível no ponto (de 3/15 para 10/15 exemplos com candidatos). **Custos = tempos das regras equivalentes do SonarQube** (campo `sonar`), com custo linear em MS e CX (`Finding.gap`, `finding_cost`) |
| `src/metrics.py` | complexidade como a regra S1541 (10 min + 1 min por ponto acima de 10); **TD em euros** (`hourly_cost`, `TechnicalDebt.principal_eur`) |
| `src/main.py` | TD em euros no `--analyze`, `--refactor` e `--compare`; opção `--salary` |
| `src/experiments.py` | **novo**: as 6 experiências do relatório (tabelas Markdown, seeds fixas), incluindo o TD em euros por perfil salarial |
| `examples/inventory.sdvm`, `examples/statistics.sdvm` | **novos**: programas com os 9 smells estruturais e com os 7 automáticos, para a demonstração |
| `tests/test_sdvm.py` | de 58 para 70 testes (NB, condição do IB, interpretador, exemplos, experiências, todos os modos da CLI, custos do SonarQube, euros); `INPUTS` passa a vir de `experiments.py`; corrigido o S5863 do SonarQube |
| `README.md` | reescrito para a entrega: o que o trabalho faz, instalação, como testar cada funcionalidade (com output de exemplo), catálogo, modelo de TD, resultados e SonarQube |
| `requirements.txt` | **novo**: dependências (`parsy`) |

### 2026-12-03 (revisão técnica e correções pós-merge)

| Ficheiro | Alteração |
| :--- | :--- |
| `src/smells.py` | **corrigido**: `dc_detect`/`dc_refactor` e `sa_detect`/`sa_refactor` passaram a atuar também sobre instruções isoladas fora de `Block` (ex.: `if (a) if (false) ...;`, `if (a) x = x;`); `ib_refactor` passou a aceitar chavetas assimétricas (`if (c) { s } else s`); `_in_decl_init` evita que literais negativos em declarações (`int min = -100;`) sejam sinalizados como `MN`; `dup_detect` deixou de contar duplamente janelas sobrepostas em blocos duplicados de 4+ instruções |
| `src/metrics.py` | **corrigido**: `halstead_tokens` passou a contabilizar o operador `"[]"` em `IndexAssign` (`a[i] = x;`) e a distinguir `CharLit` de `StringLit` na contagem de operandos distintos `n2` |
| `src/interpreter.py` | **corrigido**: `c_mod` passou a aplicar `wrap_int` diretamente sobre o resto com o sinal do dividendo, corrigindo o caso limite `INT_MIN % -1 == 0` em 32 bits |
| `src/main.py` | **corrigido**: `argparse` rejeita `--inject` combinado com modos incompatíveis ou valores negativos; `compare` e `verify` mostram a contagem real `len(log)` de smells injetados; `verify` emite um aviso quando o programa original termina em erro; `compare` suporta `--readability` |
| `tests/test_sdvm.py` | de 47 para 58 testes: adicionados testes para `DC`/`SA` fora de blocos, `IB` assimétrico, `MN` negativo, `LF`, `DUP` sem sobreposição, Halstead (`IndexAssign` e `CharLit` vs. `StringLit`), `INT_MIN % -1` e validação da CLI |
| `plano_e_arquitetura_do_projeto_sdvm.md` | atualizadas as secções §0, §2, §3.1, §3.2, §3.3, §5, §7 e esta secção |

### 2026-12-02 (branch `alex/interpretador-e-refactorings`)

| Ficheiro | Alteração |
| :--- | :--- |
| `src/interpreter.py` | **novo**: mini-interpretador SDVM (`run`, `outcome`, `same_behaviour`). Semântica e escolhas em §7.1 |
| `src/smells.py` | **novo** `si_refactor` (Rename), `rename_identifier`, `mn_refactor` (Name the Constant); campo `opt_in` em `Smell`; `refactor()` ganhou o parâmetro `readability` (por omissão `False`, por isso o comportamento anterior não muda); `is_magic_number` extraído de `mn_detect` |
| `src/main.py` | novas opções `--run`, `--stdin`, `--verify` e `--readability` |
| `tests/test_sdvm.py` | de 22 para 47 testes: `Interpreter`, `ReadabilityRefactorings`, `PreservesBehaviour` |
| `plano_e_arquitetura_do_projeto_sdvm.md` | tabelas §0, §2, §3.2, nova §3.3, §7, §7.1, §8 e esta secção |
| `README.md` | secção "Como usar" |

Nada do que existia foi removido: os 22 testes anteriores passam sem alterações.