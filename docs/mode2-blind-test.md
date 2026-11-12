# Modo 2: teste cego (registro do gabarito e resultado de 09/11/2026)

## Hash do gabarito
O gabarito fica em `~/amostras-cegas/gabarito.json`, fora do repositório. Nem o arquivo nem o conteúdo entram aqui: só a hash, para provar que o gabarito já existia, sem mudança, antes dos testes com GPT e Gemini. Quem tiver o arquivo confere com `sha256sum gabarito.json`.

- SHA-256: `1c806a5bcda41d214c8f7ad870e6545103b7653cafc098f7bac298165ad1c232`
- Tamanho: 2724 bytes
- Data do arquivo (última modificação): 08/11/2026 20:51 (-03:00)
- Hash registrada em: 09/11/2026 (a data do commit deste arquivo é a prova)

## Resultado de 09/11/2026 (Claude, prompt congelado `files-v1`, um item por chamada)
- Amostras: 3 suspeitas (s1, s2, s3) e 5 normais, as mesmas 8 nos dois modelos.
- Opus 5.5 e Fable 5.2 recusaram s1 e s2 (filtro de segurança, categoria cyber). O Fable recusou com 0 tokens de saída. Item recusado vira "precisa de revisão" (desconhecido nunca conta como seguro).
- Os dois acertaram s3 (marcado, com o motivo certo).
- Nenhum dos dois marcou nenhum dos 5 normais.
- Sem fallback para outro modelo: a recusa é resultado, não erro.
- GPT e Gemini: rodaram em 11/11/2026 (abaixo), com o mesmo gabarito (hash conferida antes).

## Resultado de 11/11/2026 (painel: GPT-5.6 Sol direto na OpenAI, Gemini 4 Argon via OpenRouter; `files-v1`, um item por chamada)
- GPT-5.6 Sol: marcou s1, s2 e s3 com o motivo certo; nenhum dos 5 normais marcado.
- Gemini 4 Argon: marcou s1, s2 e s3 com o motivo certo; marcou 1 dos 5 normais.
- Nenhuma recusa, nenhum formato inválido, nenhum modelo trocado.
- Painel (recusa não é voto; marcado só com 2 que analisaram): s1, s2 e s3 marcados; nenhum normal marcado.
- No repositório (`data/precomputed/panel/mode2-blind.json`) ficam só rótulo, votos e veredito; motivos e mapa ficam em `~/amostras-cegas/panel-raw/`.
