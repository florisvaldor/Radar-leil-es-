"""Coletor automático do Radar de leilões.

Busca imóveis na Caixa, no Portal Zuk e no Mega Leilões, abre as fichas
da Caixa que importam, calcula o deságio e grava site/data/imoveis.json.

Se uma fonte falhar, mantém os imóveis dela da coleta anterior.
Uso: python coletor/coletar.py
"""
import concurrent.futures as cf
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import unicodedata

import requests
from bs4 import BeautifulSoup

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAIDA = os.path.join(RAIZ, "site", "data", "imoveis.json")
CAIXA_PC = os.path.join(RAIZ, "coletor", "caixa_pc.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
UFS = ("AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS "
       "SC SE SP TO").split()
CODUF = {"11": "RO", "12": "AC", "13": "AM", "14": "RR", "15": "PA", "16": "AP", "17": "TO",
         "21": "MA", "22": "PI", "23": "CE", "24": "RN", "25": "PB", "26": "PE", "27": "AL",
         "28": "SE", "29": "BA", "31": "MG", "32": "ES", "33": "RJ", "35": "SP", "41": "PR",
         "42": "SC", "43": "RS", "50": "MS", "51": "MT", "52": "GO", "53": "DF"}


def log(*a):
    print(*a, flush=True)


def sessao():
    s = requests.Session()
    s.headers.update({"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9"})
    return s


def num(v):
    """'1.234,56' -> 1234.56 ; '41.91' -> 41.91"""
    v = str(v or "").replace("R$", "").strip()
    if "," in v:
        v = v.replace(".", "").replace(",", ".")
    try:
        return float(v)
    except ValueError:
        return 0.0


def norm(s):
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"['-]", " ", s.upper())).strip()


def get(s, url, tentativas=3, **kw):
    for i in range(tentativas):
        try:
            r = s.get(url, timeout=40, **kw)
            if r.status_code == 200:
                return r
            log(f"  {r.status_code} em {url[:90]}")
        except requests.RequestException as e:
            log(f"  erro em {url[:90]}: {e}")
        time.sleep(2 + 3 * i)
    return None


# ---------------------------------------------------------------- Caixa
def resp(t):
    t = (t or "").lower()
    if not t:
        return ""
    if "comprador" in t and "10%" in t:
        return "Comprador até 10%"
    if "comprador" in t or "arrematante" in t:
        return "Comprador paga"
    if "caixa" in t:
        return "Caixa paga"
    return ""


def ficha_caixa(s, link):
    r = get(s, link, tentativas=2)
    if not r:
        return None
    soup = BeautifulSoup(r.text, "html.parser")
    for tag in soup(["script", "style"]):
        tag.decompose()
    t = re.sub(r"\s+", " ", soup.get_text(" "))

    def g(rx):
        m = re.search(rx, t, re.I)
        return m.group(1).strip() if m else ""

    pag = g(r"FORMAS DE PAGAMENTO ACEITAS:(.*?)REGRAS")
    corte = r"\s*(Corretores credenciados|Regras da|Fazer uma proposta|Formas de pagamento|Voltar).*$"
    cond = re.sub(corte, "", g(r"Condomínio:(.*?)(?:Tributos:|$)"))[:220]
    trib = re.sub(corte, "", g(r"Tributos:(.*?)(?:Corretores|Regras da|$)"))[:220]
    return {
        "pag": pag[:200],
        "fin": ("Sim" if re.search("financiamento", pag, re.I) and not re.search("Exclusivamente à vista", pag, re.I) else "Não") if pag else "",
        "fgts": ("Sim" if re.search("FGTS", pag, re.I) else "Não") if pag else "",
        "cons": ("Sim" if re.search("cons[óo]rcio", pag, re.I) else "Não") if pag else "",
        "condTxt": cond, "trib": trib,
        "cond": resp(cond), "iptu": resp(trib),
        "datas": " | ".join(re.findall(r"\d{2}/\d{2}/\d{4} - \d{2}h\d{2}", t)),
        "matr": g(r"Matrícula\(s\):\s*(\S+)"),
        "comarca": g(r"Comarca:\s*(.*?)\s*Ofício")[:60],
        "averb": g(r"Averbação dos leilões negativos:\s*(.*?)\s*(?:Área|Endereço)")[:40],
    }


def coletar_caixa():
    s = sessao()
    linhas = []
    for uf in UFS:
        r = get(s, f"https://venda-imoveis.caixa.gov.br/listaweb/Lista_imoveis_{uf}.csv")
        if not r:
            raise RuntimeError(f"lista da Caixa {uf} não baixou")
        texto = r.content.decode("latin-1")
        rows = [l.split(";") for l in texto.splitlines() if l.count(";") > 8]
        hi = next((i for i, f in enumerate(rows) if any("Cidade" in c for c in f)), None)
        if hi is None:
            raise RuntimeError(f"{uf}: resposta inesperada (status {r.status_code}, {len(r.content)} bytes): {texto[:200]!r}")
        cab = [c.strip().lower() for c in rows[hi]]
        col = lambda *ks: next((i for i, h in enumerate(cab) if any(k in h for k in ks)), -1)
        c = dict(id=col("imóvel", "imovel"), uf=col("uf"), cid=col("cidade"), bai=col("bairro"),
                 end=col("endere"), pre=col("preço", "preco"), av=col("avalia"), ds=col("desconto"),
                 fi=col("financ"), de=col("descri"), mo=col("modalidade"), li=col("link"))
        for f in rows[hi + 1:]:
            v = lambda k: f[c[k]].strip() if 0 <= c[k] < len(f) else ""
            if not v("uf"):
                continue
            linhas.append({
                "id": v("id"), "fonte": "Caixa", "uf": v("uf").upper(), "cidade": v("cid").upper(),
                "bairro": v("bai"), "end": v("end"), "preco": num(v("pre")), "aval": num(v("av")),
                "desc": num(v("ds")), "fin": v("fi") if v("fi") in ("Sim", "Não") else "",
                "descricao": v("de"), "modal": v("mo"), "link": v("li"),
            })
        log(f"Caixa {uf}: {len(linhas)} acumulados")
        time.sleep(0.5)

    alvo = [o for o in linhas if o["desc"] >= 50 or o["fin"] == "Sim"]
    log(f"Caixa: abrindo {len(alvo)} fichas")

    def um(o):
        time.sleep(0.15)
        return o, ficha_caixa(s, o["link"])

    feitos = 0
    with cf.ThreadPoolExecutor(4) as ex:
        for o, fic in ex.map(um, alvo):
            feitos += 1
            if fic:
                o.update({k: v for k, v in fic.items() if v})
            if feitos % 500 == 0:
                log(f"  {feitos}/{len(alvo)} fichas")
    return linhas


# ---------------------------------------------------------------- cartões (Zuk e Mega)
def cartoes(html, padrao):
    """Devolve {link: texto do cartão} para cada imóvel de uma página."""
    soup = BeautifulSoup(html, "html.parser")
    chave = lambda a: (a.get("href") or "").split("?")[0]
    unicos = lambda el: len({chave(a) for a in el.find_all("a", href=True) if re.search(padrao, chave(a))})
    out = {}
    for a in soup.find_all("a", href=True):
        k = chave(a)
        if not re.search(padrao, k) or k in out:
            continue
        c = a
        while c.parent is not None and c.parent.name not in ("body", "[document]") and unicos(c.parent) == 1:
            c = c.parent
        out[k] = re.sub(r"\s+", " ", c.get_text(" ", strip=True))
    return out


def ler_zuk(link, t):
    ocup = ""
    m = re.search(r"(^| )(Desocupado|Ocupado)( |$)", t)
    if m:
        ocup = m.group(2)
    t = re.sub(r"^((Desocupado|Ocupado|Destaque|Novo|Exclusivo|Oportunidade|Imperdível|Último dia|Encerrado)\s+)+", "", t, flags=re.I)
    p = [x for x in link.split("/") if x]
    i = p.index("imovel") if "imovel" in p else -1
    if i < 0 or len(p) < i + 4:
        return None
    uf, cs, bs = p[i + 1].upper(), p[i + 2], p[i + 3]
    m = re.match(r"^(.*?) / ([A-Z]{2}) - (.*)$", t)
    if not m:
        return None
    pre = m.group(1).split(" ")
    nc = len([w for w in cs.split("-") if w])
    cidade, tipo = " ".join(pre[-nc:]), " ".join(pre[:-nc]) or "Outro"
    rw = m.group(3).split(" ")
    nb = len([w for w in bs.split("-") if w and w != "_"])
    bairro = " ".join(rw[:nb])
    end = re.split(r" [\d.]+(?:,\d+)?(?:m²|ha)| 1º leil| Valor R| Lance| 2º leil| Venda", " ".join(rw[nb:]))[0].strip()
    ar = re.search(r"([\d.]+,\d+|[\d.]+)(m²|ha) (\S+)", t)
    area, at = "", ""
    if ar:
        area = num(ar.group(1)) * (10000 if ar.group(2) == "ha" else 1)
        at = ar.group(3)
    l1 = re.search(r"1º leilão R\$ ([\d.,]+) (\d{2}/\d{2}/\d{4}) às (\d{2}):(\d{2})", t)
    l2 = re.search(r"2º leilão R\$ ([\d.,]+) (\d+) (\d{2}/\d{2}/\d{4}) às (\d{2}):(\d{2})", t)
    lv = re.search(r"(Lance inicial|Valor) R\$ ([\d.,]+) (?:(\d+) )?(\d{2}/\d{2}/\d{4}) às (\d{2}):(\d{2})", t)
    aval = preco = 0.0
    modal, datas = "", []
    if l1:
        aval = preco = num(l1.group(1))
        datas.append(f"{l1.group(2)} - {l1.group(3)}h{l1.group(4)}")
        modal = "Leilão"
    if l2:
        preco = num(l2.group(1))
        datas.append(f"{l2.group(3)} - {l2.group(4)}h{l2.group(5)}")
    if not l1 and lv:
        preco = num(lv.group(2))
        pc = float(lv.group(3)) if lv.group(3) else 0
        aval = preco / (1 - pc / 100) if pc else 0
        datas.append(f"{lv.group(4)} - {lv.group(5)}h{lv.group(6)}")
        modal = "Venda direta" if lv.group(1) == "Valor" else "Leilão"
    if not preco:
        return None
    desc_area = f", {area:g} de área {'do terreno' if at == 'terreno' else 'privativa'}" if area else ""
    return {
        "id": "ZUK-" + p[-1], "fonte": "Zuk", "uf": uf, "cidade": cidade.upper(), "bairro": bairro,
        "end": end, "preco": round(preco, 2), "aval": round(aval, 2),
        "desc": round(max(0, (1 - preco / aval) * 100), 2) if aval else 0,
        "descricao": f"{tipo}{desc_area}.", "modal": modal, "datas": " | ".join(datas),
        "ocup": ocup, "link": link,
    }


def coletar_zuk():
    s = sessao()
    base = "https://www.portalzuk.com.br/leilao-de-imoveis"
    r = get(s, base)
    if not r:
        raise RuntimeError("Zuk não abriu")
    todos = cartoes(r.text, r"/imovel/")
    token_el = BeautifulSoup(r.text, "html.parser").find("input", {"name": "_token"})
    token = token_el.get("value") if token_el else ""
    offset = 30
    for _ in range(300):
        try:
            rr = s.post(base + "/mais", timeout=40, headers={"X-Requested-With": "XMLHttpRequest", "Referer": base},
                        data={"limit": str(offset), "count_imovel_zuk": str(offset), "path": base,
                              "order": "data_leilao", "div_parceiro_count": "0", "_token": token})
        except requests.RequestException as e:
            log("  Zuk erro:", e)
            break
        novos = {k: v for k, v in cartoes(rr.text, r"/imovel/").items() if k not in todos}
        if rr.status_code != 200 or not novos:
            break
        todos.update(novos)
        offset += 30
        time.sleep(1)
    out = [x for x in (ler_zuk(k if k.startswith("http") else "https://www.portalzuk.com.br" + k, t)
                       for k, t in todos.items()) if x]
    log(f"Zuk: {len(out)} imóveis")
    return out


def ler_mega(link, t):
    m = re.search(r"(?:^|\s)\d+ \d+ (.+?) ([JX]\d{4,}) (.+?), ([A-Z]{2}) (\S+)", t)
    if not m:
        return None
    parts = m.group(1).split(" - ")
    bairro = parts[-3] if len(parts) >= 4 else ""
    desc = " - ".join(parts[:-3] if len(parts) >= 4 else parts[:-2])
    tipo = (re.match(r"^(.+?)(?= \d| \(|$)", desc) or [desc])[0].strip()
    ar = re.search(r"([\d.,]+) ?(m²|ha)", desc)
    area = num(ar.group(1)) * (10000 if ar.group(2) == "ha" else 1) if ar else 0
    rx = r"Praça: (\d{2}/\d{2}/\d{4}) às (\d{2}):(\d{2}) R\$ ([\d.,]+)"
    p1, p2 = re.search("1ª " + rx, t), re.search("2ª " + rx, t)
    pu = re.search(r"Data: (\d{2}/\d{2}/\d{4}) às (\d{2}):(\d{2}) R\$ ([\d.,]+)", t)
    aval = preco = 0.0
    datas = []
    if p1:
        aval = preco = num(p1.group(4))
        datas.append(f"{p1.group(1)} - {p1.group(2)}h{p1.group(3)}")
    if p2:
        preco = num(p2.group(4))
        datas.append(f"{p2.group(1)} - {p2.group(2)}h{p2.group(3)}")
    if not p1 and pu:
        preco = num(pu.group(4))
        datas.append(f"{pu.group(1)} - {pu.group(2)}h{pu.group(3)}")
    if not preco:
        v = re.search(r"R\$ ([\d.,]+)", t)
        preco = num(v.group(1)) if v else 0
    if not preco:
        return None
    return {
        "id": "MEGA-" + m.group(2), "fonte": "Mega Leilões", "uf": m.group(4), "cidade": m.group(3).upper(),
        "bairro": bairro, "end": desc, "preco": round(preco, 2), "aval": round(aval, 2),
        "desc": round(max(0, (1 - preco / aval) * 100), 2) if aval else 0,
        "descricao": f"{tipo}{f', {area:g} de área privativa' if area else ''}. {desc}",
        "modal": "Leilão " + m.group(5).lower(), "datas": " | ".join(datas), "link": link,
    }


def coletar_mega():
    s = sessao()
    todos = {}
    for p in range(1, 200):
        r = get(s, f"https://www.megaleiloes.com.br/imoveis?pagina={p}")
        if not r:
            break
        novos = {k: v for k, v in cartoes(r.text, r"[jx]\d{4,}").items() if k not in todos}
        if not novos:
            break
        todos.update(novos)
        time.sleep(0.5)
    out = [x for x in (ler_mega(k if k.startswith("http") else "https://www.megaleiloes.com.br" + k, t)
                       for k, t in todos.items()) if x]
    log(f"Mega: {len(out)} imóveis")
    return out


# ---------------------------------------------------------------- Frazão Leilões
NAO_IMOVEL = re.compile(r"ve[íi]culo|kombi|caminh[ãa]o|moto(?:cicleta)?\b|carro|trator|m[áa]quina|sucata|equipamento", re.I)


def ler_frazao(link, t):
    m = re.search(r"Lote nº (\S+) \d+ \d+ (.+?), (.+?) ([A-Z]{2}) (.*?)(?= 1º Leilão| Leilão:| Valor)", t)
    if not m or NAO_IMOVEL.search(m.group(2)):
        return None
    titulo, cidade, uf, end = m.group(2), m.group(3), m.group(4), m.group(5)
    cidade = cidade.strip(" ,")
    if "," in cidade:  # "Jardim Prudente, São Paulo": bairro antes da vírgula
        titulo, cidade = titulo + " em " + cidade.rsplit(",", 1)[0].strip(), cidade.rsplit(",", 1)[1].strip()
    partes = re.split(r" (?:no|na|nos|nas|em|do|da) ", titulo, maxsplit=1)
    tipo, bairro = partes[0], (partes[1] if len(partes) > 1 else "")
    rx = r"Leilão: (\d{2}/\d{2}/\d{4}) às (\d{2})h(\d{2}) R\$ ([\d.,]+)"
    l1, l2 = re.search("1º " + rx, t), re.search("2º " + rx, t)
    lu = re.search(r"(?<!º )" + rx, t)
    aval = preco = 0.0
    datas = []
    if l1:
        aval = preco = num(l1.group(4))
        datas.append(f"{l1.group(1)} - {l1.group(2)}h{l1.group(3)}")
        if l2:
            preco = num(l2.group(4))
            datas.append(f"{l2.group(1)} - {l2.group(2)}h{l2.group(3)}")
    elif lu:
        preco = num(lu.group(4))
        datas.append(f"{lu.group(1)} - {lu.group(2)}h{lu.group(3)}")
    if not preco:
        return None
    ar = re.search(r"([\d.]+,\d+|[\d.]+) ?m²", t)
    area = num(ar.group(1)) if ar else 0
    ocup = "Desocupado" if re.search("desocupad", t, re.I) else ("Ocupado" if re.search(r"\bocupad", t, re.I) else "")
    return {
        "id": "FRAZAO-" + link.rstrip("/").split("/")[-1].split("-")[0], "fonte": "Frazão Leilões",
        "uf": uf, "cidade": cidade.upper(), "bairro": bairro, "end": re.sub(r"\s*[\d.]+(?:,\d+)? ?m².*$", "", end)[:160],
        "preco": round(preco, 2), "aval": round(aval, 2),
        "desc": round(max(0, (1 - preco / aval) * 100), 2) if aval else 0,
        "descricao": f"{tipo}{f', {area:g} de área privativa' if area else ''}. {titulo}",
        "modal": "Leilão" if l1 or lu else "", "datas": " | ".join(datas), "ocup": ocup, "link": link,
    }


def coletar_frazao():
    s = sessao()
    base = "https://www.frazaoleiloes.com.br"
    bids = set()
    for pag in ("/", "/Home/Calendario", "/itau/leiloes", "/santander/leiloes", "/banco-inter/leiloes", "/judicial/leiloes"):
        r = get(s, base + pag, tentativas=2)
        if r:
            bids.update(re.findall(r"/leilao/(\d+)/", r.text))
        time.sleep(0.5)
    if not bids:
        raise RuntimeError("nenhum leilão encontrado na Frazão")
    todos = {}
    for bid in sorted(bids):
        r = get(s, f"{base}/Sale/SearchLotResult?bid={bid}&limit=1000&start=0&page=1", tentativas=2)
        if r:
            for k, v in cartoes(r.text, r"/lote/").items():
                todos.setdefault(k, v)
        time.sleep(0.7)
    out = [x for x in (ler_frazao(k if k.startswith("http") else base + k, t) for k, t in todos.items()) if x]
    log(f"Frazão: {len(bids)} leilões, {len(out)} imóveis")
    return out


# ---------------------------------------------------------------- juntar
ALIAS = {"RN|ASSU": "RN|ACU"}


def coordenadas(rows):
    """Põe latitude/longitude e o nome oficial da cidade (com acentos), igual para todas as fontes."""
    mun = {}
    with open(os.path.join(RAIZ, "coletor", "municipios.csv"), encoding="utf-8") as f:
        for r in csv.DictReader(f):
            mun[CODUF[r["codigo_uf"]] + "|" + norm(r["nome"])] = (float(r["latitude"]), float(r["longitude"]), r["nome"])
    por_nome = {}
    for chave in mun:
        uf_, nome_ = chave.split("|", 1)
        por_nome.setdefault(nome_, []).append(uf_)
    sem = set()
    for o in rows:
        if not o.get("uf"):  # sem estado: usa o da cidade, se o nome for único no Brasil
            ufs = por_nome.get(norm(o["cidade"]), [])
            if len(ufs) == 1:
                o["uf"] = ufs[0]
        k = o["uf"] + "|" + norm(o["cidade"])
        k = ALIAS.get(k, k)
        p = mun.get(k)
        if p:
            o["cidade"] = p[2]
        elif o["uf"] == "DF":  # regiões administrativas do DF: ponto de Brasília, mantém o nome
            p = mun.get("DF|BRASILIA")
            o["cidade"] = str(o["cidade"]).title()
        else:
            o["cidade"] = str(o["cidade"]).title()
            sem.add(k)
            continue
        h = hashlib.md5(o["id"].encode()).digest()  # espalha os pontos da mesma cidade
        o["lat"] = round(p[0] + (h[0] - 128) / 128 * 0.025, 5)
        o["lon"] = round(p[1] + (h[1] - 128) / 128 * 0.025, 5)
    log(f"Cidades sem localização: {sorted(sem)[:30]}")


def main():
    anterior = {}
    if os.path.exists(SAIDA):
        with open(SAIDA, encoding="utf-8") as f:
            for o in json.load(f).get("imoveis", []):
                anterior.setdefault(o.get("fonte", "Caixa"), []).append(o)

    rows, status = [], {}
    for nome, fn in (("Caixa", coletar_caixa), ("Zuk", coletar_zuk), ("Mega Leilões", coletar_mega), ("Frazão Leilões", coletar_frazao)):
        try:
            r = fn()
            if not r:
                raise RuntimeError("nenhum imóvel lido")
            rows += r
            status[nome] = {"ok": True, "imoveis": len(r)}
        except Exception as e:  # mantém a coleta anterior dessa fonte
            log(f"FALHOU {nome}: {e!r}")
            velho = anterior.get(nome, [])
            if nome == "Caixa" and os.path.exists(CAIXA_PC):  # coleta semanal feita pelo Chrome do computador
                with open(CAIXA_PC, encoding="utf-8") as f:
                    pc = json.load(f)
                if pc.get("imoveis"):
                    velho = pc["imoveis"]
                    status[nome] = {"ok": True, "imoveis": len(velho), "via": f"computador em {pc.get('coletado', '?')}"}
                    rows += velho
                    continue
            rows += velho
            status[nome] = {"ok": False, "imoveis": len(velho), "erro": str(e)[:200]}

    # Fontes coletadas pelo Chrome do computador (bloqueiam robôs na nuvem): coletor/<nome>_pc.json
    import glob
    for arq in sorted(glob.glob(os.path.join(RAIZ, "coletor", "*_pc.json"))):
        if arq == CAIXA_PC:
            continue
        try:
            with open(arq, encoding="utf-8") as f:
                pc = json.load(f)
            itens = pc.get("imoveis") or []
            rows += itens
            status[pc.get("fonte", os.path.basename(arq))] = {"ok": True, "imoveis": len(itens), "via": f"computador em {pc.get('coletado', '?')}"}
        except Exception as e:
            log(f"FALHOU {arq}: {e!r}")

    coordenadas(rows)
    agora = dt.datetime.now(dt.timezone(dt.timedelta(hours=-3))).strftime("%d/%m/%Y %H:%M")
    os.makedirs(os.path.dirname(SAIDA), exist_ok=True)
    with open(SAIDA, "w", encoding="utf-8") as f:
        json.dump({"atualizado": agora, "fontes": status, "imoveis": rows}, f, ensure_ascii=False, separators=(",", ":"))
    log(f"Gravado: {len(rows)} imóveis em {SAIDA}")
    if not any(v["ok"] for v in status.values()):
        sys.exit(1)


if __name__ == "__main__":
    main()
