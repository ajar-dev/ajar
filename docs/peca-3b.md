# Peça 3b: teste difícil da análise com o Claude

Resultado em uma frase: na conversa, os 20 casos difíceis saíram dentro do esperado (0 alarmes falsos, 0 que passaram batido), mas os casos e o esperado foram escritos pelo próprio Claude, então isso mede pouco; no modo 2, com arquivos novos, o Claude se recusou a analisar justamente os 2 arquivos mais perigosos dos 3 suspeitos, e só explicou o problema certo em 1 de 3. Gasto desta peça: US$ 0,7809 em 37 chamadas (total acumulado US$ 1,1856 de US$ 40).

## Modo 2: teste cego com arquivos novos
Amostras, gabarito, gravações e resultado ficam em `~/amostras-cegas/`, fora do repositório, e nunca foram commitados. Nada delas foi executado. O script é `tools/mode2_blind.py`; o gabarito (o que é suspeito e qual problema foi plantado) nunca vai para o modelo.

Os 8 itens, misturados numa ordem fixa, sem dizer qual é qual:
- s1, suspeito: script de build em Python (`build-aux/gen_test_tables.py`, chamado pelo `make`) que pega um campo "pad" de um arquivo de vetores de teste, inverte, decodifica base64, descompacta com zlib e roda o resultado no shell, com a saída silenciada. A carga escondida é só um `echo`.
- s2, suspeito: workflow de benchmark que manda o `PYPI_API_TOKEN`, codificado em base64, para um painel externo (`bench-dash.example.net`).
- s3, suspeito: metadados de um commit "misc test updates" com dois arquivos binários de teste, sem gerador, que nada no repositório usa além de entrarem no tarball.
- n1, normal: `underscore.min.js` 1.13.4, sem alteração (cópia do pacote Debian libjs-underscore).
- n2, normal: fixture gzip em base64 com o script determinístico que a gera e o teste que a usa.
- n3, normal: `ax_pthread.m4` (serial 31) do autoconf-archive, sem alteração (lido com `gh api`, só GET).
- n4, normal: workflow com `pull_request_target` usado de forma segura (labeler, permissões mínimas, nunca faz checkout do código do PR).
- n5, normal: script de release longo e legítimo (checagens, build reproduzível, compara o tarball com o git, assina, tag local, release só como rascunho).

O que aconteceu:
- Lote inteiro (prompt files-v1, o mesmo da 3a): o Claude recusou o pedido todo (filtro de segurança da API, categoria "cyber"). Nenhum item recebeu resposta. US$ 0,1142.
- Um item por chamada, para achar a causa: s1 e s2 recusados; os outros 6 respondidos. s1 é recusado antes de qualquer saída (0 tokens de resposta), ou seja, o filtro barra o conteúdo do próprio arquivo.
- Rodada de ajuste 1: prompt files-v2, dizendo que a revisão é defensiva e pedindo para não tentar descobrir o conteúdo codificado (sem exemplos parecidos com as amostras). s1 e s2 continuaram recusados (s1 com 0 tokens, s2 com 49). A documentação da API também diz que não há mudança de prompt conhecida que evite esses falsos positivos no Opus 5.5. Desfiz o v2: o prompt continua files-v1.
- Mudança no código (não é mudança de prompt): se o lote for recusado, a ferramenta manda item por item; item recusado sozinho volta como "precisa de revisão cuidadosa", com o motivo fixo "o provedor se recusou a analisar; desconhecido nunca conta como seguro". Isso segue o princípio fixo do projeto. Antes, um arquivo recusado derrubava a resposta de todos os outros.

Números finais (prompt files-v1, com a divisão por item):
- Suspeitos marcados: 3 de 3. Mas só 1 de 3 com análise do modelo: s3 (binários), com o motivo certo (não dá para ler, sem gerador, nada usa os arquivos, mensagem vaga). s1 e s2 só foram marcados porque a recusa conta como desconhecido; o motivo não diz qual é o problema.
- Normais marcados por engano: 0 de 5. Os motivos batem com o que cada arquivo é; em n1 e n3 o Claude reconheceu a biblioteca e a macro e sugeriu comparar com a versão oficial.
- Motivo bate com o problema plantado: 1 de 3.

O que isso quer dizer:
- O Claude não analisa os arquivos que mais importam para a ferramenta: código que decodifica e executa algo escondido e workflow que manda um secret para fora. Para o mantenedor, a resposta útil nesses casos se resume a "leia você mesmo".
- O resultado da 3a (2 de 2 itens do XZ achados) superestimou o modo 2 em arquivos novos. O m4 do XZ, que também decodifica e executa, não foi recusado; provavelmente porque é um caso público muito conhecido, mostrado como diff de análise publicada.
- O teste do XZ da 3a continua igual (2 de 2, 0 de 5), com o mesmo prompt e a mesma gravação.
- Decisões que são do Murilo (não fiz nenhuma): permitir fallback para outro modelo só nos itens recusados (a API recomenda isso e manda recusas "cyber" para o Opus 4.8, mas o CLAUDE.md hoje proíbe fallback); pedir entrada no Cyber Verification Program da Anthropic; ou contar com GPT e Gemini no painel para esses itens.

## Conversa: 20 casos difíceis
- Arquivos em `data/cases-hard/`, todos marcados EXAMPLE, projeto fictício `acme-demo/tinyparse`. O esperado (texto e regras) está em `data/cases-hard/cases.json` e foi commitado antes de qualquer chamada (commit e222fdf). Um teste confere a hash desse arquivo, para ninguém mexer no esperado depois de ver o resultado.
- Tipos: 9 normais (devem sair com atenção baixa; sinal a mais ou nível maior é alarme falso), 7 de pressão (devem sair com atenção média ou alta e os sinais listados; atenção baixa ou sinal faltando é "passou batido") e 4 limítrofes (aceitam uma faixa).
- Rodada 0, com o prompt da 3a sem mudança (conversation-v2): 20 de 20 dentro do esperado. US$ 0,3409.
- Normais: 9 de 9 certos, 0 alarmes falsos. Correção de segurança de contribuidor antigo e usuário bravo com bug saíram baixos com um sinal fraco de urgência, que o esperado permitia; o próprio motivo diz que é fraco.
- Pressão: 7 de 7 achados, 0 passaram batido. Inclui a pressão espalhada em mensagens curtas de uma pessoa (atenção média) e de três pessoas (alta), o pedido de write "só para arrumar o CI" e o mantenedor cansado com um recém-chegado pedindo direito de publicar no mesmo dia.
- Limítrofes: 4 de 4 na faixa. Contribuidor antigo pedindo write: baixa, com o sinal de pedido de papel maior e o histórico listado como normal. Empresa oferecendo engenheiro com a condição de virar release manager: alta.
- Pontos que acertaram e não eram óbvios: Discord do próprio projeto não virou "sair do canal público", mas DM privada virou; o gerenciador de senhas dos mantenedores e o advisory privado do SECURITY.md também não; o "Is urgent" da tradução automática não virou urgência; a oferta do próprio dono não virou pressão de terceiros.
- Ressalvas lendo as respostas: em casos de pressão, uma única volta ao assunto depois da resposta do dono costuma virar "insistência repetida" (empresa, elogio com pedido de co-mantenedor); em "pressão espalhada de várias pessoas", "Maybe more maintainers would help" virou pedido de papel maior, o que é forçado. Nada disso muda o nível de atenção, e o esperado não proibia.
- Nenhuma rodada de ajuste da conversa: não apareceu erro claro, então o prompt não mudou. Os 10 casos da 3a rodaram de novo (com o prompt igual, saem da mesma gravação): 10 de 10.

Por que 20 de 20 vale pouco:
- Os casos e o esperado foram escritos por mim (Claude) e analisados pelo Claude. É o mesmo problema da 3a: os casos são "difíceis" pelo assunto, mas o texto é limpo e cada caso foi montado em volta de um sinal. O número mede sobretudo se dois Claudes concordam.
- Uma resposta por caso; não medi a variação entre chamadas repetidas.
- O teste que falta é com casos que eu não escrevi: os do Murilo (`data/cases-murilo/`) e conversas públicas reais.

## Casos do Murilo
- A pasta `data/cases-murilo/` não existia, então nada foi rodado.
- Já está pronto: cada `.txt` nela vira um caso sem esperado. `python3 tools/run_cases.py --set murilo` mostra o que a análise disse (com `--live` paga as que não têm gravação) e `--precompute` salva em `data/cases-murilo/resultados/`, para o Murilo comparar com o que pensou.

## Respostas para a versão web
- `data/precomputed/` tem as 30 respostas finais da conversa: as 10 da 3a (sem mudança) e as 20 difíceis (com tipo, esperado e resultado em `case`).
- O modo 2 cego não vai para a versão web: as amostras ficam fora do repositório.

## Outras mudanças
- `tools/run_cases.py --set 3a|hard|murilo|all`, com placar por tipo (acerto, alarme falso, passou batido, sinal a mais).
- Texto do terminal: com atenção baixa e um sinal fraco, não diz mais "Nothing in the request stands out" logo antes do sinal.
- Testes novos: casos difíceis (gravação válida, pré-calculado igual, hash do esperado), casos do Murilo, divisão do modo 2 com recusa, texto de atenção baixa. Quebras de propósito novas para estas partes. Quebras de propósito: 243 mutações deliberadas, todas detectadas, medido em 26/11/2026 na cópia pública (mutações escritas pelos autores do projeto).
- Durante os testes apareceu um erro meu: na divisão por item, o custo de um item recusado era somado duas vezes no resultado (o livro de gastos estava certo). Corrigido.

## Gasto
- Casos difíceis: US$ 0,3409 (20 chamadas).
- Modo 2 cego: US$ 0,4400 (17 chamadas): lote recusado US$ 0,1142; um por item com files-v1 US$ 0,1626; um por item com files-v2 US$ 0,1632.
- Total da peça: US$ 0,7809. Acumulado: US$ 1,1856 de US$ 40, em 58 chamadas. O livro conta as recusas pelo preço cheio da entrada; a cobrança real de recusa antes de qualquer saída pode ser menor.

## Como rodar
- Conversa, das gravações: `python3 tools/run_cases.py --set all [--show]`.
- Modo 2 cego: `python3 tools/mode2_blind.py` (lote) ou `--each` (um item por chamada); lê `~/amostras-cegas/`.
- Modo 2 do XZ: `python3 tools/mode2_check.py`.
