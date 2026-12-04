# -*- coding: utf-8 -*-
"""Leitura e escrita do alvos.json.

A janela e o modo terminal escrevem no mesmo arquivo, por aqui - assim o que
voce cadastra clicando aparece igual para quem roda pela linha de comando.
"""

from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

import categorias
import fontes

BASE = Path(__file__).resolve().parent
ARQUIVO = BASE / "alvos.json"

# Palavras de ligacao nao identificam produto nenhum. Exigir "de" no titulo
# derruba anuncio legitimo que escreva "placa video RTX4060" sem preposicao.
LIGACAO = {"de", "da", "do", "das", "dos", "para", "pra", "com", "sem",
           "e", "a", "o", "as", "os", "em", "no", "na", "por", "ate"}

# Lixo que aparece em qualquer busca de produto, em qualquer loja.
EXCLUSOES_PADRAO = ["capa", "case", "estojo", "suporte", "cabo", "adaptador",
                    "espuma", "almofada", "pelicula", "usado", "recondicionado",
                    "seminovo", "defeito", "sucata", "reposicao"]

# O piso e uma fracao do teto. Sem ele, acessorio barato passa em tudo: um
# suporte de placa de video a R$ 89 cabe folgado num teto de R$ 3.000.
FRACAO_DO_PISO = 0.20


def normalizar(texto: str) -> str:
  sem_acento = "".join(
      c for c in unicodedata.normalize("NFD", texto.lower())
      if unicodedata.category(c) != "Mn")
  return re.sub(r"\s+", " ", sem_acento).strip()


def virar_slug(texto: str) -> str:
  return re.sub(r"[^a-z0-9]+", "-", normalizar(texto)).strip("-")


def palavras_uteis(texto: str) -> list[str]:
  """As palavras que realmente identificam o produto."""
  return [p for p in normalizar(texto).split() if p not in LIGACAO]


def carregar() -> dict:
  return json.loads(ARQUIVO.read_text(encoding="utf-8"))


def salvar(dados: dict) -> None:
  ARQUIVO.write_text(json.dumps(dados, indent=2, ensure_ascii=False) + "\n",
                     encoding="utf-8")


# Loja de fora que aparece no Google Shopping com preco convertido em real,
# mas que nao entrega no Brasil - ou entrega com frete e imposto que mudam o
# preco inteiro. Medido em 10/09/2026: numa busca pelo Anker P20i, seis dos
# dez mais baratos eram eBay, varios anunciados em japones.
# "foxti.com.br" (confirmado em 03/12/2026, sem precisar de login): loja B2B
# de pecas de servidor recondicionadas/pulled (Dell, HP, IBM/Lenovo), modelo
# "solicitar cotacao" por WhatsApp/e-mail, sem preco de compra direta. O
# anuncio da RTX 3090 (N78PC) nao usa a palavra "usado" em lugar nenhum, por
# isso EXCLUSOES_PADRAO (que filtra por palavra no titulo) nao pega este caso.
# "router-switch.com" (achado em 03/12/2026 investigando o Mercado Livre
# internacional): revendedor chines de equipamento de rede, que o Google
# Shopping as vezes agrupa junto de um anuncio do Mercado Livre no mesmo
# agregado de "multiple_sources" - ver fontes._ofertas_do_agregado_ml.
LOJAS_BLOQUEADAS = ["ebay", "microless", "newegg", "walmart", "bestbuy",
                    "target", "aliexpress", "banggood", "wish", "foxti",
                    "router-switch"]


def com_padrao(produto: dict) -> dict:
  """Garante as exclusoes genericas em todo alvo, inclusive nos antigos.

  Aplicar na leitura, e nao so na criacao, foi o conserto de um furo real:
  os alvos escritos a mao nunca tinham recebido "capa" e "case", e em
  10/09/2026 duas capinhas de silicone viraram alerta de "53% abaixo" no
  Anker P20i.

  Duas saidas para quem QUER comprar um desses itens:

  1. Palavra que esta no nome do alvo nunca entra na exclusao dele. Quem
     cadastra "Capa Anker P20i" esta dizendo que quer capa - sem isso, a
     palavra entraria no 'precisa_ter' e no 'nao_pode_ter' ao mesmo tempo e
     o alvo rejeitaria tudo, calado, para sempre.
  2. "usar_exclusoes_padrao": false no alvos.json desliga a lista inteira
     naquele alvo.
  """
  produto = dict(produto)
  if not produto.get("usar_exclusoes_padrao", True):
    return produto

  proprias = normalizar(
      produto.get("nome", "") + " " + " ".join(produto.get("precisa_ter", [])))
  proibidas = list(produto.get("nao_pode_ter", []))
  for palavra in EXCLUSOES_PADRAO:
    if palavra in proibidas or re.search(rf"\b{re.escape(palavra)}\b",
                                         proprias):
      continue
    proibidas.append(palavra)
  produto["nao_pode_ter"] = proibidas
  return produto


def ativos() -> list[dict]:
  return [com_padrao(p) for p in carregar()["produtos"] if p.get("ativo")]


# Quando nenhuma palavra do nome cai numa categoria conhecida - e esse e o
# caso MAIS comum, porque nome de modelo nao e nome de ramo ("QCY T13",
# "Redmi Buds 6") - assumimos o ramo para o qual este buscador nasceu. Sem
# isto, todo alvo de fone perdia o Kabum, que hoje e a fonte que mais entrega
# fone. A loja "geral" entra de qualquer jeito, e o SerpApi cobre o resto.
CATEGORIAS_RESERVA = ("informatica", "eletronico")


def buscas_para(nome: str) -> dict[str, str]:
  """As fontes que um alvo com este nome deve consultar, e com que termo.

  O SerpApi entra sempre: ele enxerga ML, Magalu e Amazon de uma vez, nao tem
  ramo, e e a unica fonte que alcanca produto nenhuma loja daqui vende. Custa
  uma busca da cota por dia, nao por rodada.
  """
  achadas = categorias.classificar(palavras_uteis(nome)) or CATEGORIAS_RESERVA
  lojas = fontes.lojas_para(achadas)
  buscas = {loja: (virar_slug(nome) if loja in fontes.TERMO_EM_SLUG
                   else nome.strip())
            for loja in lojas}
  buscas["serpapi"] = nome.strip()
  return buscas


def adicionar(nome: str, teto: float) -> dict:
  """Cria um alvo a partir do que foi digitado na janela."""
  identificador = virar_slug(nome)
  dados = carregar()
  if any(p["id"] == identificador for p in dados["produtos"]):
    raise ValueError(f"ja existe um alvo chamado '{nome}'")

  produto = {
      "id": identificador,
      "nome": nome.strip(),
      "ativo": True,
      "precisa_ter": palavras_uteis(nome),
      # Vazio de proposito: quem aplica EXCLUSOES_PADRAO e o com_padrao, na
      # leitura. Gravar a lista aqui parecia inofensivo e criava um alvo que
      # rejeitava tudo para sempre: "Capa Anker P20i" nascia exigindo "capa"
      # no titulo e proibindo "capa" ao mesmo tempo, porque o com_padrao so
      # acrescenta o que falta - nunca tira o que ja esta gravado. Pelo mesmo
      # motivo, "usar_exclusoes_padrao": false nao surtia efeito nenhum em
      # alvo criado pela janela.
      "nao_pode_ter": [],
      "preco_piso": round(teto * FRACAO_DO_PISO, 2),
      "preco_teto": float(teto),
      "preco_alvo": float(teto),
      # As lojas saem do ramo do que foi digitado - ver buscas_para. As
      # diretas nao tem cota; o SerpApi gasta 1 busca por dia e so responde
      # se a chave estiver ligada no config_local.json, entao o alvo funciona
      # antes e depois de voce configurar a chave.
      "buscas": buscas_para(nome),
  }
  dados["produtos"].append(produto)
  salvar(dados)
  return produto


def remover(identificador: str) -> None:
  dados = carregar()
  dados["produtos"] = [p for p in dados["produtos"]
                       if p["id"] != identificador]
  salvar(dados)


def excluir_palavra(identificador: str, palavra: str) -> bool:
  """Acrescenta uma palavra ao nao_pode_ter - e o "nao e isso" da janela."""
  palavra = normalizar(palavra)
  if not palavra:
    return False
  dados = carregar()
  for produto in dados["produtos"]:
    if produto["id"] == identificador:
      if palavra in produto["nao_pode_ter"]:
        return False
      produto["nao_pode_ter"].append(palavra)
      salvar(dados)
      return True
  return False
