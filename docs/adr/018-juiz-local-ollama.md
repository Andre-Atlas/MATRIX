# ADR-018: juiz LLM local no Ollama por padrão

Status: aceito · 2026-12-17

## Contexto
As métricas com LLM como juiz (fidelidade, relevância da resposta, precisão do contexto e G-Eval, ADR-005) rodam nos experimentos offline (`evals/runner.py:build_eval_deps`) e nas avaliações online (`workers/online_handlers.py:build_deps`). Sem `MATRIX_JUDGE_PROVIDER`, as duas caíam no `HeuristicJudge` com o `HashingEmbedder`: sobreposição de palavras, boa para testes e demonstração, mas não é uma nota de verdade. O registro de provedores de `evals/providers.py` tinha só `openai`, `anthropic` e `fake`, e fora do `openai` o embedder era sempre o de hashing. Pela restrição do ciclo 3 (ADR-016: tudo local, sem custo), a única forma de ter juiz real era apontar `openai` para um servidor compatível com `MATRIX_JUDGE_BASE_URL`, e essa URL passava pelo cliente HTTP comum, fora da exceção de rede local do ADR-016.

Além disso, as duas chamadas resolviam o juiz cada uma do seu jeito (mensagens de erro diferentes; só o runner lia `MATRIX_EMBEDDING_MODEL`).

## Decisão
1. **Juiz local por padrão quando há servidor local.**
   - Novo provedor `ollama` no registro de `evals/providers.py` (`OllamaProvider`). Ele fala a API nativa `POST /api/chat` do Ollama e só passa por `egress.local_model_client(purpose="model")`, com as regras do ADR-016: só hosts de `MATRIX_LOCAL_MODEL_ENDPOINTS`, só caminhos de inferência, cada salto de redirecionamento conferido na mesma lista, e só endereços privados ou de loopback. A URL base é `MATRIX_LOCAL_LLM_URL`, lida a cada chamada e aceita só se estiver na lista. O provedor não recebe URL como argumento, então nenhum corpo de requisição (variante de experimento, modelo da avaliação online, `params`) escolhe o destino.
   - Os nomes de modelo também vêm do operador: os modelos locais configurados (chat, embedding, visão e `MATRIX_GATEWAY_LOCAL_MODELS`, o mesmo catálogo do gateway) mais `MATRIX_JUDGE_MODEL`. Modelos `*-cloud` do Ollama são recusados, porque mandariam prompts e datasets para fora da máquina.
   - `OllamaEmbedder` (finalidade `embedding`) reaproveita o cliente de embeddings dos vetores (`vectors.embeddings.embed_texts_ollama`, `/v1/embeddings`) com `MATRIX_LOCAL_EMBED_MODEL` (padrão `all-minilm`). Falhas viram `ProviderError`.
   - Uma resolução só, `evals.runner.resolve_judge_deps(provider, model)`, usada pelos dois lugares, para que não divirjam. Sem provedor configurado (nem no ambiente nem no `model` da avaliação online), o padrão é `ollama` quando `MATRIX_LOCAL_LLM_URL` está em `MATRIX_LOCAL_MODEL_ENDPOINTS`, e a heurística quando não está. O servidor não é sondado na resolução: se o Ollama estiver fora do ar, as chamadas do juiz falham de forma visível, em vez de voltar em silêncio para a heurística. `MATRIX_JUDGE_PROVIDER=fake` continua forçando a heurística.
2. **Modelo do juiz e política de JSON.**
   - Modelo padrão `qwen2.5:1.5b` (`MATRIX_JUDGE_MODEL` troca), baixado por `make llm-pull` (`LOCAL_JUDGE_MODEL`). O `qwen2.5:0.5b`, modelo de chat padrão, não segue JSON estrito de forma confiável.
   - O juiz `ollama` pede `format: "json"` com `temperature: 0` e limita a resposta a 768 tokens. Modelos pequenos em modo JSON às vezes emitem espaços até o prazo; com o limite, a resposta cortada não parseia, em vez de travar o worker até o timeout.
   - Quando a saída não parseia no formato esperado (`JudgeParseError`: sem JSON, chave faltando, veredito ou nota inválidos), o passo é pedido mais uma vez (`parse_retries=1`). Se falhar de novo, a métrica sai `not_evaluated`: sem valor, sem veredito (`passed=None`), com o motivo em `reason` e `details.not_evaluated=true`. Nunca há nota inventada, e a métrica não conta como falha. Essa regra vale para qualquer juiz LLM em `evaluate_case`; só a retentativa é do juiz local, para que um provedor pago não cobre duas vezes por uma resposta ruim.
   - Na avaliação online, um resultado `not_evaluated` não grava `Score` (como um resultado não aplicável) e fica num aviso no log do worker. Antes, a falha de parse virava erro e a tarefa era repetida.
3. **Proveniência.** Todo resultado de métrica com juiz precisa dizer quem julgou: `judge_kind` (`llm` ou `heuristic`), `judge_model` e `simulated`. Resultados da heurística são sempre `simulated=true` e médias nunca misturam nota real com nota simulada. Esta decisão só prepara a base: o juiz expõe `kind` (`llm`/`heuristic`) e `model` (`None` na heurística), e `evals.runner.judge_kind(deps)` continua valendo. Os campos nos resultados, no banco, na API e na web são da tarefa E2 (AND-57), e o selo na interface é da E3.

## Alternativas consideradas
- **`openai` com `MATRIX_JUDGE_BASE_URL` apontando para o `/v1` do Ollama**: já funcionava, mas pelo cliente HTTP comum, sem a lista de endpoints do operador, sem conferir redirecionamentos e sem recusar endereços públicos. O `response_format` compatível com OpenAI também varia entre servidores. Continua possível para quem usa outro servidor, mas não é o padrão.
- **Manter a heurística como padrão e exigir `MATRIX_JUDGE_PROVIDER=ollama`**: o caminho real ficaria escondido atrás de uma variável que pouca gente configura, e as notas continuariam parecendo reais sem ser. Rejeitado: quem já configurou o servidor local para os motores ganha o juiz real sem passo extra.
- **Cair na heurística quando o Ollama não responde**: misturaria notas reais e simuladas no mesmo experimento sem ninguém ver. Rejeitado.
- **`qwen2.5:0.5b` como juiz**: já está baixado, mas erra o formato com frequência; a maioria das métricas sairia `not_evaluated`. **Modelos de 7B ou mais**: melhores juízes, mas lentos em CPU e com vários GB. O operador pode apontá-los por `MATRIX_JUDGE_MODEL`.
- **Schema JSON no `format` do Ollama**: mais estrito, mas exige um schema por passo e depende da versão do Ollama. Fica para depois, se o `format: "json"` com retentativa não bastar.

## Consequências
- Com `make llm-up && make llm-pull` e `MATRIX_LOCAL_MODEL_ENDPOINTS` configurado, experimentos e avaliações online passam a ter notas de um modelo real, sem custo. As notas de um juiz de 1,5B em CPU provam que o caminho real funciona; não substituem um juiz forte.
- O juiz local é lento: cada caso faz várias chamadas (uma por afirmação na fidelidade, uma por trecho na precisão do contexto). Timeouts por chamada são de 120 s; prazos e cancelamento no worker são da E2.
- Variantes de experimento podem usar o provedor `ollama` com um modelo aprovado pelo operador. A URL e a lista de modelos nunca vêm da requisição.
- As chamadas do juiz não têm sessão de banco: a tentativa de saída vai para o log (`egress.request local`), como nas sondas de saúde do ADR-016, e não para a tabela de auditoria.
- A API nativa `/api/chat` é do Ollama. Um servidor só compatível com OpenAI (llama.cpp, vLLM) continua servindo pelo provedor `openai` com `MATRIX_JUDGE_BASE_URL`.
- O teste contra o Ollama real (`tests/test_evals_ollama_judge_live.py`, marcador `engines`) é pulado com "Ollama not available" ou "Ollama model not available".
