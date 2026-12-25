# Proposta de menus e ligações

**Aprovada pelo André em 2026-12-25, 19h21 (horário de São Paulo): "Proposta inteira".** Vale tudo o que está aqui: grupos, ligações, telas juntas e nomes. Os PRs ficam prontos e testados, mas só entram no `main` depois que o Mac medir o antes (AND-146), para a medição sair com os menus de hoje. O levantamento está em [`mapa-de-telas.md`](mapa-de-telas.md).

## O problema em números

- 23 itens numa lista só, sem grupo, mais Operations e Settings.
- Coisas da mesma tarefa ficam longe uma da outra, ou aparecem em dobro.
- 6 áreas não levam a nenhuma outra: `Benchmarks`, `Data Sets`, `Judge Calibration`, `Lineage`, `Runs`, `Vector Space`.
- 5 áreas só se alcançam pelo menu: `AI Gateway`, `Judge Calibration`, `Sandboxes`, `Sweeps`, `Vector Space`.
- A tela de uma run mostra dataset, sweep e modelo, mas desligados, com o aviso "Available in a later release". As três telas já existem.

### Grupos espalhados ou repetidos

| Assunto | Onde está hoje |
|---|---|
| Treino | `Runs`, `Sweeps` e `Training`, que tem abas de runs e de sweeps próprias e não leva às outras duas |
| Drift | `Drift` e o painel "Drift Observatory" dentro de `Vector Space` |
| Linhagem | `Lineage` e a aba "Lineage DAG" de `Models` |
| Placar de modelos | `Benchmarks` e a aba "Leaderboard" de `Models` |
| Chat de teste | `Playground` e a aba "Playground SSE" de `AI Gateway` |
| Avisos | `Alerts` no menu; as regras e a avaliação online que os geram ficam em `Annotations` |
| Comparar experimentos | `Experiments` e `Blind Comparison`, que só lê experimentos |
| Conjuntos de dados | `Datasets` (casos de avaliação) e `Data Sets` (arquivos de treino), com nomes quase iguais |

## Antes e depois

**Antes**, uma lista só, nesta ordem: Overview, Traces, Sessions, Prompts, Playground, Datasets, Data Sets, Experiments, Blind Comparison, Judge Calibration, Runs, Sweeps, Training, Models, Lineage, Benchmarks, Sandboxes, Vector Space, Drift, Safety & OWASP, AI Gateway, Annotations, Alerts.

**Depois**, a Overview e 5 grupos:

| Grupo | Itens |
|---|---|
| (sem grupo) | Overview |
| **Observe** | Traces, Alerts & rules, Drift, Vector space |
| **Build** | Prompts, Playground, AI Gateway |
| **Evaluate** | Golden datasets, Experiments, Annotations, Judge calibration, Safety, Sandboxes |
| **Models** | Training, Data files, Model registry, Benchmarks, Lineage |
| **System** | Operations, Settings |

São 19 itens no lugar de 23, sem contar Operations e Settings, que já existiam. A ordem dos grupos segue o trabalho: ver o que aconteceu, construir, avaliar, treinar.

### O que cada junção faz

| Item novo | Junta | Como fica |
|---|---|---|
| Traces | Traces, Sessions | abas "Traces" e "Sessions" |
| Alerts & rules | Alerts e as regras, a avaliação online e as entregas de webhook hoje em Annotations | abas "Alerts", "Rules", "Online evals"; Annotations fica só com a fila de revisão |
| Drift | Drift e o painel de drift de Vector Space | aba "Embeddings"; Vector Space fica com a projeção e as lacunas |
| Experiments | Experiments, Blind Comparison | aba "Blind comparison" |
| Training | Training, Runs, Sweeps | abas "Runs", "Sweeps", "Live curves", "Classic ML" |
| Golden datasets, Data files | nada, só o nome | acaba a dúvida entre `Datasets` e `Data Sets` |
| Model registry | nada | as abas "Lineage DAG" e "Leaderboard" continuam e levam à tela completa |
| AI Gateway | nada | "Playground SSE" vira um link para o Playground já na rota escolhida |

Os endereços de hoje continuam valendo: os que mudarem redirecionam. Os nomes ficam em inglês, como o resto da interface.

## Ligações novas

Todas usam dados que a API já devolve, menos onde está dito.

| De | Para | Por quê |
|---|---|---|
| Run | arquivo de dados, sweep e modelo | hoje aparecem desligados |
| Curva em Training | página da run | hoje a curva não leva ao detalhe |
| Resultado de benchmark | versão do modelo e dataset | o benchmark já guarda os dois |
| Calibração do juiz | dataset e versão usados | a calibração já guarda os dois |
| Experimento, Annotations | calibração do juiz que deu a nota | mostra se dá para confiar na nota |
| Prompt | experimentos que o usaram | precisa de um filtro novo na API |
| Arquivo de dados | runs que o usaram | precisa de um filtro novo na API |
| Lineage | cada nó abre sua run, modelo ou dado | hoje o grafo é um beco |
| Trace do gateway | registro no gateway | hoje só existe a volta |
| Trace de agente | execução no sandbox | hoje só existe a volta |
| Lacuna em Vector Space | criar caso em Golden datasets | é o passo seguinte natural |
| Overview | traces já filtrados por modelo e por erro | a tela inicial não leva a lugar nenhum |

## 8 percursos comuns

Cliques contados a partir da tela de origem. "Sem link" quer dizer voltar ao menu e procurar de novo.

| Percurso | Hoje | Depois |
|---|---|---|
| Da run ao modelo que ela gerou | sem link (desligado) | 1 |
| Da run ao sweep de origem | sem link (desligado) | 1 |
| Da curva de treino à página da run | sem link | 1 |
| Do resultado de benchmark à versão do modelo | sem link | 1 |
| Da calibração do juiz ao dataset usado | sem link | 1 |
| Do prompt aos experimentos que o usaram | sem link | 1 |
| Do alerta ao trace que o disparou | 1 | 1 |
| Da tarefa no sandbox ao trace | 1 | 1 |

## Em que ordem

1. **Agrupar.** Só o menu ganha títulos e ordem. Nenhum endereço muda e é fácil desfazer.
2. **Ligar.** As ligações da tabela, começando pelas três desligadas na run.
3. **Juntar.** As abas novas, com redirecionamento dos endereços antigos.
4. **Nomes e idioma.** Itens do menu com o mesmo nome do título da tela, e os trechos em português da interface em inglês.

**Como ficou no código.** O menu mora em `apps/web/src/lib/nav.ts`. As abas são links: cada tela juntada mantém o endereço que tinha (`/sessions`, `/sweeps`, `/training`, `/blind-comparisons`). Mudaram de endereço só as entregas de webhook de uma regra (`/annotations/rules/…` leva a `/alerts/rules/…`) e a aba de sweeps do treino (`/training?tab=sweeps` leva a `/sweeps?view=explore`), as duas com redirecionamento. São novos `/alerts/rules`, `/alerts/online-evals` e `/drift/embeddings`. Os testes `nav.test.ts` e `e2e/nav.spec.ts` garantem que toda tela pertence a um item só, que o nome do menu aparece na tela e que os endereços antigos abrem.

**As ligações no código.** Os endereços de cada tipo de registro ficam em `apps/web/src/lib/entity-links.ts`, então uma run, uma versão de modelo ou um dataset abre sempre no mesmo lugar. Um registro que o servidor não reconhece (um dataset externo, uma run apagada) aparece como texto, sem um link que daria em erro.

| Contagem de `make ui-map` | Antes | Menus | Menus e ligações |
|---|---|---|---|
| Itens no menu, sem contar System | 23 | 19 | 19 |
| Ligações entre áreas | 37 | 33 | 59 |
| Áreas sem saída | 6 | 4 | 0 |
| Áreas a que só se chega pelo menu | 5 | 3 | 0 |

A segunda coluna perde ligações porque telas que se ligavam passaram a ser a mesma área.

O que mudou em relação ao plano:

- **Filtros na API:** além dos dois previstos (experimentos por prompt, runs por versão de arquivo), os traces ganharam o filtro por modelo, que a Overview usa.
- **Trace do gateway:** a chamada grava no trace o número do seu registro no log. Traces de antes da mudança não têm esse número e ficam sem o link.
- **"Playground SSE":** virou um link para o Playground, e cada rota A/B abre os seus modelos lado a lado. O Playground só chama modelos locais, então a tela não testa mais um provedor pago; a API do gateway continua aceitando.

Cada percurso tem um teste de clique em `apps/web/e2e/links.spec.ts`.

**O idioma.** A interface ficou toda em inglês: AI Gateway, Vector space, Safety, membros e o selo de fixture própria tinham textos em português. `apps/web/src/lib/ui-language.test.ts` lê os textos das telas e falha se um voltar. Documentação, comentários e testes continuam em português.

Cada passo é um PR, com a contagem de `make ui-map` antes e depois.

**Escolha do André:** a proposta inteira. A outra opção era só agrupar e ligar, sem juntar telas.
