# Fila de publicação

Ponha aqui as peças prontas. O nome do arquivo (o número `NNN`) é o ID da peça.

| Peça | Arquivos | Vira |
|---|---|---|
| Reel | `001.mp4` + `001.txt` (legenda) | Reel (também aparece no feed) |
| Foto | `002.jpg` ou `.png` + `002.txt` | Post de foto (PNG é convertido para JPEG) |
| Carrossel | pasta `003/` com 2 a 10 imagens/vídeos (`01.png`, `02.png`...) + `003.txt` | Carrossel, na ordem dos nomes |
| Story | `004.story.mp4` ou `004.story.jpg` | Story (sem legenda) |

Depois: `python publicar.py planejar` põe as peças novas nos próximos horários livres de `config.json`.

Regras da API: vídeo de Reel vertical 9:16, de 3 s a 15 min; imagem até 8 MB; legenda até 2.200 caracteres e 30 hashtags; até 50 posts por 24 h.
