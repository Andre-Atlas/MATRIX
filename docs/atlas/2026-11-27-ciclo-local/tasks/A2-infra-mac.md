# A2 — L10 infra local no Mac e guia "rodar localmente"

Linear: AND-47 · nível **C2** · Antigravity: `flash`/`pro` · Sem dependências. Leia [divisao.md](../divisao.md), [plan.md](../plan.md) (L10), `docs/adr/016-tudo-local-ollama.md` e `deploy/compose.yaml`. Branch: `feat/ciclo3-antigravity`. Esta tarefa precisa do seu Mac (Docker/OrbStack, RAM, CPU reais).

## Fazer
1. `make llm-up` e `make llm-pull` (modelos `qwen2.5:0.5b`, `all-minilm`, `moondream`) rodam no Mac. Ajuste o Makefile se algo falhar.
2. `docker compose --profile llm up` sobe a pilha completa com o serviço `ollama` (imagem fixa `ollama/ollama:0.12.6`, volume `ollama-data`). Verifique `python3 scripts/check_compose.py`.
3. RustFS (S3 de teste) sobe e `tests/test_artifacts.py` roda **sem skips** com `MATRIX_TEST_S3_ENDPOINT`.
4. Crie `make verify-local`: sobe tudo, espera saúde, roda um chat e um embedding no Ollama, roda a suíte do servidor e imprime um resumo. Falha com código não zero se algo foi pulado sem motivo.
5. Escreva `docs/local.md` ("rodar localmente"), para Mac e Linux: pré-requisitos (Docker, uv, Node, `libomp` no Mac), passos, tempos esperados em CPU, problemas comuns. Siga o guia do zero antes de entregar.

## Não fazer
Segredos no compose ou no `.env.example`, serviços pagos ou de nuvem, mudar código de produto do servidor.

## Pronto quando
`make verify-local` passa no Mac; `check_compose.py` ok; guia seguido do zero sem erro; commit `chore(local): ...` por caminho, sem push.
