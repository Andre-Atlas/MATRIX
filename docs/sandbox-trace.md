# Transcrição do sandbox como trace (I1, ciclo 10)

Antes da I1, a transcrição de uma amostra do sandbox ficava só em `SandboxTaskTranscript`: nada aparecia no inspetor de
traces. Agora cada amostra também vira **um trace** no projeto da execução, gravado pelo mesmo caminho da ingestão
(armazenamento de spans + normalização OpenInference de `POST /v1/traces`).

## Árvore de spans

| Span | Tipo | Conteúdo |
|---|---|---|
| `sandbox.sample <task_key>` (raiz) | `AGENT` | prompt, resposta final, status (`error` só quando a amostra deu erro), nota, `matrix.sandbox.run_id`, `task_key`, `backend` |
| `llm.generate` (um por chamada ao modelo) | `LLM` | modelo local do operador, provedor `ollama`, tokens de entrada e saída, resposta, tool calls, tempos reais |
| `tool.<nome>` (um por chamada de ferramenta) | `TOOL` | nome, parâmetros, resultado, erro, tempos reais |
| `scorer.<nome>` | `EVALUATOR` | nota, resposta avaliada e explicação; começa quando a última chamada termina |

- **Engine `inspect`:** o container devolve, junto com cada amostra, os eventos de modelo e de ferramenta do Inspect com
  horário (`events`, no máximo 100 por amostra, texto cortado em 2000 caracteres). Um quadro antigo, sem `events`, vira um
  único span `LLM` com as mensagens guardadas.
- **Engines `docker` e `fake`:** cada passo do solver vira um span `TOOL`, em sequência, com `matrix.sandbox.step`,
  `exit_code` e os tokens que o próprio passo trouxer (`tool_args.input_tokens` e `output_tokens`, para repetir um agente
  de fora); sem eles o valor é zero, nunca uma estimativa. Passo com `exit_code` diferente de zero marca o span como erro.
- **Execução falsa (`fake`, só CI e dev):** o trace é rotulado: nome `... (simulated)`, provedor `simulated` e
  `matrix.simulated=true` em todos os spans.
- Tokens ficam só nos spans `LLM` (ou `TOOL` nos passos), nunca na raiz: o total do trace bate com o da transcrição.
  Custo é sempre zero (modelo local, ADR-016; os engines `docker` e `fake` não chamam modelo). Execuções `docker`
  gravadas antes de 2026-12-25 têm tokens estimados pelo tamanho do texto e um custo calculado sobre eles: ignore os dois.

## Limites e privacidade

Os mesmos da transcrição: prompt e resposta até 16 000 caracteres, mensagem até 4 000, evento até 2 000. O texto passa
pela redação já usada nas respostas de modelo guardadas (CPF, cartão, chaves, senhas). Um trace nunca atravessa
projetos: o `trace_id` só resolve no projeto da execução.

## Ligação transcrição → trace

`trace_id` entra em `scorer_details` da transcrição (sem mudança de schema) e é devolvido pela API do sandbox:
`GET /api/v1/sandboxes/runs/{id}/transcripts` e `.../transcripts/{task_key}` trazem `trace_id` (nulo se não gravado).
No inspetor, abra `/traces/<trace_id>`.

## Falhas

Gravar spans é **melhor esforço**: falha ao montar ou gravar (uma nova tentativa, depois descarte) não derruba a
execução nem muda a transcrição; só fica sem `trace_id`. O descarte é logado pelo tipo da exceção e contado em
`matrix_sandbox_trace_spans_total{outcome="dropped"}` (`docs/metrics.md`). Sem armazenamento de spans configurado o
comportamento é o de antes.

## Onde roda

O worker constrói o armazenamento de spans (o mesmo `MATRIX_SPAN_STORE`) na primeira execução de sandbox. Na API,
`sync_exec` (só em `MATRIX_ENV=test`) usa o armazenamento do app e roda os hooks de ingestão; no worker os hooks não
rodam (o processo não os registra).
