# menomeia-midia: publicador do @menomeiaconcurso

Publica Reels, carrosséis, fotos e Stories no Instagram **@menomeiaconcurso** pela **API oficial do Instagram**
(app "Me Nomeia Publicador" no Meta for Developers). Roda no **GitHub Actions** a cada 15 minutos, então
funciona com o computador desligado.

A pasta `fila/` é servida pelo GitHub Pages (`https://mresende16.github.io/menomeia-midia/fila/...`):
a Meta baixa a mídia de lá. Cada arquivo sai da fila assim que é publicado.

## Peças
| Arquivo | O que é |
|---|---|
| `publicar.py` | o publicador (`python publicar.py ajuda`) |
| `config.json` | fuso, horários de postagem (12:00 e 19:00) e endereço do Pages |
| `fila/` | peças esperando a vez (formato em `fila/LEIA-ME.md`) |
| `agenda.json` | estado de cada peça: pendente, ok, falhou, incerto |
| `.github/workflows/publicar.yml` | roda `publicar.py rodar` a cada 15 min |
| `.github/workflows/renovar-token.yml` | renova o token (vale 60 dias) nos dias 1 e 15 |

## Segredos (Settings → Secrets → Actions, nunca no código)
- `IG_TOKEN`: token de longa duração do Instagram
- `IG_USER_ID`: ID da conta profissional
- `GH_PAT`: token do GitHub só deste repositório (permissão Secrets: escrita), usado para salvar o token renovado

## Do PC
```
python publicar.py planejar    # agenda as peças novas da fila e envia para o GitHub
python publicar.py status
python publicar.py agora ID    # antecipa uma peça
python publicar.py repetir ID  # depois de conferir uma peça "incerta" ou "falhou"
```
Estado `incerto` = o pedido final saiu sem resposta, pode ter publicado: conferir no Instagram antes de `repetir`.
Uma rodada com `falhou` ou `incerto` fica vermelha no GitHub, e o GitHub avisa por e-mail.
