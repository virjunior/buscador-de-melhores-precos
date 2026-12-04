# -*- coding: utf-8 -*-
"""De que ramo e o produto que a pessoa digitou.

Serve para um alvo novo nascer perguntando as lojas certas: "racao" nao
precisa bater no Kabum e "placa de video" nao precisa bater na farmacia. As
categorias daqui sao as mesmas que cada loja declara nas tabelas do fontes.py
(LOJAS_VTEX, LOJAS_SHOPIFY, LOJAS_JSON).

Categoria sem loja nenhuma VALE A PENA estar aqui. Alvo que ninguem classifica
cai no CATEGORIAS_RESERVA, que e informatica+eletronico - e ai um vinho vira
pedido ao Kabum, garantidamente vazio, em toda rodada. Classificado como
"bebida", que ainda nao tem loja, ele bate so na loja "geral" e no SerpApi.
Errar para menos custa uma oferta; errar para a loja errada custa uma
requisicao por rodada, para sempre.

E uma tabela de palavras, de proposito. Um modelo de linguagem classificaria
melhor os casos raros e erraria os comuns sem avisar - aqui, quando a escolha
sai errada, da para abrir o arquivo e ver exatamente qual palavra mandou.

Nao importa nada do projeto: quem chama passa as palavras ja normalizadas
(alvos.palavras_uteis faz isso). Assim alvos.py pode importar este modulo sem
os dois ficarem se importando em circulo.
"""

from __future__ import annotations

from typing import Iterable

# Cada palavra aqui identifica o ramo sozinha. Palavra ambigua fica de fora:
# "placa" e de video e de gesso, "escova" e de dente e de cabelo, e chutar
# nesses casos manda a busca para a loja errada calado. Quando nenhuma casa,
# quem chama usa a reserva - e isso e o esperado para nome de modelo, que e o
# caso mais comum ("QCY T13", "Redmi Buds 6").
CATEGORIAS: dict[str, tuple[str, ...]] = {
    "informatica": (
        "notebook", "computador", "pc", "monitor", "teclado", "mouse",
        "mousepad", "webcam", "impressora", "roteador", "modem", "ssd", "hd",
        "pendrive", "memoria", "ram", "processador", "gabinete", "cooler",
        "fonte", "nobreak", "hub", "cabo hdmi", "gpu", "placa-mae",
    ),
    "eletronico": (
        "fone", "headset", "headphone", "earbud", "caixa", "soundbar",
        "smartwatch", "relogio", "celular", "smartphone", "tablet", "tv",
        "televisao", "camera", "gopro", "carregador", "powerbank", "microfone",
        "alexa", "echo", "chromecast", "projetor", "drone",
    ),
    "games": (
        "console", "playstation", "ps5", "xbox", "nintendo", "switch",
        "controle", "joystick", "jogo", "gamer",
    ),
    "casa": (
        "panela", "frigideira", "talher", "prato", "copo", "toalha",
        "lencol", "travesseiro", "edredom", "cortina", "tapete", "vassoura",
        "aspirador", "liquidificador", "batedeira", "airfryer", "cafeteira",
        "micro-ondas", "geladeira", "fogao", "ventilador", "climatizador",
    ),
    "construcao": (
        "cimento", "argamassa", "tijolo", "telha", "piso", "azulejo", "tinta",
        "verniz", "massa", "porcelanato", "rejunte", "cano", "torneira",
        "chuveiro", "registro", "disjuntor", "fio", "eletroduto",
    ),
    "ferramenta": (
        "furadeira", "parafusadeira", "serra", "esmerilhadeira", "lixadeira",
        "martelo", "chave", "alicate", "trena", "nivel", "broca", "parafuso",
        "bucha", "escada", "compressor", "soldador",
    ),
    "farmacia": (
        "dipirona", "paracetamol", "ibuprofeno", "omeprazol", "vitamina",
        "whey", "colageno", "creatina", "suplemento", "termometro",
        "curativo", "band-aid", "soro", "pomada", "xarope", "comprimido",
        "capsula", "mascara", "alcool", "seringa", "glicosimetro",
    ),
    "higiene": (
        "shampoo", "condicionador", "sabonete", "desodorante", "antitranspirante",
        "creme dental", "enxaguante", "fio dental", "absorvente", "fralda",
        "lenco", "papel higienico", "barbeador", "lamina", "cotonete",
    ),
    "beleza": (
        "batom", "rimel", "mascara de cilios", "base", "corretivo", "blush",
        "delineador", "esmalte", "acetona", "hidratante", "protetor solar",
        "serum", "tonico", "secador", "chapinha", "prancha", "maquiagem",
    ),
    "perfume": (
        "perfume", "colonia", "eau", "parfum", "toilette", "fragrancia",
        "desodorante colonia",
    ),
    "moda": (
        "camiseta", "camisa", "blusa", "calca", "jeans", "bermuda", "short",
        "vestido", "saia", "jaqueta", "casaco", "moletom", "cueca", "calcinha",
        "sutia", "meia", "pijama", "biquini", "sunga", "bone", "cinto",
    ),
    "calcado": (
        "tenis", "sapato", "sandalia", "chinelo", "bota", "sapatilha",
        "mocassim", "rasteirinha", "havaianas",
    ),
    "pet": (
        "racao", "petisco", "sache", "areia", "arranhador", "coleira",
        "guia", "peitoral", "aquario", "antipulgas", "vermifugo", "gato",
        "cachorro", "caes", "felino", "passaro", "hamster", "tapete higienico",
    ),

    # As prateleiras abertas pela sondagem de 03/12/2026. Antes disto, "arroz"
    # e "sofa" caiam na reserva de informatica e iam pedir preco ao Kabum.
    #
    # Fora de proposito, por ambiguidade que mandaria a busca para a loja
    # errada calada: "bateria" (de carro, de celular e de furadeira), "oleo"
    # (de cozinha e de motor), "agua" (mineral e sanitaria), "mochila" (de
    # escola e de trilha), "luva" (de boxe, de jardim e de cozinha).
    "mercado": (
        "arroz", "feijao", "macarrao", "acucar", "cafe", "farinha", "leite",
        "manteiga", "margarina", "queijo", "iogurte", "requeijao", "ovo",
        "biscoito", "bolacha", "cereal", "granola", "molho", "extrato",
        "atum", "sardinha", "azeite", "vinagre", "maionese", "ketchup",
        "tempero", "refrigerante", "suco", "achocolatado", "chocolate",
        "azeitona", "lentilha", "aveia", "fermento",
    ),
    "bebida": (
        "vinho", "cerveja", "whisky", "vodka", "gin", "cachaca", "espumante",
        "champagne", "licor", "tequila", "rum", "aperitivo",
    ),
    "esporte": (
        "bola", "chuteira", "raquete", "halter", "anilha", "esteira",
        "bicicleta", "skate", "patins", "caneleira", "joelheira", "corda",
        "colchonete", "kimono", "luva de boxe", "boia", "nadadeira",
    ),
    "suplemento": (
        "whey", "creatina", "bcaa", "glutamina", "albumina", "maltodextrina",
        "hipercalorico", "termogenico", "cafeina", "multivitaminico",
        "omega", "pretreino", "isotonico", "barrinha",
    ),
    "movel": (
        "sofa", "poltrona", "cadeira", "mesa", "estante", "armario",
        "guarda-roupa", "comoda", "criado-mudo", "rack", "buffet",
        "escrivaninha", "cabeceira", "colchao", "beliche", "banqueta",
        "puff", "aparador", "nicho", "sapateira", "penteadeira",
    ),
    "livro": (
        "livro", "romance", "biografia", "dicionario", "enciclopedia",
        "almanaque", "quadrinho", "manga", "ficcao", "colecao",
    ),
    "brinquedo": (
        "brinquedo", "lego", "boneca", "boneco", "pelucia", "quebra-cabeca",
        "massinha", "patinete", "triciclo", "playmobil", "nerf", "hotwheels",
        "pipa", "pista", "slime",
    ),
    "bebe": (
        "mamadeira", "chupeta", "berco", "papinha", "bebe", "banheira",
        "cadeirinha", "bebe conforto", "trocador", "esterilizador",
    ),
    "auto": (
        "pneu", "amortecedor", "retrovisor", "radiador", "embreagem",
        "escapamento", "parachoque", "calota", "limpador", "aditivo",
        "alternador", "velame", "coxim", "bieleta", "catalisador",
    ),
    "papelaria": (
        "caderno", "caneta", "lapis", "borracha", "apontador", "estojo",
        "cola", "tesoura", "agenda", "grampeador", "clipe", "sulfite",
        "marcador", "canetinha", "giz", "fichario", "pasta",
    ),
}

# Palavra -> categorias em que ela aparece. Uma palavra pode servir a mais de
# uma ("mascara" e farmacia e beleza), e nesse caso as duas valem: consultar
# uma loja a mais custa uma requisicao, e nao consultar custa a oferta.
_DE_PALAVRA: dict[str, set[str]] = {}
for _categoria, _palavras in CATEGORIAS.items():
  for _palavra in _palavras:
    _DE_PALAVRA.setdefault(_palavra, set()).add(_categoria)
    # Termo de duas palavras ("creme dental") nunca casaria, porque quem
    # chama manda palavra por palavra. Vale tambem pela ultima delas.
    if " " in _palavra:
      _DE_PALAVRA.setdefault(_palavra.split()[-1], set()).add(_categoria)


def classificar(palavras: Iterable[str]) -> set[str]:
  """As categorias das palavras digitadas - ja normalizadas, sem acento.

  Plural resolvido tirando o 's' do fim, e nao com biblioteca de flexao: o
  ganho real e "fones" achar "fone" e "racoes" nao achar nada mesmo assim.
  Errar para menos aqui e barato (cai na reserva); errar para mais mandaria
  a busca para uma loja que nunca teria o produto.
  """
  achadas: set[str] = set()
  for palavra in palavras:
    for tentativa in (palavra, palavra[:-1] if palavra.endswith("s") else ""):
      if tentativa in _DE_PALAVRA:
        achadas.update(_DE_PALAVRA[tentativa])
        break
  return achadas
