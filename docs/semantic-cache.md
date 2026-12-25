# Cache semântico do gateway (G2, ciclo 11, AND-138)

O cache do gateway tem três modos por chave virtual (`cache_mode`):

| modo | o que faz |
|---|---|
| `off` | não lê nem grava o cache |
| `exact` (padrão) | acerta quando o pedido é igual (hash SHA-256) ou igual depois de colapsar espaços em branco. É o comportamento de sempre. |
| `semantic` | além do anterior, responde uma **paráfrase** com a resposta guardada. Opt-in, e desligado no servidor (veja abaixo). |

O nome "semântico" que o cache normalizado usava antes (`semantic_cache_enabled`, `enable_semantic_cache`) virou
**`normalized`** em todo o código e na API das regras (`normalized_cache_enabled`): ele nunca comparou significado, só texto sem espaços repetidos.

## Como um acerto semântico é decidido

1. **Mesmo contexto.** Só se comparam entradas **da mesma chave virtual e do mesmo `user`** (proximidade é um segredo mais fraco que o prompt exato, então o acerto semântico não atravessa chaves do mesmo projeto; o cache exato continua por projeto), e ainda entradas do mesmo projeto, mesmo modelo, mesma mensagem de sistema e histórico antes da última mensagem do usuário, mesmos parâmetros que mudam a resposta e mesma temperatura (arredondada). Nada atravessa projetos nem modelos; o filtro de modelos permitidos da chave continua valendo.
2. **Pedido elegível.** Temperatura ≤ 0,3, sem `tools`/`functions`/`response_format`, `n` = 1, última mensagem um texto de usuário de 3 a 250 caracteres (o `all-minilm` lê só os primeiros 256 tokens e ignora o resto em silêncio: dois prompts longos que diferem no fim ficariam com cosseno 1,0). Streaming nunca passa pelo cache.
3. **Perto o bastante.** Similaridade de cosseno do embedding da última mensagem (`all-minilm`, no Ollama local) ≥ limiar (`MATRIX_GATEWAY_SEMANTIC_THRESHOLD`, padrão 0,95).
4. **Travas.** Mesmo acima do limiar, não é acerto se diferirem: os **números/datas** ou a ordem deles ("de 5 para 10" × "de 10 para 5"); os **códigos** (ids com letras e dígitos, e-mails, URLs com a query, `#ids`); os **símbolos** (`+ - * / < > %`, moeda, emoji); a **contagem de negações** (not, never, não, nunca, sem…); a **ordem das palavras**, quando são as mesmas ("Celsius em Fahrenheit" e o inverso); ou uma palavra que só muda no **acento** ("avô" × "avó"). O modelo local tira acentos e lê a maioria dos símbolos como "desconhecido", então nesses casos o cosseno pode dar 1,0. Na dúvida a trava recusa: custa uma chamada, não uma resposta errada.

Se o embedding falha ou demora mais de 2 s, é um erro de cache contado: a chamada segue normal, nunca espera pelo embedding além disso. Depois de 3 falhas seguidas a busca semântica pausa por 30 s (um Ollama fora do ar custa um timeout, não um por pedido).

Resposta de um acerto: cabeçalho `x-matrix-cache: SEMANTIC`, `x_matrix.cache = "SEMANTIC"` e `x_matrix.cache_similarity`; o span da chamada leva `matrix.gateway.cache` e `matrix.gateway.cache_similarity`.

## Medição neste Mac (M5 Pro, Metal, `all-minilm`)

`scripts/semantic_threshold.py` com `server/tests/fixtures/semantic_cache_pairs.json`: 80 pares (20 paráfrases e 20 quase-iguais-com-outra-resposta, em português e em inglês). "Errados" são pares quase iguais que o cache serviria com a resposta do outro.

model all-minilm; 160 texts; embedding median 8.5 ms, p95 11.5 ms

| limiar | pt acertos | pt errados (sem trava) | pt errados (com trava) | en acertos | en errados (sem trava) | en errados (com trava) |
|---|---|---|---|---|---|---|
| 0.70 | 8/20 | 19/20 | 9/20 | 17/20 | 16/20 | 6/20 |
| 0.75 | 6/20 | 19/20 | 9/20 | 16/20 | 15/20 | 5/20 |
| 0.80 | 4/20 | 16/20 | 6/20 | 13/20 | 14/20 | 4/20 |
| 0.85 | 3/20 | 12/20 | 2/20 | 8/20 | 11/20 | 4/20 |
| 0.88 | 1/20 | 11/20 | 1/20 | 7/20 | 8/20 | 2/20 |
| 0.90 | 1/20 | 10/20 | 1/20 | 3/20 | 8/20 | 2/20 |
| 0.92 | 0/20 | 8/20 | 1/20 | 2/20 | 7/20 | 2/20 |
| 0.94 | 0/20 | 7/20 | 1/20 | 1/20 | 4/20 | 1/20 |
| 0.95 | 0/20 | 7/20 | 1/20 | 1/20 | 4/20 | 1/20 |
| 0.96 | 0/20 | 6/20 | 1/20 | 1/20 | 4/20 | 1/20 |
| 0.97 | 0/20 | 6/20 | 1/20 | 0/20 | 2/20 | 1/20 |
| 0.98 | 0/20 | 4/20 | 1/20 | 0/20 | 2/20 | 1/20 |
| 0.99 | 0/20 | 2/20 | 1/20 | 0/20 | 1/20 | 1/20 |

Pares quase iguais que passam o limiar mesmo com as travas (pior casos):
- en 0.995: How do I convert Celsius to Fahrenheit? / How do I convert Fahrenheit to Celsius?
- pt 0.994: Como converter Celsius em Fahrenheit? / Como converter Fahrenheit em Celsius?
- en 0.931: How do I turn on dark mode? / How do I turn off dark mode?
- en 0.862: Translate 'good morning' into Spanish. / Translate 'good morning' into French.
- pt 0.859: Como ativar o modo escuro? / Como desativar o modo escuro?
- en 0.858: Explain World War II. / Explain World War I.
- pt 0.838: Explique a Segunda Guerra Mundial. / Explique a Primeira Guerra Mundial.
- pt 0.832: Traduza 'bom dia' para o inglês. / Traduza 'bom dia' para o espanhol.
- pt 0.813: Qual a melhor época para visitar Salvador? / Qual a melhor época para visitar Gramado?
- pt 0.800: Quais são os benefícios do plano básico? / Quais são os benefícios do plano premium?
- pt 0.795: Qual a capital da França? / Qual a capital da Itália?
- pt 0.794: Escreva uma função que soma dois números em Python. / Escreva uma função que soma dois números em JavaScript.

> A tabela e a lista acima são da medição original. Depois dela entraram as travas de ordem, símbolos e acentos: nestes 80 pares elas passam a recusar os dois de Celsius/Fahrenheit (0,995 e 0,994) e nenhuma paráfrase a mais. Pela conta, sobra zero errado com trava a partir de 0,94 nos dois idiomas; falta repetir a medição com o modelo no Mac para confirmar.

Latência do embedding: ver a primeira linha. Pelo caminho sem busca semântica (chaves `exact`/`off`) nada de embedding roda.

## Conclusão: desligado por padrão

- Na medição original nenhum limiar zerava os errados **e** mantinha acertos úteis. As travas novas tiram os errados mais próximos, mas em 0,92 ou mais o pt continua perdendo todas as paráfrases, e abaixo disso continuam passando pares como `ativar`/`desativar o modo escuro` (0,859).
- Em inglês sobra `turn on`/`turn off dark mode` (0,93).
- Por isso `MATRIX_GATEWAY_SEMANTIC_ENABLED=false` por padrão: criar ou alterar uma chave com `cache_mode: semantic` devolve 422 explicando. Um operador que aceite o risco liga a variável, ajusta o limiar para o seu domínio e deve medir com os próprios pares (`scripts/semantic_threshold.py` aceita outro modelo com `--model`).
- Um embedding multilíngue maior (sem download nesta leva) é o caminho natural para melhorar o pt; o código aceita qualquer `Embedder`.

## Operação

- `PATCH /api/v1/gateway/keys/{id}` com `{"cache_mode": "semantic"}` (e/ou `trace_mode`), auditado em `gateway_key.update`.
- Migração `0027` (coluna `gateway_virtual_keys.cache_mode`, padrão `exact`, sobe e desce em SQLite e PG).
- O índice fica em memória por processo, como o cache que ele aponta: no máximo 1000 contextos (100 por projeto) de 32 vetores, cerca de 50 MB.
- `MATRIX_GATEWAY_SEMANTIC_ENABLED=false` desliga de fato: nenhum índice é criado e chaves que já estavam em `semantic` caem para `exact`.
- Log e estatísticas separam o acerto semântico do exato (`cache_kind` e `cache_score` em `GET /gateway/logs`, `cache.semantic_hits` em `GET /gateway/stats`); `GET /gateway/keys` diz em `semantic_cache` se o modo está ligado. Migração `0028`.
