# C3: revisão de segurança da exceção de egress local (L1, AND-45)

Escopo: `egress/local_models.py`, `egress/client.py`, `egress/policy.py`, `net.py`, ADR-012/016,
`deploy/compose.yaml` (serviço `ollama`), `scripts/check_compose.py`. Cada achado corrigido tem teste
que falhava antes do conserto, em `server/tests/test_egress_local_models.py` (seção "C3 adversarial review").

**Resultado: nenhum CRITICAL ou HIGH aberto.** C4, C5 e C6 estão liberados.

## CRITICAL
Nenhum.

## HIGH
Nenhum.

## MEDIUM
1. **A exceção cobria a API de administração inteira do servidor de modelo** (corrigido). O caminho era livre e
   qualquer método passava. Assim, um motor que montasse o caminho com dado de usuário, ou um redirecionamento do
   próprio servidor, alcançava Ollama `POST /api/pull` (SSRF de segunda ordem: o contêiner do Ollama busca
   registries arbitrários na rede do compose ou na internet), `/api/create` (envenena o modelo das avaliações),
   `/api/delete`, `/api/push`, `/api/copy` e `/api/blobs`, além de `slots` e `props` do llama.cpp.
   Conserto: `check_local_url` aceita só `LOCAL_MODEL_PATHS` mais `/v1/models/<nome>`, por igualdade exata com o caminho
   já normalizado pelo httpx (sem segmentos de ponto) e sem nenhum `%`. Isso cobre `/api/%70ull`, `/v1/../api/pull`,
   `//api/pull`, `;`, barra final e maiúsculas. A regra vale em cada salto de redirecionamento. O `LocalModelClient`
   aceita só GET, HEAD e POST, pelo novo atributo `EgressClient.allowed_methods`; a recusa gera linha de auditoria.
2. **Um nome listado que resolvesse para IP público era aceito** (corrigido). Com sequestro de NXDOMAIN pelo provedor,
   domínio de busca ou serviço `ollama` fora do ar (o compose lista `http://ollama:11434` por padrão, mesmo sem o perfil
   `llm`), prompts e datasets iriam para um host de terceiros. Conserto: todo IP resolvido tem de ser `PRIVATE`
   (loopback, RFC 1918, ULA, CGNAT). Se não for, a recusa vem como `public_address`, e um IP público literal na lista
   também é recusado.
3. **WireServer do Azure (168.63.129.16) não estava bloqueado** (corrigido; também afeta o ADR-012). É um IP público
   que serve o goal state e a configuração de extensões das VMs do Azure. No modo `allowlist`, um admin de projeto podia
   listar um domínio próprio que resolve para ele. Conserto: entrou em `ALWAYS_FORBIDDEN_IPS`.
4. **DNS rebinding pelo navegador contra `127.0.0.1:11434`** (aberto, risco aceito e documentado no ADR-016). Dentro do
   contêiner o Ollama escuta em `0.0.0.0` e por isso não confere o `Host`; a API não tem autenticação. Uma página
   maliciosa aberta na mesma máquina, com o perfil `llm` no ar, pode chamar `pull`, `create` e `delete`. A porta
   publicada é necessária para rodar e testar no host. Recomendação para servidor compartilhado: retirar `ports` do
   `ollama` e usar só a rede do compose.

## LOW
5. **Faltavam guardas no `check_compose` para expor o Ollama** (corrigido). Agora ele recusa `network_mode: host` em
   qualquer serviço (publicaria `0.0.0.0:11434`) e `OLLAMA_ORIGINS`/`OLLAMA_HOST` no serviço `ollama`. Antes, um valor
   como `${OLLAMA_ORIGINS:-*}` passava, e esse valor abre CORS para qualquer site.
6. **`::1` é sempre recusado** (aberto; falha fechada, sem risco). `::1` cai em `::/96` e a classificação o trata como
   `0.0.0.1`. Por isso `[::1]` listado não funciona, e `localhost` falha onde também resolve para `::1`. Documentado:
   use `127.0.0.1`.
7. **O parâmetro `settings=` de `local_model_client` aceita qualquer lista** (aberto). Ele existe como ponto de injeção
   para testes; um chamador descuidado poderia montar `LocalModelSettings` com dado de requisição. Regra para C4 a C6:
   nunca passe `settings` em código de produção.
8. **Os modelos `*-cloud` do Ollama 0.12 encaminham para ollama.com** (aberto; só funciona depois de `ollama signin` e
   de um `pull`, e o `pull` agora está bloqueado pelo cliente). É bom que os motores validem o nome do modelo contra a
   configuração do operador.

## Tentativas sem falha (cobertas por teste de regressão)
- **Finalidade:** só `model` e `embedding` são aceitas, inclusive em cada salto; `egress_client` nunca consulta a lista.
- **Variantes de IP:** decimal, octal, hexadecimal, `127.1`, `0.0.0.0`, `[::]`, IPv4 mapeado em IPv6, NAT64 com
  169.254.169.254 embutido, zona `%25` e `*.localhost` são recusados.
- **Autoridade da URL:** userinfo, `\`, `%2f@`, porta seguida de domínio, `file:`, `gopher:` e URL sem esquema são
  recusados; ponto final e forma IDNA/largura total normalizam para o mesmo host listado.
- **Redirecionamentos:** 3xx para metadados, rede privada, porta ou host fora da lista são recusados; cabeçalhos
  como `Authorization` e `X-Api-Key` são removidos ao trocar de origem entre endpoints listados.
- **DNS rebinding e TOCTOU:** a resolução é feita uma vez e a conexão fica presa ao IP validado.
- **Proxy:** `trust_env=False`, sem `HTTP_PROXY`/`ALL_PROXY`. `ANTHROPIC_BASE_URL` e `OPENAI_BASE_URL` pertencem ao
  gateway (ADR-011) e não passam pelo cliente local.
- **Segredos:** o cliente não acrescenta credenciais. Auditoria e log guardam só host, finalidade e status ou motivo,
  e entradas inválidas da lista são registradas só pelo motivo.
- **Limites:** prazo total, teto de bytes brutos e decodificados e conexão de 5 s.
- **Porta do Ollama:** publicada só em `127.0.0.1`.

## Verificação
`uv run pytest tests/test_egress*.py tests/test_check_compose.py -q` (441 passed) e `uv run ruff check src tests/test_egress*.py`
limpos; `python3 scripts/check_compose.py` OK. O `ruff check src tests` completo acusa só `tests/test_data_sets_hardening.py`,
de outro agente.
