# ADR-011: AI Gateway no mesmo pacote, processo próprio, segredos só por referência

Status: aceito · 2026-11-10

## Decisão
- **`matrix-gateway`** é um processo FastAPI separado (mesmo pacote `matrix_server`, outra porta), para escalar e falhar independente da API. Fala com os provedores de LLM e grava traces/custos por OTLP interno e pela fila.
- **Segredos de provedor nunca vão ao banco.** Uma rota referencia o **nome** de uma variável de ambiente do operador (`api_key_env`), resolvida a cada chamada. Rotas, chaves virtuais, políticas e orçamentos ficam no PostgreSQL.
- **Chaves virtuais** (`mxg_…`, só o hash é guardado) com escopo de projeto, lista de modelos permitidos, limite de requisições e tokens por minuto, orçamento (USD/dia, mês) e validade. Chave virtual não é chave de API do MATRIX e não acessa a API de dados.
- URLs de provedor são **configuradas pelo operador** (variável de ambiente ou configuração do servidor) e não passam pela política de egress dos usuários (ADR-012); o gateway nunca aceita URL de provedor vinda do corpo da requisição de inferência.
- Limitação de taxa e orçamento são aplicados no gateway com contadores em PostgreSQL (janela deslizante simples; Redis como backend opcional); cache exato por hash do corpo normalizado (por chave virtual/projeto, TTL) e cache semântico por embedding com limiar configurável.

## Consequências
- O corpo das requisições (prompts) é dado sensível: o trace guarda conteúdo conforme a política do projeto (`store_content: true|false|hash_only`).
- Streaming exige proxy de SSE sem buffer; TTFT é medido no próprio gateway.

## Atualização (L2, ciclo 3, 2026-12)
- Prefixo das chaves virtuais: **`mxv_`** (não `mxg_`), `mxv_<8 hex>_<segredo>`, SHA-256 do todo, comparação em tempo constante. Orçamento simples e vitalício (`budget_usd`, `budget_tokens`), reservado de forma atômica antes da chamada (`UPDATE … WHERE gasto < orçamento`) e trocado pelo gasto real depois, ou devolvido se a chamada falhar ou for cancelada; chamadas simultâneas não passam do teto (revisão C4). Limites RPM/TPM próprios na janela `vk:<id>`, além dos do projeto. Orçamento por dia/mês fica para depois.
- O gateway roda no processo da API (não há processo `matrix-gateway` separado ainda).
- SSE: o gateway repassa os chunks do provedor sem buffer, reserializados (o upstream não injeta campos SSE), fecha com um chunk de `usage` + `x_matrix` e `[DONE]`; detecta a desconexão do cliente e fecha o upstream. Nenhuma conexão de banco fica aberta durante o stream. Contrato: `docs/atlas/2026-11-27-ciclo-local/contracts/l2-gateway.md`.
- Provedor local `ollama` (ADR-016): chamadas com buffer por `egress.local_model_client`; streaming por `gateway/local_stream.py`, que usa a mesma validação (`check_local_url` sobre a lista congelada do cliente), fixa a conexão no IP validado, não segue redirecionamentos e grava a mesma auditoria `egress.request`.

## Atualização (G1, ciclo 9, 2026-12)
- Nome de modelo `matrix/<modelo do registry>@<alias>` (ou `@<versão>`): o gateway resolve pela S1 para a tag servida no Ollama local e chama só o provedor `ollama`. Sem fallback (404 se não existe, 409 se a versão não está servida). Cache de resolução curto por projeto, limpo em toda mudança de alias, ligação ou modelo. Detalhes em `docs/serving.md`.

## Atualização (G1, ciclo 11, 2026-12)
- Nome de modelo `route/<nome>`: rota A/B do projeto entre modelos locais ou `matrix/<modelo>@<alias>`, com pesos. Sorteio por hash com pesos (rendezvous) da sessão, sem estado; sem troca de braço quando um falha e com um disjuntor por braço, para não misturar os números. `allowed_models` da chave vale para todos os braços; provedor pago não entra. Detalhes em `docs/gateway-routes.md`.
