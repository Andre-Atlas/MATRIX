# Saídas do `ioreg` para os testes do backend Apple Silicon

Montadas no formato que o macOS imprime para o acelerador da GPU (`AGXAccelerator*`), com os comandos que
`matrix_sdk.system.AppleSiliconBackend` roda:

- `agx_m_series.plist`: `ioreg -r -d 1 -w 0 -c IOAccelerator -a` (plist XML, caminho principal)
- `agx_m_series.txt`: o mesmo sem `-a` (caminho reserva)
- `no_gpu.plist`: nenhum acelerador encontrado

Os números são de exemplo. Na V1 do Ciclo 9 (AND-116), grave a saída real do MacBook Pro M5 Pro com
`ioreg -r -d 1 -w 0 -c IOAccelerator -a > agx_m5_pro.plist` e acrescente um teste com ela.
