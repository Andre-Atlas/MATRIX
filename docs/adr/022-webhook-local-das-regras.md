# ADR-022: webhook das regras só para receptores locais listados pelo operador

Status: aceito · 2026-12-24

## Contexto
A ação `webhook` das regras (T60 do contrato G9; U1 do ciclo 10, AND-124) avisa um receptor quando uma regra casa com um trace. O projeto roda inteiro no Mac do dono, sem serviço externo, então o receptor é um programa da própria máquina ou da rede privada. Isso é o contrário do que o ADR-012 permite: ele só deixa sair para endereço público e bloqueia loopback e rede privada, porque um servidor que faz `POST` em qualquer endereço interno a pedido de um usuário é SSRF (ClickHouse, a própria API, o Ollama). O ADR-016 já abriu uma exceção estreita para os servidores de modelo.

## Decisão
1. **Lista do operador.** O destino precisa ter esquema, host e porta iguais aos de uma entrada de `MATRIX_RULE_WEBHOOK_ENDPOINTS`, lida só do ambiente. O padrão é uma porta combinada, a 9099: `http://127.0.0.1:9099,http://localhost:9099` fora do compose e `http://host.docker.internal:9099` nele. Vazia, a ação fica desligada.
2. **Nunca um endereço público.** Todo IP resolvido precisa ser privado ou loopback. Um nome da lista que resolva para fora é recusado (`public_address`), e link-local, metadados e multicast continuam proibidos. A lista `egress_hosts` do projeto não abre nada aqui.
3. **Mesmo cliente de saída.** `egress.local_webhook_client` é um `EgressClient`: IP fixado depois de validado, limites de tempo e tamanho, uma linha de auditoria por requisição (finalidade `rule_webhook`). Só `POST`, sem seguir redirecionamento, sem credencial, query ou fragmento na URL. Um servidor que também esteja em `MATRIX_LOCAL_MODEL_ENDPOINTS` nunca é receptor (ADR-016), mesmo com outro nome do loopback. O prazo vale para a requisição inteira, cabeçalhos incluídos, em todo `EgressClient` de uma conexão só.
4. **Segredo por nome.** A regra guarda o nome de uma variável do worker, só com o prefixo `MATRIX_RULE_SECRET_`: sem o prefixo, um admin de projeto poderia assinar com `MATRIX_SECRET_KEY` ou descobrir que variáveis existem. A `routing_key` do PagerDuty vai no corpo, então tem prefixo próprio, `MATRIX_RULE_ROUTING_KEY_`: um segredo de assinatura nunca pode ser mandado como `routing_key`. O valor é lido no envio e não vai para banco, log nem resposta. Com menos de 16 caracteres conta como ausente.
5. **Templates só dão formato.** `slack` e `pagerduty` montam o corpo desses serviços para um receptor local que os entenda ou repasse. Não abrem saída.

## Alternativas consideradas
- **Liberar qualquer loopback ou rede privada:** mais simples de usar, mas dá a todo admin de projeto um `POST` em qualquer serviço interno.
- **`MATRIX_EGRESS_ALLOW_PRIVATE=1`:** abre a rede privada para toda finalidade. Já rejeitado no ADR-016.
- **`egress_client` com o host na lista do projeto:** permitiria Slack e PagerDuty direto. Depende de decisão do dono sobre serviço externo e fica fora deste ciclo.

## Consequências
- Usar outra porta ou outra máquina pede uma linha no `deploy/.env`, não só na regra.
- Mandar para fora do Mac exige rever o item 2 deste ADR.
