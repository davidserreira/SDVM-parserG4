# SDVM-parserG4: smells, refactoring e Technical Debt para a linguagem SDVM

Trabalho prático de **Manutenção e Evolução de Software** (Mestrado em Engenharia Informática, Universidade do Minho,
2026/27). **Grupo 4:** David Serreira, Francisco Maia, Alexandre Correia.

Uma ferramenta, escrita em Python com **programação estratégica** (`pyztrategic`), que para programas escritos na
linguagem SDVM:

1. faz o **parsing** para uma AST e volta a gerar o código (*pretty-printer*);
2. **deteta 17 smells** de um catálogo próprio e **conta-os**;
3. **elimina-os** com refactorings que **não mudam o comportamento** do programa;
4. **injeta smells ao acaso** com um `once_randomTP` (como o do Ztrategic), de forma reprodutível;
5. calcula **métricas de código** (LOC, ifs, complexidade ciclomática, aninhamento, Halstead, nº de smells);
6. calcula o **Technical Debt** com os tempos de correção do **SonarQube**, em **minutos e em euros**;
7. **executa** os programas num mini-interpretador, para provar que o refactoring não muda o output.

Além disso, analisámos o **código Python do próprio projeto com o SonarQube** (quality gate aprovado, 0 issues,
96% de cobertura).

| Documento | Conteúdo |
| :--- | :--- |
| Este README | o que o trabalho faz, como instalar e **como testar tudo** |
| [`relatorio.md`](relatorio.md) | relatório completo: decisões, catálogo, modelo de TD, resultados das experiências, SonarQube |
| [`plano_e_arquitetura_do_projeto_sdvm.md`](plano_e_arquitetura_do_projeto_sdvm.md) | desenho de cada módulo e registo de alterações |

A especificação da linguagem (gramática e exemplos) **não é nossa**: vem do repositório da turma
[sooraia/SDVM-lang](https://github.com/sooraia/SDVM-lang) e está incluída como submódulo em `spec/`.

---

## Índice

1. [Instalação](#1-instalação)
2. [Como testar (passo a passo)](#2-como-testar-passo-a-passo)
3. [Catálogo de smells](#3-catálogo-de-smells)
4. [Technical Debt: como o definimos](#4-technical-debt-como-o-definimos)
5. [Como está feito](#5-como-está-feito)
6. [Resultados principais](#6-resultados-principais)
7. [SonarQube no código do projeto](#7-sonarqube-no-código-do-projeto)
8. [Limitações](#8-limitações)
9. [Organização do repositório](#9-organização-do-repositório)

---

## 1. Instalação

Requer **Python 3.12 ou superior** e a biblioteca [`parsy`](https://pypi.org/project/parsy/). A `pyztrategic`
(da ficha TP7) já vem incluída em `src/pyztrategic/`, sem alterações.

```bash
git clone --recurse-submodules https://github.com/davidserreira/SDVM-parserG4.git
cd SDVM-parserG4

python -m venv .venv
# Windows (PowerShell):  .venv\Scripts\Activate.ps1
# Linux / macOS:         source .venv/bin/activate

pip install -r requirements.txt
```

O `--recurse-submodules` traz a gramática e os exemplos da turma para `spec/`. Se a pasta `spec/` ficar vazia:

```bash
git submodule update --init
```

---

## 2. Como testar (passo a passo)

> Os testes correm-se **a partir da raiz** do repositório; os outros comandos **a partir de `src/`**.
> `python main.py --help` mostra todas as opções.

### 2.1 Testes automáticos

```bash
python -m unittest discover tests -v
```

Devem passar os **70 testes** (cerca de 35 s). Cobrem o parser, o pretty-printer, cada smell (deteção, refactoring e
injeção), as salvaguardas de semântica, as métricas, o TD, o interpretador, as experiências e todos os modos da linha
de comandos.

### 2.2 Parser e AST

```bash
cd src
python main.py --all                              # reconhece os exemplos da spec?
python main.py ../spec/examples/factorial         # imprime a AST
python main.py --pretty ../spec/examples/factorial   # volta a gerar o código a partir da AST
```

O `--all` termina com `15/15 exemplos reconhecidos`.

### 2.3 Métricas, smells e Technical Debt

```bash
python main.py --analyze ../spec/examples/prime_check
```

```
Tamanho: LOC 31, NCLOC 23, 2 funções, 0 globais
Halstead: n1=14 n2=7 N1=22 N2=24 V=202.0 D=24.0 E=4849.1

função               NCLOC  par  ifs  ciclos   CC  aninh       V
is_prime                13    1    2       1    4      2   121.1
main                    10    0    1       0    2      1    53.8

Smells (1):
  MN  Magic Number x1 = 5 min (5 min cada, SonarQube S109)
        [is_prime] 2

Technical Debt: 5 min (0.1 h, 2.03 €) = 5 smells + 0 complexidade | TD ratio 0.7% | rating A
```

Para ver muitos smells de uma vez, use os programas que escrevemos de propósito com smells:

```bash
python main.py --analyze ../examples/statistics.sdvm   # os smells automáticos
python main.py --analyze ../examples/inventory.sdvm    # os smells estruturais
```

### 2.4 Eliminação de smells (refactoring)

```bash
python main.py --refactor ../examples/statistics.sdvm                 # refactorings automáticos
python main.py --refactor --readability ../examples/statistics.sdvm   # + Rename e Name the Constant
python main.py --compare --readability ../examples/statistics.sdvm    # tabela antes / depois
```

```
versão           NCLOC   CC  smells  TD (min)   TD (€)   ratio  rating
original            43   11      14        78    31.67    6.0%       B
refatorado          30    9       3        15     6.09    1.7%       A
refat. + legib.     32    9       0         0     0.00    0.0%       A
```

### 2.5 Injeção aleatória de smells

```bash
python main.py --inject 3 --seed 3 ../spec/examples/factorial
```

```
// 3 smells injetados (seed 3): RB (Redundant Boolean), RA (Redundant Arithmetic), DC (Dead Code)
int factorial(int n) {
    if (!!(n * 1 <= 1)) {
        return 1;
    }
    ...
    return 0;
    print(factorial(value));
}
```

A mesma seed dá sempre o mesmo resultado. O `--compare` mostra as métricas das três versões: o refatorado volta a ser
igual ao original.

```bash
python main.py --compare --inject 4 --seed 2 ../spec/examples/factorial
```

```
versão           NCLOC   CC  smells  TD (min)   TD (€)   ratio  rating
original            12    3       1         2     0.81    0.6%       A
injetado (4)        18    5       5        32    12.99    5.9%       B
refatorado          12    3       1         2     0.81    0.6%       A
```

### 2.6 O comportamento mantém-se? (interpretador)

```bash
python main.py --run ../spec/examples/factorial --stdin 5          # executa: imprime 120
python main.py --verify --inject 6 --seed 3 --readability --stdin 5 ../spec/examples/factorial
```

```
original                  igual     1 linhas impressas, main devolveu 0
injetado (6)              igual     1 linhas impressas, main devolveu 0
refatorado                igual     1 linhas impressas, main devolveu 0
refatorado + legibilidade igual     1 linhas impressas, main devolveu 0
```

### 2.7 Technical Debt em euros com outro salário

```bash
python main.py --analyze --salary 48000 ../examples/statistics.sdvm   # sénior: 44.01 € em vez de 31.67 €
```

### 2.8 Experiências do relatório

```bash
python experiments.py                    # todas as tabelas do relatório (cerca de 3 min)
python experiments.py --only injection   # só uma: metrics, handwritten, salaries, injection, per_smell, timeline
```

As seeds são fixas: correr de novo dá exatamente os mesmos números que estão no [relatório](relatorio.md#8-resultados-experimentais).

---

## 3. Catálogo de smells

17 smells em três grupos. O custo é o tempo de correção da regra equivalente do SonarQube.

**Eliminados automaticamente.** A deteção coincide com as posições onde o refactoring se aplica. Todos menos o NB
também se injetam: cada injeção é a inversa do refactoring.

| Código | Smell | Refactoring | SonarQube | Custo |
| :--- | :--- | :--- | :--- | ---: |
| RB | Redundant Boolean | `e == true`, `!!e`, `if (c) return true; else return false;` → forma simples (só se `e` for `bool`) | S1125 | 5 min |
| CI | Collapsible Nested If | `if (a) { if (b) s }` → `if (a && b) s` | S1066 | 5 min |
| DC | Dead Code | remove código depois de `return`/`break`/`continue`, `if (false)`, `while (false)` | S1763 | 5 min |
| IB | Identical Branches | `if (c) A else A` → `A` (se `c` não tiver chamadas) | S3923 | 15 min |
| NB | Nested Block | `{ a; { b } }` → `{ a; b }` (se o bloco interior não declarar variáveis) | S1199 | 10 min |
| RA | Redundant Arithmetic | `e + 0`, `e - 0`, `e * 1`, `e / 1` → `e` (`e` int ou double); `e * 0` → `0` (`e` int, sem chamadas) | (como S1125) | 5 min |
| SA | Self-Assignment | remove `x = x;` | S1656 | 3 min |
| UV | Unused Variable | remove a variável local que nunca é lida | S1481 | 5 min |

**Só diagnóstico.** Entram no TD; o refactoring indicado exige decisões de desenho e fica manual.

| Código | Smell | Limiar | Refactoring indicado | SonarQube | Custo |
| :--- | :--- | :--- | :--- | :--- | ---: |
| LF | Long Function | mais de 40 NCLOC | Extract Function | S138 | 20 min |
| LP | Long Parameter List | 4 ou mais parâmetros | Introduce Parameter Object | S107 | 20 min |
| DN | Deep Nesting | mais de 3 níveis | Extract Function | S134 | 10 min |
| GM | Global Mutable State | função que escreve numa global | Replace Global with Parameter | S2696 | 20 min |
| MS | Magic String | a mesma string 2 ou mais vezes | (o SDVM não tem tipo `string`) | S1192 | 2 + 2 por repetição |
| CX | Complex Conditional | 3 ou mais `&&`/`\|\|` | Decompose Conditional | S1067 | 5 + 1 por operador acima de 2 |
| DUP | Duplicated Code | 3 instruções iguais em 2 sítios | Extract Function | S4144 | 15 min |

**Refactoring opcional** (`--readability`), porque os nomes gerados são mecânicos:

| Código | Smell | Refactoring | SonarQube | Custo |
| :--- | :--- | :--- | :--- | ---: |
| SI | Short Identifier | **Rename**: `int f(int a)` → `int function(int number)`, em todos os usos | S117 | 2 min |
| MN | Magic Number | **Name the Constant**: `n * 100` → `n * CONST_100` (exceto 0 e 1) | S109 | 5 min |

**Salvaguardas.** A spec segue a semântica de C, por isso um refactoring só se aplica quando é seguro. Por exemplo,
`e == true` → `e` não se aplica se `e` for `int` (em C, `2 == true` é falso), e `c + 0` → `c` não se aplica se `c` for
`char` (`print(c + 0)` imprime 97). Na dúvida, não se aplica. Pormenores no [relatório, §4](relatorio.md#4-catálogo-de-smells-e-refactorings).

---

## 4. Technical Debt: como o definimos

"Quanto tempo leva um engenheiro de software a corrigir um smell?" Usamos o tempo que o **SonarQube** atribui à regra
equivalente (tabelas acima) e o mesmo modelo de TD do SonarQube:

```
Principal       = Σ custo dos smells + custo da complexidade
                  (complexidade: cada função com CC > 10 custa 10 min + 1 min por ponto acima de 10, regra S1541)
Custo de escrita = NCLOC × 30 min
TD ratio        = Principal ÷ Custo de escrita
Rating          A ≤ 5%  <  B ≤ 10%  <  C ≤ 20%  <  D ≤ 50%  <  E
```

**Em euros**, a partir do custo de uma hora de um engenheiro de software para a empresa, em Portugal:

| | Valor |
| :--- | ---: |
| Salário bruto anual mediano (14 meses) | 34 000 € |
| + TSU da empresa (23,75%), seguro de acidentes (1%), subsídio de refeição (10,46 €/dia × 230 dias) | 44 821 € por ano |
| ÷ 1 840 horas de trabalho por ano (230 dias × 8 h) | **24,36 € por hora** |

Assim, os 78 minutos de dívida do `statistics.sdvm` custam 31,67 €. O salário muda-se com `--salary`; o rácio e o
rating não dependem dele. Fontes e análise de sensibilidade no [relatório, §6.3](relatorio.md#63-de-minutos-para-euros).

---

## 5. Como está feito

```
código SDVM ──► parser ──► AST ──► estratégias (pyztrategic) ──► métricas e TD
                                    · deteção    full_tdTU        código (pretty-printer)
                                    · eliminação innermost        execução (interpretador)
                                    · injeção    once_randomTP
```

| Ficheiro (`src/`) | Responsabilidade |
| :--- | :--- |
| `parser_sdvm.py` | parser de combinadores (`parsy`), uma regra por produção da gramática |
| `ast_sdvm.py` | AST em 42 dataclasses (igualdade estrutural: dois programas comparam-se com `==`) |
| `pretty_printer.py` | AST → código, com os parênteses mínimos (`parse(pretty(p)) == p`) |
| `analysis.py` | tipo de cada expressão, se tem chamadas, nomes livres (usado pelas salvaguardas) |
| `strategies_ext.py` | o nosso `once_randomTP` e correções a armadilhas da `pyztrategic` com a nossa AST |
| `smells.py` | o catálogo: deteção, refactoring e injeção de cada smell |
| `metrics.py` | métricas, Technical Debt e conversão para euros |
| `interpreter.py` | mini-interpretador com a semântica de C (inteiros de 32 bits, divisão de C, curto-circuito) |
| `experiments.py` | experiências do relatório, com seeds fixas |
| `main.py` | linha de comandos |

**Programação estratégica.** A deteção usa `full_tdTU` (percorre a árvore e recolhe os findings); a eliminação usa
`innermost` (os refactorings ativam-se uns aos outros, por isso repete-se até ao ponto fixo); a injeção usa um
`once_randomTP` nosso, que recolhe as posições onde a transformação se aplica e escolhe uma com
`random.Random(seed)`.

---

## 6. Resultados principais

| Experiência | Resultado |
| :--- | :--- |
| `refactor(inject(p)) == p`: 15 programas da spec × 10 seeds × N = 0, 2, …, 10 smells (900 casos) | **100%** |
| Mesmo output no original, no injetado e no refatorado (os mesmos 900 casos) | **100%** |
| Um smell de cada tipo injetado: detetado, eliminado e com o mesmo output (760 casos) | **100%** |
| TD médio dos exemplos da spec, sem injeção → com 10 smells injetados | 8 → 84 min (3,36 → 34,10 €) |
| `statistics.sdvm`: original → refatorado → com legibilidade | 78 → 15 → 0 min, rating B → A |

Tabelas completas no [relatório, §8](relatorio.md#8-resultados-experimentais).

---

## 7. SonarQube no código do projeto

O SonarQube não analisa SDVM, por isso aplicámo-lo ao código Python do projeto (perfil e quality gate *Sonar way*):

| | Antes | Depois |
| :--- | ---: | ---: |
| Quality gate | falha | **aprovado** |
| Bugs · code smells | 1 · 1 | **0 · 0** |
| Cobertura | 90,4% | **95,9%** |
| Technical Debt | 10 min | **0 min** |

O bug era um teste cuja asserção comparava a mesma expressão dos dois lados, ou seja, nunca podia falhar (S5863).

**Para repetir a análise** (Docker; a partir da raiz do repositório):

```bash
docker run -d --name sonarqube -p 9001:9000 sonarqube:community
# em http://localhost:9001 criar o projeto "sdvm-parser" e gerar um token

pip install coverage
coverage run -m unittest discover tests && coverage xml      # gera coverage.xml (ver .coveragerc)

# PowerShell: substituir "\" no fim das linhas por "`"
docker run --rm -e SONAR_HOST_URL="http://host.docker.internal:9001" -e SONAR_TOKEN="<token>" \
  -v "$(pwd):/usr/src" sonarsource/sonar-scanner-cli         # lê sonar-project.properties
```

A configuração está em [`sonar-project.properties`](sonar-project.properties); a `pyztrategic` fica excluída por ser
código da UC. O token nunca fica no repositório.

---

## 8. Limitações

- Os refactorings estruturais (Extract Function, Decompose Conditional, Replace Global with Parameter) ficam por
  implementar: exigem decidir nomes e parâmetros.
- O juro do TD (o custo de não corrigir) não é medido.
- Os tempos de correção são os do SonarQube para Java e Python, não para SDVM; o custo em euros é um limite inferior.
- Os findings indicam a função, mas não a linha: o parser não guarda posições.
- O interpretador não verifica tipos.

Ver o [relatório, §10](relatorio.md#10-limitações-e-trabalho-futuro).

---

## 9. Organização do repositório

```
SDVM-parserG4/
├── spec/                  ← submódulo: gramática e exemplos da turma (não editar)
├── extensions/            ← extensões do grupo à gramática (nenhuma, por agora)
├── examples/              ← statistics.sdvm e inventory.sdvm: programas com smells escritos por nós
├── src/                   ← código (ver §5); src/pyztrategic é a biblioteca da UC
├── tests/test_sdvm.py     ← 70 testes (unittest)
├── docs/                  ← apresentação
├── relatorio.md           ← relatório final
├── plano_e_arquitetura_do_projeto_sdvm.md
├── requirements.txt
└── sonar-project.properties, .coveragerc   ← análise com o SonarQube
```

**Regras do grupo:** nunca editar `spec/` (alterações à gramática vão para `extensions/GRAMMAR-EXT.md`); trabalhar em
branches e juntar ao `main` por Pull Request; commits separados para a gramática e para o parser.

**Atualizar a spec da turma** (é uma decisão do grupo, não automática):

```bash
git submodule update --remote spec
git -C spec log --oneline -5       # ver o que mudou
git commit -am "spec: atualiza para <commit>"
```

Os outros elementos, depois de `git pull`, correm `git submodule update`. Propostas de alteração à gramática da turma
vão como *issue* em [sooraia/SDVM-lang](https://github.com/sooraia/SDVM-lang/issues).
