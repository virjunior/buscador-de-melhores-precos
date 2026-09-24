# -*- coding: utf-8 -*-
"""Avisos: Telegram e notificacao do Windows.

Reaproveita a ideia e o formato de config do bonus-hunter, nao o arquivo:
o notificar.py de la tem 385 linhas e mais da metade e especifica de bonus de
casa de aposta (rotulos, prioridades, montagem da mensagem de oferta). Aqui
sobra o que interessa - mandar texto.
"""

from __future__ import annotations

import html
import json
import logging
import subprocess
from pathlib import Path

import requests

log = logging.getLogger("buscador.avisar")

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config_local.json"
LIMITE_TELEGRAM = 3800  # o teto real e 4096; sobra folga para as tags

PADRAO = {
    "telegram": {"ativo": False, "token": "", "chat_id": ""},
    "notificacao_windows": True,
}


def carregar() -> dict:
  if not CONFIG.exists():
    CONFIG.write_text(json.dumps(PADRAO, indent=2, ensure_ascii=False),
                      encoding="utf-8")
    return dict(PADRAO)
  try:
    return {**PADRAO, **json.loads(CONFIG.read_text(encoding="utf-8"))}
  except json.JSONDecodeError:
    log.warning("config_local.json ilegivel; usando padrao")
    return dict(PADRAO)


def enviar_telegram(texto: str, cfg: dict | None = None) -> bool:
  cfg = cfg or carregar()
  tg = cfg.get("telegram", {})
  if not tg.get("ativo") or not tg.get("token") or not tg.get("chat_id"):
    return False

  url = f"https://api.telegram.org/bot{tg['token']}/sendMessage"
  try:
    resposta = requests.post(
        url,
        data={"chat_id": tg["chat_id"], "text": texto[:LIMITE_TELEGRAM],
              "parse_mode": "HTML", "disable_web_page_preview": "true"},
        timeout=20)
    if resposta.status_code != 200:
      log.warning("Telegram recusou: HTTP %s - %s",
                  resposta.status_code, resposta.text[:200])
      return False
    return True
  except requests.RequestException as erro:
    log.warning("Telegram falhou: %s", type(erro).__name__)
    return False


def notificar_windows(titulo: str, texto: str) -> bool:
  """Balao do Windows. Falha em silencio se o sistema nao cooperar."""
  script = f"""
  [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime] > $null
  $xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
      [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
  $textos = $xml.GetElementsByTagName("text")
  $textos.Item(0).AppendChild($xml.CreateTextNode("{_seguro(titulo)}")) > $null
  $textos.Item(1).AppendChild($xml.CreateTextNode("{_seguro(texto)}")) > $null
  $aviso = [Windows.UI.Notifications.ToastNotification]::new($xml)
  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier(
      "Buscador de Precos").Show($aviso)
  """
  try:
    subprocess.run(["powershell", "-NoProfile", "-Command", script],
                   capture_output=True, timeout=25, check=False)
    return True
  except (OSError, subprocess.SubprocessError):
    return False


def _seguro(texto: str) -> str:
  """Tira o que quebraria o XML ou o comando do PowerShell."""
  return (texto.replace('"', "'").replace("`", "'")
          .replace("$", "").replace("\n", " ")[:180])


def montar_mensagem(achados: list[dict]) -> str:
  """achados: [{nome, preco, alvo, minima, loja, url, titulo}]"""
  linhas = ["<b>Queda de preco</b>", ""]
  for a in achados:
    linhas.append(f"<b>{html.escape(a['nome'])}</b>")
    linhas.append(f"R$ {a['preco']:.2f} no {html.escape(a['loja'])}")
    if a.get("normal"):
      linhas.append(f"normal R$ {a['normal']:.2f} "
                    f"({a.get('desconto', 0) * 100:.0f}% abaixo, "
                    f"pela {html.escape(a.get('origem', ''))})")
    linhas.append(f"seu orcamento: R$ {a['alvo']:.2f}")
    if a.get("minima") is not None:
      linhas.append(f"menor ja vista em 90 dias: R$ {a['minima']:.2f}")
    linhas.append(f"<a href=\"{html.escape(a['url'])}\">"
                  f"{html.escape(a['titulo'][:70])}</a>")
    linhas.append("")
  return "\n".join(linhas)


def avisar(achados: list[dict]) -> None:
  if not achados:
    return
  cfg = carregar()

  if enviar_telegram(montar_mensagem(achados), cfg):
    log.info("aviso enviado ao Telegram")
  elif cfg.get("telegram", {}).get("ativo"):
    log.warning("Telegram ativo mas o envio falhou")

  if cfg.get("notificacao_windows"):
    primeiro = achados[0]
    resto = f" (e mais {len(achados) - 1})" if len(achados) > 1 else ""
    notificar_windows(
        "Queda de preco",
        f"{primeiro['nome']}: R$ {primeiro['preco']:.2f}{resto}")
