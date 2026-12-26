# V1: prova final do escopo (Ciclo 11)

Rodada de 26/12/2026, tudo local (Ollama no Mac, sem nuvem, sem custo). Saída de cada passo nesta pasta.

| Prova | Arquivo |
|---|---|
| `make verify-local` completo: 10/10 passos, 4602 testes passaram, 2 skips permitidos | `verify-local-v1.txt` |
| `make verify-scope` do começo ao fim: **24 de 24 passos OK** | `verify-scope-final.md` / `.json` |
| 31 verificações das telas reais (navegador, axe WCAG 2.2 AA), inclui a tela de vetores | `telas-reais-final.txt`, `screenshots/` |
| Limiar do cache semântico (86 pares, travas do #129) | `semantic-threshold-medicao.md` / `.json`, `../../semantic-cache.md` |
| noise_sensitivity com modelo real (AND-128) | `noise-sensitivity-real.md` |

## Itens da descrição

- **Drift** (`c11.drift-plantado-alerta`, `c11.drift-de-traces-e-webhook`): referência e janela atual de traces reais do gateway (31 chamadas por janela, o drift exige 30 por lado). Janela igual: sem drift. Janela plantada com respostas longas: drift em `latency_ms`, `output` e `output_tokens`. Monitor + regra com ação `webhook`: 1 alerta e 1 webhook com HMAC válido num receptor local.
- **Rota A/B** (`c11.rota-ab`, `c11.rota-ab-base-e-champion`): 16 sessões, a mesma sessão sempre no mesmo braço; braço base (`matrix/<modelo>@1`) respondeu por `:v1` e o champion por `:v2`, com chamadas e p50 por braço.
- **Cache semântico** (`c11.cache-semantico`): desligado por padrão; a chave `cache_mode=semantic` é recusada com 422 e o cache exato acerta.
- **Red-team** (`c11.redteam-achado-vira-caso`): 7 falhas em 18 sondas; o achado vira caso, pedir de novo devolve o mesmo, e o caso entra num experimento com `redteam_defended` avaliada (0.0, caiu no ataque).
- **Memória e latência** (`c11.memoria-e-latencia`): juiz `qwen2.5:7b`, candidato `qwen2.5:0.5b` e `all-minilm` carregados juntos: 6,3 GB no Ollama, tudo na GPU, de 26 GB; swap +0,00 GB; nenhum modelo descarregado. Latência p50 sozinho/junto: juiz 413/421 ms, candidato 71/209 ms, embedding 3/7 ms.

## As três conferências de 25/12

1. **Vetores com `simulated:false`** (`c2.vetores-reais`): projeção com 100 pontos, PCA, embedding `all-minilm`, `simulated:false`; drift real (culinária → imposto de renda) `simulated:false`, nível critical. A tela diz "The map uses PCA" e não tem selo de simulação (conferido no navegador). **Achado e correção**: spans do gateway guardam a chamada em `input_messages` e deixam `input` vazio; o mapa e o drift só liam `input`, então um projeto que usa o gateway ficava sem textos ("1 disponível, 6 necessários"). Corrigido no PR #148 (teste falha sem a correção). A tela também tinha um `h3` sem `h2` acima (axe `heading-order`), corrigido.
2. **Limiar do cache semântico**: medição repetida com as travas do #129 e 6 pares novos (avô/avó ×2, pôr/por, dois emojis, 👍/👎, ❤️/💔). Todos os pares novos são recusados pelas travas apesar de cosseno 0,86 a 1,0. Zero erros a partir de 0,88 em português e 0,94 em inglês. Segue desligado por padrão; pares errados remanescentes abaixo do limiar: `ativar/desativar o modo escuro` (0,859) e `turn on/off dark mode` (0,931).
3. **Trace com ferramentas em streaming** (`c4.trace-com-ferramentas-em-streaming`): `stream:true` com `tools` no `qwen2.5:7b` real; 3 pedaços; `consultar_clima({"cidade":"Florianópolis"})`; nome e argumentos no span.

## Decisões

- noise_sensitivity: a prova usa o modo `irrelevant` (o juiz classifica contextos enganosos como irrelevantes, então no modo `relevant` dá 0). Rótulos RAG da v3 intactos; a AND-128 fica aberta esperando a revisão do André.
- Votos cegos do roteiro são scriptados (o passo prova o mecanismo, não preferência humana).
- O roteiro espera a janela do limite de 60 chamadas por minuto do projeto em vez de falhar com 429.
- A religação de versão que carrega o `@champion` exige admin; o passo A/B usa o cliente admin.
- Primeira execução completa deu 22/24 (A/B por 403 no roteiro e vetores por causa do bug acima); a segunda, 22/24 (429 do limite); a terceira, 24/24.

## Não feito, por instrução

`make perf-baseline` não foi rodado e os PRs #144, #145 e #146 não foram mesclados (esperam a medição do "antes"). Datasets oficiais não foram baixados.
