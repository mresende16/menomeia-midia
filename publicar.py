"""Publicador do @menomeiaconcurso: publica Reels, carrosséis, fotos e Stories pela API oficial do Instagram.

Roda igual no PC e no GitHub Actions (nuvem, a cada 15 min, com o PC ligado ou desligado).
Esta pasta é o repositório público mresende16/menomeia-midia, servido pelo GitHub Pages:
a Meta baixa a mídia de  https://mresende16.github.io/menomeia-midia/fila/<arquivo>.

Fluxo
  1. Ponha as peças em  fila/  (formato em fila/LEIA-ME.md).
  2. `planejar` (no PC): converte imagens para JPEG, põe cada peça nova num horário livre
     e envia a fila para o GitHub. Em ~1 min a mídia está no ar.
  3. `rodar` (na nuvem, sozinho): publica a próxima peça vencida, apaga os arquivos dela da fila
     e grava a agenda. No máximo 1 peça por rodada.

Comandos
  python publicar.py testar            confere o token e mostra a conta e o limite de posts
  python publicar.py planejar          agenda as peças novas da fila e envia para o GitHub
  python publicar.py status            mostra a agenda
  python publicar.py rodar [--seco]    publica a próxima peça vencida (--seco: só simula)
  python publicar.py vigiar [MIN]      (na nuvem) plantão de MIN minutos publicando no horário
  python publicar.py agora ID          antecipa uma peça para "agora" (e envia a agenda)
  python publicar.py repetir ID        volta uma peça com falha/incerta para pendente
  python publicar.py renovar-token     renova o token de longa duração (vale 60 dias)

Token: variável IG_TOKEN (na nuvem, segredo do GitHub) ou ~/.config/menomeia/meta.env no PC.
"""
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")  # acentos certos no terminal do Windows

AQUI = Path(__file__).resolve().parent           # raiz do repositório
CONFIG = json.loads((AQUI / "config.json").read_text(encoding="utf-8"))
FUSO = ZoneInfo(CONFIG["fuso"])
FILA = AQUI / "fila"
AGENDA = AQUI / "agenda.json"
CRED = Path.home() / ".config" / "menomeia" / "meta.env"
VERSAO = os.environ.get('IG_API_VERSAO', CONFIG.get('api_versao', 'v23.0'))
API = f"https://graph.instagram.com/{VERSAO}"          # token do login do Instagram (IGAA...)
API_FB = f"https://graph.facebook.com/{VERSAO}"        # token de usuário do sistema (EAA...), login unificado


def token_sistema(token):
    """Token de usuário do sistema (portfólio empresarial): começa com EAA, usa graph.facebook.com e não expira."""
    return bool(token) and token.startswith("EAA")


def base_api(token):
    return API_FB if token_sistema(token) else API
NA_NUVEM = os.environ.get("GITHUB_ACTIONS") == "true"
EXT_IMG = {".jpg", ".jpeg", ".png", ".webp"}
EXT_VID = {".mp4", ".mov"}
TENTATIVAS = 2


class Falha(Exception):
    """A Meta recusou: nada foi publicado, pode tentar de novo."""


class Incerto(Exception):
    """O pedido final saiu e a resposta não voltou: pode ter publicado. Não repetir sozinho."""


# ---------------------------------------------------------------- credenciais
def ler_cred():
    c = {}
    if CRED.is_file():
        for linha in CRED.read_text(encoding="utf-8").splitlines():
            if "=" in linha and not linha.lstrip().startswith("#"):
                k, v = linha.split("=", 1)
                c[k.strip()] = v.strip().strip('"')
    c.update({k: os.environ[k] for k in ("IG_TOKEN", "IG_USER_ID") if os.environ.get(k)})
    if not c.get("IG_TOKEN"):
        sys.exit("Sem token: defina IG_TOKEN (segredo do GitHub) ou cole IG_TOKEN=... em " + str(CRED))
    return c


def gravar_cred(chave, valor):
    CRED.parent.mkdir(parents=True, exist_ok=True)
    linhas = CRED.read_text(encoding="utf-8").splitlines() if CRED.is_file() else []
    novas, achou = [], False
    for linha in linhas:
        if linha.split("=", 1)[0].strip() == chave:
            novas.append(f"{chave}={valor}")
            achou = True
        else:
            novas.append(linha)
    if not achou:
        novas.append(f"{chave}={valor}")
    CRED.write_text("\n".join(novas) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- API
def api(metodo, caminho, dados=None, token=None, final=False):
    """Chamada à API. O token vai no corpo/consulta e nunca é impresso."""
    dados = dict(dados or {})
    dados["access_token"] = token
    url = f"{base_api(token)}/{caminho.lstrip('/')}"
    if metodo == "GET":
        req = urllib.request.Request(url + "?" + urllib.parse.urlencode(dados), method="GET")
    else:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(dados).encode(), method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            erro = json.loads(e.read()).get("error", {})
            msg = erro.get("error_user_msg") or erro.get("message", "")
        except Exception:
            msg = ""
        raise Falha(f"HTTP {e.code} {msg}".strip())
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        if final:
            raise Incerto(f"sem resposta da Meta ({type(e).__name__})")
        raise Falha(f"rede fora ({type(e).__name__})")


def conta(c):
    if token_sistema(c["IG_TOKEN"]):
        if not c.get("IG_USER_ID"):
            sys.exit("Token de usuário do sistema: defina também IG_USER_ID (ID da conta do Instagram).")
        eu = api("GET", c["IG_USER_ID"], {"fields": "username,name"}, c["IG_TOKEN"])
        eu["account_type"] = "profissional"
        return c["IG_USER_ID"], eu
    eu = api("GET", "me", {"fields": "user_id,username,account_type"}, c["IG_TOKEN"])
    return eu.get("user_id") or eu.get("id"), eu


# ---------------------------------------------------------------- git
def git(*args, checar=True):
    r = subprocess.run(["git", "-C", str(AQUI), *args], capture_output=True, text=True)
    if checar and r.returncode != 0:
        raise SystemExit(f"git {args[0]} falhou: {r.stderr.strip()[:300]}")
    return r.stdout


def enviar(msg):
    """Grava fila + agenda no GitHub. Na nuvem o próprio workflow faz isso no fim."""
    if NA_NUVEM:
        return
    caminhos = ["fila"] + (["agenda.json"] if AGENDA.is_file() else [])
    git("add", "-A", *caminhos)
    if not git("status", "--porcelain", *caminhos).strip():
        return
    git("commit", "-q", "-m", msg)
    git("pull", "-q", "--rebase")
    git("push", "-q")
    print("Enviado para o GitHub.")


# ---------------------------------------------------------------- fila
def para_jpeg(p):
    """A API só aceita JPEG: converte PNG/WEBP no lugar."""
    if p.suffix.lower() in {".png", ".webp"}:
        from PIL import Image
        novo = p.with_suffix(".jpg")
        Image.open(p).convert("RGB").save(novo, quality=92)
        p.unlink()
        return novo
    return p


def ler_fila():
    """Cada peça: NNN.mp4 / NNN.jpg / NNN.story.mp4 / pasta NNN/ (carrossel), com legenda em NNN.txt."""
    pecas = {}
    if not FILA.is_dir():
        return pecas
    for p in sorted(FILA.iterdir()):
        if p.name.startswith((".", "_")) or p.name.upper().startswith("LEIA-ME"):
            continue
        if p.is_dir():
            itens = sorted(x for x in p.iterdir() if x.suffix.lower() in EXT_IMG | EXT_VID)
            if 2 <= len(itens) <= 10:
                pecas[p.name] = {"tipo": "carrossel", "arquivos": [x.relative_to(FILA).as_posix() for x in itens]}
            else:
                print(f"  aviso: carrossel {p.name} precisa ter de 2 a 10 imagens/vídeos (tem {len(itens)})")
        elif ".capa." in p.name.lower():
            continue  # capa de Reel: entra junto com o NNN.mp4 (veja abaixo)
        elif p.suffix.lower() in EXT_IMG | EXT_VID:
            base = p.name.split(".")[0]
            story = ".story." in p.name.lower()
            tipo = "story" if story else ("reel" if p.suffix.lower() in EXT_VID else "foto")
            pecas[base + ("-story" if story else "")] = {"tipo": tipo, "arquivos": [p.name]}
    for pid, peca in pecas.items():
        capa = FILA / f"{pid}.capa.jpg"
        if peca["tipo"] == "reel" and capa.is_file():
            peca["capa"] = capa.name
        leg = FILA / f"{pid.removesuffix('-story')}.txt"
        peca["legenda"] = leg.read_text(encoding="utf-8").strip() if leg.is_file() and peca["tipo"] != "story" else ""
    return pecas


def url_de(arq):
    return f"{CONFIG['pages_url'].rstrip('/')}/fila/{urllib.parse.quote(arq)}"


def no_ar(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
            return r.status == 200
    except Exception:
        return False


def tirar_da_fila(peca):
    """Depois de publicar: apaga a mídia e a legenda da fila (o envio grava a remoção no GitHub)."""
    pid = peca["id"].removesuffix("-story")
    for arq in peca["arquivos"] + ([peca["capa"]] if peca.get("capa") else []):
        (FILA / arq).unlink(missing_ok=True)
    if peca["tipo"] == "carrossel":
        shutil.rmtree(FILA / pid, ignore_errors=True)
    if peca["tipo"] != "story":
        (FILA / f"{pid}.txt").unlink(missing_ok=True)


# ---------------------------------------------------------------- agenda
def carregar():
    return json.loads(AGENDA.read_text(encoding="utf-8")) if AGENDA.is_file() else {"pecas": []}


def salvar(ag):
    tmp = AGENDA.with_suffix(".tmp")
    tmp.write_text(json.dumps(ag, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(AGENDA)


def proximos_horarios(ocupados, agora):
    dia = agora.date()
    while True:
        for h in CONFIG["horarios"]:
            hh, mm = map(int, h.split(":"))
            t = datetime(dia.year, dia.month, dia.day, hh, mm, tzinfo=FUSO)
            if t > agora and t.isoformat() not in ocupados:
                yield t
        dia += timedelta(days=1)


def cmd_planejar():
    for p in list(FILA.rglob("*")):
        if p.is_file() and p.suffix.lower() in {".png", ".webp"}:
            para_jpeg(p)
    ag = carregar()
    ja = {p["id"] for p in ag["pecas"]}
    novas = {k: v for k, v in ler_fila().items() if k not in ja}
    ocupados = {p["quando"] for p in ag["pecas"] if p["estado"] == "pendente"}
    livres = proximos_horarios(ocupados, datetime.now(FUSO))
    for pid, peca in novas.items():
        quando = next(livres)
        ag["pecas"].append({"id": pid, **peca, "quando": quando.isoformat(), "estado": "pendente",
                            "tentativas": 0, "media_id": None, "erro": None})
        print(f"  + {pid} ({peca['tipo']}) -> {quando:%d/%m %H:%M}")
    salvar(ag)
    print(f"{len(novas)} peça(s) nova(s) na agenda." if novas else "Nada novo na fila.")
    enviar(f"fila: {', '.join(novas) or 'atualização'}")


def cmd_status():
    ag = carregar()
    if not ag["pecas"]:
        return print("Agenda vazia.")
    for p in sorted(ag["pecas"], key=lambda x: x["quando"]):
        q = datetime.fromisoformat(p["quando"]).astimezone(FUSO)
        extra = f"  ({p['erro']})" if p.get("erro") else ""
        print(f"  {q:%d/%m %H:%M}  {p['estado']:<9} {p['tipo']:<9} {p['id']}{extra}")


def alterar(pid, **campos):
    ag = carregar()
    for p in ag["pecas"]:
        if p["id"] == pid:
            p.update(campos)
            salvar(ag)
            print(f"{pid}: {campos}")
            return enviar(f"agenda: {pid}")
    sys.exit(f"Peça {pid} não está na agenda.")


# ---------------------------------------------------------------- publicação
def esperar_pronto(cont, tok):
    for _ in range(60):  # vídeo: a Meta baixa e processa, até ~10 min
        st = api("GET", cont, {"fields": "status_code"}, tok).get("status_code")
        if st in (None, "FINISHED"):
            return
        if st in ("ERROR", "EXPIRED"):
            raise Falha(f"a Meta não aceitou a mídia ({st})")
        time.sleep(10)
    raise Falha("a mídia não ficou pronta em 10 min")


def item_dados(url, extra=None):
    eh_video = Path(urllib.parse.urlparse(url).path).suffix.lower() in EXT_VID
    d = {"video_url": url, "media_type": "VIDEO"} if eh_video else {"image_url": url}
    d.update(extra or {})
    return d


def publicar(peca, urls, tok, ig):
    tipo, leg = peca["tipo"], peca.get("legenda", "")
    if tipo == "reel":
        dados = {"media_type": "REELS", "video_url": urls[0], "caption": leg, "share_to_feed": "true"}
        if peca.get("capa"):
            dados["cover_url"] = url_de(peca["capa"])  # capa própria no feed e na grade do perfil
        cont = api("POST", f"{ig}/media", dados, tok)["id"]
    elif tipo == "foto":
        cont = api("POST", f"{ig}/media", {"image_url": urls[0], "caption": leg}, tok)["id"]
    elif tipo == "story":  # imagem ou vídeo, sempre com media_type=STORIES
        cont = api("POST", f"{ig}/media", item_dados(urls[0], {"media_type": "STORIES"}), tok)["id"]
    else:  # carrossel
        filhos = []
        for u in urls:
            f = api("POST", f"{ig}/media", item_dados(u, {"is_carousel_item": "true"}), tok)["id"]
            esperar_pronto(f, tok)
            filhos.append(f)
        cont = api("POST", f"{ig}/media", {"media_type": "CAROUSEL", "children": ",".join(filhos),
                                           "caption": leg}, tok)["id"]
    esperar_pronto(cont, tok)
    return api("POST", f"{ig}/media_publish", {"creation_id": cont}, tok, final=True)["id"]


def cmd_rodar(seco=False):
    ag = carregar()
    agora = datetime.now(FUSO)
    vencidas = sorted((p for p in ag["pecas"] if p["estado"] == "pendente"
                       and datetime.fromisoformat(p["quando"]) <= agora), key=lambda p: p["quando"])
    if not vencidas:
        return print("Nada vencido agora.")
    p = vencidas[0]
    print(f"{agora:%d/%m %H:%M} {p['id']} ({p['tipo']}){' [SECO]' if seco else ''}")
    urls = [url_de(a) for a in p["arquivos"]]
    extras = [url_de(p["capa"])] if p.get("capa") else []
    if seco:
        for u in urls:
            print(f"  {'no ar' if no_ar(u) else 'AINDA NÃO ESTÁ NO AR'}: {u}")
        return print("  legenda:", (p.get("legenda") or "(sem legenda)")[:80])
    fora = [u for u in urls + extras if not no_ar(u)]
    if fora and agora - datetime.fromisoformat(p["quando"]) < timedelta(minutes=40):
        # o GitHub Pages leva alguns minutos para pôr a mídia no ar: espera sem gastar tentativa
        return print(f"  aguardando a mídia subir no GitHub Pages: {fora[0]}")
    try:
        if fora:
            raise Falha(f"mídia ainda não está no GitHub Pages: {fora[0]}")
        c = ler_cred()
        ig = c.get("IG_USER_ID") or conta(c)[0]
        p["media_id"] = publicar(p, urls, c["IG_TOKEN"], ig)
        p.update(estado="ok", erro=None, publicado=datetime.now(FUSO).isoformat())
        print(f"  publicado: {p['media_id']}")
        tirar_da_fila(p)
    except Incerto as e:
        p.update(estado="incerto", erro=str(e))
        print(f"  INCERTO: {e}. Confira no Instagram; se não saiu: python publicar.py repetir {p['id']}")
    except Falha as e:
        p["tentativas"] = p.get("tentativas", 0) + 1
        p["erro"] = str(e)
        p["estado"] = "falhou" if p["tentativas"] >= TENTATIVAS else "pendente"
        print(f"  falha ({p['tentativas']}/{TENTATIVAS}): {e}")
    salvar(ag)
    enviar(f"publicação: {p['id']} {p['estado']}")
    if p["estado"] in ("falhou", "incerto"):
        sys.exit(1)  # deixa a rodada vermelha no GitHub (e o GitHub avisa por e-mail)


def gravar_nuvem(msg):
    """Na nuvem, dentro do vigia: grava fila + agenda no GitHub depois de cada peça."""
    git("add", "-A", "fila", "agenda.json", checar=False)
    if subprocess.run(["git", "-C", str(AQUI), "diff", "--cached", "--quiet"]).returncode == 0:
        return
    git("commit", "-q", "-m", msg, checar=False)
    for _ in range(4):
        r = subprocess.run(["git", "-C", str(AQUI), "pull", "-q", "--rebase"], capture_output=True, text=True)
        if r.returncode != 0:
            subprocess.run(["git", "-C", str(AQUI), "rebase", "--abort"], capture_output=True)
            print(f"  pull falhou: {r.stderr.strip()[:200]}")
        elif subprocess.run(["git", "-C", str(AQUI), "push", "-q"], capture_output=True).returncode == 0:
            return
        time.sleep(10)
    print("  AVISO: não consegui enviar a agenda; tento de novo na próxima peça.")


def cmd_vigiar(minutos):
    """Fica de plantão por N minutos: a cada minuto publica tudo o que venceu.
    O agendamento do GitHub atrasa horas em repositório pouco movimentado; o vigia não depende dele."""
    fim = time.time() + minutos * 60
    falhou = False
    print(f"Vigia ligado por {minutos} min ({datetime.now(FUSO):%d/%m %H:%M}).")
    while time.time() < fim:
        subprocess.run(["git", "-C", str(AQUI), "pull", "-q", "--rebase"], capture_output=True)
        agora = datetime.now(FUSO)
        while any(p["estado"] == "pendente" and datetime.fromisoformat(p["quando"]) <= agora
                  for p in carregar()["pecas"]):
            antes = json.dumps(carregar(), sort_keys=True)
            try:
                cmd_rodar()
            except SystemExit:
                falhou = True
            gravar_nuvem("publicador: agenda atualizada")
            if json.dumps(carregar(), sort_keys=True) == antes:
                break  # nada mudou: não fica em laço
            time.sleep(20)  # respiro entre posts seguidos
        time.sleep(60)
    print("Vigia encerrado.")
    if falhou:
        sys.exit(1)


# ---------------------------------------------------------------- token e conta
def cmd_testar():
    c = ler_cred()
    ig, eu = conta(c)
    print(f"Token ok: @{eu.get('username')} (conta {eu.get('account_type')}, id {ig})")
    if not NA_NUVEM and not c.get("IG_USER_ID"):
        gravar_cred("IG_USER_ID", ig)
        print("IG_USER_ID salvo no meta.env.")
    lim = api("GET", f"{ig}/content_publishing_limit", {"fields": "quota_usage,config"}, c["IG_TOKEN"])
    d = (lim.get("data") or [{}])[0]
    print(f"Posts nas últimas 24 h: {d.get('quota_usage', '?')} de {d.get('config', {}).get('quota_total', '?')}")


def cmd_renovar():
    """Renova o token. Na nuvem, grava o token novo em GITHUB_OUTPUT (mascarado) para o workflow salvar."""
    c = ler_cred()
    if token_sistema(c["IG_TOKEN"]):
        return print("Token de usuário do sistema: não expira, nada a renovar.")
    url = "https://graph.instagram.com/refresh_access_token?" + urllib.parse.urlencode(
        {"grant_type": "ig_refresh_token", "access_token": c["IG_TOKEN"]})
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            novo = json.loads(r.read())
    except urllib.error.HTTPError as e:
        sys.exit(f"Não renovou (HTTP {e.code}).")
    dias = int(novo.get("expires_in", 0)) // 86400
    if NA_NUVEM:
        print(f"::add-mask::{novo['access_token']}")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as f:
            f.write(f"token={novo['access_token']}\n")
    else:
        gravar_cred("IG_TOKEN", novo["access_token"])
    print(f"Token renovado; vale mais {dias} dias.")


def main():
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help", "ajuda"):
        return print(__doc__)
    cmd = a[0]
    if cmd == "testar":
        cmd_testar()
    elif cmd == "planejar":
        cmd_planejar()
    elif cmd == "status":
        cmd_status()
    elif cmd == "rodar":
        cmd_rodar(seco="--seco" in a)
    elif cmd == "vigiar":
        cmd_vigiar(int(a[1]) if len(a) > 1 else 330)
    elif cmd == "agora" and len(a) > 1:
        alterar(a[1], quando=datetime.now(FUSO).isoformat())
    elif cmd == "repetir" and len(a) > 1:
        alterar(a[1], estado="pendente", tentativas=0, erro=None)
    elif cmd == "renovar-token":
        cmd_renovar()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
