# Webhook assinado das regras

Uma regra com a ação `webhook` faz um `POST` num receptor seu quando casa com um trace: latência, erro, nota ou feedback negativo (U1 do ciclo 10, AND-124; [ADR-022](adr/022-webhook-local-das-regras.md)). O receptor fica na sua máquina ou na rede privada dela. Nada sai para a internet.

## Ligar no Mac
1. Em `deploy/.env`, defina o segredo que assina: `MATRIX_RULE_SECRET_DEFAULT=` com o resultado de `openssl rand -hex 32`. Rode `make up` para o worker recebê-lo.
2. Suba o receptor na porta 9099 do Mac. Do contêiner, ela é `http://host.docker.internal:9099`, o padrão de `MATRIX_RULE_WEBHOOK_ENDPOINTS`. Outra porta ou outro host entram nessa variável, separados por vírgula. No Linux, `host.docker.internal` só existe com o `extra_hosts` de `deploy/compose.ollama-native.yaml`.
3. Crie a regra (papel admin):

```json
POST /api/v1/rules
{
  "name": "Respostas pouco fiéis",
  "condition": {"score_name": "faithfulness", "op": "<", "value": 0.7},
  "actions": ["alert", "webhook"],
  "webhook": {
    "url": "http://host.docker.internal:9099/matrix",
    "secret_ref": "MATRIX_RULE_SECRET_DEFAULT",
    "template": "generic"
  }
}
```

| Campo | O que é |
|---|---|
| `url` | Endereço do receptor. Esquema, host e porta precisam estar na lista do operador; o caminho é livre; sem query, fragmento ou credencial |
| `secret_ref` | Nome da variável do worker com o segredo (`MATRIX_RULE_SECRET_*`, 16 caracteres ou mais). Nunca o segredo: a regra é lida por todos do projeto |
| `template` | `generic` (padrão), `slack` (`text` e `blocks`) ou `pagerduty` (Events API v2). Os dois últimos só mudam o formato do corpo |
| `routing_key_ref` | Só no `pagerduty`, obrigatório: nome da variável do worker com a `routing_key` (`MATRIX_RULE_ROUTING_KEY_*`). Vai no corpo, por isso não pode ser uma `MATRIX_RULE_SECRET_*` |

Para um segundo segredo ou uma `routing_key`, acrescente a variável ao serviço `worker` do compose.

## O que chega
Corpo do `generic`:

```json
{"event":"rule.fired","delivery_id":"…","project_id":"…","rule":{"id":"…","name":"…"},"trace_id":"…","reason":"faithfulness=0.4 < 0.7","link":"http://localhost:3000/traces/…","fired_at":"2026-12-24T04:00:00Z"}
```

Numa regra de [drift](drift.md#avisar-pelas-regras), `trace_id` vem `null`, `drift_report_id` traz o relatório e o `link` abre `/drift/<relatório>`. A regra dispara uma vez por drift.

O corpo não leva entrada nem saída do trace, só o link (origem de `MATRIX_WEB_ORIGIN`). Cabeçalhos: `X-Matrix-Signature`, `X-Matrix-Timestamp`, `X-Matrix-Event` e `X-Matrix-Delivery`. A assinatura é `sha256=` mais o HMAC-SHA256 de `<timestamp>.<corpo>`, a mesma dos webhooks do registro de modelos. Receptor mínimo:

```python
import hashlib, hmac, os, time
from http.server import BaseHTTPRequestHandler, HTTPServer

SECRET = os.environ["MATRIX_RULE_SECRET_DEFAULT"].encode()

class Hook(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        stamp = self.headers.get("X-Matrix-Timestamp", "0")
        good = "sha256=" + hmac.new(SECRET, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        fresh = stamp.isdigit() and abs(time.time() - int(stamp)) < 300
        ok = fresh and hmac.compare_digest(good, self.headers.get("X-Matrix-Signature", ""))
        self.send_response(204 if ok else 401)
        self.end_headers()
        if ok:
            print(body.decode())

HTTPServer(("127.0.0.1", 9099), Hook).serve_forever()
```

## Entregas
`GET /api/v1/rules/{id}/deliveries` (papel viewer; `status`, `limit`, `cursor`) lista as entregas, da mais nova para a mais antiga, com cada tentativa em `attempt_log`.

- **Uma por regra e trace** (ou por regra e relatório de drift). O mesmo trace não dispara a regra de novo. As tentativas repetem o mesmo corpo e o mesmo `delivery_id`. Para descartar repetição, use o `delivery_id` do corpo (`dedup_key` no `pagerduty`), que a assinatura cobre; o cabeçalho `X-Matrix-Delivery` ela não cobre.
- **5 tentativas**, com espera de 2, 4, 8 e 16 segundos. Resposta fora de 2xx, timeout (5 s no total) e erro de conexão ou DNS são repetidos.
- **Sem nova tentativa:** destino recusado (`egress:…`), redirecionamento e segredo ausente ou curto (`secret_unset`).
- **Guardadas por 90 dias.** Depois disso a entrega terminada é apagada, e uma nota nova num trace tão antigo volta a disparar a regra.
- **`skipped`:** o projeto já tinha 200 entregas na fila; o disparo fica registrado e não é enviado.

O corpo da resposta do receptor nunca é gravado. Apagar a regra apaga as entregas dela.
