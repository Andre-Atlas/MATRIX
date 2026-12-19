# U3 · jsdom 31, TypeScript 7 e sqlitedict reavaliado (AND-91)

## O que mudou

| Pacote | Antes | Depois | Onde |
|---|---|---|---|
| `jsdom` | 25.0.1 | 31.3.0 | `apps/web` (ambiente do Vitest) |
| `typescript` | 5.9.3 | 7.1.2 | `apps/web` |

- **jsdom 31** pede Node `^22.22.2`; o CI usa `node-version: 22`, que resolve para a 22 mais nova. Os avisos de `getContext()` do canvas continuam iguais (agora citam `@napi-rs/canvas` em vez de `canvas`) e não quebram teste.
- **TypeScript 7** está estável (`latest` = 7.1.2 em 19/12). Adotado: `tsc --noEmit` e `next build` (Next 16.5.3 roda o passo "Running TypeScript" com o 7) verdes. Conferido que os dois ainda acusam erro de tipo: um erro plantado de propósito fez os dois falharem.

## sqlitedict (PYSEC-2026-1939)

Continua ignorado no `audit.yml`, com o motivo atualizado:
- `sqlitedict` 2.1.0 ainda é a versão mais nova e não tem correção.
- `lm-eval` 0.4.13 ainda é a versão mais nova e ainda exige `sqlitedict` sem extra, então não dá para tirar nem trocar.
- Só entra pela extra `engines` do servidor. O MATRIX não importa o `sqlitedict` e chama `simple_evaluate` sem `use_cache`, então o `lm-eval` nunca abre um arquivo SqliteDict.

## Testes

- Vitest: 62 arquivos, 686 testes verdes.
- `tsc --noEmit`: verde.
- `next build`: verde.
- `npm audit`: 0 vulnerabilidades.

## Fica para depois

- Reavaliar o `sqlitedict` quando sair `lm-eval` novo ou correção do aviso.
