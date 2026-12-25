# Auditoria final do Ciclo 9 (Z1) — parcial, 2026-12-25

`ATLAS · audit · auditoria · large → leitura das fases no main, correção, relatório parcial · lanes: auditoria`

**Situação: a parte da nuvem está feita; falta a V1 (AND-116) no Mac.** A auditoria foi adiantada enquanto o fine-tune
esperava o modelo base; o André liberou o download em 25/12, e o Mac já rodou parte das provas. A AND-117 só fecha com as provas da seção "O que falta esperar da AND-116".

Escopo: o Ciclo 9 como está no `main` em `f302b96`: S1 (#65), B1 (#64), T1 (#62), H1 (#66), M0 (#63), A1 (#73), G1 (#72),
L1 (#82) e a parte já feita da V1 (#96). Os PRs #97 e #103 (bibliotecas) e #99 (dados simulados) entram só no que sobrou
deles. O que a auditoria do Ciclo 10 já achou (PR #115, Z-01 a Z-18) não se repete aqui.

## Resumo

**0 CRITICAL. 1 HIGH, corrigido no PR #117.** Mais 5 MEDIUM, todas corrigidas (PRs #117, #118 e #119), e 9 LOW: 3
corrigidas e 6 com destino.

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
- O comportamento do Ollama usado nas correções (`remote_host` em `/api/tags`, o download do modelo base no `create`) vem da
  documentação dele. **Não foi conferido num Ollama real.**
- **Não foi verificado aqui:** nada no Mac, nenhum `ollama create` real, nenhum fine-tune. Não houve um segundo revisor
  independente. As suítes do SDK que pedem PyTorch não rodam na nuvem e ficaram com o CI.

## Conferência do plano

| Tarefa | Issue | Critério do plano | Situação no `main` |
|---|---|---|---|
| S1 | AND-108 | versão ligada à tag, alias resolve, tag inexistente dá erro, isolamento e papéis | atendido; o comando sobrescrevia tag alheia e podia baixar o modelo base (A9-02, A9-03), corrigido |
| B1 | AND-109 | fixtures reais com `simulated=false` e rótulo próprio | atendido; a tela ainda abria na simulação (A9-05), corrigido |
| T1 | AND-110 | métricas, artefato e linhagem com `mlx_lm` falso; sem o extra, erro claro | atendido; o treino real espera a V1 |
| H1 | AND-111 | telemetria sem `sudo`, backend visível no run | atendido; saída real do `ioreg` do M5 Pro gravada como teste (#96) |
| M0 | AND-112 | Ollama nativo no Mac sem abrir egress; Linux igual | atendido; provado no Mac (100% GPU) |
| A1 | AND-113 | avaliação `simulated=false` ligada à versão; sem `serving`, 409 | atendido; podia dar a nota de outros pesos à versão (A9-01), corrigido |
| G1 | AND-114 | mover o alias troca o destino na próxima requisição; sem fallback | atendido e provado no Mac com dois modelos; a tag recriada era o caso que faltava (A9-01), corrigido |
| L1 | AND-115 | Vitest, Playwright e axe; campo ausente como "—" | atendido; telas com dados reais esperam a V1 |
| V1 | AND-116 | laço inteiro no Mac | **em aberto** (última seção) |

## As frentes que a issue pede

| Frente | Resultado |
|---|---|
| `ollama create` no host | Sem injeção: a tag e o Modelfile são validados, o comando não passa por shell, e o zip não sai da pasta nem traz links. O servidor continua sem criar modelo. O problema era o efeito no Ollama do Mac: A9-02, A9-03 e A9-04 |
| Alias no gateway | A troca do alias vale na próxima chamada, não há fallback nem provedor pago, e projetos não se cruzam. Faltava conferir se a tag ainda tinha os mesmos pesos: A9-01 |
| Simulado fora do modo demo | A avaliação de versão nunca simula sem `demo: true`. O que sobrou depois do #99 estava em benchmarks: A9-05 e A9-06. O Z-05 do Ciclo 10 (sandbox `docker` pela API) segue aberto lá |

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

## Aberto, com destino

Destinos propostos. Seguem para a triagem da AND-129, e o Z1 do Ciclo 11 (AND-145) fecha cada linha em correção ou "não
faremos", que vai ao André em lote.

| ID | Sev. | Achado | Destino |
|---|---|---|---|
| A9-10 | LOW | `POST /benchmarks/runs` aceita `model_version_id` de uma versão e `target_model` de outro modelo. A nota aparece na coluna daquela versão no leaderboard. Só pela API ou pelo SDK, com os dois campos trocados. | Ciclo 11: recusar quando a versão está servida por outra tag |
| A9-11 | LOW | O prefixo `matrix/` diferencia maiúsculas: `Matrix/x@champion` segue a rota dos provedores pagos. Sem chave paga configurada, como no Mac, dá erro e nada sai. | Ciclo 11, uma linha |
| A9-12 | LOW | Um modelo de nuvem com nome comum ainda entra pelas listas do operador (`MATRIX_GATEWAY_LOCAL_MODELS`, modelos do juiz e dos benchmarks), que só olham o nome. | Não faremos (proposta): quem escreve a lista é o próprio André |
| A9-13 | LOW | O digest é comparado antes da chamada. Uma tag recriada enquanto uma avaliação roda ainda mistura pesos naquela execução; no gateway, o atraso máximo é o do cache de 2 s. | Não faremos (proposta): o `serve-version` já não troca a tag sem `--replace` |
| A9-14 | LOW | A comparação base × fine-tune pode misturar quantizações: o fine-tune fundido vai para o Ollama em f16, e o modelo base instalado costuma ser q4. Parte da diferença seria da quantização. | V1 (AND-116): registrar a quantização dos dois no relatório ou importar o base pelo mesmo caminho |
| A9-15 | LOW | O lock do SDK não inclui o extra `mlx`, e o `audit` diário não olha esses pacotes. A consulta avulsa de 24/12 não achou aviso. | V1 (AND-116): lock refeito no Mac, na branch `claude/ciclo11-v1-mac-finetune`; fecha quando ela entrar no `main` |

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

## O que falta esperar da AND-116

O Mac já rodou o laço com um fine-tune real. A prova está na branch `claude/ciclo11-v1-mac-finetune` (commit `25fe5e4`,
`docs/atlas/2026-12-24-ciclo11/verify-scope-ft.md`, 8 de 8 passos), ainda fora do `main`. **Li o relatório e o roteiro; não
repeti a execução.** Ela saiu do `main` em `3259fbd`, antes das correções #117, #118 e #119.

**Com prova no Mac, à espera do merge daquela branch:**

1. **Fine-tune real** com MLX-LM: 150 iterações, curvas de treino e validação, memória e GPU do Metal no run. `pytest -m mlx_live`
   passou com o `transformers` 5.27.1, segundo o comentário na AND-117.
2. **Fine-tune fundido e servido no Ollama**, com base e ajustado ligados às versões 1 e 2. Os dois foram importados da mesma
   pasta pelo mesmo caminho, o que evita a mistura de quantizações do A9-14 nesta comparação.
3. **Benchmark real** das duas versões com `lm_eval`, sem simulação.
4. **`@champion`** pelo gateway, com a troca valendo na chamada seguinte.
5. **`uv lock`** do SDK com o extra `mlx` (A9-15).

**Ainda sem prova:**

6. **O mesmo roteiro no `main` com o #117, o #118 e o #119.** O roteiro chama `ollama create` direto, então não passa pelo
   `serve-version`.
7. **As correções desta auditoria num Ollama real:** recriar uma tag já ligada e ver o 409; o `serve-version` servir uma versão,
   recusar uma tag existente e recusar um modelo base que não está instalado, sem baixar nada.
8. **Base contra fine-tune no leaderboard.** O roteiro registra a pasta do modelo como `base_model`, e a coluna Base só aparece
   se ele for o nome do Ollama: registrar com `base_model="<nome no Ollama>"` e rodar um benchmark no base pela tela.
9. **Telas da L1 com dados reais e axe**, e o formulário novo de benchmarks (#119).
10. **`make verify-local`** inteiro, depois da correção de teste do #96.

Com isso: atualizar as contagens daqui, reler o que entrar no `main` nas mesmas frentes e fechar a AND-117.
