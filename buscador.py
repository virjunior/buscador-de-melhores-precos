#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Buscador de melhores precos.

Uso rapido:
    python buscador.py                # uma varredura
    python buscador.py --loop 6h      # roda sozinho, a cada 6 horas
    python buscador.py --relatorio    # so regera o HTML a partir do banco
    python buscador.py --sem-aviso    # varre e mostra, sem mandar Telegram

Saidas em ./dados/ : precos.db (SQLite) e relatorio.html
"""

from __future__ import annotations

import argparse
import html
import logging
import os
import re
import subprocess
import sys
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import alvos
import avisar
import banco
import fontes

BASE = Path(__file__).resolve().parent
RELATORIO = BASE / "dados" / "relatorio.html"

log = logging.getLogger("buscador")

normalizar = alvos.normalizar


def contem(titulo: str, termo: str) -> bool:
  """O termo aparece no titulo como palavra inteira?

  Palavra inteira, e nao pedaco: comparando por substring, "anc" casa dentro
  de "cANCelamento" e de "brANCo", e "pro" casa dentro de "PROduto". Na
  primeira rodada isso deixou passar um QCY T13 comum como se fosse T13 ANC.
  """
  return re.search(rf"\b{re.escape(normalizar(termo))}\b", titulo) is not None


def serve(oferta: dict, produto: dict) -> bool:
  """A oferta e mesmo este produto?

  Tres barreiras, e as tres sao necessarias. Medido em 10/09/2026: a busca do
  Kabum por 'anker-soundcore-p20i' devolveu caixa de som, headphone Q30 e um
  air cooler modelo P50i - nenhum filtro sozinho segura isso.
  """
  loja = normalizar(oferta.get("loja", ""))
  if any(bloqueada in loja for bloqueada in alvos.LOJAS_BLOQUEADAS):
    return False

  titulo = normalizar(oferta["titulo"])

  if not all(contem(titulo, t) for t in produto["precisa_ter"]):
    return False
  if any(contem(titulo, t) for t in produto["nao_pode_ter"]):
    return False
  return produto["preco_piso"] <= oferta["preco"] <= produto["preco_teto"]


# ------------------------------------------------------- o que e "barato"

# Quanto abaixo do normal um preco precisa estar para valer um aviso. Sem
# margem, qualquer centavo viraria alarme e voce pararia de ler os avisos.
MARGEM_BARATO = 0.08

# Dias distintos de historico para confiar na referencia longa. Varredura de
# meia em meia hora nao enche essa conta: cinco leituras do mesmo dia sao um
# dia so. Quem enche e o calendario, nao a frequencia.
DIAS_PARA_HISTORICO = 5


def mediana(valores: list[float]) -> float | None:
  if not valores:
    return None
  ordenados = sorted(valores)
  meio = len(ordenados) // 2
  if len(ordenados) % 2:
    return ordenados[meio]
  return (ordenados[meio - 1] + ordenados[meio]) / 2


def referencia(ofertas: list[dict],
               serie: list[tuple[str, float]]) -> tuple[float | None, str, int]:
  """O preco 'normal' deste produto, e de onde ele saiu.

  Duas referencias respondem perguntas diferentes. A dos vendedores de hoje
  funciona ja na primeira busca, porque uma varredura sozinha traz dezenas de
  anuncios. A do historico e a que desmascara desconto falso, mas precisa de
  dias. Enquanto a segunda nao existe, usamos a primeira e dizemos isso.
  """
  dias = len(serie)
  if dias >= DIAS_PARA_HISTORICO:
    return mediana([valor for _, valor in serie]), "histórico", dias
  return mediana([o["preco"] for o in ofertas]), "vendedores de hoje", dias


# ------------------------------------------------------------------ varredura

# Teto de lojas consultadas ao mesmo tempo. Hoje nenhum alvo pede mais que 4
# fontes, entao o numero nao aperta nada - ele existe para o dia em que um
# alvo pedir dez, e a maquina nao abrir dez conexoes de uma vez por isso.
MAXIMO_EM_PARALELO = 6


def consultar(pedidos: list[tuple[str, str, object]]) -> list[tuple[str, list]]:
  """Consulta as fontes ao mesmo tempo e devolve (fonte, ofertas cruas).

  A gentileza com cada loja nao mora aqui: mora no fontes.py, que poe uma fila
  por loja. Daqui saem todos os pedidos de uma vez, e quem estiver batendo na
  mesma loja espera a vez sozinho.

  Colhido na ordem em que foi pedido, e nao na ordem em que responde: o
  paralelismo e o mesmo - todos ja foram disparados - e o log de uma varredura
  fica igual ao da anterior, o que importa quando se compara duas.

  Fonte que estoura excecao vira lista vazia e um aviso. Sequencial, uma
  resposta estranha de uma loja derrubava a varredura inteira, inclusive as
  lojas que tinham respondido bem.
  """
  if not pedidos:
    return []

  with ThreadPoolExecutor(
      max_workers=min(len(pedidos), MAXIMO_EM_PARALELO)) as executor:
    futuros = [(fonte, executor.submit(funcao, termo))
               for fonte, termo, funcao in pedidos]
    colhido = []
    for fonte, futuro in futuros:
      try:
        colhido.append((fonte, futuro.result()))
      except Exception as erro:  # noqa: BLE001 - uma loja nao derruba as outras
        log.warning("fonte '%s' quebrou: %s: %s", fonte,
                    type(erro).__name__, erro)
        colhido.append((fonte, []))
  return colhido


def varrer_produto(con, produto: dict, registrar: bool = True) -> dict:
  """Consulta as fontes de um alvo e devolve tudo o que a tela precisa.

  Separado de varrer() porque a janela busca um alvo de cada vez, para ir
  mostrando resultado enquanto os outros ainda estao rodando.

  'registrar' desligado nao marca o aviso como dado. Sem isso, uma varredura
  com --sem-aviso silenciava o alerta real do dia seguinte: o produto ficava
  anotado como ja avisado sem que ninguem tivesse sido avisado.
  """
  pedidos = []
  for fonte, termo in produto.get("buscas", {}).items():
    funcao = fontes.FONTES.get(fonte)
    if not funcao:
      log.warning("fonte '%s' nao existe (produto %s)", fonte, produto["id"])
      continue
    pedidos.append((fonte, termo, funcao))

  ofertas, descartadas = [], []
  for fonte, cruas in consultar(pedidos):
    passaram = 0
    for oferta in cruas:
      if serve(oferta, produto):
        ofertas.append(oferta)
        passaram += 1
      else:
        descartadas.append(oferta)
    log.info("%s / %s: %d de %d ofertas passaram no filtro",
             produto["nome"], fonte, passaram, len(cruas))

  if not ofertas:
    return {"produto": produto, "melhor": None, "minima": None,
            "normal": None, "origem": "", "dias": 0, "desconto": 0.0,
            "ofertas": [], "descartadas": descartadas, "achado": None}

  # A minima e a serie tem que ser lidas ANTES de gravar, senao a leitura de
  # agora entra na conta e o preco de hoje nunca parece uma queda.
  minima = banco.minima(con, produto["id"])
  serie = banco.serie(con, produto["id"])
  banco.gravar(con, produto["id"], ofertas)

  melhor = min(ofertas, key=lambda o: o["preco"])
  normal, origem, dias = referencia(ofertas, serie)
  desconto = (normal - melhor["preco"]) / normal if normal else 0.0

  # Duas condicoes, e as duas importam: cabe no seu bolso E esta abaixo do
  # normal. So a primeira avisaria todo dia por um preco que e o de sempre;
  # so a segunda avisaria de uma pechincha que voce ainda nao pode pagar.
  cabe_no_bolso = melhor["preco"] <= produto["preco_alvo"]
  esta_barato = desconto >= MARGEM_BARATO

  achado = None
  if (cabe_no_bolso and esta_barato
      and not banco.ja_avisou(con, produto["id"], melhor["preco"])):
    achado = {
        "nome": produto["nome"], "preco": melhor["preco"],
        "alvo": produto["preco_alvo"], "minima": minima,
        "normal": normal, "origem": origem, "desconto": desconto,
        "loja": melhor["loja"], "url": melhor["url"],
        "titulo": melhor["titulo"],
    }
    if registrar:
      banco.registrar_aviso(con, produto["id"], melhor["preco"])

  return {"produto": produto, "melhor": melhor, "minima": minima,
          "normal": normal, "origem": origem, "dias": dias,
          "desconto": desconto,
          "ofertas": sorted(ofertas, key=lambda o: o["preco"]),
          "descartadas": descartadas, "achado": achado}


def motivo_do_descarte(oferta: dict, produto: dict) -> str:
  """Por que esta oferta nao passou - na mesma ordem em que serve() decide.

  Existe para o diagnostico poder dizer o que aconteceu. Sem isto, "207
  descartadas" e um numero que nao ensina nada.
  """
  loja = normalizar(oferta.get("loja", ""))
  if any(bloqueada in loja for bloqueada in alvos.LOJAS_BLOQUEADAS):
    return "loja bloqueada"

  titulo = normalizar(oferta["titulo"])
  faltando = [t for t in produto["precisa_ter"] if not contem(titulo, t)]
  if faltando:
    return f"falta no titulo: {', '.join(faltando)}"

  proibidas = [t for t in produto["nao_pode_ter"] if contem(titulo, t)]
  if proibidas:
    return f"palavra proibida: {', '.join(proibidas)}"

  if oferta["preco"] < produto["preco_piso"]:
    return "abaixo do piso"
  if oferta["preco"] > produto["preco_teto"]:
    return "acima do teto"
  return "?"


def diagnosticar() -> int:
  """Mostra o que cada fonte entrega para cada alvo. Nao grava nada.

  O que ele acha de verdade e **alvo quebrado**: o que rejeita tudo em toda
  fonte, sem nunca reclamar. Em 24/09/2026 foi assim que apareceu o JBL Vibe
  Beam, exigindo no titulo um nome que nenhuma das lojas usa - 71 ofertas
  cruas, zero aproveitaveis, em silencio desde sempre.

  Ele NAO serve para escolher fonte a cortar. Este buscador procura qualquer
  coisa, e a loja que nao tem fone hoje e a que vai ter racao amanha.

  O SerpApi fica de fora de proposito: gasta de um teto mensal, e diagnostico
  nao pode custar cota.
  """
  produtos = alvos.ativos()
  if not produtos:
    print("Nenhum produto ativo no alvos.json.")
    return 1

  print(f"\n{'ALVO':<30}{'FONTE':<14}{'CRUAS':>7}{'PASSARAM':>10}")
  print("-" * 61)

  sugestoes: list[str] = []
  motivos: dict[str, int] = {}

  for produto in produtos:
    pedidos = [(fonte, termo, fontes.FONTES[fonte])
               for fonte, termo in produto.get("buscas", {}).items()
               if fonte in fontes.FONTES_DIRETAS and fonte in fontes.FONTES]
    if not pedidos:
      print(f"{produto['nome'][:29]:<30}{'(so SerpApi)':<14}{'-':>7}{'-':>10}")
      continue

    passou_no_alvo = 0
    for fonte, cruas in consultar(pedidos):
      passou = 0
      for oferta in cruas:
        if serve(oferta, produto):
          passou += 1
        else:
          chave = motivo_do_descarte(oferta, produto).split(":")[0]
          motivos[chave] = motivos.get(chave, 0) + 1
      passou_no_alvo += passou
      print(f"{produto['nome'][:29]:<30}{fonte:<14}"
            f"{len(cruas):>7}{passou:>10}")
      if passou == 0:
        sugestoes.append(
            f"'{fonte}' nao entregou nada para {produto['nome']} "
            f"({len(cruas)} ofertas cruas, nenhuma aproveitavel)")

    if passou_no_alvo == 0:
      sugestoes.append(
          f"{produto['nome']}: NENHUMA fonte direta acha este modelo - "
          f"ele existe a venda nestas lojas?")

  if motivos:
    print("\nPor que as ofertas foram descartadas:")
    for chave, quantas in sorted(motivos.items(), key=lambda x: -x[1]):
      print(f"  {quantas:5d}  {chave}")

  print("\nConsultas que nao entregaram nada nesta medicao:")
  for sugestao in sugestoes or ["  nada - toda consulta entregou algo"]:
    print(f"  - {sugestao}" if sugestoes else sugestao)

  # O rotulo aqui e de proposito uma constatacao, e nao um conselho. Este
  # buscador procura qualquer coisa, nao so fone: loja que nao entrega fone
  # hoje e a mesma que vai entregar racao amanha, e a lista abaixo empurrava
  # para cortar justamente essas. O que ela acha de verdade e alvo quebrado -
  # o que rejeita tudo em toda fonte, como um modelo que loja nenhuma vende
  # com esse nome.
  print("\nIsto e UMA medicao, e nao um motivo para cortar fonte: a loja pode"
        "\nestar sem estoque hoje, e a mesma loja serve a outros ramos - este"
        "\nbuscador nao e so de fone. Linha que se repete em varios dias, e"
        "\nsobretudo alvo que nao acha nada em NENHUMA fonte, ai sim merece"
        "\nolhada: costuma ser nome que as lojas nao usam."
        "\nNada foi gravado, e o SerpApi nao foi consultado.")
  return 0


def varrer(mandar_aviso: bool = True) -> list[dict]:
  produtos = alvos.ativos()
  if not produtos:
    log.warning("nenhum produto ativo no alvos.json")
    return []

  con = banco.abrir()
  resultados = [varrer_produto(con, p, registrar=mandar_aviso)
                for p in produtos]
  achados = [r["achado"] for r in resultados if r["achado"]]

  gerar_html(resultados, con)
  imprimir(resultados, achados, mandar_aviso)

  if achados and mandar_aviso:
    avisar.avisar(achados)
  con.close()
  return achados


# ------------------------------------------------------------------- saidas

def imprimir(resultados: list[dict], achados: list[dict],
             avisou: bool = True) -> None:
  print()
  print(f"{'PRODUTO':<26}{'MELHOR HOJE':>13}{'NORMAL':>11}{'ABAIXO':>9}"
        f"{'ORÇAMENTO':>11}  REFERÊNCIA")
  print("-" * 92)
  for r in resultados:
    produto, melhor = r["produto"], r["melhor"]
    if not melhor:
      print(f"{produto['nome'][:25]:<26}{'sem oferta':>13}{'-':>11}{'-':>9}"
            f"{produto['preco_alvo']:>11.2f}  -")
      continue
    normal = f"{r['normal']:.2f}" if r["normal"] else "-"
    abaixo = f"{r['desconto'] * 100:.0f}%" if r["normal"] else "-"
    marca = "  <<" if r["achado"] else ""
    print(f"{produto['nome'][:25]:<26}{melhor['preco']:>13.2f}{normal:>11}"
          f"{abaixo:>9}{produto['preco_alvo']:>11.2f}  "
          f"{r['origem']}{marca}")

  print()
  if achados:
    destino = "Aviso enviado." if avisou else "Aviso NAO enviado (--sem-aviso)."
    print(f"{len(achados)} produto(s) barato(s) de verdade. {destino}")
  else:
    print("Nada barato o bastante nesta varredura — cabe no bolso não basta,"
          " precisa estar abaixo do normal.")
  print(f"Relatorio: {RELATORIO}")


def navegador_do_sistema() -> str | None:
  """O navegador que o Windows usa para https - nao o dono do .html.

  Sao duas associacoes diferentes, e elas divergem. Medido em 24/09/2026 nesta
  maquina: o protocolo https esta no Firefox e a extensao .html esta no Edge.
  `os.startfile` de um arquivo pergunta a EXTENSAO, entao o relatorio abria no
  Edge mesmo com o Firefox sendo o navegador da pessoa. Quem responde "qual e
  o seu navegador" e a associacao de PROTOCOLO.
  """
  try:
    import winreg  # so existe no Windows
  except ModuleNotFoundError:
    return None

  try:
    with winreg.OpenKey(
        winreg.HKEY_CURRENT_USER,
        r"Software\Microsoft\Windows\Shell\Associations"
        r"\UrlAssociations\https\UserChoice") as chave:
      programa = winreg.QueryValueEx(chave, "ProgId")[0]
    with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT,
                        rf"{programa}\shell\open\command") as chave:
      comando = winreg.QueryValueEx(chave, "")[0]
  except OSError:
    return None

  # O comando vem como '"C:\...\firefox.exe" -osint -url "%1"'.
  achado = re.match(r'\s*"([^"]+)"', comando) or re.match(r"\s*(\S+)", comando)
  if not achado:
    return None
  caminho = achado.group(1)
  return caminho if Path(caminho).exists() else None


def abrir_relatorio() -> bool:
  """Abre o relatorio no navegador da pessoa. Falso se ele nao existe ainda.

  O endereco vai como file://, e nao como caminho do Windows: a pasta deste
  projeto tem espaco e cedilha, e o navegador sabe desfazer %20 e %C3%87 - o
  shell do Windows nao sabia, e por isso o botao nao abria nada nem reclamava.
  """
  if not RELATORIO.exists():
    return False

  navegador = navegador_do_sistema()
  if navegador:
    subprocess.Popen([navegador, RELATORIO.as_uri()])
    return True

  try:
    os.startfile(RELATORIO)  # so existe no Windows
  except AttributeError:
    webbrowser.open(RELATORIO.as_uri())
  return True


def curva(pontos: list[tuple[str, float]], alvo: float) -> str:
  """Desenha o historico em SVG puro, escrito no proprio HTML.

  Sem biblioteca de grafico de proposito: o relatorio e um arquivo local e
  precisa abrir offline. Grafico vindo de CDN fica em branco sem internet.
  """
  if not pontos:
    return "<span class='sem'>sem histórico ainda</span>"

  largura, altura, margem = 240, 46, 4
  valores = [v for _, v in pontos]
  menor, maior = min(valores + [alvo]), max(valores + [alvo])
  faixa = (maior - menor) or 1.0
  util = altura - 2 * margem

  def y_de(valor: float) -> float:
    return margem + util - (valor - menor) / faixa * util

  if len(pontos) == 1:
    corpo = (f"<circle cx='{largura / 2:.0f}' cy='{y_de(valores[0]):.1f}'"
             f" r='3' fill='#0F6E56'/>")
  else:
    passo = largura / (len(pontos) - 1)
    caminho = " ".join(f"{i * passo:.1f},{y_de(v):.1f}"
                       for i, v in enumerate(valores))
    corpo = (f"<polyline points='{caminho}' fill='none' stroke='#0F6E56'"
             f" stroke-width='1.8' stroke-linejoin='round'/>")

  linha_alvo = (f"<line x1='0' y1='{y_de(alvo):.1f}' x2='{largura}'"
                f" y2='{y_de(alvo):.1f}' stroke='#993C1D' stroke-width='1'"
                f" stroke-dasharray='3 3'/>")
  return (f"<svg width='{largura}' height='{altura}' role='img'"
          f" aria-label='Histórico de preço: menor R$ {min(valores):.2f},"
          f" maior R$ {max(valores):.2f}, em {len(pontos)} dia(s)'>"
          f"{linha_alvo}{corpo}</svg>")


def gerar_html(resultados: list[dict], con=None) -> None:
  agora = datetime.now().strftime("%d/%m/%Y as %H:%M")
  linhas = []
  for r in resultados:
    produto, melhor = r["produto"], r["melhor"]
    grafico = (curva(banco.serie(con, produto["id"]), produto["preco_alvo"])
               if con is not None else "")
    if not melhor:
      linhas.append(
          f"<tr class='vazio'><td>{html.escape(produto['nome'])}</td>"
          f"<td colspan='4'>sem oferta que passe no filtro</td></tr>")
      continue
    classe = "alvo" if r.get("achado") else ""
    normal = (f"R$ {r['normal']:.2f}<br><small>{r['origem']}</small>"
              if r.get("normal") else "-")
    abaixo = (f"{r['desconto'] * 100:.0f}%" if r.get("normal") else "-")
    linhas.append(
        f"<tr class='{classe}'>"
        f"<td><a href='{html.escape(melhor['url'])}'>"
        f"{html.escape(produto['nome'])}</a><br>"
        f"<small>{html.escape(melhor['titulo'][:80])}</small></td>"
        f"<td class='n'><b>R$ {melhor['preco']:.2f}</b></td>"
        f"<td class='n'>{normal}</td>"
        f"<td class='n'>{abaixo}</td>"
        f"<td>{grafico}</td></tr>")

  RELATORIO.parent.mkdir(exist_ok=True)
  RELATORIO.write_text(f"""<!doctype html>
<html lang="pt-br"><head><meta charset="utf-8">
<title>Buscador de precos</title>
<style>
  body {{ font-family: system-ui, sans-serif; margin: 2rem auto; max-width: 60rem;
         color: #1a1a1a; background: #fafafa; }}
  table {{ border-collapse: collapse; width: 100%; background: #fff; }}
  th, td {{ padding: .6rem .8rem; border-bottom: 1px solid #e0e0e0;
            text-align: left; vertical-align: top; }}
  th {{ background: #f0f0f0; }}
  .n {{ text-align: right; white-space: nowrap; }}
  tr.alvo {{ background: #e8f6ec; }}
  tr.vazio td {{ color: #767676; }}
  small, .sem {{ color: #565656; }}
  a {{ color: #0b5cab; }}
  svg {{ display: block; }}
</style></head><body>
<h1>Buscador de melhores precos</h1>
<p>Varredura de {agora}. Linha verde: barato de verdade - cabe no orcamento
   e esta abaixo do preco normal. No grafico, a linha tracejada e o seu
   orcamento.</p>
<table>
  <tr><th>Produto</th><th class="n">Melhor hoje</th><th class="n">Normal</th>
      <th class="n">Abaixo</th><th>Historico (90 dias)</th></tr>
  {''.join(linhas)}
</table>
</body></html>""", encoding="utf-8")


# --------------------------------------------------------------------- CLI

def intervalo_em_segundos(texto: str) -> int:
  achado = re.fullmatch(r"(\d+)\s*([hm]?)", texto.strip().lower())
  if not achado:
    raise argparse.ArgumentTypeError("use algo como 6h, 90m ou 3600")
  valor, unidade = int(achado.group(1)), achado.group(2)
  return valor * {"h": 3600, "m": 60, "": 1}[unidade]


def rerotear() -> int:
  """Reconsulta o roteamento por categoria e oferece as lojas que faltam.

  O alvos.buscas_para so roda no cadastro, entao alvo que ja existe NAO ganha
  loja nova: foi assim que as seis VTEX de 11/09/2026 ficaram registradas e
  dormindo. Cada vez que uma loja entra no fontes.py, isto e o que liga ela
  nos alvos que ja estavam la.

  So ACRESCENTA. Nunca tira fonte que esta gravada, por dois motivos medidos
  neste projeto: fonte no arquivo pode ter sido posta a mao de proposito, e
  tirar o serpapi de um alvo e decisao de cota, nao de categoria. O que o
  roteamento deixaria de fora aparece na tela como aviso, para a pessoa
  resolver - e a mesma escolha do alvos.com_padrao, que tambem so soma.
  """
  dados = alvos.carregar()
  produtos = dados["produtos"]
  mudancas = []

  for produto in produtos:
    if not produto.get("ativo"):
      continue
    atuais = dict(produto.get("buscas", {}))
    deveria = alvos.buscas_para(produto["nome"])
    faltando = {f: t for f, t in deveria.items() if f not in atuais}
    sobrando = [f for f in atuais if f not in deveria]
    if faltando or sobrando:
      mudancas.append((produto, faltando, sobrando))

  if not mudancas:
    print("Nada a fazer: todo alvo ativo ja consulta as lojas do ramo dele.")
    return 0

  print(f"{len(mudancas)} alvo(s) com roteamento desatualizado:\n")
  for produto, faltando, sobrando in mudancas:
    print(f"  {produto['nome']}")
    print(f"    hoje:  {', '.join(sorted(produto.get('buscas', {}))) or '-'}")
    if faltando:
      nomes = (fontes.NOMES_DE_FONTE.get(f, f) for f in sorted(faltando))
      print(f"    somar: {', '.join(nomes)}")
    if sobrando:
      print(f"    o roteamento nao pediria: {', '.join(sorted(sobrando))} "
            f"(fica, veja a docstring)")

  a_somar = sum(len(f) for _, f, _ in mudancas)
  if not a_somar:
    print("\nNada a somar - so havia fonte a mais, e essas ficam.")
    return 0

  print(f"\nIsto soma {a_somar} consulta(s) por varredura, em loja direta sem "
        f"cota.")
  try:
    resposta = input("Gravar no alvos.json? [s/N] ").strip().lower()
  except (EOFError, KeyboardInterrupt):
    print("\nNada gravado.")
    return 1
  if resposta not in ("s", "sim"):
    print("Nada gravado.")
    return 0  # dizer "nao" nao e erro - so o Ctrl+C acima e

  for produto, faltando, _ in mudancas:
    produto.setdefault("buscas", {}).update(faltando)
  alvos.salvar(dados)
  print(f"Gravado. {a_somar} fonte(s) somada(s) em {len(mudancas)} alvo(s).")
  return 0


def main() -> int:
  analisador = argparse.ArgumentParser(description="Buscador de precos")
  analisador.add_argument("--loop", type=intervalo_em_segundos,
                          help="repete a varredura nesse intervalo (ex: 6h)")
  analisador.add_argument("--relatorio", action="store_true",
                          help="so abre o relatorio existente")
  analisador.add_argument("--sem-aviso", action="store_true",
                          help="varre sem mandar Telegram")
  analisador.add_argument("--diagnostico", action="store_true",
                          help="mostra o que cada fonte entrega por alvo,"
                               " sem gravar nada e sem gastar cota")
  analisador.add_argument("--rerotear", action="store_true",
                          help="liga nos alvos que ja existem as lojas do"
                               " ramo deles que entraram depois")
  analisador.add_argument("--verboso", action="store_true")
  args = analisador.parse_args()

  logging.basicConfig(
      level=logging.INFO if args.verboso else logging.WARNING,
      format="%(levelname)s %(name)s: %(message)s")

  if args.diagnostico:
    return diagnosticar()

  if args.rerotear:
    return rerotear()

  if args.relatorio:
    if abrir_relatorio():
      return 0
    print("Ainda nao existe relatorio. Rode uma varredura primeiro.")
    return 1

  while True:
    varrer(mandar_aviso=not args.sem_aviso)
    if not args.loop:
      return 0
    print(f"\nProxima varredura em {args.loop // 60} min. Ctrl+C para parar.")
    try:
      time.sleep(args.loop)
    except KeyboardInterrupt:
      print("\nEncerrado.")
      return 0


if __name__ == "__main__":
  sys.exit(main())
