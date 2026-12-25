# Auditoria final do Ciclo 9 (Z1) — 2026-12-25

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, relatório · lanes: auditoria`

**Situação: concluída.** A leitura e as correções foram feitas na nuvem enquanto o fine-tune esperava o modelo base. A V1
(AND-116) terminou no Mac em 25/12, e as provas dela foram lidas contra a lista que esta auditoria deixou (última seção).

Escopo: o Ciclo 9 como está no `main` em `f302b96`: S1 (#65), B1 (#64), T1 (#62), H1 (#66), M0 (#63), A1 (#73), G1 (#72),
L1 (#82) e a parte já feita da V1 (#96). Os PRs #97 e #103 (bibliotecas) e #99 (dados simulados) entram só no que sobrou
deles. O que a auditoria do Ciclo 10 já achou (PR #115, Z-01 a Z-18) não se repete aqui.

## Resumo

**0 CRITICAL. 1 HIGH, corrigido no PR #117.** Mais 5 MEDIUM, todas corrigidas (PRs #117, #118 e #119), e 9 LOW: 7
resolvidas e 2 com proposta de "não faremos". Nada CRITICAL, HIGH ou MEDIUM está aberto.

| Frente | CRITICAL | HIGH | MEDIUM | LOW |
|---|---|---|---|---|
| `serve-version`, que roda `ollama create` no host (S1) | 0 | 0 | 2 | 1 |
| Alias no gateway e avaliação da versão (G1, A1) | 0 | 1 | 1 | 5 |
| Simulado fora do modo demo (B1, L1, benchmarks) | 0 | 0 | 2 | 1 |
| Fine-tune, telemetria e Ollama nativo (T1, H1, M0) | 0 | 0 | 0 | 2 |

## Como foi verificado, e o que não foi

- Leitura do código atual das três frentes que a issue pede e das fases T1, H1, M0, B1 e L1.
- O HIGH foi reproduzido no `main` pela API, com um servidor de modelos de mentira: depois de recriar a tag, o gateway
  respondia 200 com a versão e o digest antigos. A avaliação também terminava como `completed`.
- Os testes novos do #117 e do #118 foram rodados no código anterior e falharam. Os do #119 cobrem um padrão de tela e uma
  recusa que não existiam.
- Rodaram aqui, em SQLite, as suítes do gateway, do serving, da avaliação e dos benchmarks, as do `serve-version` no SDK e o
  Vitest inteiro (955). A prova final é o CI de cada PR.
- Num **Ollama real**, no Mac: o 409 da tag recriada, as recusas do `serve-version` e o formulário novo de benchmarks (última
  seção). Li o relatório, a saída, as capturas e o código do roteiro; não repeti a execução.
- **Ficou só na documentação do Ollama e nos testes:** a recusa de tag feita de modelo de nuvem (`remote_host`, A9-04). Provar
  no Mac pediria uma conta na nuvem do Ollama.
- **Ficou só nos testes:** a avaliação que falha com o motivo quando a tag mudou. No Mac foi provado o caminho do gateway, que
  usa a mesma checagem.
- Não houve um segundo revisor independente.

## Conferência do plano

| Tarefa | Issue | Critério do plano | Situação no `main` |
|---|---|---|---|
| S1 | AND-108 | versão ligada à tag, alias resolve, tag inexistente dá erro, isolamento e papéis | atendido; o comando sobrescrevia tag alheia e podia baixar o modelo base (A9-02, A9-03), corrigido |
| B1 | AND-109 | fixtures reais com `simulated=false` e rótulo próprio | atendido; a tela ainda abria na simulação (A9-05), corrigido |
| T1 | AND-110 | métricas, artefato e linhagem com `mlx_lm` falso; sem o extra, erro claro | atendido; treino real no Mac com 150 iterações (#131) |
| H1 | AND-111 | telemetria sem `sudo`, backend visível no run | atendido; saída real do `ioreg` do M5 Pro gravada como teste (#96) |
| M0 | AND-112 | Ollama nativo no Mac sem abrir egress; Linux igual | atendido; provado no Mac (100% GPU) |
| A1 | AND-113 | avaliação `simulated=false` ligada à versão; sem `serving`, 409 | atendido; podia dar a nota de outros pesos à versão (A9-01), corrigido |
| G1 | AND-114 | mover o alias troca o destino na próxima requisição; sem fallback | atendido e provado no Mac com dois modelos; a tag recriada era o caso que faltava (A9-01), corrigido |
| L1 | AND-115 | Vitest, Playwright e axe; campo ausente como "—" | atendido; 28 verificações com dados reais e axe no Mac (#139) |
| V1 | AND-116 | laço inteiro no Mac | atendido; AND-116 fechada (última seção) |

## As frentes que a issue pede

| Frente | Resultado |
|---|---|
| `ollama create` no host | Sem injeção: a tag e o Modelfile são validados, o comando não passa por shell, e o zip não sai da pasta nem traz links. O servidor continua sem criar modelo. O problema era o efeito no Ollama do Mac: A9-02, A9-03 e A9-04 |
| Alias no gateway | A troca do alias vale na próxima chamada, não há fallback nem provedor pago, e projetos não se cruzam. Faltava conferir se a tag ainda tinha os mesmos pesos: A9-01 |
| Simulado fora do modo demo | A avaliação de versão nunca simula sem `demo: true`. O que sobrou depois do #99 estava em benchmarks: A9-05 e A9-06. O Z-05 do Ciclo 10 (sandbox `docker` pela API) foi corrigido lá (#121) |

## Corrigido

| ID | Sev. | Achado | Correção |
|---|---|---|---|
| A9-01 | HIGH | Uma tag do Ollama é só um nome. Se ela fosse recriada com outros pesos, `matrix/<modelo>@champion` chamava o modelo novo e dizia versão e digest antigos, e o benchmark e o experimento davam a nota dele à versão antiga. Acontece com `--tag` repetida entre versões e com modelos de mesmo nome em dois projetos, porque a tag padrão só leva o nome e a versão. O laço inteiro existe para dizer qual modelo é melhor, e a resposta sairia errada sem aviso. O cache de respostas também guardava o texto dos pesos antigos. | #117: o digest da ligação é comparado na resolução do gateway e no começo da avaliação; diferente, responde 409 `model_version_changed`, ou a execução falha com o motivo. O digest entra na chave do cache |
| A9-02 | MEDIUM | O `serve-version` rodava `ollama create` por cima de qualquer tag existente: a de outro projeto, ou a do juiz, com `--tag qwen2.5:7b`. É a origem mais provável do A9-01. | #118: recusa a tag que não é a da versão; sobrescrever pede `--replace` |
| A9-03 | MEDIUM | O fine-tune com MLX grava como base um nome do Hugging Face ou uma pasta. O `serve-version` usava isso no `FROM`, e o Ollama tentava baixar o que não tinha, contra a regra de só baixar com o OK do André. | #118: o modelo base precisa estar instalado; usa o primeiro que estiver, e senão para e pede `--base` |
| A9-04 | MEDIUM | Uma tag criada a partir de um modelo de nuvem do Ollama tem nome comum, e a checagem olhava só o nome. Os prompts sairiam do Mac. No SDK, `x-cloud:latest` e `X-Cloud` também passavam. | #117 e #118: recusada pelo `remote_host` que o Ollama informa, e pelo nome em qualquer caixa |
| A9-05 | MEDIUM | A tela **Launch Benchmark** abria no simulador, com modelos que não existem no Mac, e o motor real caía para a simulação se "Require real engine" ficasse desmarcada. As opções vLLM e HTTP eram sempre recusadas pela API. | #119: abre no motor real e nunca cai para a simulação; "Demo" é uma escolha com nome próprio |
| A9-06 | MEDIUM | Os backends `http` e `vllm` da API dão nota pelo hash da resposta. O resultado saía rotulado, mas ninguém tinha pedido uma simulação. | #119: 422 sem `allow_simulation: true` |
| A9-07 | LOW | A avaliação de versão aceitava até 100 amostras; o motor recusa acima de 50, e a execução falhava depois de entrar na fila. | #119: limite de 50 na API e na tela |
| A9-08 | LOW | O leaderboard tratava uma execução `http` ou `vllm` como real, e ela podia esconder a última execução real. | #119 |
| A9-09 | LOW | `OLLAMA_HOST` só com o endereço, como o comando `ollama` aceita, fazia o `serve-version` procurar o Ollama na porta 80. | #118 |

## LOW com destino

As duas linhas "não faremos" são propostas; o aceite do André vai no lote do fechamento do escopo (AND-145).

| ID | Sev. | Achado | Destino |
|---|---|---|---|
| A9-10 | LOW | `POST /benchmarks/runs` aceita `model_version_id` de uma versão e `target_model` de outro modelo. A nota aparece na coluna daquela versão no leaderboard. Só pela API ou pelo SDK, com os dois campos trocados. | **Corrigido** no #133: 422 quando a versão está servida por outra tag |
| A9-11 | LOW | O prefixo `matrix/` diferencia maiúsculas: `Matrix/x@champion` segue a rota dos provedores pagos. Sem chave paga configurada, como no Mac, dá erro e nada sai. | **Corrigido** no #130: o prefixo vale em qualquer caixa |
| A9-12 | LOW | Um modelo de nuvem com nome comum ainda entra pelas listas do operador (`MATRIX_GATEWAY_LOCAL_MODELS`, modelos do juiz e dos benchmarks), que só olham o nome. | Não faremos (proposta): quem escreve a lista é o próprio André |
| A9-13 | LOW | O digest é comparado antes da chamada. Uma tag recriada enquanto uma avaliação roda ainda mistura pesos naquela execução; no gateway, o atraso máximo é o do cache de 2 s. | Não faremos (proposta): o `serve-version` já não troca a tag sem `--replace` |
| A9-14 | LOW | A comparação base × fine-tune pode misturar quantizações: o fine-tune fundido vai para o Ollama em f16, e o modelo base instalado costuma ser q4. Parte da diferença seria da quantização. | **Resolvido** no roteiro (#131): os dois são importados da mesma pasta, pelo mesmo caminho |
| A9-15 | LOW | O lock do SDK não inclui o extra `mlx`, e o `audit` diário não olha esses pacotes. A consulta avulsa de 24/12 não achou aviso. | **Resolvido** no #131: o lock traz `mlx`, `mlx-lm` e `transformers` 5.27.1, e o `audit` exporta todos os extras |

## Triagem do backlog do Z1 do Ciclo 8 (AND-107, PR #94)

| ID | Achado | Destino |
|---|---|---|
| O1-02 | Spans de uma gravação travada na parada não entram na conta de perdidos | Continua no código. **Só se o André ligar o OTLP `queued`** (lista de aprovações): corrigir antes de ligar. Se ele não ligar, "não faremos" na AND-145 |
| O1-03 | A fila OTLP tem limite por quantidade, não por bytes | Idem, junto com o Z-11 do Ciclo 10, que é o mesmo caso na fila do gateway |
| P1-02 | Nenhum alerta para spans perdidos pela fila | Idem |
| P1-03 | Os contêineres do compose alcançam `prometheus:9090` e `backup-status:9100` | Não faremos: decidido no Ciclo 8 e documentado em `docs/local.md` |
| J1-01 | Botão de rejulgar na web | **Feito** na W2 do Ciclo 10 (#98) |
| `audit` diário vermelho | `transformers` e `lightgbm` | `transformers` corrigido (#97). `lightgbm` **contornado, não corrigido** (#103): não há versão com a correção, e a exceção vence em 24/01/2027 |

O teste instável `test_live_parallel_runs_leave_no_orphans`, anotado na AND-117, foi ajustado no #107.

## Provas da AND-116 no Mac

Fontes: `v1-mac-finetune.md` (#131), `auditoria-c9-mac.md` e `auditoria-c9-a117-a118.json` (#139) e `verify-scope-parte2.md`
(#140), em `docs/atlas/2026-12-24-ciclo11/`. O #139 rodou sobre o `main` em `d4ed590`, já com o #117, o #118 e o #119.

| O que a auditoria esperava | Prova | Situação |
|---|---|---|
| Fine-tune real com MLX, curvas e telemetria do Metal | 150 iterações, Qwen3-0.6B; `pytest -m mlx_live` com o `transformers` 5.27.1 | provado |
| Servir o fine-tune, avaliar, benchmark real, `@champion` | `verify-scope` 8 de 8 no `main` novo e 19 de 19 na parte 2 | provado |
| #117: tag recriada com outros pesos | 200, depois 409 `model_version_changed`, e 200 ao ligar de novo | provado, com a janela de 2 s abaixo |
| #118: `serve-version` | serviu uma versão; recusou a tag alheia sem alterá-la; `--replace` passou; recusou o modelo base ausente sem baixar nada | provado |
| #119: formulário de benchmarks | abre em "Real LM-Eval"; um benchmark lançado por ele terminou como "Real engine" | provado (capturas `real-benchmark-form.png` e `real-benchmark-launched.png`) |
| Telas da L1 com dados reais e axe | 28 de 28, sem violação | provado |
| Base contra fine-tune no leaderboard | v1 (base) contra v2 (ajustado), com a diferença por tarefa | provado; a coluna **Base** fica "—", porque o base já é a v1 |
| `make verify-local` inteiro | 10 de 10, **antes** das correções | não segura o fechamento, ver abaixo |

**Janela de 2 s.** No primeiro ensaio do #117 a chamada logo após recriar a tag ainda deu 200: o gateway guarda a resolução por
2 s (`MATRIX_GATEWAY_SERVED_REF_CACHE_SECONDS`). É o limite do A9-13, documentado em `docs/serving.md`.

**`make verify-local`.** O `auditoria-c9-mac.md` diz que o código do servidor não mudou desde a última rodada. Isso não confere:
ela foi na branch do #131, que saiu de `3259fbd`, e entre `05c061f` e `d4ed590` mudaram arquivos do gateway, do `mlops`, do drift
e do sandbox, inclusive os do #117. Não seguro o fechamento por isso:

- o critério da AND-117 é zero CRITICAL e HIGH abertos, relatório e backlog com destino, e o da AND-116 foi cumprido na rodada dela;
- a suíte do servidor passou no CI do `main` depois das correções, com Postgres e ClickHouse;
- o que esta auditoria mudou foi provado no Ollama real (tabela acima), menos os dois pontos de "Como foi verificado".

O que sobra é a suíte com Ollama e Docker do próprio Mac sobre o código novo. **A AND-144 já pede essa rodada**, e o escopo só
fecha com ela.

**Leitura do que entrou depois.** Reli o que entrou nas mesmas frentes entre `f302b96` e `5f68848`: #116 (cache semântico nas
telas), #123, #129, #130, #131 e #133. Nenhum achado novo. A chave do cache semântico também leva o digest da versão, então uma tag
recriada não responde com texto dos pesos antigos. Fora do ciclo, o #137 corrigiu o formulário do sandbox, que puxava o foco
depois de abrir.

Os números dos benchmarks são de fixtures próprias e de um ajuste minúsculo: provam o laço, não que o fine-tune seja melhor.
