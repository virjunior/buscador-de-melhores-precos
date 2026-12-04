# -*- coding: utf-8 -*-
"""Sonda de lojas: da para ler preco aqui, e por qual porta?

Existe porque as duas sondagens anteriores (28 lojas em 11/09/2026, 8 em
24/09/2026) foram feitas a mao e nao deixaram ferramenta: o que sobrou foi
texto no README, que envelhece calado e nao se reexecuta. Agora sondar e
'python sonda.py'.

O que ela NAO faz: nao escreve no fontes.py e nao liga loja nenhuma. A saida e
uma medicao em dados/sondagem-AAAA-MM-DD.json mais as linhas de dicionario
prontas para colar. Ligar e decisao de gente que olhou o resultado.

Tres cuidados que vem de armadilha ja paga neste projeto:

1. **Codigo HTTP nao e resposta.** O Terabyte devolve 200 com a pagina de
   perifericos para qualquer endereco inventado. Aqui so conta sucesso quando
   existe PRECO MAIOR QUE ZERO, conferido oferta a oferta.
2. **Teste de isca.** Toda loja aprovada e consultada de novo com um termo que
   nao existe. A Chipart devolveu 2 produtos para 'xyzabc123' e 1.295 para
   'Edifier TWS1 Pro 2': a busca dela e um OU e ela nunca diz 'nao achei'.
   Loja assim entra marcada, para ninguem confiar na contagem dela depois.
3. **Varredura cega de JSON inventa oferta.** No Kabum, procurar qualquer par
   nome+preco no JSON traz banner de campanha com preco. Por isso a sonda nao
   conclui 'achei precos': ela diz EM QUE CAMINHO do JSON achou e quantos
   irmaos tinha, e quem escreve a fonte de verdade usa esse caminho exato.

Reusa do fontes.py o que ja foi medido: a identidade honesta (UA e CABECALHO),
o fontes.permitido - que le o robots.txt com o NOSSO cabecalho, por causa do
403 que o urllib.robotparser traduz como 'tudo proibido' - e o _next_data.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import threading
import time
import urllib.parse
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests

import alvos
import fontes

log = logging.getLogger("sonda")

BASE = Path(__file__).resolve().parent
CANDIDATAS = BASE / "candidatas.json"
SAIDA = BASE / "dados"

# Mesma gentileza da varredura: lojas diferentes correm juntas, a mesma loja
# atende uma de cada vez. Aqui cada candidata e uma thread, e os pedidos dela
# ja saem em fila por construcao - ver Visita.
INTERVALO = fontes.INTERVALO_POR_FONTE
LOJAS_AO_MESMO_TEMPO = 6

# Termo que nao e nada. Serve de isca: loja que devolve produto para isto tem
# busca que nunca falha, e contagem dela nao quer dizer nada.
ISCA = "xyzabc123"

POR_BUSCA = fontes.POR_BUSCA_VTEX


# ------------------------------------------------------- uma visita por loja


class Visita:
  """Os pedidos de uma loja, em fila, com intervalo entre eles.

  Uma instancia por candidata, usada por uma thread so - entao nao precisa de
  cadeado. O intervalo e marcado no FIM do pedido, nao no comeco: o que a loja
  sente e o tempo entre a resposta dela e o pedido seguinte.
  """

  def __init__(self, host: str):
    self.host = host
    self.ultimo = 0.0
    self.pedidos = 0

  def pedir(self, url: str, aceita_json: bool = False):
    """(resposta, erro). resposta=None quando nem chegou a responder."""
    desde = time.monotonic() - self.ultimo
    if 0 < desde < INTERVALO:
      time.sleep(INTERVALO - desde)

    cabecalho = dict(fontes.CABECALHO)
    if aceita_json:
      cabecalho["Accept"] = "application/json"

    self.pedidos += 1
    try:
      resposta = requests.get(url, headers=cabecalho,
                              timeout=fontes.TEMPO_LIMITE)
      return resposta, None
    except requests.RequestException as erro:
      return None, type(erro).__name__
    finally:
      self.ultimo = time.monotonic()


# ------------------------------------------------------------------- robots

_robots_status: dict[str, int | str] = {}
_trava_robots = threading.Lock()


def ler_robots(visita: Visita) -> int | str:
  """Baixa o robots.txt e guarda o codigo, alimentando o cache do fontes.

  O fontes.permitido devolve so sim/nao, e para o relatorio a diferenca
  importa: 403 e a loja dizendo nao (regra 1 do projeto, nao se pergunta duas
  vezes), 404 e loja SEM robots.txt - pela convencao isso libera tudo, mas o
  fontes.permitido de hoje trata como proibido. Essa diferenca nao pode se
  perder num booleano: ela aparece no relatorio como 'sem_robots' para alguem
  decidir, e a sonda nao muda o comportamento do fontes por conta propria.

  Preenche o fontes._robots_lidos com a mesma logica do fontes.permitido, para
  que a decisao continue sendo tomada por lá e nao haja um segundo pedido do
  mesmo arquivo.
  """
  host = visita.host
  with _trava_robots:
    if host in _robots_status:
      return _robots_status[host]

  url = f"https://{host}/robots.txt"
  resposta, erro = visita.pedir(url)

  leitor = urllib.robotparser.RobotFileParser()
  if resposta is None:
    situacao: int | str = erro or "sem resposta"
    leitor = None
  elif resposta.status_code == 200:
    leitor.parse(resposta.text.splitlines())
    situacao = 200
  else:
    situacao = resposta.status_code
    leitor = None

  with _trava_robots:
    _robots_status[host] = situacao
    fontes._robots_lidos[host] = leitor
  return situacao


# ------------------------------------------------------- achar preco no JSON

CHAVES_NOME = ("nome", "name", "title", "titulo", "productname", "nomeproduto",
               "displayname", "product_name")
CHAVES_PRECO = ("preco", "price", "precovenda", "sellingprice", "lowprice",
                "finalprice", "bestprice", "pricewithdiscount", "valor",
                "preco_venda", "salesprice")


def em_numero(valor) -> float | None:
  """Preco que veio como numero ou como texto de loja brasileira.

  '1.234,56' tem ponto de milhar e virgula de centavo; '199.90' e o contrario.
  Quem tem os dois sinais e brasileiro; quem tem so virgula tambem. Errar isto
  faz R$ 1.234,56 virar R$ 1,23 - e um preco cem vezes menor passaria por
  pechincha do seculo.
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


PROFUNDIDADE = 40   # JSON de loja nao passa disso; e trava contra ciclo
TETO_DE_ACHADOS = 2000


def _varrer(no, caminho: str, achados: list, fundo: int = 0) -> None:
  """Anda o JSON juntando todo dict que tenha nome E preco, e de onde veio."""
  if fundo > PROFUNDIDADE or len(achados) >= TETO_DE_ACHADOS:
    return
  if isinstance(no, dict):
    chaves = {str(k).lower().replace("-", "").replace("_", ""): k
              for k in no}
    nome = preco = None
    for candidata in CHAVES_NOME:
      chave = chaves.get(candidata.replace("_", ""))
      if chave and isinstance(no[chave], str) and len(no[chave].strip()) > 5:
        nome = no[chave].strip()
        break
    for candidata in CHAVES_PRECO:
      chave = chaves.get(candidata.replace("_", ""))
      if chave is None:
        continue
      preco = em_numero(no[chave])
      if preco:
        campo = str(chave)
        break
    else:
      campo = ""

    if nome and preco:
      achados.append({"caminho": caminho or ".", "campo_preco": campo,
                      "titulo": nome[:120], "preco": preco})

    for chave, valor in no.items():
      _varrer(valor, f"{caminho}.{chave}", achados, fundo + 1)

  elif isinstance(no, list):
    for item in no:
      # Posicao nao entra no caminho de proposito: o que interessa e o caminho
      # da LISTA, para contar quantos irmaos o achado tem. Banner de campanha
      # aparece sozinho ou em dois; catalogo de busca vem em vinte.
      _varrer(item, f"{caminho}[]", achados, fundo + 1)

  elif isinstance(no, str) and len(no) > 40 and no.lstrip()[:1] in ("{", "["):
    # JSON dentro de JSON. Nao e exotico: o Kabum guarda o catalogo inteiro
    # como TEXTO em props.pageProps.data (757 KB de string, medido em
    # 03/12/2026), e sem abrir isso a sonda conclui "zero precos" numa pagina
    # com 60 produtos. Foi exatamente o que o controle do Kabum pegou.
    try:
      dentro = json.loads(no)
    except (json.JSONDecodeError, ValueError):
      return
    _varrer(dentro, f"{caminho}<json>", achados, fundo + 1)


def ofertas_no_json(dados) -> tuple[list[dict], str, int]:
  """(ofertas do maior grupo, caminho do grupo, grupos achados).

  Devolve o MAIOR grupo de irmaos, nao a soma de tudo. Foi o que separou o
  catalogo do Kabum dos banners 'OFERTAS KABUM' que tambem tinham preco.
  """
  achados: list[dict] = []
  _varrer(dados, "", achados)
  if not achados:
    return [], "", 0

  grupos: dict[str, list[dict]] = {}
  for achado in achados:
    grupos.setdefault(achado["caminho"], []).append(achado)

  caminho, ofertas = max(grupos.items(), key=lambda par: len(par[1]))
  return ofertas, caminho, len(grupos)


# ------------------------------------------------------------- plataformas

def _tentar(visita: Visita, url: str, extrair, aceita_json: bool = True):
  """Um endereco: confere robots, pede, e manda o corpo para o extrator."""
  if not fontes.permitido(url):
    return {"http": None, "erro": "robots nao libera este caminho",
            "ofertas": []}

  resposta, erro = visita.pedir(url, aceita_json=aceita_json)
  if resposta is None:
    return {"http": None, "erro": erro, "ofertas": []}
  if resposta.status_code not in (200, 206):
    return {"http": resposta.status_code, "erro": None, "ofertas": []}

  try:
    return {"http": resposta.status_code, "erro": None, **extrair(resposta)}
  except (ValueError, KeyError, TypeError) as falha:
    return {"http": resposta.status_code,
            "erro": f"corpo ilegivel ({type(falha).__name__})",
            "ofertas": []}


def _ofertas_vtex(produtos: list) -> list[dict]:
  """Preco 0 com AvailableQuantity 0 e vendedor sem estoque, nao preco
  faltando: medido em 11/09/2026 numa busca por fones, dois dos quatro
  primeiros vinham assim junto de ofertas legitimas."""
  ofertas = []
  for produto in produtos:
    if not isinstance(produto, dict):
      continue
    nome = str(produto.get("productName") or produto.get("name") or "").strip()
    if not nome:
      continue
    melhor = None
    for item in produto.get("items", []) or []:
      for vendedor in item.get("sellers", []) or []:
        oferta = vendedor.get("commertialOffer", {}) or {}
        preco = oferta.get("Price")
        if not isinstance(preco, (int, float)) or preco <= 0:
          continue
        if not oferta.get("IsAvailable", oferta.get("AvailableQuantity", 0)):
          continue
        if melhor is None or preco < melhor:
          melhor = float(preco)
    if melhor is not None:
      ofertas.append({"titulo": nome[:120], "preco": melhor})
  return ofertas


def tentar_vtex(visita: Visita, termo: str) -> dict:
  """Catalogo publico do VTEX legado - sem chave e sem cota.

  A resposta normal e 206, nao 200: a API devolve uma faixa de resultados.
  Tratar 206 como erro faria a plataforma inteira parecer morta.
  """
  url = (f"https://{visita.host}/api/catalog_system/pub/products/search"
         f"?ft={urllib.parse.quote(termo)}&_from=0&_to={POR_BUSCA - 1}")

  def extrair(resposta):
    produtos = resposta.json()
    if not isinstance(produtos, list):
      return {"erro": "esperava lista de produtos", "ofertas": []}
    return {"ofertas": _ofertas_vtex(produtos), "produtos": len(produtos),
            "campo": "items[].sellers[].commertialOffer.Price"}

  resultado = _tentar(visita, url, extrair)
  resultado["url"] = url
  return resultado


def tentar_vtex_io(visita: Visita, termo: str) -> dict:
  """Intelligent Search - a porta das lojas VTEX que fecharam o catalogo
  legado. E a aposta desta sonda sobre o grupo que deu 404 em 11/09/2026."""
  url = (f"https://{visita.host}/api/io/_v/api/intelligent-search/"
         f"product_search/?query={urllib.parse.quote(termo)}"
         f"&count={POR_BUSCA}")

  def extrair(resposta):
    dados = resposta.json()
    if not isinstance(dados, dict) or "products" not in dados:
      return {"erro": "sem 'products' na resposta", "ofertas": []}
    produtos = dados.get("products") or []
    ofertas = _ofertas_vtex(produtos)
    campo = "items[].sellers[].commertialOffer.Price"
    if not ofertas:
      # Algumas lojas IO so expoem priceRange no produto.
      for produto in produtos:
        faixa = (produto.get("priceRange") or {}).get("sellingPrice") or {}
        preco = em_numero(faixa.get("lowPrice"))
        nome = str(produto.get("productName") or "").strip()
        if preco and nome:
          ofertas.append({"titulo": nome[:120], "preco": preco})
      if ofertas:
        campo = "priceRange.sellingPrice.lowPrice"
    return {"ofertas": ofertas, "produtos": len(produtos), "campo": campo}

  resultado = _tentar(visita, url, extrair)
  resultado["url"] = url
  return resultado


def tentar_shopify(visita: Visita, termo: str) -> dict:
  """Toda loja Shopify responde ao mesmo suggest.json, sem chave e sem cota -
  e por isso vale como familia, nao como loja."""
  url = (f"https://{visita.host}/search/suggest.json"
         f"?q={urllib.parse.quote(termo)}&resources[type]=product"
         f"&resources[limit]=10")

  def extrair(resposta):
    dados = resposta.json()
    produtos = (((dados.get("resources") or {}).get("results") or {})
                .get("products") or [])
    ofertas = []
    for produto in produtos:
      preco = em_numero(produto.get("price"))
      nome = str(produto.get("title") or "").strip()
      if preco and nome:
        ofertas.append({"titulo": nome[:120], "preco": preco})
    return {"ofertas": ofertas, "produtos": len(produtos),
            "campo": "resources.results.products[].price"}

  resultado = _tentar(visita, url, extrair)
  resultado["url"] = url
  return resultado


# Caminhos de busca mais comuns. A Chipart responde JSON cru em /pesquisa?q=
# (medido em 24/09/2026); outras devolvem HTML com o JSON do Next.js dentro.
CAMINHOS_DE_BUSCA = ("/pesquisa?q={t}", "/busca?q={t}", "/search?q={t}",
                     "/busca/{t}")


def tentar_busca_livre(visita: Visita, termo: str) -> dict:
  """Ultimo recurso: o endereco de busca do proprio site.

  Serve tanto para JSON cru (Chipart) quanto para o __NEXT_DATA__ embutido no
  HTML (Kabum, Renner). Aqui a sonda NAO afirma que achou ofertas: ela diz em
  que caminho do JSON apareceu o maior grupo de nome+preco e quantos grupos
  havia. Quem for escrever a fonte le esse caminho e confere - varredura cega
  e justamente o que faz banner de campanha virar oferta fantasma.
  """
  melhor = {"http": None, "erro": "nenhum caminho de busca respondeu",
            "ofertas": []}

  for molde in CAMINHOS_DE_BUSCA:
    caminho = molde.format(t=urllib.parse.quote(termo))
    url = f"https://{visita.host}{caminho}"

    def extrair(resposta):
      corpo = resposta.text
      tipo = resposta.headers.get("Content-Type", "")
      if "json" in tipo or corpo.lstrip()[:1] in ("{", "["):
        try:
          dados = json.loads(corpo)
        except json.JSONDecodeError:
          return {"erro": "disse json e nao era", "ofertas": []}
        formato = "json"
      else:
        dados = fontes._next_data(corpo)
        formato = "__NEXT_DATA__"
        if dados is None:
          return {"erro": "HTML sem __NEXT_DATA__", "ofertas": []}

      ofertas, onde, grupos = ofertas_no_json(dados)
      return {"ofertas": [{"titulo": o["titulo"], "preco": o["preco"]}
                          for o in ofertas],
              "produtos": len(ofertas),
              "campo": f"{formato}: {onde} ({grupos} grupos no JSON)",
              "conferir_a_mao": True}

    resultado = _tentar(visita, url, extrair, aceita_json=False)
    resultado["url"] = url
    if resultado["ofertas"]:
      return resultado
    # Guarda a tentativa mais informativa para o relatorio: quem respondeu
    # algo diz mais do que quem nem respondeu.
    if resultado.get("http") and not melhor.get("http"):
      melhor = resultado
  return melhor


PLATAFORMAS = (("vtex", tentar_vtex),
               ("vtex_io", tentar_vtex_io),
               ("shopify", tentar_shopify),
               ("busca_livre", tentar_busca_livre))


# ---------------------------------------------------------------- a sondagem

def sondar(candidata: dict) -> dict:
  """Mede uma loja. Nunca levanta excecao: o relatorio tem que ficar inteiro
  mesmo com loja caindo no meio."""
  nome = candidata["nome"]
  visita = Visita(candidata["host"])
  registro = {
      "nome": nome,
      "host": candidata["host"],
      "categorias": candidata.get("categorias", []),
      "termo": candidata["termo"],
      "nota": candidata.get("nota", ""),
      "robots": None,
      "resultado": "",
      "plataforma": "",
      "motivo": "",
      "tentativas": {},
  }

  try:
    situacao = ler_robots(visita)
    registro["robots"] = situacao

    if situacao != 200:
      registro["resultado"] = ("sem_robots" if situacao == 404
                               else "nao_definitivo")
      registro["motivo"] = (
          "robots.txt HTTP 404 - pela convencao isso libera tudo, mas o "
          "fontes.permitido de hoje trata como proibido e nada foi pedido. "
          "Decisao de gente." if situacao == 404 else
          f"robots.txt respondeu {situacao} - e um nao, e nao se pergunta "
          f"duas vezes (regra 1)")
      return registro

    for plataforma, tentar in PLATAFORMAS:
      resultado = tentar(visita, candidata["termo"])
      registro["tentativas"][plataforma] = {
          "http": resultado.get("http"),
          "erro": resultado.get("erro"),
          "ofertas": len(resultado.get("ofertas", [])),
          "produtos": resultado.get("produtos"),
          "campo": resultado.get("campo"),
          "url": resultado.get("url"),
      }

      ofertas = resultado.get("ofertas", [])
      if not ofertas:
        continue

      registro["plataforma"] = plataforma
      registro["resultado"] = "aprovada"
      registro["campo_preco"] = resultado.get("campo")
      registro["conferir_a_mao"] = bool(resultado.get("conferir_a_mao"))
      registro["exemplos"] = ofertas[:3]
      registro["ofertas"] = len(ofertas)

      # A isca, na mesma porta que funcionou.
      isca = tentar(visita, ISCA)
      achou = len(isca.get("ofertas", []))
      registro["isca"] = {"ofertas": achou, "busca": "OU" if achou else "E"}
      if achou:
        registro["motivo"] = (
            f"ATENCAO: devolveu {achou} produto(s) para '{ISCA}', que nao e "
            f"nada. A busca dela e um OU e ela nunca diz 'nao achei' - o "
            f"filtro de palavra inteira do buscador.serve segura, mas nao "
            f"confie em contagem desta loja")
      return registro

    tentou = registro["tentativas"]
    respondeu = [p for p, t in tentou.items() if t["http"] in (200, 206)]
    caiu = [p for p, t in tentou.items() if t["erro"] and not t["http"]]
    if respondeu:
      registro["resultado"] = "sem_preco"
      registro["motivo"] = (f"respondeu em {', '.join(respondeu)} e nao "
                            f"entregou nenhum preco maior que zero")
    elif len(caiu) == len(tentou):
      registro["resultado"] = "caiu"
      registro["motivo"] = "nao respondeu em nenhuma porta: " + ", ".join(
          f"{p}={t['erro']}" for p, t in tentou.items())
    else:
      registro["resultado"] = "fechada"
      registro["motivo"] = "so codigo de erro: " + ", ".join(
          f"{p}={t['http'] or t['erro']}" for p, t in tentou.items())
    return registro

  except Exception as falha:  # noqa: BLE001 - relatorio inteiro vale mais
    registro["resultado"] = "erro_da_sonda"
    registro["motivo"] = f"{type(falha).__name__}: {falha}"
    log.exception("sonda quebrou em %s", nome)
    return registro
  finally:
    registro["pedidos"] = visita.pedidos


def chave_de(nome: str) -> str:
  """O nome vira chave do dicionario de fontes: 'Oba Hortifruti' ->
  'oba_hortifruti'. Mesma chave que vai no 'buscas' do alvos.json.

  Reusa o alvos.virar_slug, que ja tira acento e pontuacao; aqui so troca o
  hifen por sublinhado, que e o padrao das chaves de LOJAS_VTEX
  ('drogaria_sp', 'pague_menos').
  """
  return alvos.virar_slug(nome).replace("-", "_")


def linhas_para_colar(aprovadas: list[dict]) -> str:
  """As linhas de dicionario, por plataforma, prontas para o fontes.py."""
  por_plataforma: dict[str, list[dict]] = {}
  for registro in aprovadas:
    por_plataforma.setdefault(registro["plataforma"], []).append(registro)

  partes = []
  for plataforma, lojas in por_plataforma.items():
    partes.append(f"\n# ---- {plataforma}: {len(lojas)} loja(s)")
    if plataforma != "vtex":
      partes.append(f"# Precisa do adaptador de {plataforma} no fontes.py "
                    f"(Fase 2) antes destas linhas valerem.")
    for loja in lojas:
      categorias = ", ".join(f'"{c}"' for c in loja["categorias"])
      virgula = "," if len(loja["categorias"]) == 1 else ""
      aviso = ""
      if loja.get("isca", {}).get("busca") == "OU":
        aviso += "  # busca e OU - nunca diz 'nao achei'"
      if loja.get("conferir_a_mao"):
        aviso += f"  # conferir o caminho: {loja.get('campo_preco')}"
      partes.append(f'    "{chave_de(loja["nome"])}": ("{loja["nome"]}", '
                    f'"{loja["host"]}", ({categorias}{virgula})),{aviso}')
  return "\n".join(partes)


def main() -> int:
  analisador = argparse.ArgumentParser(
      description="Mede quais lojas candidatas entregam preco, e por qual "
                  "plataforma. Nao liga loja nenhuma: so mede e relata.")
  analisador.add_argument("--so", nargs="+", metavar="NOME",
                          help="sonda so estas candidatas (parte do nome)")
  analisador.add_argument("--verboso", action="store_true")
  args = analisador.parse_args()

  logging.basicConfig(level=logging.INFO if args.verboso else logging.WARNING,
                      format="%(message)s")

  dados = json.loads(CANDIDATAS.read_text(encoding="utf-8"))
  candidatas = dados["candidatas"]
  if args.so:
    procurados = [p.lower() for p in args.so]
    candidatas = [c for c in candidatas
                  if any(p in c["nome"].lower() for p in procurados)]
  if not candidatas:
    print("nenhuma candidata bate com --so")
    return 1

  print(f"Sondando {len(candidatas)} loja(s), {LOJAS_AO_MESMO_TEMPO} ao mesmo "
        f"tempo, {INTERVALO:.0f}s entre pedidos a mesma loja.")
  print("Cada loja leva de 2 a 6 pedidos, entao isto demora alguns minutos.\n")

  comeco = time.monotonic()
  with ThreadPoolExecutor(max_workers=LOJAS_AO_MESMO_TEMPO) as equipe:
    registros = list(equipe.map(sondar, candidatas))
  demorou = time.monotonic() - comeco

  ordem = {"aprovada": 0, "sem_preco": 1, "sem_robots": 2, "fechada": 3,
           "caiu": 4, "nao_definitivo": 5, "erro_da_sonda": 6}
  registros.sort(key=lambda r: (ordem.get(r["resultado"], 9), r["nome"]))

  print(f"{'loja':<24} {'resultado':<15} {'porta':<12} {'ofertas':>7}  "
        f"exemplo")
  print("-" * 100)
  for registro in registros:
    exemplo = ""
    if registro.get("exemplos"):
      primeiro = registro["exemplos"][0]
      exemplo = f"R$ {primeiro['preco']:.2f} · {primeiro['titulo'][:40]}"
    elif registro["motivo"]:
      exemplo = registro["motivo"][:60]
    print(f"{registro['nome'][:23]:<24} {registro['resultado']:<15} "
          f"{registro['plataforma'] or '-':<12} "
          f"{registro.get('ofertas', 0):>7}  {exemplo}")

  contagem: dict[str, int] = {}
  for registro in registros:
    contagem[registro["resultado"]] = contagem.get(registro["resultado"], 0) + 1

  print("\n" + ", ".join(f"{n} {r}" for r, n in sorted(contagem.items())))
  print(f"{sum(r.get('pedidos', 0) for r in registros)} pedidos em "
        f"{demorou:.0f}s")

  aprovadas = [r for r in registros if r["resultado"] == "aprovada"]
  if aprovadas:
    print("\n=== linhas para colar no fontes.py (depois de conferir) ===")
    print(linhas_para_colar(aprovadas))

  # O controle e a conferencia do instrumento. Loja que ja le preco em
  # producao tem que ser aprovada pela porta esperada; se nao for, o defeito
  # esta na sonda e nenhum outro resultado desta rodada vale. Medir errado e
  # achismo com numero.
  controles = [(c, next((r for r in registros
                         if r["nome"] == c["nome"]), None))
               for c in candidatas if c.get("controle")]
  if controles:
    print("\n=== controle do instrumento ===")
    for candidata, registro in controles:
      esperado = candidata["controle"]
      obtido = (registro or {}).get("plataforma") or "nada"
      bom = obtido == esperado
      print(f"  {'OK  ' if bom else 'FALHOU'} {candidata['nome']}: "
            f"esperava {esperado}, deu {obtido}")
      if not bom:
        print("        a sonda esta errada, nao a loja - nao confie nesta "
              "rodada")

  suspeitas = [r for r in aprovadas if r.get("isca", {}).get("busca") == "OU"]
  if suspeitas:
    print("\n=== busca OU: aprovadas, mas nunca dizem 'nao achei' ===")
    for registro in suspeitas:
      print(f"  {registro['nome']}: {registro['isca']['ofertas']} produto(s) "
            f"para '{ISCA}'")

  SAIDA.mkdir(exist_ok=True)
  arquivo = SAIDA / f"sondagem-{datetime.now():%Y-%m-%d}.json"
  arquivo.write_text(json.dumps(
      {"medido_em": datetime.now().isoformat(timespec="seconds"),
       "identidade": fontes.UA,
       "candidatas": len(candidatas),
       "segundos": round(demorou, 1),
       "contagem": contagem,
       "lojas": registros}, indent=2, ensure_ascii=False), encoding="utf-8")
  print(f"\nmedicao inteira em {arquivo}")
  return 0


if __name__ == "__main__":
  sys.exit(main())
