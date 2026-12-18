"""Sonda sites de leiloeiros: mostra se respondem e como listam os imóveis."""
import re, sys, requests
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
for url in sys.argv[1:]:
    print("=" * 80, "\n", url)
    try:
        r = requests.get(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR"}, timeout=40)
    except Exception as e:
        print("ERRO", e); continue
    t = r.text
    print("status", r.status_code, "bytes", len(t), "tipo", r.headers.get("content-type"))
    print("titulo", (re.search(r"<title>(.*?)</title>", t, re.S | re.I) or [None, ""])[1].strip()[:120])
    print("R$:", t.count("R$"), "| captcha:", bool(re.search("captcha|cloudflare|radware|challenge", t, re.I)))
    links = sorted(set(re.findall(r'href="([^"]*(?:lote|imovel|imoveis|leilao|oferta|offer)[^"]*)"', t, re.I)))
    print("links", len(links)); [print("  ", l[:150]) for l in links[:15]]
    apis = sorted(set(re.findall(r'https?://[a-z0-9.-]*(?:api|query|search|graphql)[a-z0-9.-]*[^"\'\s<>]*', t, re.I)))
    print("apis", len(apis)); [print("  ", a[:160]) for a in apis[:15]]
    for pat in (r"\$\.(?:ajax|post|get)\(", r"fetch\(", r"url\s*:", r"prd-api", r"/api/", r"\.ashx", r"axios"):
        for m in list(re.finditer(pat, t))[:4]:
            print("  ctx", pat, "::", t[max(0, m.start()-60):m.start()+200].replace("\n", " ")[:260])
    m = re.search(r'id="__NEXT_DATA__"[^>]*>(.{0,1500})', t, re.S)
    if m: print("NEXT_DATA:", m.group(1)[:1500])
    if "json" in (r.headers.get("content-type") or ""):
        print("json:", t[:1500])
