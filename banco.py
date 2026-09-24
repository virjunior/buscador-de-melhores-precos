# -*- coding: utf-8 -*-
"""Historico de precos em SQLite.

Guarda UMA LINHA POR LEITURA, nao so o estado atual. E o que permite responder
"qual foi a menor dos ultimos 90 dias" - e e isso que desmascara o desconto
falso de Black Friday, que e o motivo de existir um rastreador.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

BASE = Path(__file__).resolve().parent
PASTA_DADOS = BASE / "dados"
CAMINHO = PASTA_DADOS / "precos.db"

ESQUEMA = """
CREATE TABLE IF NOT EXISTS leituras (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  produto_id TEXT    NOT NULL,
  loja       TEXT    NOT NULL,
  titulo     TEXT    NOT NULL,
  url        TEXT    NOT NULL,
  preco      REAL    NOT NULL,
  visto_em   TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_produto_data ON leituras (produto_id, visto_em);

CREATE TABLE IF NOT EXISTS avisos (
  produto_id TEXT PRIMARY KEY,
  preco      REAL NOT NULL,
  avisado_em TEXT NOT NULL
);
"""


def agora() -> str:
  return datetime.now(timezone.utc).isoformat(timespec="seconds")


def abrir() -> sqlite3.Connection:
  PASTA_DADOS.mkdir(exist_ok=True)
  con = sqlite3.connect(CAMINHO)
  con.row_factory = sqlite3.Row
  con.executescript(ESQUEMA)
  return con


def gravar(con: sqlite3.Connection, produto_id: str,
           ofertas: list[dict]) -> None:
  """Registra a leitura de agora. Repeticao e esperada: e o historico."""
  instante = agora()
  con.executemany(
      "INSERT INTO leituras (produto_id, loja, titulo, url, preco, visto_em)"
      " VALUES (?, ?, ?, ?, ?, ?)",
      [(produto_id, o["loja"], o["titulo"], o["url"], o["preco"], instante)
       for o in ofertas])
  con.commit()


def minima(con: sqlite3.Connection, produto_id: str,
           dias: int = 90) -> float | None:
  """Menor preco ja visto do produto na janela, ignorando a leitura de agora."""
  corte = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat()
  linha = con.execute(
      "SELECT MIN(preco) AS m FROM leituras"
      " WHERE produto_id = ? AND visto_em >= ?",
      (produto_id, corte)).fetchone()
  return linha["m"] if linha and linha["m"] is not None else None


def serie(con: sqlite3.Connection, produto_id: str,
          dias: int = 90) -> list[tuple[str, float]]:
  """Menor preco de cada dia - a materia-prima do grafico do relatorio."""
  corte = (datetime.now(timezone.utc) - timedelta(days=dias)).isoformat()
  return [(linha["dia"], linha["m"]) for linha in con.execute(
      "SELECT substr(visto_em, 1, 10) AS dia, MIN(preco) AS m FROM leituras"
      " WHERE produto_id = ? AND visto_em >= ?"
      " GROUP BY dia ORDER BY dia", (produto_id, corte))]


def leituras_do_produto(con: sqlite3.Connection, produto_id: str,
                        limite: int = 30) -> list[sqlite3.Row]:
  return con.execute(
      "SELECT preco, titulo, url, loja, visto_em FROM leituras"
      " WHERE produto_id = ? ORDER BY visto_em DESC, preco ASC LIMIT ?",
      (produto_id, limite)).fetchall()


def ja_avisou(con: sqlite3.Connection, produto_id: str, preco: float) -> bool:
  """Evita repetir o mesmo aviso.

  So avisa de novo se o preco caiu mais um pouco (1 centavo ja conta). Sem
  isto, um produto em promocao longa dispara mensagem a cada varredura e voce
  para de ler os avisos - que e o pior defeito possivel num alertador.
  """
  linha = con.execute("SELECT preco FROM avisos WHERE produto_id = ?",
                      (produto_id,)).fetchone()
  return bool(linha) and preco >= linha["preco"]


def registrar_aviso(con: sqlite3.Connection, produto_id: str,
                    preco: float) -> None:
  con.execute(
      "INSERT INTO avisos (produto_id, preco, avisado_em) VALUES (?, ?, ?)"
      " ON CONFLICT(produto_id) DO UPDATE SET preco = ?, avisado_em = ?",
      (produto_id, preco, agora(), preco, agora()))
  con.commit()
