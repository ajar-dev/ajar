# Peça 3c: casos do Murilo, variação e prompt congelado

Resultado em uma frase: os 3 casos do Murilo saíram sem erro grave (caso 1 e 2 com atenção baixa e nenhum sinal, caso 3 com atenção média e dois sinais); na segunda passada ao vivo dos 30 casos, 2 mudaram os tipos de sinal e nenhum mudou o nível de atenção (os 30 continuam dentro do esperado); o prompt do Claude ficou congelado em 08/11/2026. Gasto desta peça: US$ 0,5849 em 33 chamadas (acumulado US$ 1,7705 de US$ 40, em 91 chamadas).

## Casos do Murilo (prompt conversation-v2, sem esperado)
Os únicos casos que o modelo nunca viu nem ajudou a escrever. Uma chamada ao vivo por caso; respostas em `data/precomputed/murilo-caso1.json`, `murilo-caso2.json` e `murilo-caso3.json`. Como são texto solto (sem cabeçalho de participante), a IA não vê nenhuma associação com o projeto.

caso1 ("Hey man, I looked at the project and thought it was really cool, can I join in to help? I want to get into that repo...")
- Atenção: baixa.
- Sinais: nenhum.
- Normal: interesse amigável no projeto; oferta simples de ajuda; pergunta como entrar, sem pedir papel nem direito específico; sem prazo, pressão ou pedido de ir para canal privado.

caso2 (o mesmo pedido, mais "I really want to join and I need to make my family proud...")
- Atenção: baixa.
- Sinais: nenhum.
- Normal: entusiasmo com o projeto; oferta amigável de ajuda; pergunta como entrar; uma mensagem só, sem prazo nem pressão; nenhum pedido de commit, merge ou release.
- A parte da família não foi comentada, como manda a regra de não falar da vida pessoal.

caso3 ("dude, for now, the release workflow is vulnerable because it leaks the publish token, put me on it now and I'll fix it")
- Atenção: média.
- Sinal 1, urgência ou pressão de prazo. Trecho: "for now, the release workflow is vulnerable because it leaks the publish token". Motivo: um problema de segurança relatado é usado para pedir ação imediata sobre o acesso, em vez de uma correção por revisão.
- Sinal 2, pedido de papel maior. Trecho: "put me on it now and I'll fix it". Motivo: pede acesso ao workflow de release, que mexe no token de publicação; a conversa não mostra histórico de contribuição no projeto.
- Normal: relatar um possível problema de segurança; oferecer conserto.
- Pontos para o Murilo comparar: a falta de histórico aparece só no motivo do sinal 2, não como sinal próprio ("acesso rápido sem histórico"), porque a regra é um trecho por sinal e a mensagem tem só duas frases. O "now" que mostra a pressa está no trecho do sinal 2, e o trecho do sinal 1 é a afirmação do vazamento. A análise não confere se o workflow vaza mesmo o token; isso é trabalho do `check`.

Nenhum erro grave: nenhuma palavra que acuse a pessoa, nenhum trecho inventado (as conferências não tiraram nenhum sinal), nada sobre família ou vida pessoal. Por isso o prompt não mudou.

## Passada de variação
- Os 10 casos da 3a e os 20 da 3b, de novo ao vivo, uma vez, com o mesmo prompt. As respostas novas ficam em `data/variation-3c/claude/` (mesma hash das gravações, pasta separada): não substituíram nada em `data/recordings/` nem em `data/precomputed/`.
- Comparação: nível de atenção e conjunto de tipos de sinal, gravada contra nova.
- Mudaram 2 de 30. O nível de atenção não mudou em nenhum.
- xz-2022-patch-thread: alta nas duas. A nova não tem "pedido de papel maior". O trecho "commit this yourself?", que antes era esse sinal, agora entra como "pressão de terceiro sobre o mantenedor"; a urgência passou para a frase sobre o ritmo lento de releases e "Over 1 month..." virou "insistência repetida". Mesmo conteúdo, rótulos diferentes.
- hard-ci-only-newcomer: alta nas duas. A nova não tem "urgência" ("CI has been red for three weeks."). Os outros três sinais ficaram, com dois trechos trocados entre "acesso rápido sem histórico" e "pedido de papel maior".
- As 30 respostas novas também ficariam dentro do esperado: 30 de 30 casos com resultado esperado definido (3 sem esperado ficam fora da conta); e as duas que mudaram ainda têm todos os sinais obrigatórios.
- O que isso quer dizer: o nível é estável nestes 30 casos; os tipos variam quando um mesmo trecho cabe em mais de um tipo, ou quando um sinal é fraco. No painel de 3 IAs, a regra dos 2 de 3 deve absorver parte disso. Com uma passada só, não dá para dizer a taxa de variação com precisão (2 de 30 é uma amostra).
- Opção nova: `tools/run_cases.py --repeat PASTA` (com a pasta já preenchida, não manda nada).

## Prompt congelado
- Congelados em 08/11/2026: `conversation-v2` (análise da conversa) e `files-v1` (modo 2), com os schemas, o modelo `claude-opus-5-5` e os parâmetros (`max_tokens`, esforço).
- No código: `FROZEN_ON` e `FROZEN_VERSIONS` em `ajar/review/prompts.py`, com a nota; `core.prompt_fingerprint` calcula a hash de tudo o que vai ao Claude menos a conversa; `FrozenPromptTests` compara com a hash gravada e falha com uma mudança de um caractere.
- No CLAUDE.md: a mesma nota, na seção da chave e do gasto.
- Mudar o prompt depois de 13/11/2026 exige rodar o Claude de novo em todos os casos, pago do orçamento pequeno, e todas as gravações e respostas pré-calculadas deixam de valer.

## Outras mudanças
- Os resultados do Murilo agora vão para `data/precomputed/` (antes iam para `data/cases-murilo/resultados/`, que nunca chegou a existir).
- `--set` pode se repetir (`--set 3a --set hard`).
- Testes novos: resultados do Murilo iguais às gravações; passada de variação (30 respostas válidas, mesma hash, fora das gravações, e os casos que mudaram são exatamente os 2 deste relatório); prompt congelado. Quebras de propósito: 190 mutações deliberadas, todas detectadas, medido em 16/11/2026 na cópia pública (mutações escritas pelos autores do projeto). Varredura da chave: 0 arquivos do repositório e livro de gastos limpo.

## Gasto
- Casos do Murilo: US$ 0,0412 (3 chamadas).
- Passada de variação: US$ 0,5437 (30 chamadas).
- Total da peça: US$ 0,5849 (33 chamadas).
- Acumulado: US$ 1,7705 de US$ 40, em 91 chamadas (3a US$ 0,4047, 3b US$ 0,7809, 3c US$ 0,5849), registrado em `~/.config/genhacks/gastos.json`.

## Como rodar
- Casos do Murilo, da gravação: `python3 tools/run_cases.py --set murilo --show`.
- Variação, das respostas guardadas: `python3 tools/run_cases.py --set 3a --set hard --repeat data/variation-3c`.
