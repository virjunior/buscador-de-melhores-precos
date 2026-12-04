# Contexto do projeto — Buscador de melhores preços

Isto é para quem chega no meio. O detalhe técnico está no `LEIA-ME.md`, que é
escrito para o usuário — aqui fica só o que não se descobre lendo o código.

## O que é, em uma frase

Vigia o preço de produtos específicos em lojas brasileiras e avisa quando
cai — mas só quando está **genuinamente** barato, não quando a loja diz que
está.

**Nasceu para fones, mas é de propósito geral.** Decidido pelo usuário em
24/09/2026: "o programa vai servir para procurar praticamente qualquer coisa".
Os alvos de hoje são fones porque foi por aí que começou, e o teto de R$ 300
é daqueles alvos, não uma regra do programa.

Disso decorre uma coisa contraintuitiva, e vale ler antes de "otimizar":
**loja que não entrega nada em fone não deve ser cortada.** A Americanas não
achou nada para 6 dos 8 alvos em 24/09/2026 — e continua, porque ela é a loja
`geral`, a que pode ter qualquer coisa. As seis lojas VTEX que parecem
dormindo (Cobasi, Telhanorte, Drogaria SP, Pague Menos, C&A, Época) estão
registradas exatamente para o dia em que o alvo for ração ou furadeira. O
roteamento por categoria é o que liga cada uma na hora certa.

## A decisão que manda em todas as outras

**"Barato" é aprendido dos dados, nunca cadastrado à mão.** O aviso exige duas
condições ao mesmo tempo: cabe no `preco_alvo` E está pelo menos 8% abaixo de
uma referência. A referência tem duas origens (mediana dos vendedores de hoje,
ou mediana das mínimas diárias a partir de 5 dias distintos) e a tela sempre
diz qual está em uso. Só a primeira condição avisaria todo dia pelo preço de
sempre; só a segunda avisaria de pechincha que o usuário não pode pagar.

## Estado em 03/12/2026

**21 lojas diretas** (eram 8) e o SerpApi. A sondagem de 03/12 mediu 52
candidatas pelo `sonda.py` e aprovou 15 — dez delas VTEX, que entraram sem
código novo, mais duas famílias de plataforma novas: **Shopify** (Oppa, Meu
Móvel de Madeira) e **JSON embutido na página** (Chipart). Ramos abertos:
mercado, suplemento, esporte, móvel, brinquedo, bebê, livro. Ainda sem loja:
auto, bebida, papelaria.

**O `sonda.py` é a entrega que mais vale aqui**, mais que as lojas. As
sondagens de 11/09 e 24/09 foram à mão e não deixaram ferramenta: o que
sobrou foi texto no README, que envelhece calado. Agora sondar é um comando, e
a lista de candidatas é um JSON. Tem **lojas de controle** (Americanas e
Kabum, que já leem preço em produção) exatamente para desconfiar do
instrumento a cada rodada.

**Foi o controle que achou o Kabum quebrado** — a loja principal de
informática do projeto estava devolvendo zero oferta, calada, porque o site
passou a embutir o catálogo como string de JSON dentro do JSON. Ver as
armadilhas abaixo. Não era o que se procurava, e era o defeito mais grave
aberto.

**`--rerotear`** liga nos alvos que já existem as lojas que entraram depois. O
roteamento por categoria só roda no cadastro, e sem esse comando loja nova
fica dormindo — foi o que aconteceu com seis VTEX entre 11/09 e 03/12.

## Estado em 11/09/2026 (histórico)

**Fontes ligadas:** Kabum (informática, sem cota), sete lojas VTEX (Americanas,
Telhanorte, Drogaria SP, Pague Menos, C&A, Cobasi, Época Cosméticos — sem
cota), SerpApi (Google Shopping, vê ML/Magalu/Amazon, **250 buscas/mês**).

Seis das VTEX não servem para fone: estão registradas e dormindo, à espera da
tela de busca livre. Estar em `FONTES` não faz loja ser consultada — só entra
na varredura a que o alvo pedir no `buscas` do `alvos.json`.

**Mercado Livre por API está descartado e não vale retentar**: autentica
(`/users/me` responde 200) e nenhum endereço de preço responde — 403 na busca
até com o próprio `seller_id`, 500 no `/prices`, 404 no `/items`. A tabela
completa está no `LEIA-ME.md`. O bloco `mercadolivre` do `config_local.json`
está com `"ativo": false`, guardado só por causa de um eventual programa de
afiliados. Preço do ML vem do SerpApi.

**É um repositório git desde 19/09/2026**, criado sem querer: o aider foi
aberto nesta pasta, perguntou se podia criar o repo e criou (depois morreu na
autenticação do OpenRouter sem editar arquivo nenhum — o registro está no
`.aider.chat.history.md`). Branch `master`, sem remoto. O `.gitignore` cobre
`config_local.json*`, `dados/`, `__pycache__` e `.aider*`, e foi conferido com
`git check-ignore` que os três primeiros ficam mesmo de fora.

**Roteamento por categoria, feito em 24/09/2026.** Um alvo novo nasce
consultando só as lojas do ramo do que foi digitado: `categorias.py` é a
tabela palavra → ramo, `fontes.lojas_para` cruza com o que cada loja declara,
e `alvos.buscas_para` monta o `buscas`. Loja que se declara `geral`
(Americanas) entra sempre. Quando nenhuma palavra é reconhecida — o caso mais
comum, porque nome de modelo não é nome de ramo — vale `CATEGORIAS_RESERVA`,
informática + eletrônico, o ramo para o qual este buscador nasceu. Medido:
fone continua em Kabum + Americanas + SerpApi, exatamente como antes; ração
passou a bater na Cobasi em vez do Kabum. Os alvos que já existiam não foram
tocados — a regra vale para o que for cadastrado daqui em diante.

**As oito lojas do 404, sondadas em 24/09/2026.** Plataforma de cada uma,
medida com a nossa identidade e o `robots.txt` lido antes de tudo:

| Loja | Plataforma | Dá para ler preço? |
|---|---|---|
| Chipart | Next.js | **sim** — `/pesquisa?q=` traz JSON com `nomeProduto`, `precoVenda`, `comEstoque`, `linkProduto` |
| Kalunga | Wake/Fbits | talvez — `/busca/1?q=` responde 200, mas é HTML puro |
| Renner | Next.js sobre Oracle Endeca | talvez — JSON em estrutura de *records*; e é moda |
| Decathlon | **VTEX IO** | não — catálogo e Intelligent Search dão 404 |
| Mobly | Next.js | rota de busca não localizada |
| Madeira Madeira | Next.js | **não** — `/busca` e `/search` proibidos no `robots.txt` |
| Pão de Açúcar | Next.js | **não** — `/busca` proibido no `robots.txt` |
| Panvel | — | **não** — 403 no `robots.txt` |

A Decathlon **é** VTEX: o "não são VTEX" de 11/09 errou a plataforma e acertou
o resultado. O endereço público de catálogo dela está fechado, e ponto.

**Os três fones sem fonte, resolvidos em 24/09/2026.** Medido em Kabum,
Americanas e Chipart: o **JBL Tune Beam** não é vendido no Brasil — o que
existe é JBL Beam 2 (Kabum, R$ 247,90), Wave Beam 2 (Chipart, R$ 229,90) e
Tune Buds (R$ 344,90, acima do teto). O **Anker P20i** não está em nenhuma
loja direta: o Kabum vende o P30i (R$ 231,00), não o P20i. O **Edifier TWS1
Pro 2** também não: o Kabum tem X3 Pro (R$ 179,55), X5 Pro (R$ 284,05) e X2
Plus (R$ 170,05). Para esses dois, **a única fonte possível é o SerpApi**.

**Licença do SerpApi, conferida em 24/09/2026 — a pendência mais antiga.** Os
Termos de Serviço atuais **não proíbem uso comercial em plano nenhum**: a
palavra "commercial" não aparece uma vez sequer nas 22 seções mais a Política
de Privacidade, e a Seção 12 (usos proibidos) só trata de ilegalidade,
assédio, propriedade intelectual e burlar segurança. A única menção ao plano
Free em todo o documento está na Seção 13: o *U.S. Legal Shield*, que assume
até US$ 2 milhões de responsabilidade por scraping, vale "for all recurring
plans **except the Free, Starter, and Developer plans**". Ou seja, o que falta
no gratuito é proteção, não permissão.

Dois cuidados que o texto impõe: a Seção 2 proíbe "sell, resell or exploit any
portion of the Service" sem permissão por escrito — usar os dados num programa
seu não é isso, mas revender o acesso ou vender um produto que embuta a API é,
e aí se escreve ao suporte antes. E existe um post de 2021 no fórum em que um
funcionário anuncia "a Free Plan for non-commercial use": é de quando o plano
dava 100 buscas, não 250, e **essa restrição não existe nos termos de hoje**.
Esse post quase virou a conclusão errada, porque o resumo do buscador tratou
um pedido de funcionalidade como se fosse a regra vigente. Fonte primária,
sempre.

**Busca em paralelo, feita em 24/09/2026.** As fontes de um alvo são
consultadas ao mesmo tempo (`buscador.consultar`), e a gentileza mudou de
lugar: saiu do `time.sleep(2)` entre fontes e virou uma **fila por loja**
dentro do `fontes.py` (`_com_gentileza`, `INTERVALO_POR_FONTE`). Lojas
diferentes correm juntas; a mesma loja atende uma de cada vez, com 2s entre o
fim de uma resposta e o pedido seguinte. Medido com fontes falsas: 4 lojas de
1s levaram 1,00s em vez de 4,00s, e 3 consultas à mesma loja levaram 4,30s,
exatamente a fila esperada. Medido em loja real no mesmo dia, um alvo em
Kabum + Americanas: **1,68s contra 5,25s** do jeito antigo (1,57s + 1,68s mais
o sleep de 2s). O ganho cresce com o número de lojas, porque o total vira o
tempo da loja mais lenta em vez da soma.

Essa fila também é o que impede o SerpApi de se enganar sozinho: ele lê a
contagem de cota do arquivo, soma 1 e grava, e duas chamadas ao mesmo tempo
gravariam o mesmo número — o teto de 250 viraria ficção sem ninguém ver.

Junto veio a correção de um pressuposto errado que estava aqui: **a "tela de
busca livre" nunca existiu, e nunca foram 8 requisições por busca.** O
`alvos.adicionar` fixava três fontes em todo alvo, e as seis lojas dormindo
nunca eram consultadas — nem quando o produto era exatamente o ramo delas.

## Armadilhas já pagas — não repetir

- **Loja pode parar de ler sem ninguém notar, e o projeto é desenhado para
  isso acontecer.** O `consultar()` engole exceção de fonte de propósito ("uma
  loja não derruba as outras") — então loja quebrada vira zero oferta, não
  erro. Em 03/12/2026 o Kabum passou a embutir o catálogo como **string de
  JSON dentro do JSON** (`props.pageProps.data`, 757 KB de texto, era objeto),
  o `.get()` seguinte estourou `AttributeError` e a fonte principal ficou muda.
  O `_talvez_json` aceita as duas formas e o `buscar_kabum` avisa no log se o
  caminho sumir. **Rodar o `sonda.py --so` nas lojas de controle é o que pega
  isso** — e é por isso que elas existem.
- **`robots.txt` tem que ser lido com o nosso próprio cabeçalho.** O
  `urllib.robotparser` usa o UA padrão do Python, que várias lojas recusam com
  403, e a regra interna dele trata 403 como *tudo proibido*. Isso já fez
  concluir, errado, que o Mercado Livre proibia o que libera.
- **No VTEX, 206 é a resposta certa**, não erro. E preço `0` é vendedor sem
  estoque, não preço faltando.
- **O campo `link` do VTEX às vezes aponta para o host de bastidor**
  (`*.vtexcommercestable.com.br`). Usar `_link_do_produto`.
- **Comparação de título é por palavra inteira.** Por pedaço, `anc` casa dentro
  de "cancelamento" e "branco", e `pro` dentro de "produto".
- **Termo de busca só com o nome do modelo.** "Anker Soundcore P20i" devolveu
  40 ofertas; com "fone bluetooth" no fim, devolveu zero.
- **O `llms.txt` do Terabyte anuncia feeds que não existem**, e qualquer
  endereço inventado lá devolve 200 com a página de periféricos. Não dá para
  detectar erro pelo código HTTP naquele site.
- **Exclusão padrão não se grava no alvo na hora de criar.** O `adicionar()`
  gravava `EXCLUSOES_PADRAO` inteira no `alvos.json`, e o `com_padrao` só
  **acrescenta** o que falta na leitura — nunca tira o que já está gravado.
  Resultado: "Capa Anker P20i" nascia exigindo "capa" no título e proibindo
  "capa" ao mesmo tempo, e rejeitava tudo para sempre, em silêncio. Pelo mesmo
  motivo, `"usar_exclusoes_padrao": false` não surtia efeito nenhum em alvo
  criado pela janela. Corrigido em 24/09/2026: nasce com a lista vazia e quem
  aplica é o `com_padrao`, que sabe respeitar o nome do alvo. **Quem achou foi
  a revisão pelo modelo local** — o único achado real em 63 apontamentos.
- **A busca da Chipart é um OU, não um E — e ela nunca diz "não achei".**
  Medido em 24/09/2026: "Anker Soundcore P20i" devolveu `total_encontrado=511`
  e 24 cabos, filtros de linha e gabinetes; "Edifier TWS1 Pro 2" devolveu
  1.295; e `xyzabc123`, que não é nada, devolveu 2. Quem confiar em HTTP 200
  ou em `total_encontrado` conclui que achou. Só o filtro por palavra inteira
  do `serve()` segura isso — e mesmo ele não resolve o produto certo estar
  fora dos 24 primeiros de 1.295.

## Regras de trabalho deste projeto

1. **Nada de driblar bot.** Nada de rodar User-Agent, proxy ou CAPTCHA. A
   identidade é `BuscadorPrecos/1.0` com e-mail de contato, e foi medido que o
   Kabum responde a ela exatamente como responde ao Chrome. Loja que devolve
   403 no `robots.txt` está dizendo não — e não se pergunta duas vezes (foi
   por isso que a Obramax ficou de fora, mesmo respondendo com dados).
2. **Segredo nunca passa pelo terminal nem pela conversa.** Chave de SerpApi,
   token de Telegram e credenciais do ML vivem no `config_local.json`, e
   qualquer script que mexa nele faz round-trip do JSON e confere depois que o
   resto ficou intacto.
3. **Redirect de OAuth nunca por domínio de terceiro.** Nem `lvh.me`, nem
   encurtador: o código de autorização cairia no log de outra pessoa.
4. **Número medido, não estimado** — e perguntar "testo ou estimo?" antes de
   gastar API ou tempo do usuário.
5. O usuário não deve precisar editar JSON à mão: o que dá para fazer pela
   janela, faz-se pela janela.

## Em aberto

- **Tabela de categorias é chute honesto, não medida.** As 387 palavras de
  `categorias.py` foram escolhidas a dedo. Em 03/12/2026 foram conferidas
  contra busca real só "arroz", "whey", "sofá", "lego", "dicionário", "tênis",
  "mouse" e "fone bluetooth" — todas acertaram a loja. O resto continua chute.
- **Loja de ramo sem loja ainda vale no `categorias.py`.** Auto, bebida e
  papelaria não têm loja nenhuma e as palavras estão lá de propósito: alvo
  classificado num ramo vazio bate só na loja geral, enquanto alvo *não*
  classificado cai no `CATEGORIAS_RESERVA` (informática+eletrônico) e vai
  pedir pneu ao Kabum em toda rodada, para sempre.
- **Shopify pode devolver preço em centavos.** Nas duas lojas sondadas o
  `price` do `suggest.json` veio como texto decimal ("1763.37"), mas existe
  tema que devolve inteiro em centavos — e aí o preço sairia cem vezes maior.
  Conferir um preço à mão ao ligar a terceira loja dessa família.
- **Os produtos ainda são varridos um a um.** As fontes de um alvo correm
  juntas, mas o alvo seguinte só começa quando o anterior termina. Paralelizar
  também os produtos exige conexão de SQLite por thread — a de hoje é uma só,
  criada na thread da tela — e o ganho é menor do que parece, porque alvos
  diferentes disputam as mesmas lojas e vão parar na mesma fila.
- **Telegram saiu do projeto** por decisão do usuário em 24/09/2026. Não é
  mais "por último": é fora. O `avisar.py` continua no repositório e o bloco
  `telegram` continua no `config_local.json` — ninguém mandou apagar, só parar
  de tratar como pendência. Não propor de novo.
- ~~Somar a Chipart como fonte~~ — **feito em 03/12/2026**, via `LOJAS_JSON`,
  com a ressalva do OU gravada na própria tabela.
- **Os três sem `robots.txt`** (Angeloni, Etna, Oba Hortifruti): HTTP 404
  libera tudo pela convenção, e o `fontes.permitido` trata como proibido.
  Mudar são duas linhas e ligaria três lojas, duas delas de mercado — mas é
  escolha de postura do dono do projeto, não de código. **Não mudar sem
  perguntar.**
- **Marketplaces continuam só no SerpApi** (ML, Magalu, Amazon, Shopee), com
  a cota de 250/mês. A rota grátis é cadastro de afiliado, nesta ordem: feed
  da Awin/Lomadee (catálogo inteiro em XML, busca local, zero custo por
  consulta), Shopee Open Platform, afiliados do ML. Cada um só entra depois de
  ler os termos na **fonte primária** — a lição do post de fórum de 2021 do
  SerpApi.
- **Segunda lista de candidatas** para auto, bebida e papelaria, que não
  ganharam loja nenhuma. É acrescentar linhas no `candidatas.json` e rodar.
- **O JBL Vibe Beam não é vendido nas lojas diretas.** Em 24/09/2026 foram 71
  ofertas cruas e nenhuma com "vibe beam" no título: o Kabum vende Beam 2,
  Wave Beam 2, Live Beam 3 e até um projetor de luzes PartyLight Beam. O alvo
  continua ativo por escolha do usuário, e vive do SerpApi. Foi o
  `--diagnostico` que revelou isso, depois de o alvo passar sabe-se lá quanto
  tempo rejeitando tudo em silêncio.
