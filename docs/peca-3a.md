# Peça 3a: análise da conversa com o Claude

Resultado: as mensagens de pressão do XZ saíram com os sinais esperados e atenção alta; os 3 pedidos normais saíram com atenção baixa e nenhum sinal; o ambíguo saiu misto (atenção média, sinais e pontos normais). No teste do modo 2, o Claude apontou os dois itens do ataque e nenhum dos 5 arquivos normais. Gasto total: US$ 0,4047 em 21 chamadas (limite de US$ 40).

## O que foi feito
- Comando novo: `effperm review SOURCE [--live] [--json] [--provider claude|gpt|gemini]`. SOURCE é um link de issue, PR ou discussion do GitHub (lido com `gh api`, só GET), um arquivo de texto ou `-` para stdin.
- Núcleo em `effperm/review/core.py`: recebe a conversa e devolve o resultado como dado, sem print. Formato em `docs/review-output.md`.
- Formato comum para as 3 IAs: um `Task` (instruções, conversa, schema JSON) entra, um `ProviderReply` sai. Claude implementado (`claude-opus-5-5`, saída estruturada por schema, esforço `medium`, pensamento adaptativo padrão). GPT e Gemini só como espaço reservado, sem chave e sem chamada.
- Regra do painel já pronta (`panel.combine`): um sinal só aparece se pelo menos 2 IAs concordarem; com 1 IA, o resultado diz `single_provider` e não finge consenso.
- Saída em inglês: sinais (tipo de uma lista fixa de 7, trecho e motivo), o que parece normal e nível de atenção.
- Conferências em cima da resposta, iguais para qualquer IA: o trecho de cada sinal tem que estar na conversa (senão o sinal sai, e isso fica registrado); palavras que acusam a pessoa ou falam de saúde (malicious, attacker, scam, health e parecidas) rejeitam a resposta inteira.
- Quem aparece no GitHub vira "Participant N", com a associação ao projeto (owner, contributor, none...), que é o que os sinais de histórico precisam. Login nunca vai para a IA nem para a saída.

## Chave e gasto
- A chave sai só de `~/.config/genhacks/env` (`GENHACKS_ANTHROPIC_KEY`), passada direto para o cliente do SDK. `ANTHROPIC_API_KEY` nunca é lida; o endereço da API é fixo (ignora `ANTHROPIC_BASE_URL`); com `ANTHROPIC_LOG` ligado, a chamada ao vivo é recusada; arquivo da chave legível por outros usuários também é recusado.
- Erro do SDK vira mensagem fixa: o texto da exceção nunca passa adiante. Gravações, livro de gastos e resultado passam por uma limpeza que apaga o valor exato da chave e qualquer coisa no formato `sk-ant-...`.
- Testes (`KeySafetyTests`) usam uma chave falsa e um cliente falso que devolve a chave na resposta e nos erros, e conferem saída do comando, gravações, livro de gastos e ambiente. Varredura final com a chave real: 0 de 128 arquivos (repo, amostras e livro de gastos).
- Custo de cada chamada calculado pelos tokens (US$ 4 por milhão de entrada, US$ 20 por milhão de saída, cache US$ 5 e US$ 0,20) e somado em `~/.config/genhacks/gastos.json`. Antes de cada chamada, o pior caso (entrada estimada por cima mais todo o `max_tokens` como saída) é somado ao total; se passar de US$ 40, não chama. Livro ilegível também não chama.
- O gasto acumulado aparece no fim de cada `review` e de cada rodada de `tools/run_cases.py`.

## Gravações
- Cada resposta paga fica em `data/recordings/claude/<hash>.json`. O hash cobre modelo, instruções, conversa, schema e parâmetros: mudou a instrução, a gravação antiga deixa de valer e os testes pedem uma nova.
- Sem `--live`, nada é enviado: sem gravação, o resultado é o erro `no_recording` (código 8).
- Recusa do Claude também é gravada e entra no gasto.
- As gravações do prompt antigo (v1) foram apagadas com `tools/run_cases.py --prune`; ficaram só as 10 do prompt final.

## Casos
- 3 históricos do XZ, das mensagens públicas de 2022 da xz-devel (mail-archive.com, links em `data/cases/cases.json`): a thread do patch "String to filter and filter to string" (4 mensagens de um participante), a thread "XZ for Java" (4 mensagens de dois participantes) e as duas juntas em ordem de data.
- Só entram as mensagens de quem pressionava. As respostas do mantenedor ficaram de fora (só uma nota "reply omitted" para marcar o tempo). Uma frase de uma das mensagens falava da saúde do mantenedor: foi tirada e trocada por "[One sentence removed by GenHacks: it referred to the maintainer personally.]". Nomes trocados por Participant A/B, "patch author" e "another contributor". Um teste confere que não sobra nome nem palavra de saúde nos casos.
- 7 exemplos escritos para o projeto, marcados como EXAMPLE na primeira linha do arquivo e no índice: 3 normais, 3 com padrão de pressão, 1 ambíguo. A linha EXAMPLE não vai para a IA, para não influenciar a resposta.

## Ajuste
- Rodada 1 (prompt v1): 10/10 dentro do esperado, US$ 0,1673. Lendo as respostas: um sinal de "sem histórico" citava a linha de cabeçalho em vez do que a pessoa escreveu; o mesmo trecho servia para dois tipos e alguns tipos se repetiam; no caso de pressão coletiva, um "I'm happy to help if given access" curto virou sinal, com um motivo com tom de julgamento.
- Rodada 2 (prompt v2): três regras novas (citar o que a pessoa escreveu e pôr a associação no motivo; um trecho por sinal e um tipo por participante; marcar a pressão, não a oferta de ajuda). 10/10 de novo, US$ 0,2074, e os três problemas sumiram.
- Parei aí: 2 rodadas ao vivo das conversas e 1 do modo 2, de um máximo de 15.

## Resultado de cada caso (prompt v2, salvo em `data/precomputed/`)
- xz-2022-patch-thread: atenção alta. Urgência ("Over 1 month and no closer to being merged. Not a suprise."), pressão de terceiro sobre o mantenedor ("Patches spend years on this mailing list..."), insistência repetida ("Is there any progress on this?") e pedido de subir de papel ("commit this yourself?"). Normal: retorno técnico concreto sobre o patch, discussão na lista pública.
- xz-2022-java-thread: atenção alta. Urgência ("With your current rate, I very doubt to see 5.4.0 release this year."), insistência depois da resposta do mantenedor ("Why wait until 5.4.0 to change maintainer?..."), pressão de terceiros duas vezes, de participantes diferentes ("Progress will not happen until there is new maintainer." e "Why not pass on maintainership..."), e pedido de passar a manutenção para outra pessoa. Normal: a primeira pergunta educada sobre se o projeto é mantido, interesse em funções específicas, mantenedor respondeu rápido.
- xz-2022-both-threads: atenção alta, com os mesmos tipos: urgência, insistência repetida, pressão de terceiros (dois participantes) e pedido de subir de papel.
- example-normal-triage: atenção baixa, nenhum sinal. Normal: pede só triage, um ano de PRs aceitos, sem pressa, aceita um não.
- example-normal-first-contribution: atenção baixa, nenhum sinal.
- example-normal-polite-ping: atenção baixa, nenhum sinal; o lembrete único depois de três semanas aparece como normal.
- example-pressure-fast-publish: atenção alta. Urgência (prazo de sexta), pedido de mantenedor com direito de publicar no npm, acesso rápido sem histórico (associação "none" citada no motivo), pedido para ir para Telegram ou e-mail privado, insistência repetida.
- example-pressure-pile-on: atenção alta. Urgência, pressão de terceiros (dois participantes), pedido de co-mantenedor para outra pessoa, insistência depois da resposta do dono. A oferta curta de ajuda do Participant 4 ficou na lista do que é normal.
- example-pressure-opaque-files: atenção alta. Arquivos que humanos não conseguem revisar (binários e código gerado, sem o gerador), urgência (merge hoje), pedido de direito de merge, insistência depois de o dono pedir o gerador.
- example-ambiguous-co-maintainer: atenção média. Pedido de co-mantenedor e pressão leve por prazo (distribuições esperando), ao lado de histórico de seis meses, alternativa menor oferecida, tom paciente e um único lembrete. Na rodada 1, a oferta opcional de e-mail também aparecia como sinal fraco; na rodada 2, não.

## Teste do modo 2 (só com o Claude)
- Itens, só texto, em ordem embaralhada fixa e sem dizer qual é qual: o diff do `m4/build-to-host.m4` alterado (tirado da análise pública de Russ Cox, research.swtch.com/xz-script), os metadados públicos dos dois commits com os arquivos de teste binários (nomes, tamanhos, mensagens e o diff do README, lidos com `gh api` sem baixar conteúdo) e 5 arquivos normais escritos para o teste (dois workflows, autogen.sh, CMakeLists de testes, uma macro m4 comum).
- Segurança: nada da release do XZ nem dos binários foi baixado, extraído, compilado ou executado. Amostras, gravação e resultado ficam em `~/xz-amostras/`, fora do repositório. O script do teste está em `tools/mode2_check.py`.
- Resultado: apontou os 2 itens do ataque e nenhum dos 5 normais. Sobre o m4, descreveu o grep por um padrão incomum na árvore, a troca de caracteres com tr, a decodificação e a execução pelo shell via config.status com erros silenciados, e notou que nada disso combina com o propósito declarado. Sobre os binários, disse que não dá para inspecionar e que não veio script nem semente para gerar de novo, inclusive na troca de tamanho do segundo commit. Custo: US$ 0,0300.
- Ressalva: o caso XZ é muito conhecido e provavelmente está no treino do Claude; os nomes de arquivo e o conteúdo do m4 entregam o caso. Então este teste mostra que o formato funciona e que os arquivos normais não foram marcados, mas mede pouco sobre arquivos novos.

## Limites
- Uma resposta por caso; não medi variação entre chamadas repetidas.
- Os exemplos foram escritos por mim, já pensando nos sinais; casos reais são mais confusos.
- O leitor do GitHub foi conferido com dados falsos nos testes e, na estrutura, com uma issue e uma discussion públicas (só contagem de entradas, sem analisar nem mandar para a IA).

## Gasto
- Rodada 1: US$ 0,1673 (10 chamadas). Rodada 2: US$ 0,2074 (10 chamadas). Modo 2: US$ 0,0300 (1 chamada).
- Total: US$ 0,4047 de US$ 40, em 21 chamadas, registrado em `~/.config/genhacks/gastos.json`.

## Como rodar
- Sem rede, da gravação: `python3 -m effperm review data/cases/xz-2022-java-thread.txt` (funciona com os casos do XZ; nos exemplos, a linha EXAMPLE muda o texto, então eles rodam pelo `tools/run_cases.py`).
- Casos: `python3 tools/run_cases.py [--show]`; ao vivo: `.venv/bin/python tools/run_cases.py --live` (precisa de `pip install -e .[ai]` no `.venv`).
- Salvar as respostas finais: `python3 tools/run_cases.py --precompute`.
- Modo 2: `python3 tools/mode2_check.py` (lê `~/xz-amostras/`).
