# Teste em organização (peça 2c)

Os demos foram transferidos para a organização `ajar-dev`. Fixtures regravadas em 08/11/2026 (dono agora `Organization`); configuração dos repositórios igual à de antes (DEMO_PUBLISH_TOKEN continua em demo-autorelease, valor falso). Saídas de `ajar check` com `prepare-release` (padrão) e `review-only`.

## ajar-dev/demo-autorelease (release publicada por workflow em tag, com secret)
- read (sem papel, repositório público): PR de fork, revisar e comentar.
- triage: organizar issues e PRs (labels, fechar, atribuir, milestones, pedir revisão). Não chega a código, tag, release nem secret.
- write: além do triage, push, push direto na main, merge sem aprovação, tags de versão, releases e troca de anexos, disparar o workflow de release com o secret, ler o secret com um workflow próprio numa branch nova, criar ou sobrescrever secrets.
- maintain: igual ao write aqui (nada da configuração atual muda entre os dois).
- admin: não é calculado pela ferramenta (ela só recomenda até maintain); pela documentação do GitHub, faz tudo do maintain e ainda muda rulesets, proteção de branch, environments e configurações do repositório.
- prepare-release: recomendado agora triage; o menor papel que cobre o pedido é write, depois de mover o DEMO_PUBLISH_TOKEN para um environment com revisor obrigatório. Enquanto isso, push da branch de preparação e merge ficam com o mantenedor.
- review-only: triage.

## ajar-dev/demo-manual-release (mantenedor publica à mão, sem secret)
- read: igual ao outro demo.
- triage: igual ao outro demo.
- write: push, push direto na main, merge sem aprovação, tags de versão, releases e troca de anexos, disparar workflows por tag (sem credencial), sobrescrever secrets.
- maintain: igual ao write aqui.
- admin: como no outro demo (fora do cálculo).
- prepare-release: write agora, com as proteções sugeridas (ruleset na main com 1 aprovação, ruleset de tag v*, immutable releases).
- review-only: triage.

## O que mudou em relação à conta pessoal
- demo-autorelease, prepare-release: na conta pessoal a recomendação imediata era "nenhum papel (só PR de fork)"; na organização é triage. Ou seja, quando o mantenedor fica com os merges, o triage aparece como alternativa.
- demo-autorelease, mudança obrigatória para chegar ao write: a mesma (secret num environment com revisor).
- demo-manual-release, prepare-release: não mudou (write, com as mesmas proteções).
- review-only, nos dois: na conta pessoal era "nenhum papel necessário"; na organização é triage, porque organizar issues e PRs passa a ser possível sem dar write.
- Linhas de triage e maintain: na conta pessoal diziam "não existe neste tipo de conta"; agora aparecem com o que cada um faz.
