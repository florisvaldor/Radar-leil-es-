# Radar de leilões

Site que reúne imóveis de leilão do Brasil todo (Caixa, Portal Zuk e Mega Leilões), com deságio, nota de oportunidade, filtros, ficha e mapa.

## Como funciona

- `coletor/coletar.py` busca os imóveis nos sites, abre as fichas da Caixa com deságio de 50% ou mais ou que aceitam financiamento, e grava `site/data/imoveis.json`.
- `.github/workflows/coletar.yml` roda o coletor **todo dia às 05:30** (horário de Brasília) e publica o site no GitHub Pages.
- Se uma fonte falhar num dia, o site mantém os imóveis dela da coleta anterior e mostra "(coleta anterior)" ao lado do nome.
- `site/index.html` é o Radar: lista, filtros, ficha e mapa com ruas.

## Configuração (uma vez só)

1. No repositório, vá em **Settings › Pages** e em "Source" escolha **GitHub Actions**.
2. Vá em **Actions**, abra "Coletar imóveis e publicar o site" e clique em **Run workflow** para a primeira coleta.
3. Quando terminar, o endereço do site aparece no resumo da execução.

## Rodar no próprio computador

```
pip install requests beautifulsoup4
python coletor/coletar.py
```

Depois abra `site/` com um servidor local (por exemplo `python -m http.server` dentro da pasta `site`).

## Observações

- A ocupação só é informada por alguns leiloeiros (como o Zuk). A Caixa não publica.
- Os dados de localização das cidades vêm de [kelvins/municipios-brasileiros](https://github.com/kelvins/municipios-brasileiros); o ponto no mapa é o da cidade, não o endereço exato.
- O mapa usa os mapas do OpenStreetMap. Com muitos acessos, vale trocar por um provedor pago.
