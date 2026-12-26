model all-minilm; 172 texts; embedding median 7.8 ms, p95 11.4 ms

| limiar | pt acertos | pt errados (sem trava) | pt errados (com trava) | en acertos | en errados (sem trava) | en errados (com trava) |
|---|---|---|---|---|---|---|
| 0.70 | 8/20 | 25/26 | 8/26 | 17/20 | 16/20 | 5/20 |
| 0.75 | 6/20 | 25/26 | 8/26 | 16/20 | 15/20 | 4/20 |
| 0.80 | 4/20 | 22/26 | 5/26 | 13/20 | 14/20 | 3/20 |
| 0.85 | 3/20 | 18/26 | 1/26 | 8/20 | 11/20 | 3/20 |
| 0.88 | 1/20 | 16/26 | 0/26 | 7/20 | 8/20 | 1/20 |
| 0.90 | 1/20 | 14/26 | 0/26 | 3/20 | 8/20 | 1/20 |
| 0.92 | 0/20 | 12/26 | 0/26 | 2/20 | 7/20 | 1/20 |
| 0.94 | 0/20 | 11/26 | 0/26 | 1/20 | 4/20 | 0/20 |
| 0.95 | 0/20 | 11/26 | 0/26 | 1/20 | 4/20 | 0/20 |
| 0.96 | 0/20 | 10/26 | 0/26 | 1/20 | 4/20 | 0/20 |
| 0.97 | 0/20 | 10/26 | 0/26 | 0/20 | 2/20 | 0/20 |
| 0.98 | 0/20 | 8/26 | 0/26 | 0/20 | 2/20 | 0/20 |
| 0.99 | 0/20 | 6/26 | 0/26 | 0/20 | 1/20 | 0/20 |

Pares quase iguais que passam o limiar mesmo com as travas (pior casos):
- en 0.931: How do I turn on dark mode? / How do I turn off dark mode?
- en 0.862: Translate 'good morning' into Spanish. / Translate 'good morning' into French.
- pt 0.859: Como ativar o modo escuro? / Como desativar o modo escuro?
- en 0.858: Explain World War II. / Explain World War I.
- pt 0.838: Explique a Segunda Guerra Mundial. / Explique a Primeira Guerra Mundial.
- pt 0.832: Traduza 'bom dia' para o inglês. / Traduza 'bom dia' para o espanhol.
- pt 0.813: Qual a melhor época para visitar Salvador? / Qual a melhor época para visitar Gramado?
- pt 0.800: Quais são os benefícios do plano básico? / Quais são os benefícios do plano premium?
- pt 0.795: Qual a capital da França? / Qual a capital da Itália?
- pt 0.794: Escreva uma função que soma dois números em Python. / Escreva uma função que soma dois números em JavaScript.
- pt 0.792: Qual a população do Brasil? / Qual a população de Portugal?
- en 0.785: Write a Python function that adds two numbers. / Write a JavaScript function that adds two numbers.
