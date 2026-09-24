#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Janela do buscador de precos.

Roda o mesmo motor do buscador.py - o que voce cadastra aqui vai para o
alvos.json e vale tambem na linha de comando.

    python janela.py
"""

from __future__ import annotations

import queue
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime, timedelta

import ttkbootstrap as tb
from ttkbootstrap.constants import DANGER, INFO, SUCCESS

import alvos
import avisar
import banco
import buscador
import fontes

TEMA_CLARO = "pydata-light"
TEMA_ESCURO = "pydata-dark"

# Medido em 10/09/2026: os 30 temas do ttkbootstrap trazem a borda entre
# 1,4 e 1,7:1 contra o fundo, e o minimo da WCAG para contorno de campo e
# 3:1. Sem corrigir, a borda do campo de digitar some no fundo. A cor certa
# nao e escolhida no olho: e calculada contra o fundo do tema em uso.
CONTRASTE_MINIMO_BORDA = 3.0

def montar_intervalos() -> dict[str, int]:
  """15 minutos, e daí de meia em meia hora até 12h, mais 24h e o manual."""
  opcoes = {"15 minutos": 900}
  for minutos in range(30, 721, 30):
    horas, resto = divmod(minutos, 60)
    if not horas:
      rotulo = f"{resto} minutos"
    elif not resto:
      rotulo = "1 hora" if horas == 1 else f"{horas} horas"
    else:
      rotulo = f"{horas}h{resto:02d}"
    opcoes[rotulo] = minutos * 60
  opcoes["24 horas"] = 86400
  opcoes["só quando eu mandar"] = 0
  return opcoes


INTERVALOS = montar_intervalos()

# A lista ficou longa; o Combobox do ttk rola sozinho quando passa disto.
ALTURA_DA_LISTA = 12


def luminancia(hexa: str) -> float:
  hexa = hexa.lstrip("#")
  canais = []
  for i in (0, 2, 4):
    v = int(hexa[i:i + 2], 16) / 255
    canais.append(v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4)
  return 0.2126 * canais[0] + 0.7152 * canais[1] + 0.0722 * canais[2]


def contraste(cor_a: str, cor_b: str) -> float:
  la, lb = luminancia(cor_a), luminancia(cor_b)
  return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def borda_legivel(fundo: str) -> str:
  """Primeiro cinza que alcanca 3:1 contra este fundo."""
  escala = ["#8A8A8A", "#767676", "#6E6E6E", "#5F5F5F", "#4A4A4A", "#333333",
            "#9E9E9E", "#B0B0B0", "#C4C4C4", "#DADADA", "#F0F0F0"]
  candidatos = [(contraste(c, fundo), c) for c in escala]
  bons = [c for razao, c in candidatos if razao >= CONTRASTE_MINIMO_BORDA]
  if bons:
    return bons[0]
  return max(candidatos)[1]  # nenhum chega la: usa o de maior contraste


def ligar_menu_de_edicao(campo: tk.Entry) -> None:
  """Botao direito no campo abre Recortar / Copiar / Colar.

  O Tk nao traz esse menu de graca - so os atalhos de teclado. Quem copia o
  nome do modelo de uma pagina espera clicar com o direito e colar, e sem isto
  a impressao e de que o campo esta travado.

  Os itens sao ligados por evento virtual (<<Paste>>), e nao chamando
  clipboard_get() na mao: assim quem trata a area de transferencia continua
  sendo o proprio Tk, que ja sabe substituir a selecao atual pelo texto colado.
  """
  menu = tk.Menu(campo, tearoff=0)
  for rotulo, evento in (("Recortar", "<<Cut>>"), ("Copiar", "<<Copy>>"),
                         ("Colar", "<<Paste>>")):
    menu.add_command(label=rotulo,
                     command=lambda e=evento: campo.event_generate(e))
  menu.add_separator()
  menu.add_command(label="Selecionar tudo",
                   command=lambda: campo.select_range(0, tk.END))

  def abrir(evento=None) -> str:
    campo.focus_set()

    # Item que nao faria nada aparece apagado, em vez de enganar quem clica.
    try:
      campo.clipboard_get()
      tem_o_que_colar = True
    except tk.TclError:
      tem_o_que_colar = False
    tem_selecao = campo.selection_present()
    menu.entryconfigure("Recortar", state=tk.NORMAL if tem_selecao
                        else tk.DISABLED)
    menu.entryconfigure("Copiar", state=tk.NORMAL if tem_selecao
                        else tk.DISABLED)
    menu.entryconfigure("Colar", state=tk.NORMAL if tem_o_que_colar
                        else tk.DISABLED)

    if evento is not None:
      x, y = evento.x_root, evento.y_root
    else:  # veio do teclado: abre junto do campo, nao onde o mouse estiver
      x = campo.winfo_rootx() + 10
      y = campo.winfo_rooty() + campo.winfo_height()
    try:
      menu.tk_popup(x, y)
    finally:
      menu.grab_release()
    return "break"

  campo.bind("<Button-3>", abrir)
  # Quem nao usa mouse chega no mesmo menu: Shift+F10 e a tecla de menu do
  # teclado sao o padrao do Windows para isso.
  campo.bind("<Shift-F10>", lambda _: abrir())
  campo.bind("<App>", lambda _: abrir())


class Janela(tb.Window):

  def __init__(self):
    super().__init__(themename=TEMA_CLARO, title="Buscador de preços")
    self.geometry("940x680")
    self.minsize(760, 560)

    self.fila = queue.Queue()
    self.ultimos: dict[str, dict] = {}
    self.buscando = False
    self.proxima: datetime | None = None

    self._montar()
    self._corrigir_bordas()
    self._recarregar_alvos()
    self.after(200, self._ler_fila)
    self.after(1000, self._tique)

  # ------------------------------------------------------------------ tela

  def _montar(self) -> None:
    cadastro = tb.Frame(self, padding=(12, 12, 12, 8))
    cadastro.pack(fill=tk.X)
    cadastro.columnconfigure(1, weight=1)

    tb.Label(cadastro, text="O que buscar").grid(
        row=0, column=0, sticky=tk.W, padx=(0, 8))
    tb.Label(cadastro, text="Preço até R$").grid(
        row=0, column=2, sticky=tk.W, padx=(12, 8))

    self.campo_nome = tb.Entry(cadastro)
    self.campo_nome.grid(row=1, column=0, columnspan=2, sticky=tk.EW)
    self.campo_teto = tb.Entry(cadastro, width=12)
    self.campo_teto.grid(row=1, column=2, sticky=tk.W, padx=(12, 8))

    tb.Button(cadastro, text="Adicionar", bootstyle=SUCCESS,
              command=self._adicionar).grid(row=1, column=3)

    # Enter em qualquer um dos dois campos cadastra: quem usa teclado nao
    # precisa sair para o mouse so para confirmar.
    self.campo_nome.bind("<Return>", lambda _: self._adicionar())
    self.campo_teto.bind("<Return>", lambda _: self._adicionar())

    for campo in (self.campo_nome, self.campo_teto):
      ligar_menu_de_edicao(campo)

    # A dica fica na tela, nao num comentario de codigo: quem cadastra alvo e
    # voce. Medido em 10/09/2026: "Anker Soundcore P20i" devolveu 40 ofertas
    # no Google Shopping e "Anker Soundcore P20i fone bluetooth" devolveu zero.
    tb.Label(cadastro, font=("", 8),
             text="Digite só o nome do modelo. Palavras de enfeite como "
                  "\"fone\" ou \"bluetooth\" derrubam a busca.").grid(
                      row=2, column=0, columnspan=4, sticky=tk.W, pady=(6, 0))

    self.aviso = tb.Label(cadastro, text="", bootstyle=DANGER)
    self.aviso.grid(row=3, column=0, columnspan=4, sticky=tk.W, pady=(2, 0))

    corpo = tb.Frame(self, padding=(12, 0))
    corpo.pack(fill=tk.BOTH, expand=True)

    tb.Label(corpo, text="Produtos monitorados").pack(anchor=tk.W, pady=(4, 4))
    self.lista_alvos = tb.Treeview(
        corpo, columns=("melhor", "normal", "abaixo", "orcamento", "estado"),
        show="tree headings", height=7, bootstyle=INFO)
    self.lista_alvos.heading("#0", text="Produto")
    for coluna, titulo, largura in (("melhor", "Melhor hoje", 105),
                                    ("normal", "Normal", 95),
                                    ("abaixo", "Abaixo", 70),
                                    ("orcamento", "Orçamento", 95),
                                    ("estado", "Situação", 160)):
      self.lista_alvos.heading(coluna, text=titulo)
      self.lista_alvos.column(coluna, width=largura, anchor=tk.E
                              if coluna != "estado" else tk.W)
    self.lista_alvos.column("#0", width=260)
    self.lista_alvos.pack(fill=tk.BOTH, expand=True)
    self.lista_alvos.bind("<<TreeviewSelect>>", lambda _: self._mostrar_ofertas())

    barra_alvos = tb.Frame(corpo)
    barra_alvos.pack(fill=tk.X, pady=(6, 10))
    tb.Button(barra_alvos, text="Remover alvo", bootstyle=DANGER,
              command=self._remover).pack(side=tk.LEFT)

    cabecalho = tb.Frame(corpo)
    cabecalho.pack(fill=tk.X, pady=(0, 4))
    tb.Label(cabecalho, text="Resultados do alvo selecionado").pack(side=tk.LEFT)

    # As lojas de cada alvo sao escolhidas pelo ramo do que voce digitou.
    # Escolha automatica que ninguem ve e escolha que ninguem pode corrigir.
    self.rotulo_lojas = tb.Label(cabecalho, text="", font=("", 8))
    self.rotulo_lojas.pack(side=tk.LEFT, padx=(10, 0))
    self.lista_ofertas = tb.Treeview(
        corpo, columns=("preco", "loja"), show="tree headings", height=7)
    self.lista_ofertas.heading("#0", text="Anúncio")
    self.lista_ofertas.heading("preco", text="Preço")
    self.lista_ofertas.heading("loja", text="Loja")
    self.lista_ofertas.column("#0", width=460)
    self.lista_ofertas.column("preco", width=100, anchor=tk.E)
    self.lista_ofertas.column("loja", width=90)
    self.lista_ofertas.pack(fill=tk.BOTH, expand=True)

    barra_ofertas = tb.Frame(corpo)
    barra_ofertas.pack(fill=tk.X, pady=(6, 4))
    tb.Button(barra_ofertas, text="Não é isso", bootstyle=DANGER,
              command=self._nao_e_isso).pack(side=tk.LEFT)
    tb.Button(barra_ofertas, text="Abrir anúncio",
              command=self._abrir_anuncio).pack(side=tk.LEFT, padx=6)

    rodape = tb.Frame(self, padding=(12, 8, 12, 12))
    rodape.pack(fill=tk.X)

    tb.Label(rodape, text="Buscar a cada").pack(side=tk.LEFT, padx=(0, 8))
    self.intervalo = tb.Combobox(rodape, values=list(INTERVALOS),
                                 state="readonly", width=18,
                                 height=ALTURA_DA_LISTA)
    self.intervalo.set("1 hora")
    self.intervalo.pack(side=tk.LEFT)
    self.intervalo.bind("<<ComboboxSelected>>", lambda _: self._agendar())

    self.contador = tb.Label(rodape, text="")
    self.contador.pack(side=tk.LEFT, padx=12)

    tb.Button(rodape, text="Buscar agora", bootstyle=SUCCESS,
              command=self._buscar_tudo).pack(side=tk.RIGHT)
    tb.Button(rodape, text="Abrir relatório",
              command=self._abrir_relatorio).pack(side=tk.RIGHT, padx=6)
    tb.Button(rodape, text="Tema escuro",
              command=self._trocar_tema).pack(side=tk.RIGHT)

    self.situacao = tb.Label(self, text="Pronto.", padding=(12, 0, 12, 10))
    self.situacao.pack(fill=tk.X)

  def _corrigir_bordas(self) -> None:
    fundo = self.style.colors.bg
    cor = borda_legivel(fundo)
    for estilo in ("TEntry", "TCombobox", "TSpinbox", "Treeview"):
      self.style.configure(estilo, bordercolor=cor, lightcolor=cor,
                           darkcolor=cor)
    self.borda_atual = cor
    self.razao_borda = contraste(cor, fundo)

  # --------------------------------------------------------------- acoes

  def _adicionar(self) -> None:
    nome = self.campo_nome.get().strip()
    bruto = self.campo_teto.get().strip().replace("R$", "").replace(".", "")
    bruto = bruto.replace(",", ".")

    if not nome:
      return self._reclamar("Digite o que você quer buscar.")
    try:
      teto = float(bruto)
    except ValueError:
      return self._reclamar("O preço precisa ser um número, como 300 ou 2500.")
    if teto <= 0:
      return self._reclamar("O preço precisa ser maior que zero.")

    enfeites = {"fone", "fones", "ouvido", "bluetooth", "sem", "fio",
                "wireless", "barato", "promocao", "oferta", "original"}
    sobrando = [p for p in alvos.palavras_uteis(nome) if p in enfeites]
    if sobrando:
      return self._reclamar(
          f"Tire {', '.join(sobrando)} — palavra de enfeite derruba a busca. "
          f"Deixe só o nome do modelo.")

    try:
      produto = alvos.adicionar(nome, teto)
    except ValueError as erro:
      return self._reclamar(str(erro))

    self._reclamar("")
    self.campo_nome.delete(0, tk.END)
    self.campo_teto.delete(0, tk.END)
    self.campo_nome.focus_set()
    self._recarregar_alvos()
    # Seleciona o alvo recem-criado para que o rotulo ja diga em que lojas
    # ele vai bater - e voce descobre isso antes da busca, nao depois.
    if self.lista_alvos.exists(produto["id"]):
      self.lista_alvos.focus(produto["id"])
      self.lista_alvos.selection_set(produto["id"])
    self._mostrar_ofertas()
    self._buscar([produto])

  def _reclamar(self, texto: str) -> None:
    self.aviso.configure(text=texto)

  def _remover(self) -> None:
    identificador = self._alvo_selecionado()
    if not identificador:
      return self._reclamar("Selecione um alvo na lista primeiro.")
    alvos.remover(identificador)
    self.ultimos.pop(identificador, None)
    self._reclamar("")
    self._recarregar_alvos()
    self.lista_ofertas.delete(*self.lista_ofertas.get_children())

  def _nao_e_isso(self) -> None:
    identificador = self._alvo_selecionado()
    escolhida = self.lista_ofertas.focus()
    if not identificador or not escolhida:
      return self._reclamar("Selecione o anúncio errado na lista de baixo.")
    titulo = self.lista_ofertas.item(escolhida, "text")
    EscolherPalavra(self, titulo, identificador)

  def _abrir_anuncio(self) -> None:
    escolhida = self.lista_ofertas.focus()
    if not escolhida:
      return self._reclamar("Selecione um anúncio.")
    endereco = self.lista_ofertas.item(escolhida, "tags")
    if endereco:
      webbrowser.open(endereco[0])

  def _abrir_relatorio(self) -> None:
    if not buscador.abrir_relatorio():
      self._reclamar("Ainda não há relatório. Faça uma busca primeiro.")

  def _trocar_tema(self) -> None:
    escuro = self.style.theme.name == TEMA_ESCURO
    self.style.theme_use(TEMA_CLARO if escuro else TEMA_ESCURO)
    self._corrigir_bordas()

  # -------------------------------------------------------------- buscas

  def _buscar_tudo(self) -> None:
    self._buscar(alvos.ativos())

  def _buscar(self, produtos: list[dict]) -> None:
    if self.buscando:
      return self._reclamar("Já tem uma busca rodando.")
    if not produtos:
      return self._reclamar("Nenhum alvo cadastrado ainda.")
    self.buscando = True
    self.situacao.configure(text="Buscando…")
    threading.Thread(target=self._trabalhar, args=(produtos,),
                     daemon=True).start()

  def _trabalhar(self, produtos: list[dict]) -> None:
    """Roda fora da thread da tela, senao a janela congela durante a busca."""
    con = banco.abrir()
    achados = []
    try:
      for produto in produtos:
        resultado = buscador.varrer_produto(con, produto)
        if resultado["achado"]:
          achados.append(resultado["achado"])
        self.fila.put(("resultado", resultado))
    except Exception as erro:  # a tela nao pode morrer por causa da rede
      self.fila.put(("erro", f"{type(erro).__name__}: {erro}"))
    finally:
      con.close()
      self.fila.put(("fim", achados))

  def _ler_fila(self) -> None:
    while True:
      try:
        tipo, carga = self.fila.get_nowait()
      except queue.Empty:
        break
      if tipo == "resultado":
        self.ultimos[carga["produto"]["id"]] = carga
        self._recarregar_alvos()
        self._mostrar_ofertas()
      elif tipo == "erro":
        self._reclamar(carga)
      elif tipo == "fim":
        self.buscando = False
        self._gerar_relatorio()
        if carga:
          avisar.avisar(carga)
        quando = datetime.now().strftime("%H:%M")
        quantos = len(carga)
        recado = (f"{quantos} abaixo do alvo" if quantos
                  else "nada abaixo do alvo")
        self.situacao.configure(
            text=f"Última varredura {quando} · {recado}")
        self._agendar()
    self.after(200, self._ler_fila)

  def _gerar_relatorio(self) -> None:
    """Sempre com TODOS os alvos, nao so os que acabaram de ser buscados."""
    con = banco.abrir()
    try:
      buscador.gerar_html(
          [self.ultimos.get(p["id"],
                            {"produto": p, "melhor": None, "minima": None})
           for p in alvos.ativos()], con)
    finally:
      con.close()

  # ------------------------------------------------------------- listas

  def _alvo_selecionado(self) -> str | None:
    escolhido = self.lista_alvos.focus()
    return escolhido or None

  def _recarregar_alvos(self) -> None:
    lembrado = self.lista_alvos.focus()
    self.lista_alvos.delete(*self.lista_alvos.get_children())
    for produto in alvos.ativos():
      resultado = self.ultimos.get(produto["id"])
      melhor = normal = abaixo = "—"
      if resultado and resultado["melhor"]:
        preco = resultado["melhor"]["preco"]
        melhor = f"R$ {preco:.2f}"
        if resultado.get("normal"):
          normal = f"R$ {resultado['normal']:.2f}"
          abaixo = f"{resultado['desconto'] * 100:.0f}%"
        estado = self._situacao_do(produto, resultado)
      elif resultado:
        estado = "nada encontrado"
      else:
        estado = "ainda não buscado"
      self.lista_alvos.insert(
          "", tk.END, iid=produto["id"], text=produto["nome"],
          values=(melhor, normal, abaixo,
                  f"R$ {produto['preco_alvo']:.2f}", estado))
    if lembrado and self.lista_alvos.exists(lembrado):
      self.lista_alvos.focus(lembrado)
      self.lista_alvos.selection_set(lembrado)
    self._atualizar_contador()

  def _situacao_do(self, produto: dict, resultado: dict) -> str:
    """Diz em palavras por que este preco e ou nao e uma boa.

    Separar "cabe no bolso" de "esta barato" importa: um produto pode estar
    dentro do seu orcamento e ainda assim custar o de sempre.
    """
    preco = resultado["melhor"]["preco"]
    cabe = preco <= produto["preco_alvo"]
    barato = resultado["desconto"] >= buscador.MARGEM_BARATO
    dias = resultado.get("dias", 0)

    if cabe and barato:
      return "barato de verdade"
    if cabe:
      return "cabe no bolso, preço de sempre"
    if barato:
      return "abaixo do normal, mas acima do orçamento"
    if dias < buscador.DIAS_PARA_HISTORICO:
      return f"preço de sempre · histórico com {dias} dia(s)"
    return "preço de sempre"

  def _mostrar_lojas(self, identificador: str | None) -> None:
    """Em que lojas este alvo busca.

    Le o que esta gravado no alvo, e nao o que o roteamento diria hoje: alvo
    criado antes da regra atual tem as fontes com que nasceu, e a tela precisa
    dizer a verdade sobre ele, nao a regra em vigor.
    """
    produto = next((p for p in alvos.ativos() if p["id"] == identificador),
                   None)
    if not produto:
      return self.rotulo_lojas.configure(text="")
    nomes = [fontes.NOMES_DE_FONTE.get(fonte, fonte)
             for fonte in produto.get("buscas", {})]
    self.rotulo_lojas.configure(
        text=f"busca em {' · '.join(nomes)}" if nomes else "sem fonte nenhuma")

  def _mostrar_ofertas(self) -> None:
    self.lista_ofertas.delete(*self.lista_ofertas.get_children())
    identificador = self._alvo_selecionado()
    self._mostrar_lojas(identificador)
    resultado = self.ultimos.get(identificador or "")
    if not resultado:
      return
    for oferta in resultado["ofertas"]:
      self.lista_ofertas.insert(
          "", tk.END, text=oferta["titulo"],
          values=(f"R$ {oferta['preco']:.2f}", oferta["loja"]),
          tags=(oferta["url"],))

  def _atualizar_contador(self) -> None:
    """Duas contas separadas, porque as fontes gastam de formas diferentes.

    Somar tudo mentiria: as lojas diretas rodam no intervalo que voce escolher
    e nao tem cota; o SerpApi consulta uma vez por dia por alvo, independente
    do intervalo, e gasta de um teto mensal.

    O que conta e a consulta, nao o alvo: um alvo que busca no Kabum e no
    Americanas bate em duas lojas a cada rodada, e e isso que o numero precisa
    dizer.
    """
    segundos = INTERVALOS[self.intervalo.get()]
    ativos = alvos.ativos()
    diretas = fontes.FONTES_DIRETAS
    com_direta = [p for p in ativos
                  if any(f in diretas for f in p.get("buscas", {}))]
    por_rodada = sum(1 for p in ativos
                     for f in p.get("buscas", {}) if f in diretas)
    no_serpapi = sum(1 for p in ativos if "serpapi" in p.get("buscas", {}))

    if segundos:
      parte = (f"{len(com_direta)} nas lojas diretas · "
               f"{por_rodada * (86400 // segundos)} consultas por dia")
    else:
      parte = f"{len(com_direta)} nas lojas diretas · nada automático"

    if no_serpapi:
      usadas, limite = fontes.cota_serpapi()
      parte += (f"   |   {no_serpapi} no SerpApi · "
                f"{usadas} de {limite} buscas no mês")
    self.contador.configure(text=parte)

  # ---------------------------------------------------------- agendamento

  def _agendar(self) -> None:
    segundos = INTERVALOS[self.intervalo.get()]
    self.proxima = (datetime.now() + timedelta(seconds=segundos)
                    if segundos else None)
    self._atualizar_contador()

  def _tique(self) -> None:
    if self.proxima and not self.buscando:
      if datetime.now() >= self.proxima:
        self._buscar_tudo()
    self.after(1000, self._tique)


class EscolherPalavra(tb.Toplevel):
  """Mostra o titulo em palavras clicaveis: voce clica na que denuncia o erro.

  Deixar o programa adivinhar sozinho qual palavra excluir e tentador e
  perigoso - ele exclui demais e passa a esconder anuncio bom, sem avisar.
  Um clique a mais aqui vale a precisao.
  """

  def __init__(self, dono: Janela, titulo: str, produto_id: str):
    super().__init__(title="Qual palavra denuncia o erro?")
    self.dono, self.produto_id = dono, produto_id
    self.geometry("620x260")
    self.transient(dono)

    tb.Label(self, text="Clique na palavra que não deveria aparecer:",
             padding=(12, 12, 12, 4)).pack(anchor=tk.W)
    tb.Label(self, text=titulo, wraplength=580, bootstyle=INFO,
             padding=(12, 0, 12, 8)).pack(anchor=tk.W)

    caixa = tb.Frame(self, padding=12)
    caixa.pack(fill=tk.BOTH, expand=True)

    vistas = set()
    for palavra in alvos.palavras_uteis(titulo):
      if palavra in vistas or len(palavra) < 3:
        continue
      vistas.add(palavra)
      tb.Button(caixa, text=palavra, bootstyle=DANGER + "-outline",
                command=lambda p=palavra: self._escolher(p)).pack(
                    side=tk.LEFT, padx=3, pady=3)

    tb.Button(self, text="Cancelar", command=self.destroy,
              padding=(12, 4)).pack(pady=(0, 12))
    self.bind("<Escape>", lambda _: self.destroy())

  def _escolher(self, palavra: str) -> None:
    alvos.excluir_palavra(self.produto_id, palavra)
    self.dono.situacao.configure(
        text=f"'{palavra}' não vai mais aparecer nesse alvo.")
    self.destroy()
    self.dono._buscar([p for p in alvos.ativos()
                       if p["id"] == self.produto_id])


if __name__ == "__main__":
  Janela().mainloop()
