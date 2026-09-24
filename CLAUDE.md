# Contexto do projeto — Buscador de melhores preços

Isto é para quem chega no meio. O detalhe técnico está no `LEIA-ME.md`, que é
escrito para o usuário — aqui fica só o que não se descobre lendo o código.

## O que é, em uma frase

Vigia o preço de fones de ouvido específicos em lojas brasileiras e avisa
quando cai — mas só quando está **genuinamente** barato, não quando a loja diz
que está. Teto de R$ 300 para tudo.

## A decisão que manda em todas as outras

**"Barato" é aprendido dos dados, nunca cadastrado à mão.** O aviso exige duas
condições ao mesmo tempo: cabe no `preco_alvo` E está pelo menos 8% abaixo de
uma referência. A referência tem duas origens (mediana dos vendedores de hoje,
ou mediana das mínimas diárias a partir de 5 dias distintos) e a tela sempre
diz qual está em uso. Só a primeira condição avisaria todo dia pelo preço de
sempre; só a segunda avisaria de pechincha que o usuário não pode pagar.

## Estado em 11/09/2026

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

- **Tabela de categorias é chute honesto, não medida.** As palavras de
  `categorias.py` foram escolhidas a dedo e nunca conferidas contra busca
  real: ninguém testou se a Cobasi responde bem a "ração" ou se a Telhanorte
  tem airfryer. Quando alguém cadastrar alvo fora de fone, olhar o resultado.
- **Os produtos ainda são varridos um a um.** As fontes de um alvo correm
  juntas, mas o alvo seguinte só começa quando o anterior termina. Paralelizar
  também os produtos exige conexão de SQLite por thread — a de hoje é uma só,
  criada na thread da tela — e o ganho é menor do que parece, porque alvos
  diferentes disputam as mesmas lojas e vão parar na mesma fila.
- **Telegram é a última coisa**, por pedido do usuário: "deixa o telegram por
  último para quando tiver tudo pronto".
- Sondar as lojas que deram 404 (não são VTEX): Decathlon, Panvel, Renner,
  Madeira Madeira, Mobly, Kalunga, Pão de Açúcar, Chipart. Categorias ainda
  descobertas: mercado/alimentos, esporte, móveis, papelaria.
- **Não confirmado**: se o plano gratuito do SerpApi permite uso comercial.
  Prometido verificar, ainda não verificado — não afirmar que permite.
- Decidir o **JBL Tune Beam** (não existe à venda aqui) e achar fonte para
  **Anker P20i** e **Edifier TWS1 Pro 2**.

## Fora deste projeto, mas anotado

`C:\PROJETOS\bonus-hunter\config_local.json` tem um token de Telegram real em
texto puro e aquela pasta **não tem `.gitignore`**. Foi avisado ao usuário em
10/09/2026 e continua assim.
