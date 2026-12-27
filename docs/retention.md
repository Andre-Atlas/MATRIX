# Prazo para guardar traces

Por padrão o MATRIX guarda todos os traces para sempre. `MATRIX_SPAN_RETENTION_DAYS` põe um prazo: passado ele, o
ClickHouse apaga o trace sozinho e o espaço em disco volta.

**Apagar não tem volta.** O prazo vale também para os traces que já estão gravados. Faça um `make backup` antes de ligar.

## Antes de ligar: quanto há e de quando

```bash
docker compose -f deploy/compose.yaml exec clickhouse sh -c 'clickhouse-client --password "$CLICKHOUSE_PASSWORD" --query "
SELECT partition AS mes, sum(rows) AS spans, formatReadableSize(sum(bytes_on_disk)) AS disco
FROM system.parts WHERE active AND database = '"'"'matrix'"'"' AND table = '"'"'spans'"'"' GROUP BY mes ORDER BY mes FORMAT PrettyCompact"'
```

## Ligar, mudar e desligar

1. Em `deploy/.env`, ponha `MATRIX_SPAN_RETENTION_DAYS=90` (de 7 a 3650).
2. Rode `make start`. A API aplica o prazo quando sobe e escreve no log dela o que passou a valer.
3. Para voltar a guardar tudo, deixe a variável vazia e rode `make start`. O que já foi apagado não volta.

O ClickHouse apaga em segundo plano, em geral dentro de algumas horas, e segue apagando conforme os dias passam. Mudar o
prazo com muitos traces reescreve os arquivos da tabela uma vez, então o disco e a CPU trabalham mais nesse momento.

## O que some e o que fica

| Some depois do prazo | Fica |
|---|---|
| O trace, com os spans, entradas e saídas | Datasets, inclusive os casos criados a partir de um trace |
| Os números do período antigo em Overview e nas buscas de traces | Runs de treino e suas métricas, modelos, experimentos e avaliações |
| O trace por trás de uma nota ou de um alerta antigo: o link abre como não encontrado | A nota, o alerta e os relatórios de drift |

A conta é pela data de início de cada span. Um trace antigo enviado hoje, já fora do prazo, também some.

## Com o backup

O backup leva os traces que existem na hora. Ao restaurar, todos voltam; se o prazo continuar ligado, a API o aplica de
novo quando subir e os vencidos somem outra vez. Para manter os antigos, esvazie a variável antes do `make start`.
