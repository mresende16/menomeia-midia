"""Robô de comentários do @menomeiaconcurso.

  python comentarios.py testar      só lê: confere permissões, posts e comentários (não responde nada)
  python comentarios.py rodar       responde votos A/B e elogios; quem comenta MAPA recebe a amostra e quem comenta APOSTILA recebe os links das apostilas no direct
  python comentarios.py pendentes   (no computador) mostra as dúvidas que esperam resposta humana

O repositório é público: o log e o comentarios.json guardam só IDs, nunca nome nem texto de quem comentou.
"""
import json, os, re, sys, time, unicodedata, zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

import publicar as P

AQUI = Path(__file__).resolve().parent
ESTADO = AQUI / "comentarios.json"
CFG = json.loads((AQUI / "config.json").read_text(encoding="utf-8")).get("comentarios", {})
DIAS = CFG.get("dias", 10)          # só comentários recentes
MAX_ACOES = CFG.get("max_acoes", 25)  # por rodada
LOJA = "https://menomeiaconcursos.github.io"
AMOSTRA = f"{LOJA}/materiais/amostra-mapas-me-nomeia.pdf"

VOTO = [
    "Voto {x} anotado! 🗳️ A próxima parte sai em breve. Segue o perfil pra não perder.",
    "Anotado: {x}! 📝 Se ganhar, o próximo episódio vai por esse caminho.",
    "Boa! Voto {x} contado ✅ Fica de olho que a continuação vem aí.",
    "Voto {x} registrado! 💛 Quem vence a gente conta no próximo vídeo.",
]
ELOGIO = [
    "Valeu demais! 💛 Bora juntos até a nomeação.",
    "Que bom que ajudou! 🙌 Salva o post pra revisar depois.",
    "Obrigado! Isso motiva a gente a trazer mais conteúdo. 💪",
    "Valeu! 💛 Se quiser 3 mapas mentais grátis, comenta MAPA aqui.",
]
MAPA_PUBLICO = [
    "Te mandei no direct! 📩 Se não aparecer, olha em Solicitações de mensagem.",
    "Enviado no direct! 📩 Confere lá (às vezes cai em Solicitações).",
]
APOSTILAS = (
    "🏦 Banco do Brasil: " + LOJA + "/apostila-bb/\n"
    "🏦 CAIXA: " + LOJA + "/apostila-caixa/\n"
    "🏦 BNB: " + LOJA + "/apostila-bnb/\n"
    "⚖️ TJ-SP Escrevente: " + LOJA + "/apostila-tjsp/\n"
    "🏛️ Prefeitura de Contagem: " + LOJA + "/apostila-contagem/\n"
    "📘 Português: " + LOJA + "/apostila-portugues/\n"
    "📗 Matemática e RL: " + LOJA + "/apostila-matematica/\n"
    "💻 Informática: " + LOJA + "/apostila-informatica/\n"
)
# A Meta só aceita resposta privada de até 1000 caracteres, e uma mensagem só por comentário.
MAPA_DM = (
    "Oi! Aqui está a sua amostra grátis com 3 mapas mentais do Me Nomeia: crase, porcentagem "
    "e a conta do chute no Cebraspe 👇\n{link}\n\n"
    "Se gostar, tem mapas mentais por matéria a partir de R$ 9,90 e apostilas completas a R$ 47,00 "
    "(com mnemônicos, pegadinhas das bancas e simulado). Tudo aqui:\n" + LOJA + "/\n\n"
    "Qualquer dúvida, é só responder aqui. Bons estudos! 💛"
)
APOSTILA_DM = (
    "Oi! Aqui estão as apostilas do Me Nomeia. Todas têm mnemônicos, pegadinhas das bancas e simulado no fim. "
    "Cada uma sai por R$ 47,00 (até 12x), com o PDF na hora e garantia de 7 dias:\n" + APOSTILAS +
    "\n📝 Para treinar: cadernos com 250 questões e gabarito comentado de cada apostila, R$ 29,90 cada, na loja."
    "\nTodos os materiais: " + LOJA + "/\n\n"
    "Qualquer dúvida, é só responder aqui. Bons estudos! 💛"
)
APOSTILA_PUBLICO = [
    "Te mandei os links das apostilas no direct! 📩 Se não aparecer, olha em Solicitações de mensagem.",
    "Enviado no direct! 📩 Lá tem o link de cada apostila (às vezes cai em Solicitações).",
]
for _m in (MAPA_DM.format(link=AMOSTRA), APOSTILA_DM):
    assert len(_m) <= 1000, f"direct com {len(_m)} caracteres (máximo 1000)"
ELOGIOS = ("top", "otimo", "otima", "amei", "adorei", "show", "parabens", "massa", "incrivel", "muito bom",
           "muito boa", "obrigad", "valeu", "perfeito", "sensacional", "excelente", "demais", "ajudou", "maravilh")
PERGUNTA = re.compile(r"\?|^(como|quando|qual|quais|quanto|onde|tem |vai |pode|sera|e o |e a |alguem)")
RE_VOTO = re.compile(r"^(?:eu\s+)?(?:voto|vou de|escolho|fico com|letra|opcao)?\s*[(\[]?([ab])[)\]]?"
                     r"(?:\s*(?:com certeza|claro|sempre|sem duvida|total))?[\s!.,]*$")


def norm(t):
    t = unicodedata.normalize("NFKD", t.lower())
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", t).strip()


def so_emoji(t):
    s = re.sub(r"\s", "", t)
    return bool(s) and not re.search(r"\w", s)


VAZIAS = {"a", "o", "as", "os", "de", "da", "do", "com", "e", "so", "nas", "nos", "na", "no", "um", "uma", "pra", "para"}


def opcoes_da_legenda(legenda):
    """{'A': {'monta', 'ciclo', ...}, 'B': {...}} a partir das linhas 'A) ...' e 'B) ...' da legenda."""
    ops = {}
    for letra, txt in re.findall(r"^\s*([AB])\)\s*(.+)$", legenda or "", re.M):
        ops[letra] = {w for w in re.findall(r"\w+", norm(txt)) if len(w) > 2 and w not in VAZIAS}
    return ops


def classificar(texto, ops=None):
    t = norm(texto)
    sem_emoji = re.sub(r"[^\w\s?!.,()\[\]]", "", t).strip()
    if re.search(r"\bapostilas?\b", t) and len(t) <= 80 and "?" not in t:
        return "apostila", None
    if re.search(r"\bmapas?\b", t) and len(t) <= 80:
        return "mapa", None
    m = RE_VOTO.match(sem_emoji)
    if m and len(sem_emoji) <= 30:
        return "voto", m.group(1).upper()
    if ops and "?" not in t and len(sem_emoji) <= 60:
        palavras = set(re.findall(r"\w+", sem_emoji))
        m = re.match(r"^(?:eu\s+)?(?:voto|vou de|escolho|fico com|letra|opcao)?\s*[(\[]?([ab])\b", sem_emoji)
        if m and ops.get(m.group(1).upper(), set()) & palavras:
            return "voto", m.group(1).upper()  # "A ciclo com as 12"
        hits = {k: len(v & palavras) for k, v in ops.items()}
        melhor = max(hits, key=hits.get) if hits else None
        if melhor and hits[melhor] >= min(2, len(ops[melhor])) and hits[melhor] > 0 and list(hits.values()).count(hits[melhor]) == 1:
            return "voto", melhor  # "tô dentro" sem a letra
    if PERGUNTA.search(t):
        return "pendente", None
    if so_emoji(texto) or (len(t) <= 120 and any(e in t for e in ELOGIOS)):
        return "elogio", None
    return "pendente", None


def escolher(lista, chave):
    return lista[zlib.crc32(chave.encode()) % len(lista)]


def carregar():
    if ESTADO.is_file():
        return json.loads(ESTADO.read_text(encoding="utf-8"))
    return {"vistos": {}, "dm": None}


def salvar(st):
    ESTADO.write_text(json.dumps(st, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def midias(ig, tok, limite=50):
    r = P.api("GET", f"{ig}/media", {"fields": "id,timestamp,comments_count,media_product_type,caption", "limit": limite}, tok)
    return r.get("data", [])


def comentarios(mid, tok):
    r = P.api("GET", f"{mid}/comments", {"fields": "id,text,username,timestamp,replies{username}", "limit": 50}, tok)
    return r.get("data", [])


def pagina_da_conta(ig, tok):
    r = P.api("GET", "me/accounts", {"fields": "id,access_token,instagram_business_account"}, tok)
    for pg in r.get("data", []):
        if (pg.get("instagram_business_account") or {}).get("id") == ig:
            return pg["id"], pg["access_token"]
    raise P.Falha("a página do Facebook ligada ao Instagram não apareceu em me/accounts")


def dm_privada(cid, texto, ig, tok, st):
    """Resposta privada a um comentário (a única DM que a Meta deixa mandar primeiro)."""
    dados = {"recipient": json.dumps({"comment_id": cid}), "message": json.dumps({"text": texto}, ensure_ascii=False)}
    modos = [st["dm"]] if st.get("dm") else ["ig", "pagina"]
    erro = None
    for modo in modos:
        try:
            if modo == "ig":
                P.api("POST", f"{ig}/messages", dados, tok)
            else:
                pid, ptok = pagina_da_conta(ig, tok)
                P.api("POST", f"{pid}/messages", dados, ptok)
            st["dm"] = modo
            return
        except P.Falha as e:
            erro = e
    raise erro


def responder(cid, texto, tok):
    P.api("POST", f"{cid}/replies", {"message": texto}, tok)


def cmd_testar():
    c = P.ler_cred()
    ig, eu = P.conta(c)
    tok = c["IG_TOKEN"]
    print(f"conta ok: @{eu.get('username')}")
    try:
        perms = P.api("GET", "me/permissions", {}, tok).get("data", [])
        ok = sorted(p["permission"] for p in perms if p.get("status") == "granted")
        print("permissões:", ", ".join(ok) or "(nenhuma listada)")
    except P.Falha as e:
        print("permissões: não consegui listar:", e)
    ms = midias(ig, tok)
    print(f"posts lidos: {len(ms)}; com comentários: {sum(1 for m in ms if m.get('comments_count'))}")
    alvo = next((m for m in ms if m.get("comments_count")), None)
    if alvo:
        try:
            cs = comentarios(alvo["id"], tok)
            print(f"leitura de comentários: ok ({len(cs)} no post {alvo['id']})")
        except P.Falha as e:
            print("leitura de comentários: FALHOU:", e)
    for nome, fn in (("conversas pela conta IG", lambda: P.api("GET", f"{ig}/conversations", {"platform": "instagram"}, tok)),
                     ("conversas pela página", lambda: P.api("GET", f"{pagina_da_conta(ig, tok)[0]}/conversations",
                                                             {"platform": "instagram"}, pagina_da_conta(ig, tok)[1]))):
        try:
            fn()
            print(f"direct ({nome}): ok")
        except P.Falha as e:
            print(f"direct ({nome}): FALHOU: {e}")
    print("amostra:", "no ar" if P.no_ar(AMOSTRA) else "AINDA NÃO ESTÁ NO AR", AMOSTRA)


def cmd_rodar():
    c = P.ler_cred()
    ig, eu = P.conta(c)
    tok, eu_nome = c["IG_TOKEN"], (eu.get("username") or "").lower()
    st = carregar()
    limite = datetime.now(timezone.utc) - timedelta(days=DIAS)
    acoes, cont = 0, {"voto": 0, "elogio": 0, "mapa": 0, "apostila": 0, "pendente": 0, "erro": 0}
    for m in midias(ig, tok):
        if not m.get("comments_count"):
            continue
        if datetime.fromisoformat(m["timestamp"].replace("+0000", "+00:00")) < limite - timedelta(days=30):
            continue
        ops = opcoes_da_legenda(m.get("caption"))
        for cm in comentarios(m["id"], tok):
            cid = cm["id"]
            antes = st["vistos"].get(cid, {}).get("acao")
            if (antes and antes != "pendente") or (cm.get("username") or "").lower() == eu_nome:
                continue
            if datetime.fromisoformat(cm["timestamp"].replace("+0000", "+00:00")) < limite:
                st["vistos"][cid] = {"acao": "antigo"}
                continue
            if any((r.get("username") or "").lower() == eu_nome for r in (cm.get("replies") or {}).get("data", [])):
                st["vistos"][cid] = {"acao": "ja_respondido"}
                continue
            tipo, letra = classificar(cm.get("text") or "", ops)
            if antes == "pendente" and tipo == "pendente":
                continue
            reg = {"acao": tipo, "media": m["id"], "quando": datetime.now(timezone.utc).isoformat(timespec="minutes")}
            if tipo == "pendente":
                st["vistos"][cid] = reg
                cont["pendente"] += 1
                continue
            if acoes >= MAX_ACOES:
                break
            try:
                if tipo == "apostila":
                    dm_privada(cid, APOSTILA_DM, ig, tok, st)
                    responder(cid, escolher(APOSTILA_PUBLICO, cid), tok)
                elif tipo == "mapa":
                    dm_privada(cid, MAPA_DM.format(link=AMOSTRA), ig, tok, st)
                    responder(cid, escolher(MAPA_PUBLICO, cid), tok)
                elif tipo == "voto":
                    responder(cid, escolher(VOTO, cid).format(x=letra), tok)
                else:
                    responder(cid, escolher(ELOGIO, cid), tok)
                cont[tipo] += 1
                acoes += 1
            except P.Falha as e:
                reg = {**reg, "acao": "erro_" + tipo, "erro": str(e)[:120]}
                cont["erro"] += 1
                print(f"  erro em {cid} ({tipo}): {e}")
            st["vistos"][cid] = reg
            salvar(st)
            time.sleep(4)
    salvar(st)
    print("rodada:", ", ".join(f"{k} {v}" for k, v in cont.items()))


def cmd_pendentes():
    if P.NA_NUVEM:
        sys.exit("Só no computador: o log do GitHub é público.")
    c = P.ler_cred()
    tok = c["IG_TOKEN"]
    st = carregar()
    ids = [k for k, v in st["vistos"].items() if v.get("acao") in ("pendente",) or v.get("acao", "").startswith("erro_")]
    if not ids:
        return print("Nenhum comentário esperando resposta.")
    for cid in ids:
        try:
            cm = P.api("GET", cid, {"fields": "text,username,timestamp,media{permalink}"}, tok)
            print(f"[{cid}] @{cm.get('username')} ({cm.get('timestamp', '')[:16]}) {cm.get('media', {}).get('permalink', '')}\n    {cm.get('text')}")
        except P.Falha as e:
            print(f"[{cid}] não li: {e}")


def cmd_resolver(cid, texto=None):
    """Responde (ou só marca como resolvido) um pendente: python comentarios.py resolver <id> ["resposta"]."""
    c = P.ler_cred()
    st = carregar()
    if texto:
        responder(cid, texto, c["IG_TOKEN"])
    st["vistos"].setdefault(cid, {})["acao"] = "respondido_a_mao" if texto else "resolvido"
    salvar(st)
    print("ok", cid)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "testar":
        cmd_testar()
    elif cmd == "rodar":
        cmd_rodar()
    elif cmd == "pendentes":
        cmd_pendentes()
    elif cmd == "resolver" and len(sys.argv) >= 3:
        cmd_resolver(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    else:
        print(__doc__)
