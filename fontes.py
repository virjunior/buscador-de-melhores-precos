# -*- coding: utf-8 -*-
"""Fontes de preco.

Cada fonte e uma funcao que recebe o termo de busca e devolve uma lista de
ofertas cruas: {loja, titulo, preco, url, disponivel}. Quem decide se a oferta
serve e o buscador, nao a fonte.

Para somar uma fonte nova (Mercado Livre por API, SerpApi), escreva a funcao e
registre em FONTES no fim do arquivo.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.parse
import urllib.robotparser
from datetime import datetime
from pathlib import Path

import requests

log = logging.getLogger("buscador.fontes")

# Identidade honesta: diz o que e e deixa contato. Medido em 10/09/2026, o
# Kabum responde a isto exatamente como responde ao Chrome (mesma pagina, mesmo
# tamanho) - ele so recusa a string padrao "python-requests". Fingir navegador
# nao traz nada e tira da loja a chance de falar com voce.
UA = "BuscadorPrecos/1.0 (+contato: seu-email@exemplo.com)"

CABECALHO = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "pt-BR,pt;q=0.9",
}

TEMPO_LIMITE = 25
_robots_lidos: dict[str, urllib.robotparser.RobotFileParser | None] = {}


def permitido(url: str) -> bool:
  """O robots.txt do site libera este endereco para nos?

  Baixa o arquivo com o NOSSO cabecalho de proposito. O urllib.robotparser usa
  o user-agent padrao do Python, que varias lojas recusam com 403 - e a regra
  interna dele e tratar 403 como "tudo proibido". Em 10/09/2026 isso me fez
  concluir, errado, que o Mercado Livre proibia paginas que na verdade libera.
  Instrumento tambem erra: leia o arquivo com a mesma identidade da requisicao.
  """
  host = urllib.parse.urlparse(url).netloc
  if host not in _robots_lidos:
    leitor = urllib.robotparser.RobotFileParser()
    try:
      resposta = requests.get(f"https://{host}/robots.txt",
                              headers=CABECALHO, timeout=TEMPO_LIMITE)
      if resposta.status_code == 200:
        leitor.parse(resposta.text.splitlines())
      else:
        log.warning("robots.txt de %s veio HTTP %s; tratando como proibido",
                    host, resposta.status_code)
        leitor = None
    except requests.RequestException as erro:
      log.warning("robots.txt de %s ilegivel (%s); tratando como proibido",
                  host, type(erro).__name__)
      leitor = None
    _robots_lidos[host] = leitor

  leitor = _robots_lidos[host]
  return bool(leitor and leitor.can_fetch(UA, url))


def em_numero(valor) -> float | None:
  """Preco que veio como numero ou como texto de loja brasileira.

  '1.234,56' tem ponto de milhar e virgula de centavo; '199.90' e o contrario.
  Quem tem os dois sinais e brasileiro, e quem tem so virgula tambem. Errar
  isto faria R$ 1.234,56 virar R$ 1,23 - um preco cem vezes menor passaria por
  pechincha do seculo e disparava aviso na hora.
  """
  if isinstance(valor, bool):
    return None
  if isinstance(valor, (int, float)):
    return float(valor) if valor > 0 else None
  if not isinstance(valor, str):
    return None

  texto = valor.strip().replace("R$", "").replace(" ", "")
  if not texto:
    return None
  if "," in texto:
    texto = texto.replace(".", "").replace(",", ".")
  try:
    numero = float(texto)
  except ValueError:
    return None
  return numero if numero > 0 else None


def _next_data(html: str) -> dict | None:
  """Extrai o JSON que o Next.js embute na pagina."""
  achado = re.search(r'id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
  if not achado:
    return None
  try:
    return json.loads(achado.group(1))
  except json.JSONDecodeError:
    log.warning("__NEXT_DATA__ encontrado mas ilegivel")
    return None


def _talvez_json(valor):
  """Abre o valor quando ele e JSON guardado como TEXTO.

  Em 03/12/2026 o Kabum passou a embutir o catalogo assim: o
  props.pageProps.data, que era objeto, virou uma string de 757 KB com o JSON
  dentro. O .get() seguinte estourava AttributeError, o consultar() do
  buscador engolia a excecao como manda ("uma loja nao derruba as outras") e o
  Kabum passou a devolver zero oferta sem ninguem notar - na loja que e a
  principal de informatica aqui. Quem achou foi o controle da sonda.

  Aceitar as duas formas, em vez de trocar uma pela outra, porque nao se sabe
  se a string e definitiva: se o site voltar ao objeto, isto continua lendo.
  """
  if isinstance(valor, str):
    try:
      return json.loads(valor)
    except json.JSONDecodeError:
      log.warning("campo veio como texto e nao e json (%d chars)", len(valor))
      return {}
  return valor if isinstance(valor, dict) else {}


def buscar_kabum(termo: str) -> list[dict]:
  """Busca no Kabum e devolve as ofertas da pagina de resultados.

  Os produtos ficam em props.pageProps.data.catalogServer.data - e o 'data' do
  meio pode vir como objeto ou como texto com JSON dentro (ver _talvez_json).
  Vale ler esse caminho exato, e nao varrer o JSON inteiro atras de qualquer
  par nome+preco: a varredura cega traz banners de campanha ("OFERTAS KABUM",
  "9DO9") com preco, que viram oferta fantasma.
  """
  url = f"https://www.kabum.com.br/busca/{termo}"
  if not permitido(url):
    log.warning("robots.txt do Kabum nao libera %s - pulando", url)
    return []

  try:
    resposta = requests.get(url, headers=CABECALHO, timeout=TEMPO_LIMITE)
  except requests.RequestException as erro:
    log.warning("Kabum falhou em '%s': %s", termo, type(erro).__name__)
    return []

  if resposta.status_code != 200:
    log.warning("Kabum devolveu HTTP %s em '%s'", resposta.status_code, termo)
    return []

  dados = _next_data(resposta.text)
  if not dados:
    return []

  miolo = _talvez_json(dados.get("props", {}).get("pageProps", {})
                       .get("data", {}))
  catalogo = miolo.get("catalogServer", {}).get("data", [])
  if not catalogo:
    log.warning("Kabum: '%s' respondeu sem catalogo em "
                "props.pageProps.data.catalogServer.data - o site mudou de "
                "forma. Campos vistos: %s", termo,
                ", ".join(sorted(miolo)[:10]) or "nenhum")

  ofertas = []
  for item in catalogo:
    if not isinstance(item, dict):
      continue
    preco = item.get("priceWithDiscount") or item.get("price")
    nome = item.get("name")
    if not nome or not isinstance(preco, (int, float)) or preco <= 0:
      continue
    codigo = item.get("code")
    apelido = item.get("friendlyName", "")
    ofertas.append({
        "loja": "Kabum",
        "titulo": str(nome).strip(),
        "preco": float(preco),
        "url": (f"https://www.kabum.com.br/produto/{codigo}/{apelido}"
                if codigo else url),
        "disponivel": bool(item.get("available", True)),
    })

  log.info("Kabum '%s': %d ofertas cruas", termo, len(ofertas))
  return ofertas


# --------------------------------------------------------------------- VTEX

# Toda loja VTEX expoe o mesmo endereco publico de catalogo, sem chave e sem
# cota. Cada linha aqui e uma loja inteira - nao ha codigo por loja.
#
# Sondagem de 11/09/2026, 28 lojas de 9 categorias, sempre com a nossa
# identidade. Entraram as que liberam no robots.txt E devolvem preco de
# verdade, conferido oferta a oferta. Ficaram de fora: Centauro, Netshoes,
# Drogasil, Marisa, Petz, Havan, Extra e Leroy Merlin (403 no proprio
# robots.txt); Decathlon, Panvel, Renner, Madeira Madeira, Mobly, Kalunga, Pao
# de Acucar e Chipart (404 - nao sao VTEX, usam outra plataforma); Riachuelo e
# Boticario (ReadTimeout ate com 45s); Submarino (ConnectionError); Shoptime
# (200 com algo que nao e json); Carrefour (403 no www, 503 no mercado); Fast
# Shop (503 "DNS failure").
#
# A Obramax responde 206 com dados e o robots.txt dela devolve 403 para nos.
# Esta fora de proposito: 403 no robots e um nao, e nao se pergunta duas vezes.
#
# As categorias ainda nao sao usadas por ninguem - sao o dado medido que o
# roteamento da tela de busca livre vai precisar, para "racao" nao bater no
# Kabum nem "placa de video" na farmacia.
LOJAS_VTEX = {
    "americanas": ("Americanas", "www.americanas.com.br",
                   ("geral", "eletronico", "casa")),
    "telhanorte": ("Telhanorte", "www.telhanorte.com.br",
                   ("construcao", "ferramenta", "casa")),
    "drogaria_sp": ("Drogaria SP", "www.drogariasaopaulo.com.br",
                    ("farmacia", "higiene")),
    "pague_menos": ("Pague Menos", "www.paguemenos.com.br",
                    ("farmacia", "higiene")),
    "cea": ("C&A", "www.cea.com.br", ("moda", "calcado")),
    "cobasi": ("Cobasi", "www.cobasi.com.br", ("pet",)),
    "epoca": ("Epoca Cosmeticos", "www.epocacosmeticos.com.br",
              ("beleza", "perfume")),

    # Sondagem de 03/12/2026, pelo sonda.py: 52 candidatas, 15 aprovadas. As
    # dez daqui entraram sem UMA linha de codigo novo - e o que a tabela de
    # lojas existe para permitir. Cada uma foi conferida com preco de verdade
    # no termo de prova da categoria dela, nao pelo codigo HTTP.
    "atacadao": ("Atacadao", "www.atacadao.com.br", ("mercado",)),
    "mambo": ("Mambo", "www.mambo.com.br", ("mercado",)),
    "sams_club": ("Sam's Club", "www.samsclub.com.br", ("mercado",)),
    "super_muffato": ("Super Muffato", "www.supermuffato.com.br",
                      ("mercado",)),
    "max_titanium": ("Max Titanium", "www.maxtitanium.com.br",
                     ("suplemento",)),
    "track_field": ("Track&Field", "www.tf.com.br", ("esporte", "moda")),
    "authentic_feet": ("Authentic Feet", "www.authenticfeet.com.br",
                       ("esporte", "calcado")),
    "ri_happy": ("Ri Happy", "www.rihappy.com.br", ("brinquedo", "bebe")),
    "livraria_da_vila": ("Livraria da Vila", "www.livrariadavila.com.br",
                         ("livro",)),
    # "eletronico" tambem, conferido em 03/12/2026: "fone bluetooth" devolveu
    # 4 ofertas aqui e 10 na Chipart, fone de verdade e nao acessorio. Sem
    # essa palavra, alvo de fone - que e por onde este projeto nasceu - nao
    # chegava nas duas unicas lojas de hardware somadas desde o Kabum.
    "waz": ("Waz", "www.waz.com.br", ("informatica", "eletronico")),
}

POR_BUSCA_VTEX = 24  # a API aceita ate 50 por chamada; 24 e a pagina do site


def _link_do_produto(produto: dict, host: str, reserva: str) -> str:
  """O endereco publico da oferta - e nao o de bastidor.

  O campo 'link' da resposta as vezes aponta para o host interno da
  plataforma. Medido em 11/09/2026 na Epoca Cosmeticos: veio
  'epocacosmeticos.vtexcommercestable.com.br/...', e quem clicasse sairia da
  loja sem saber. Quando o host nao bate com o da loja, montamos o endereco a
  partir do 'linkText', que e o padrao do VTEX.
  """
  link = str(produto.get("link") or "")
  if link and urllib.parse.urlparse(link).netloc == host:
    return link
  apelido = str(produto.get("linkText") or "")
  if apelido:
    return f"https://{host}/{apelido}/p"
  return link or reserva


def _buscar_vtex(chave: str, termo: str) -> list[dict]:
  """Catalogo publico de uma loja VTEX.

  A resposta normal e HTTP **206**, nao 200: a API devolve uma faixa de
  resultados e diz no cabecalho 'resources' qual faixa e de quantos. Tratar
  206 como erro faria a fonte inteira parecer morta.

  Preco 0 com AvailableQuantity 0 nao e preco faltando - e vendedor sem
  estoque. Medido: numa busca por fones, dois dos quatro primeiros vinham
  assim, junto de ofertas legitimas de R$ 229 e R$ 199 no mesmo lote.
  """
  nome_loja, host, _ = LOJAS_VTEX[chave]
  url = (f"https://{host}/api/catalog_system/pub/products/search"
         f"?ft={urllib.parse.quote(termo)}&_from=0&_to={POR_BUSCA_VTEX - 1}")

  if not permitido(url):
    log.warning("robots.txt do %s nao libera %s - pulando", nome_loja, url)
    return []

  try:
    resposta = requests.get(url, headers={**CABECALHO,
                                          "Accept": "application/json"},
                            timeout=TEMPO_LIMITE)
  except requests.RequestException as erro:
    log.warning("%s falhou em '%s': %s", nome_loja, termo,
                type(erro).__name__)
    return []

  if resposta.status_code not in (200, 206):
    log.warning("%s devolveu HTTP %s em '%s'", nome_loja,
                resposta.status_code, termo)
    return []

  try:
    produtos = resposta.json()
  except json.JSONDecodeError:
    log.warning("%s respondeu algo que nao e json em '%s'", nome_loja, termo)
    return []

  if not isinstance(produtos, list):
    log.warning("%s: esperava lista de produtos, veio %s", nome_loja,
                type(produtos).__name__)
    return []

  ofertas = []
  for produto in produtos:
    if not isinstance(produto, dict):
      continue
    nome = str(produto.get("productName", "")).strip()
    if not nome:
      continue

    # Um produto tem varias variacoes (items) e cada uma varios vendedores.
    # Vale o mais barato entre os que tem estoque - e a mesma escolha que o
    # site faz para mostrar o "a partir de".
    melhor = None
    for item in produto.get("items", []):
      for vendedor in item.get("sellers", []):
        oferta = vendedor.get("commertialOffer", {})
        preco = oferta.get("Price")
        if not isinstance(preco, (int, float)) or preco <= 0:
          continue
        if not oferta.get("IsAvailable", oferta.get("AvailableQuantity", 0)):
          continue
        if melhor is None or preco < melhor:
          melhor = float(preco)

    if melhor is None:
      continue

    ofertas.append({
        "loja": nome_loja,
        "titulo": nome,
        "preco": melhor,
        "url": _link_do_produto(produto, host, url),
        "disponivel": True,
    })

  log.info("%s '%s': %d ofertas cruas (de %d produtos)", nome_loja, termo,
           len(ofertas), len(produtos))
  return ofertas


def _fonte_vtex(chave: str):
  """Fabrica a funcao de busca de uma loja VTEX.

  Uma funcao escrita a mao por loja seriam sete copias identicas do mesmo
  corpo - e sete lugares para esquecer de consertar quando algo mudar.
  """
  def buscar(termo: str) -> list[dict]:
    return _buscar_vtex(chave, termo)

  buscar.__name__ = f"buscar_{chave}"
  buscar.__doc__ = f"{LOJAS_VTEX[chave][0]} - catalogo VTEX, de graca e sem cota."
  return buscar


buscar_americanas = _fonte_vtex("americanas")


# ------------------------------------------------------------------ Shopify

# Toda loja Shopify responde ao mesmo /search/suggest.json, sem chave e sem
# cota - e por isso vale como familia, nao como loja, igual ao VTEX. Sondado
# em 03/12/2026 com preco conferido: sofa de R$ 1.763,37 na Oppa e estante de
# R$ 846,07 no Meu Movel de Madeira.
#
# Estas duas foram as primeiras lojas de MOVEL do projeto - a categoria estava
# vazia desde o comeco.
LOJAS_SHOPIFY = {
    "oppa": ("Oppa", "www.oppa.com.br", ("movel",)),
    "meu_movel": ("Meu Movel de Madeira", "www.meumoveldemadeira.com.br",
                  ("movel",)),
}

# O suggest.json nao aceita mais que isso por chamada, e nao ha paginacao
# nele: dez por loja e o teto da plataforma, nao uma escolha nossa.
POR_BUSCA_SHOPIFY = 10


def _buscar_shopify(chave: str, termo: str) -> list[dict]:
  """Busca sugestiva de uma loja Shopify.

  Duas decisoes medidas em 03/12/2026 na Oppa:

  O link sai do 'handle', nao do campo 'url'. O 'url' vem carimbado com a
  busca que o gerou ('?_pos=1&_psq=sofa&_psid=db5c40a77&_ss=e') - endereco
  descartavel, que amanha nao diz nada. O 'handle' monta /products/<handle>,
  que e o endereco de verdade do produto. E o mesmo cuidado do
  _link_do_produto no VTEX, por motivo diferente.

  O preco vem como TEXTO decimal ('1763.37') nas duas lojas sondadas. Fica o
  aviso para quem somar a terceira: existe tema de Shopify que devolve
  centavos inteiros (176337), e ai o preco sairia cem vezes maior. Conferir um
  preco a mao ao ligar loja nova desta familia - o em_numero nao tem como
  adivinhar qual dos dois e.
  """
  nome_loja, host, _ = LOJAS_SHOPIFY[chave]
  url = (f"https://{host}/search/suggest.json"
         f"?q={urllib.parse.quote(termo)}&resources[type]=product"
         f"&resources[limit]={POR_BUSCA_SHOPIFY}")

  if not permitido(url):
    log.warning("robots.txt do %s nao libera %s - pulando", nome_loja, url)
    return []

  try:
    resposta = requests.get(url, headers={**CABECALHO,
                                          "Accept": "application/json"},
                            timeout=TEMPO_LIMITE)
  except requests.RequestException as erro:
    log.warning("%s falhou em '%s': %s", nome_loja, termo,
                type(erro).__name__)
    return []

  if resposta.status_code != 200:
    log.warning("%s devolveu HTTP %s em '%s'", nome_loja,
                resposta.status_code, termo)
    return []

  try:
    bruto = resposta.json()
  except json.JSONDecodeError:
    log.warning("%s respondeu algo que nao e json em '%s'", nome_loja, termo)
    return []

  produtos = (((bruto.get("resources") or {}).get("results") or {})
              .get("products") or [])

  ofertas = []
  for produto in produtos:
    if not isinstance(produto, dict):
      continue
    nome = str(produto.get("title", "")).strip()
    preco = em_numero(produto.get("price")) or em_numero(
        produto.get("price_min"))
    if not nome or not preco:
      continue
    apelido = str(produto.get("handle") or "").strip()
    ofertas.append({
        "loja": nome_loja,
        "titulo": nome,
        "preco": preco,
        "url": (f"https://{host}/products/{apelido}" if apelido
                else f"https://{host}{produto.get('url', '')}"),
        "disponivel": bool(produto.get("available", True)),
    })

  log.info("%s '%s': %d ofertas cruas (de %d produtos)", nome_loja, termo,
           len(ofertas), len(produtos))
  return ofertas


def _fonte_shopify(chave: str):
  def buscar(termo: str) -> list[dict]:
    return _buscar_shopify(chave, termo)

  buscar.__name__ = f"buscar_{chave}"
  buscar.__doc__ = f"{LOJAS_SHOPIFY[chave][0]} - Shopify, de graca e sem cota."
  return buscar


# ------------------------------------------- JSON embutido na propria pagina

# Loja que nao e de plataforma conhecida mas publica o catalogo como JSON
# dentro da pagina de busca. Aqui cada loja precisa do CAMINHO dentro do JSON
# e do nome dos campos, porque isso e invencao de cada site - por isso a
# tabela e de dicionarios, e nao de tuplas como as outras duas: sao sete
# informacoes por loja, e numa tupla ninguem lembraria a ordem.
#
# O caminho NUNCA e descoberto na hora. Varredura cega atras de qualquer par
# nome+preco traz banner de campanha com preco, que vira oferta fantasma - foi
# medido no Kabum. O caminho sai da sonda, e uma pessoa confere antes de colar.
#
# O Kabum continua com funcao propria de proposito: ele usa /busca/<slug> em
# vez de ?q=, guarda o catalogo como texto dentro do JSON, e e a fonte mais
# usada do projeto. Nao se refatora o que acabou de ser consertado.
LOJAS_JSON = {
    "chipart": {
        "nome": "Chipart",
        "host": "www.chipart.com.br",
        "categorias": ("informatica", "eletronico", "games"),
        "busca": "/pesquisa?q={termo}",
        "caminho": ("props", "pageProps", "data", "search", "produtos"),
        "campos": {"titulo": "nomeProduto", "preco": "precoVenda",
                   "estoque": "comEstoque", "link": "linkProduto"},
        # Medido em 24/09 e confirmado em 03/12/2026: a busca dela e um OU e
        # ela NUNCA diz "nao achei". 'xyzabc123', que nao e nada, devolve
        # produto; 'Edifier TWS1 Pro 2' devolveu 1.295. Quem segura isso e o
        # filtro de palavra inteira do buscador.serve - e ele nao resolve o
        # produto certo estar fora dos 24 primeiros de 1.295. Nunca tratar
        # contagem desta loja como sinal de nada.
        "busca_e_ou": True,
    },
}


def _buscar_json(chave: str, termo: str) -> list[dict]:
  """Catalogo que a loja embute na pagina de busca, no caminho da tabela."""
  loja = LOJAS_JSON[chave]
  nome_loja, host = loja["nome"], loja["host"]
  url = (f"https://{host}"
         + loja["busca"].format(termo=urllib.parse.quote(termo)))

  if not permitido(url):
    log.warning("robots.txt do %s nao libera %s - pulando", nome_loja, url)
    return []

  try:
    resposta = requests.get(url, headers=CABECALHO, timeout=TEMPO_LIMITE)
  except requests.RequestException as erro:
    log.warning("%s falhou em '%s': %s", nome_loja, termo,
                type(erro).__name__)
    return []

  if resposta.status_code != 200:
    log.warning("%s devolveu HTTP %s em '%s'", nome_loja,
                resposta.status_code, termo)
    return []

  no = _next_data(resposta.text)
  if no is None:
    log.warning("%s: pagina sem __NEXT_DATA__ em '%s'", nome_loja, termo)
    return []

  # Anda o caminho da tabela, abrindo JSON guardado como texto no meio do
  # trajeto (e o que o Kabum faz) - ver _talvez_json.
  for passo in loja["caminho"]:
    no = _talvez_json(no) if isinstance(no, str) else no
    if not isinstance(no, dict) or passo not in no:
      log.warning("%s: caminho %s nao existe mais nesta pagina (parou em "
                  "'%s') - o site mudou de forma", nome_loja,
                  ".".join(loja["caminho"]), passo)
      return []
    no = no[passo]

  if isinstance(no, str):
    no = _talvez_json(no)
  if not isinstance(no, list):
    log.warning("%s: esperava lista de produtos no fim do caminho, veio %s",
                nome_loja, type(no).__name__)
    return []

  campos = loja["campos"]
  ofertas = []
  for produto in no:
    if not isinstance(produto, dict):
      continue
    nome = str(produto.get(campos["titulo"], "")).strip()
    preco = em_numero(produto.get(campos["preco"]))
    if not nome or not preco:
      continue
    link = str(produto.get(campos.get("link", ""), "") or "")
    if link.startswith("/"):
      link = f"https://{host}{link}"
    ofertas.append({
        "loja": nome_loja,
        "titulo": nome,
        "preco": preco,
        "url": link or url,
        "disponivel": bool(produto.get(campos.get("estoque", ""), True)),
    })

  log.info("%s '%s': %d ofertas cruas (de %d no catalogo)", nome_loja, termo,
           len(ofertas), len(no))
  return ofertas


def _fonte_json(chave: str):
  def buscar(termo: str) -> list[dict]:
    return _buscar_json(chave, termo)

  buscar.__name__ = f"buscar_{chave}"
  buscar.__doc__ = (f"{LOJAS_JSON[chave]['nome']} - JSON na propria pagina, "
                    f"de graca e sem cota.")
  return buscar


# ------------------------------------------------------------------ SerpApi

CONFIG = BASE_ARQUIVO = Path(__file__).resolve().parent / "config_local.json"
CACHE_SERPAPI = Path(__file__).resolve().parent / "dados" / "cache_serpapi.json"
SERPAPI = "https://serpapi.com/search"

# O SerpApi nao devolve pagina guardada: ele vai consultar o Google na hora,
# e isso passa folgado dos 25 segundos que bastam para uma loja. Medido em
# 10/09/2026: com 25s deu ReadTimeout; com folga, responde.
TEMPO_LIMITE_SERPAPI = 120


def _config_serpapi() -> dict:
  try:
    return json.loads(CONFIG.read_text(encoding="utf-8")).get("serpapi", {})
  except (OSError, json.JSONDecodeError):
    return {}


def _ler_cache() -> dict:
  try:
    return json.loads(CACHE_SERPAPI.read_text(encoding="utf-8"))
  except (OSError, json.JSONDecodeError):
    return {"mes": "", "usadas": 0, "termos": {}}


def _gravar_cache(cache: dict) -> None:
  CACHE_SERPAPI.parent.mkdir(exist_ok=True)
  CACHE_SERPAPI.write_text(json.dumps(cache, indent=2, ensure_ascii=False),
                           encoding="utf-8")


def _ofertas_do_agregado_ml(item: dict, cfg: dict, cache: dict,
                            limite: int) -> list[dict]:
  """Resolve um agregado do Mercado Livre ('multiple_sources') nas ofertas
  reais de dentro dele.

  Medido em 03/12/2026 (1 busca gasta investigando): o agregado NAO e "varios
  vendedores do Mercado Livre" - e o Google Shopping juntando o MESMO produto
  vindo de SITES diferentes (no exemplo real: Mercado Livre, eBay e
  Router-switch.com) sob um rotulo so, "source": "Mercado Livre". Por isso a
  correcao certa e explodir em uma oferta por loja - o filtro de
  LOJAS_BLOQUEADAS de sempre (aplicado la na frente, em buscador.serve) ja
  pega o eBay escondido ali dentro, sem precisar duplicar a lista aqui.

  Cuidado ja pago: o 'extracted_price' de cada loja pode ser so o valor da
  parcela (vem com 'installments_description' do lado) - o preco real esta
  em 'extracted_total'. No exemplo medido, 'extracted_price' era R$ 1.462,47
  (a 12a parte) e 'extracted_total' os R$ 15.215,58 reais.

  Nenhum campo separado marcava "Compra Internacional" nessa amostra - o selo
  so foi visto na pagina do Mercado Livre (RTX 5070 Ti, 03/12/2026), nao no
  JSON desta API. Por seguranca, qualquer loja cujo 'details_and_offers'
  mencione "internacional" e descartada mesmo assim - mas isso ainda nao foi
  visto acontecer de verdade, so e uma rede de proteção.
  """
  if cache["usadas"] >= limite:
    log.warning("SerpApi: cota do mes esgotada, pulando agregado do ML "
                "'%s' sem detalhar as lojas.", item.get("title"))
    return []

  url = item.get("serpapi_immersive_product_api")
  if not url:
    return []

  try:
    resposta = requests.get(url, timeout=TEMPO_LIMITE_SERPAPI,
                            params={"api_key": cfg["chave"]})
  except requests.RequestException as erro:
    log.warning("google_immersive_product falhou em '%s': %s",
                item.get("title"), type(erro).__name__)
    return []
  cache["usadas"] += 1

  if resposta.status_code != 200:
    log.warning("google_immersive_product devolveu HTTP %s em '%s'",
                resposta.status_code, item.get("title"))
    return []

  detalhe = resposta.json()
  (CACHE_SERPAPI.parent / "ultima_resposta_immersive_product.json").write_text(
      json.dumps(detalhe, indent=2, ensure_ascii=False)[:400000],
      encoding="utf-8")

  ofertas = []
  for loja in detalhe.get("product_results", {}).get("stores", []):
    nome = str(loja.get("name", "")).strip()
    link = str(loja.get("link", "")).strip()
    if not nome or not link:
      continue
    aviso = " ".join(loja.get("details_and_offers", []))
    if "internacional" in aviso.lower():
      continue
    preco = loja.get("extracted_total")
    if not isinstance(preco, (int, float)) or preco <= 0:
      preco = loja.get("extracted_price")
    if not isinstance(preco, (int, float)) or preco <= 0:
      continue
    ofertas.append({
        "loja": nome[:40],
        "titulo": str(loja.get("title") or item.get("title", "")).strip(),
        "preco": float(preco),
        "url": link,
        "disponivel": True,
    })
  return ofertas


def buscar_serpapi(termo: str) -> list[dict]:
  """Google Shopping via SerpApi - ve ML, Magalu e Amazon de uma vez.

  Uma consulta real por termo por dia, e o resto do dia vem do cache. O plano
  gratuito da 250 buscas por mes: sem essa trava, cinco alvos de hora em hora
  queimariam a cota inteira em dois dias.

  O termo tem que ser so o nome do produto. Medido em 10/09/2026:
  "Anker Soundcore P20i" devolveu 40 ofertas e "Anker Soundcore P20i fone
  bluetooth" devolveu zero. Palavra de enfeite derruba o resultado inteiro.
  """
  cfg = _config_serpapi()
  if not cfg.get("ativo") or not cfg.get("chave"):
    return []

  hoje = datetime.now().strftime("%Y-%m-%d")
  mes = hoje[:7]
  cache = _ler_cache()

  if cache.get("mes") != mes:  # virou o mes, a cota renovou
    cache = {"mes": mes, "usadas": 0, "termos": {}}

  guardado = cache["termos"].get(termo)
  if guardado and guardado.get("dia") == hoje:
    log.info("SerpApi '%s': veio do cache de hoje (cota intacta)", termo)
    return guardado["ofertas"]

  limite = int(cfg.get("_cota_mensal", 250))
  if cache["usadas"] >= limite:
    log.warning("SerpApi: cota do mes esgotada (%d de %d). Usando o que tem"
                " guardado e seguindo so com as outras fontes.",
                cache["usadas"], limite)
    return guardado["ofertas"] if guardado else []

  try:
    resposta = requests.get(SERPAPI, timeout=TEMPO_LIMITE_SERPAPI, params={
        "engine": "google_shopping",
        "api_key": cfg["chave"],
        "q": termo,
        "gl": "br",
        "hl": "pt-br",
        "google_domain": "google.com.br",
    })
  except requests.RequestException as erro:
    log.warning("SerpApi falhou em '%s': %s", termo, type(erro).__name__)
    return guardado["ofertas"] if guardado else []

  if resposta.status_code != 200:
    log.warning("SerpApi devolveu HTTP %s em '%s'",
                resposta.status_code, termo)
    return guardado["ofertas"] if guardado else []

  bruto = resposta.json()

  # Guarda a resposta inteira da ultima chamada. Cada consulta custa cota, e
  # sem isto um resultado vazio vira adivinhacao - ou outra busca so para
  # olhar. Nao tem chave nenhuma aqui dentro: a chave vai na URL, nao volta.
  (CACHE_SERPAPI.parent / "ultima_resposta_serpapi.json").write_text(
      json.dumps(bruto, indent=2, ensure_ascii=False)[:400000],
      encoding="utf-8")

  if "shopping_results" not in bruto:
    log.warning("SerpApi sem 'shopping_results'. Campos recebidos: %s",
                ", ".join(sorted(bruto)[:15]))
    if bruto.get("error"):
      log.warning("SerpApi respondeu erro: %s", bruto["error"])

  ofertas = []
  for item in bruto.get("shopping_results", []):
    preco = item.get("extracted_price")
    titulo = item.get("title")
    if not titulo or not isinstance(preco, (int, float)) or preco <= 0:
      continue
    if item.get("source") == "Mercado Livre" and item.get("multiple_sources"):
      # Agregado: a oferta real esta espalhada entre lojas diferentes dentro
      # dele (ver _ofertas_do_agregado_ml) - o 'item' em si nao entra.
      ofertas.extend(_ofertas_do_agregado_ml(item, cfg, cache, limite))
      continue
    ofertas.append({
        "loja": str(item.get("source", "?"))[:40],
        "titulo": str(titulo).strip(),
        "preco": float(preco),
        "url": item.get("product_link") or item.get("link") or "",
        "disponivel": True,
    })

  cache["usadas"] += 1
  cache["termos"][termo] = {"dia": hoje, "ofertas": ofertas}
  _gravar_cache(cache)
  log.info("SerpApi '%s': %d ofertas · %d de %d buscas usadas no mes",
           termo, len(ofertas), cache["usadas"], limite)
  return ofertas


def cota_serpapi() -> tuple[int, int]:
  """(usadas, limite) no mes corrente - para a janela mostrar."""
  cache = _ler_cache()
  limite = int(_config_serpapi().get("_cota_mensal", 250))
  if cache.get("mes") != datetime.now().strftime("%Y-%m"):
    return 0, limite
  return cache.get("usadas", 0), limite


# ------------------------------------------------- uma loja de cada vez

# Consultar lojas DIFERENTES ao mesmo tempo e gentileza nenhuma custa; mandar
# varias requisicoes de uma vez para a MESMA loja e martelar. Cada fonte tem
# seu proprio cadeado: consultas a mesma loja entram em fila, com este
# intervalo entre elas, e lojas diferentes correm juntas.
#
# O cadeado tambem protege o SerpApi de si mesmo. Ele le o arquivo de cache,
# soma 1 em 'usadas' e grava; duas chamadas ao mesmo tempo leriam a mesma
# contagem e gravariam o mesmo numero - a cota andaria 1 onde gastou 2, e o
# teto de 250 no mes viraria ficcao sem ninguem perceber.
INTERVALO_POR_FONTE = 2.0

_cadeados: dict[str, threading.Lock] = {}
_ultima_consulta: dict[str, float] = {}
_registro_de_cadeados = threading.Lock()


def _cadeado(chave: str) -> threading.Lock:
  with _registro_de_cadeados:
    return _cadeados.setdefault(chave, threading.Lock())


def _com_gentileza(chave: str, funcao):
  """Poe a fonte na fila dela - ver INTERVALO_POR_FONTE."""
  def buscar(termo: str) -> list[dict]:
    with _cadeado(chave):
      desde = time.monotonic() - _ultima_consulta.get(chave, 0.0)
      if 0 < desde < INTERVALO_POR_FONTE:
        time.sleep(INTERVALO_POR_FONTE - desde)
      try:
        return funcao(termo)
      finally:
        # Marcado no fim, e nao no comeco: o intervalo que a loja sente e o
        # que vai entre uma resposta e o pedido seguinte.
        _ultima_consulta[chave] = time.monotonic()

  buscar.__name__ = getattr(funcao, "__name__", f"buscar_{chave}")
  buscar.__doc__ = funcao.__doc__
  return buscar


# Registro de fontes. A chave e o nome usado em 'buscas' dentro do alvos.json.
# Toda fonte sai daqui ja com a fila da loja dela: quem chama pode disparar
# varias de uma vez sem precisar saber disso.
FONTES = {chave: _com_gentileza(chave, funcao) for chave, funcao in {
    "kabum": buscar_kabum,
    "serpapi": buscar_serpapi,
    **{chave: _fonte_vtex(chave) for chave in LOJAS_VTEX},
    **{chave: _fonte_shopify(chave) for chave in LOJAS_SHOPIFY},
    **{chave: _fonte_json(chave) for chave in LOJAS_JSON},
}.items()}

# Loja consultada direto, sem cota e sem intermediario: roda toda varredura.
# O SerpApi fica de fora porque gasta de um teto mensal e so consulta uma vez
# por dia - a janela conta as duas coisas separadas de proposito.
#
# Estar registrada aqui nao faz loja nenhuma ser consultada: so entra na
# varredura a que o alvo pedir no 'buscas' do alvos.json. Quem preenche esse
# 'buscas' num alvo novo e o roteamento por categoria, logo abaixo.
FONTES_DIRETAS = {
    "kabum": "Kabum",
    **{chave: dados[0] for chave, dados in LOJAS_VTEX.items()},
    **{chave: dados[0] for chave, dados in LOJAS_SHOPIFY.items()},
    **{chave: dados["nome"] for chave, dados in LOJAS_JSON.items()},
}

NOMES_DE_FONTE = {**FONTES_DIRETAS, "serpapi": "Google Shopping"}


# ------------------------------------------------- roteamento por categoria

# O que cada loja cobre. As sete VTEX declaram isso na propria tabela, medido
# na sondagem de 11/09/2026; o Kabum e catalogo de informatica e eletronico,
# que e o que ele vende. Sem esta linha, o Kabum era consultado ate quando o
# alvo era racao de gato - requisicao garantidamente vazia, toda rodada.
CATEGORIAS_KABUM = ("informatica", "eletronico", "games")

# A categoria sai da propria tabela de cada familia, e nao de uma lista
# separada: lista paralela e lugar de esquecer de somar a loja nova, e loja
# sem categoria fica registrada e dormindo para sempre - foi o que aconteceu
# com seis VTEX entre 11/09 e 03/12/2026.
CATEGORIAS_POR_FONTE = {
    "kabum": CATEGORIAS_KABUM,
    **{chave: dados[2] for chave, dados in LOJAS_VTEX.items()},
    **{chave: dados[2] for chave, dados in LOJAS_SHOPIFY.items()},
    **{chave: dados["categorias"] for chave, dados in LOJAS_JSON.items()},
}

# O Kabum quer o termo em slug ("anker-soundcore-p20i"); VTEX e SerpApi querem
# o nome como foi escrito. Isto morava solto dentro do alvos.adicionar, onde
# so valia para as duas lojas que ele fixava.
TERMO_EM_SLUG = {"kabum"}


def lojas_para(categorias) -> list[str]:
  """As fontes diretas que cobrem alguma destas categorias.

  Loja que se declara "geral" entra em qualquer busca - e isso que "geral"
  quer dizer. Sem esta linha, a Americanas ficava de fora de "notebook", que
  ela vende, so porque nao tinha a palavra "informatica" na tabela dela.

  Ordem estavel (a do CATEGORIAS_POR_FONTE) para que dois alvos iguais gerem
  o mesmo alvos.json - diff de arquivo de configuracao que muda de ordem
  sozinho esconde a mudanca de verdade no meio do ruido.
  """
  procuradas = set(categorias)
  return [chave for chave, cobertas in CATEGORIAS_POR_FONTE.items()
          if "geral" in cobertas or procuradas.intersection(cobertas)]
