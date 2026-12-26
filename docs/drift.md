# Drift de tabelas, texto e qualidade de dados

Compara uma fonte atual com uma de referência, coluna por coluna, e diz o que mudou. Fases D1 e D2 do Ciclo 11 (contrato G4, seção 3). Um [monitor](#monitores) repete a comparação sozinho e avisa pelas regras. O drift de embedding avulso continua em `/api/v1/vectors/drift`.

O cálculo roda no worker, só com `numpy`, sem modelo e sem rede.

## Usar

```python
from datetime import datetime, timedelta, timezone

import matrix_sdk as mx
from matrix_sdk import drift

client = mx.init()

# Duas versões de um data set
report = client.drift.create(drift.data_set("vendas@3"), drift.data_set("vendas"))
report = client.drift.wait(report.id)
for c in report.drifted:
    print(c.name, c.test, c.statistic)

# Esta semana contra a anterior
now = datetime.now(timezone.utc)
week = timedelta(days=7)
client.drift.create(drift.traces(now - 2 * week, now - week), drift.traces(now - week, now))
```

| Rota | Papel | O que faz |
|---|---|---|
| `POST /api/v1/drift/reports` | member | Confere as fontes, fixa as versões e responde `202 {id, status}` |
| `GET /api/v1/drift/reports?limit&offset` | viewer | Lista, do mais novo ao mais antigo, com o resumo. Só os pedidos à mão; com `monitor_id`, as rodadas daquele monitor |
| `GET /api/v1/drift/reports/{id}` | viewer | Relatório inteiro |

## Na tela

`/drift` lista os relatórios e, para os que comparam as mesmas fontes, a parte de colunas com drift ao longo do tempo. `/drift/new` cria um relatório (member) e `/drift/{id}` mostra o resultado: cada coluna com o teste, o veredito e o histograma dos dois lados, os descritores de texto e a qualidade. `alpha` e os limites dos testes ficam no padrão; para mudá-los, use a API ou o SDK.

Os monitores aparecem em cima da lista, com o estado, a última fração e a linha das últimas 30 execuções. `/drift/monitors/new` cria um (admin) e `/drift/monitors/{id}` mostra as mudanças de estado, com link para o relatório de cada uma, e tem os botões de ligar, desligar e apagar. O alerta de drift em `/alerts` leva ao relatório. A regra com a condição `drift` se cria em `/annotations`.

## Fontes

| `type` | `ref` | Colunas |
|---|---|---|
| `dataset_version` | `nome`, `nome@3`, `nome@tag`; `path` quando a versão tem mais de um arquivo de tabela | As do arquivo `.csv`, `.tsv`, `.jsonl` ou `.ndjson` (até 500 MB). Objeto JSON aninhado vira `a.b` |
| `golden_dataset` | `dataset_id` ou `dataset_id@commit_id` | `input.*`, `expected_output`, `context_chunks`, `metadata.*` |
| `traces` | nome do trace, opcional; `window: {from, to}` | `latency_ms`, `input_tokens`, `output_tokens`, `cost_usd`, `status`, `model`, `input`, `output` |

- Numa chamada do gateway, que guarda a conversa em mensagens, a coluna `input` é a última mensagem do usuário.
- Só entram fontes do próprio projeto. A versão do data set, o arquivo e o fim da janela ficam gravados no `config` do relatório. Um golden dataset sem commit é lido como está na hora em que o worker roda.
- `sample` (padrão 10 000, máximo 50 000) é o número de linhas por lado. Acima disso a amostra é uniforme e se repete igual; `summary.rows` mostra a amostra e o total.
- A janela de traces é `[from, to)`: duas janelas seguidas não contam o mesmo trace duas vezes.

## Como cada coluna é testada

| Tipo da coluna | `auto` com 1000 ou mais valores dos dois lados | `auto` com menos |
|---|---|---|
| Número | Wasserstein dividido pelo desvio padrão da referência, limite 0,1 | KS |
| Categoria | PSI, limite 0,2 | χ² |
| Texto | Cada descritor como número, padrões proibidos com χ² | Igual |

`tests` escolhe outro teste para uma coluna: `ks`, `psi`, `wasserstein`, `kl` ou `chi2`. `alpha`, `psi_threshold`, `kl_threshold` e `wasserstein_threshold` mudam os limites.

- **Tipo:** uma coluna é número quando pelo menos 95% dos valores são. Texto com poucos valores distintos é categoria; com muitos e três palavras ou mais em média, é texto. O que sobra parece identificador e não é testado. `text_columns` força texto.
- **Muitas colunas:** o p-valor é ajustado pelo número de testes do relatório (Benjamini-Hochberg) antes de comparar com `alpha`. Sem isso, um relatório com 12 colunas iguais acusaria drift em quase metade das vezes. `p_value` traz o valor cru e `p_adjusted`, o ajustado.
- **Descritores de texto:** `length` (caracteres), `tokens` (estimativa do gateway), `oov` (palavras fora do vocabulário da referência) e `readability` (Flesch adaptado ao português: `248,835 − 1,015 × palavras/frase − 84,6 × sílabas/palavra`, com sílabas aproximadas por grupos de vogais). O vocabulário sai de metade da referência e é comparado com a outra metade: medida nos próprios textos, a referência nunca teria palavra desconhecida e todo texto novo pareceria drift.
- **Padrões proibidos:** `forbidden_patterns` aceita até 20 expressões regulares e compara a parte dos textos que casa com cada uma.

## Quando não há veredito

`drifted` é `null`, e nunca `false`, quando falta dado. O campo `verdict` diz qual foi o caso, e `reason`, o motivo:

- `insufficient_data`: menos de 30 valores num dos lados, ou poucos para o teste escolhido. PSI, KL e Wasserstein dão um número maior que zero mesmo sem drift nenhum; quando esse ruído esperado passa da metade do limite, o relatório mostra a estatística mas não conclui. No PSI de 10 faixas com limite 0,2, isso pede uns 180 valores por lado.
- `not_tested`: a coluna parece identificador, ou o teste escolhido não se aplica a ela.

`summary.share` é a parte com drift entre as colunas testadas, e `null` quando nenhuma foi.

## Qualidade

`quality` traz os nulos por coluna (com veredito, para mudanças de um ponto percentual ou mais), as colunas ausentes e a mais, as mudanças de tipo e a parte de outliers pelas cercas de IQR da referência. `summary.quality_issues` soma os problemas de esquema, tipo e nulos. Uma coluna que ficou vazia aparece aqui, já que não há valor para testar.

## Monitores

Um monitor é a configuração de um relatório com um intervalo, de 15 minutos a 7 dias. Só admin cria, muda ou apaga; o primeiro relatório sai na hora.

```json
POST /api/v1/drift/monitors
{
  "name": "Chat: hoje contra a semana passada",
  "every_minutes": 60,
  "config": {
    "reference": {"type": "traces", "window": {"last_minutes": 10080, "ending_minutes_ago": 1440}},
    "current": {"type": "traces", "window": {"last_minutes": 1440}}
  }
}
```

| Rota | Papel | O que faz |
|---|---|---|
| `POST /api/v1/drift/monitors` | admin | Cria; até 50 por projeto |
| `GET /api/v1/drift/monitors` | viewer | Lista com estado, próxima rodada e resumo da última |
| `GET /api/v1/drift/monitors/{id}` | viewer | O mesmo, mais as 50 últimas mudanças de estado em `events` |
| `PATCH /api/v1/drift/monitors/{id}` | admin | Muda `name`, `config` (inteiro), `every_minutes` ou `enabled`. Configuração nova ou religar roda na hora; intervalo novo conta da última rodada |
| `DELETE /api/v1/drift/monitors/{id}` | admin | Apaga o monitor e os relatórios dele. Os alertas ficam, e as regras que o citam são desligadas |

- **Fontes:** são resolvidas de novo a cada rodada. `vendas` é sempre a versão mais nova do data set e `vendas@3` fica fixa. A janela de traces é móvel (`last_minutes`, até 90 dias, e `ending_minutes_ago`) ou fechada, com `from` e `to`.
- **Horário:** a rodada seguinte é marcada quando a atual termina. Se o Mac dormiu, roda uma vez ao acordar e segue daí, sem recuperar as perdidas.
- **Relatórios guardados:** os 200 mais novos de cada monitor. Um relatório ligado a um alerta fica por 90 dias.

### Avisar pelas regras

```json
POST /api/v1/rules
{
  "name": "Drift no chat",
  "condition": {"drift": {"monitor_id": "…", "min_share": 0.3}},
  "actions": ["alert"]
}
```

- `min_share` é a parte mínima de colunas com drift, de 0 a 1. Sem ele, qualquer coluna basta.
- A condição `drift` fica sozinha na regra, e as ações são `alert` e [`webhook`](rule-webhooks.md): não há trace para anotar.
- **Um aviso por drift.** A regra dispara quando a parte passa do limite e só volta a disparar depois de voltar ao normal. A volta fica em `events` e em `resolved_at` do alerta; ela não manda webhook. Uma regra criada no meio de um drift dispara na rodada seguinte.
- **Sem veredito, nada muda.** Dados insuficientes ou rodada com erro não alertam e não contam como volta ao normal. Vale também quando faltam dados só na coluna que tinha drift, mesmo com as outras normais.

### Drift de embedding

Nas colunas de texto, o monitor também embeda até 200 textos por lado com o modelo local (`all-minilm`) e calcula JSD, PSI e distância entre centroides, em `text.<coluna>.embedding`. São no máximo quatro colunas por rodada.

A coluna conta com drift quando a JSD entre os grupos de textos chega a 0,10, o limite de atenção da tela de vetores, e a diferença é significativa no χ². Com menos de 30 textos de um lado não há veredito.

Sem modelo local, `summary.embedding.status` diz `not_configured` ou `unavailable`, e o resto do relatório sai igual. Se o drift tinha aparecido só no embedding e o Ollama parou, o monitor continua em drift até medir de novo. `"embedding": false` na configuração desliga essa parte.

## Limites

200 colunas por relatório, 8 000 caracteres por célula, 50 faixas por histograma (a última categoria é `(other)`), relatório de até 5 MB. A amostra encolhe, com aviso em `warnings`, quando passa de 2 milhões de células ou 160 milhões de caracteres por lado. Matriz de correlações, sentimento, Parquet e fonte `runs_table` ficaram fora do escopo aprovado do Ciclo 11.
