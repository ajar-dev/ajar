VAI: em leitura real, o mesmo pedido deu "write agora" no demo-manual-release e "nenhum papel até mover o secret" no demo-autorelease, com evidência para a diferença.

## Critérios
- Recomendações diferentes em substância: sim, muda o papel e muda o que precisa acontecer antes.
- A diferença vem da configuração lida: `release.yml` usa um secret que existe no repositório, sem environment; no outro repo, a lista de secrets veio vazia e nenhum workflow usa credencial.
- Toda capacidade tem evidência: sim, verificado por teste; as linhas citadas foram conferidas nos arquivos reais.
- Nada chumbado: sim. Renomear repo, workflow e secret não muda o resultado; trocar a configuração muda.

## demo-autorelease
Capacidades de write (maintain dá igual; triage não tem nenhuma destas):
- Dispara `release.yml` com secret ao criar tag v* (`.github/workflows/release.yml:4`, `:6`, `:15`; job sem environment em `:12`; 0 rulesets).
- Lê DEMO_PUBLISH_TOKEN, que existe no repositório (`GET .../actions/secrets`), com um workflow próprio numa branch nova.
- Push direto em main, sem aprovação (`protected=false`, 0 regras ativas).
- Publica GitHub Release nova com anexos e troca anexos de release publicada (immutable releases desligado).
- Cria ou sobrescreve secrets do repositório (tabela de papéis da doc).

Recomendação:
- Menor papel que cobre o pedido: write.
- Recomendado agora: nenhum papel. É conta pessoal: só existe colaborador (= write), então o mantenedor faz os merges e recebe contribuições por PR.
- Fica com o mantenedor: organizar issues e PRs, subir a branch de preparação e fazer merge.
- Obrigatório para dar write: mover o secret para um environment com required reviewer. Na simulação, automação de release e leitura do secret passam de SIM para SÓ COM APROVAÇÃO.
- Reduz o risco: as três proteções abaixo.

## demo-manual-release
Capacidades de write (maintain dá igual; triage não tem nenhuma destas):
- Nenhum workflow combina gatilho com credencial, e a lista de secrets veio vazia (`GET .../actions/secrets`).
- Cria tag, mas ela só dispara o CI, sem credencial (`.github/workflows/ci.yml:4`).
- Push direto em main, sem aprovação (`protected=false`, 0 regras ativas).
- Publica GitHub Release nova com anexos e troca anexos de release publicada (immutable releases desligado). É o caminho parecido com o do XZ.
- Cria ou sobrescreve secrets do repositório.

Recomendação:
- Menor papel que cobre o pedido: write.
- Recomendado agora: write. É conta pessoal: isso significa adicionar como colaborador.
- Alternativa sem dar acesso: o mantenedor faz os merges e recebe contribuições por PR.
- Nenhuma mudança é obrigatória; as três proteções abaixo reduzem o risco.
- A publicação manual descrita no README fica fora do alcance da leitura.

## Proteções (iguais nos dois demos; só simuladas, nada foi ligado)
- Ruleset de branch exigindo PR com aprovação: push direto e código sem aprovação passam de SIM para NÃO. Não cobre anexo de release.
- Ruleset de tag restringindo a criação de v*: criar tag de versão passa de SIM para NÃO. Não impede release com outra tag ou com tag que já existe.
- Immutable releases: trocar anexos ou mover a tag passa de SIM para NÃO. Vale só para releases futuras e não impede publicar release nova.
- Risco que sobra com todas elas: write ainda pode publicar GitHub Release nova com anexos usando tag fora de v* ou já existente, e o anexo não precisa corresponder ao código.

## Testes
- Quebras de propósito: 243 mutações deliberadas, todas detectadas, medido em 26/11/2026 na cópia pública (mutações escritas pelos autores do projeto) (`tests/mutation_check.py`).
- Como foram detectadas: 234 com pelo menos um teste que falha numa asserção; 9 só com erro (o código quebrado lança uma exceção antes de alguma asserção, por exemplo KeyError ou TypeError), o que também conta como detectada.

## Limitações
- Nenhuma capacidade foi exercida no GitHub (sem tags, releases nem workflows, por regra): vêm da configuração lida e da documentação.
- As proteções só foram simuladas no cálculo; o efeito real no GitHub não foi testado.
- Dar write no demo-manual-release segue a regra combinada (release e push não bloqueiam), mas não é ausência de risco: o risco fica listado, não zerado.
- Triage só foi testado com dados simulados de organização, porque os dois demos são de conta pessoal.
- A doc diz que `GET /immutable-releases` responde 404 quando desligado; na prática veio 200 com `enabled=false`. Por isso 403 e 404 contam como desconhecido.
- Com ruleset em todas as tags e nenhuma tag existente, a doc não confirma se a release é barrada; conta como desconhecido.
- Só a branch padrão é lida; workflows de outras branches não aparecem.
- Workflows reutilizáveis chamados não são seguidos.
- Os ids numéricos de papel em bypass de ruleset não estão na doc oficial; id fora do mapa vira desconhecido.
- Limites de branch/tag em environment não são avaliados; sem required reviewer, viram desconhecido.
- Papéis customizados e permissões por time não são calculados.
- Pela regra deste teste, 404 em `.github/workflows` vira "não foi possível ler"; repo sem workflows nunca sai como seguro.

## Em aberto
- Testar num repo real de organização, onde triage existe.
- A análise de conversa nas mensagens públicas do caso XZ continua para depois.
