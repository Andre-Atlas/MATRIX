# Conferências do Ciclo 9 no Mac, sobre o main atualizado (AND-116)

Main em `d4ed590` (inclui #117, #118, #119, #120, #131). Compose reconstruído (api, worker, web) e worker do host
(com `lm-eval` e Docker) no ar; Ollama 0.40.25 nativo; tudo local, sem custo, sem dataset oficial baixado.

| # | Conferência (lista do Z1) | Resultado |
|---|---|---|
| 1 | `make verify-scope` com o fine-tune (`MATRIX_FINETUNE_BASE=Qwen3-0.6B-bf16`) sobre o main de agora | **8 de 8 OK** (duas vezes). Relatório: `verify-scope-main-c9.md` / `.json` |
| 2 | #117: recriar com outros pesos uma tag já ligada e chamar `matrix/<modelo>@champion` | **OK.** Com a tag original: 200. Recriada sobre `qwen2.5:7b`: **409 `model_version_changed`**. Ligada de novo: 200. |
| 3 | #118: `serve-version` serve, recusa `--tag` alheia, recusa base ausente | **OK**, abaixo |
| 4 | #119: formulário de Benchmarks no motor real | **OK.** O formulário abre com "Real LM-Eval (Local Ollama)" já selecionado; só "Demo" simula. Rodou pela tela (qwen2.5:0.5b, 4 tarefas, limite 8): terminou como **Real engine** (mmlu_pro 62,5 %, ifeval 62,5 %, bbh 25 %, gsm8k 62,5 %; GPQA e HumanEval "Not evaluated"). Capturas `real-benchmark-form.png`, `real-benchmark-launched.png`. |
| 5 | Telas com dados reais e axe sobre o main novo | **28 de 28 PASS**, axe sem violações |
| 6 | Coluna **Base** do leaderboard (opcional) | **Continua "—".** O roteiro registra o `base_model` como a pasta do modelo; a coluna só enche com o nome do Ollama. Não mudei o roteiro. |

`make verify-local` inteiro (item 6 do Z1) já tinha dado 10 de 10 no #131 (server 4461 passed, 2 skipped); o código do
servidor não mudou desde então, então não repeti os 19 min.

## #117 em detalhe (`scripts/verify_auditoria_c9.py --only a117`)
1. `ollama create c9-aud-<ts>:v1` sobre `qwen2.5:0.5b`, versão registrada e ligada, alias `champion` na v1: `matrix/c9-aud-<ts>@champion` responde 200.
2. `ollama create` da **mesma tag** sobre `qwen2.5:7b` (outros pesos). **A primeira tentativa deu 200**, não 409: o gateway guarda a
   resolução por 2 s (`MATRIX_GATEWAY_SERVED_REF_CACHE_SECONDS`, `docs/serving.md`) e recriar a tag não limpa esse cache (só mudar
   alias ou ligação limpa). Depois de 3 s a chamada deu **409 `model_version_changed`**. É o comportamento documentado, mas vale saber
   que a janela de 2 s existe.
3. Ligar a versão de novo (`PUT .../serving`) volta a 200. Essa ligação **exige admin** quando a versão tem o alias `champion`
   (`_ensure_serving_role`), e uma chave de projeto com `write` recebeu 403: correto, e o roteiro agora usa a sessão admin.

## #118 em detalhe (`--only a118`, 69 s, inclui o registro de 1,1 GB da base Qwen3-0.6B)
* Serviu a versão (`--full-model`, a base MLX registrada no registry) como `c9-serve-<ts>:v1`; ficou ligada, digest `0cefba8f0cd7`.
* `--tag` de outro modelo (`c9-other-<ts>:v1`, já existente): **recusado** ("already exists on this machine's Ollama and this version is not…"), a tag ficou idêntica
  (`ollama show --modelfile` antes e depois). Com `--replace` passou.
* Adaptador cujo modelo base (`modelo-que-nao-existe:1b`) não está no `ollama list`: **recusado** ("is not on this machine's Ollama, and…"),
  e o conjunto de modelos do `ollama list` ficou igual: nada foi baixado.

## Observações
* O `verify-scope` apaga projetos antigos `verify-scope-*` ao bater o limite de 5 por usuário, inclusive o que acabou de ser usado por outro script;
  por isso as telas foram refeitas depois de uma nova rodada.
* Ficaram no Ollama as tags `c9-*` removidas ao fim dos passos; as `verify-scope-*`, `matrix-qwen3-ft*` e `matrix-v1ciclo9` das rodadas anteriores continuam.
