# Buscador de melhores preços

Rastreia o preço de fones de ouvido específicos e avisa quando cai abaixo do
seu alvo. Guarda histórico, então sabe dizer se o "desconto" de hoje é menor
que o preço normal de dois meses atrás.

## Como usar

**Pela janela** — clique em `BUSCADOR.bat`, ou:

```bash
python janela.py
```

Digite o que quer buscar, o preço máximo, e clique em adicionar. Ele busca na
hora e continua buscando no intervalo que você escolher no rodapé, enquanto a
janela estiver aberta.

**Pelo terminal**, se preferir:

```bash
python buscador.py              # uma varredura
python buscador.py --loop 6h    # roda sozinho a cada 6 horas
python buscador.py --relatorio  # abre o último relatório no navegador
python buscador.py --sem-aviso  # varre e mostra, sem mandar Telegram
python buscador.py --verboso    # mostra o que está acontecendo
```

Os dois escrevem no mesmo `alvos.json` — o que você cadastra clicando vale
também na linha de comando.

Precisa de `requests` e `ttkbootstrap`:

```bash
pip install requests ttkbootstrap
```

## Os arquivos

| Arquivo | O que faz |
|---|---|
| `janela.py` | a interface |
| `alvos.json` | os produtos e os preços-alvo (a janela escreve aqui) |
| `alvos.py` | lê e grava o `alvos.json` |
| `buscador.py` | varre, filtra, compara e avisa |
| `fontes.py` | de onde vem o preço (Kabum, Americanas e SerpApi) |
| `banco.py` | histórico em SQLite |
| `avisar.py` | Telegram e balão do Windows |
| `config_local.json` | token do Telegram, chave do SerpApi, credenciais do ML — **nunca versionar** |
| `dados/` | `precos.db` e `relatorio.html` |

## O botão "não é isso"

É o jeito de ensinar o filtro sem editar arquivo. Selecione o alvo, selecione
o anúncio errado na lista de baixo, clique em **não é isso** — abre o título
quebrado em palavras e você clica na que denuncia o erro. Ela entra no
`nao_pode_ter` daquele alvo e aquele tipo de anúncio não volta.

Ele **não** adivinha sozinho qual palavra excluir de propósito: adivinhando,
excluiria demais e passaria a esconder anúncio bom sem avisar. Um clique a
mais vale a precisão.

## O intervalo e o contador

No rodapé você escolhe de quanto em quanto tempo ele busca, e ao lado aparece
quantas consultas por dia aquilo gera. Cinco alvos de hora em hora são 120
consultas diárias; vinte alvos a cada 15 minutos são 1.920. O número aparece
antes de você confirmar, e não depois de ser bloqueado.

Uma hora é o bastante. Preço de loja não muda de 15 em 15 minutos, e varrer
mais rápido só aumenta a chance de perder o acesso.

**Com a janela fechada, nada roda.** Para vigiar de madrugada, use
`python buscador.py --loop 6h` ou o Agendador de Tarefas do Windows.

## Ligando o Telegram

1. Fale com o `@BotFather` no Telegram e crie um bot. Ele devolve um token.
2. Mande qualquer mensagem para o seu bot.
3. Abra `https://api.telegram.org/bot<SEU_TOKEN>/getUpdates` e pegue o
   `chat.id`.
4. Preencha no `config_local.json`:

```json
{
  "telegram": {"ativo": true, "token": "...", "chat_id": "..."},
  "notificacao_windows": true
}
```

Sem isso, ele ainda funciona — mostra no terminal e gera o relatório.

## Como ajustar um alvo

Cada produto no `alvos.json` tem:

- **`precisa_ter`** — palavras que o título *tem* que ter.
- **`nao_pode_ter`** — palavras que eliminam o anúncio.
- **`preco_piso`** — abaixo disso é acessório ou golpe, não o fone.
- **`preco_teto`** — acima disso é kit ou combo.
- **`preco_alvo`** — o que dispara o aviso.

A comparação é por **palavra inteira**, não por pedaço. Isso importa: com
comparação por pedaço, `anc` casa dentro de "c**anc**elamento" e de
"br**anc**o", e `pro` casa dentro de "**pro**duto". Na primeira rodada isso
deixou passar um QCY T13 comum como se fosse T13 ANC.

Para reativar um produto desligado, mude `"ativo": false` para `true` e
preencha `buscas`.

### Quando "barato" dispara o aviso

Duas condições, e as duas precisam bater:

1. **Cabe no orçamento** — está abaixo do `preco_alvo`.
2. **Está abaixo do normal** — pelo menos 8% abaixo do preço de referência.

Só a primeira te chamaria todo dia por um preço que é o de sempre; só a
segunda te chamaria por uma pechincha que você ainda não pode pagar.

O "normal" tem duas origens, e a tela diz qual está em uso:

- **Vendedores de hoje** — a mediana dos anúncios da própria busca. Funciona
  já na primeira varredura, porque uma busca traz dezenas de anúncios.
- **Histórico** — a mediana das mínimas de cada dia, a partir de 5 dias
  distintos. É a que desmascara desconto falso.

Varrer de meia em meia hora **não** acelera a segunda: cinco leituras do
mesmo dia contam como um dia. Quem enche essa conta é o calendário.

Um produto com **um anúncio só** marca sempre 0% abaixo — com um vendedor
não há comparação possível. Ele só passa a dizer algo quando houver
histórico.

### Se você quiser comprar justamente um acessório

As exclusões genéricas (capa, case, suporte, cabo…) entram sozinhas em todo
alvo. Mas **palavra que está no nome do alvo nunca entra na exclusão dele**:
cadastrando "Capa Anker P20i", a palavra `capa` deixa de ser proibida ali —
e continua proibida no alvo do fone.

Para desligar a lista inteira num alvo, acrescente:

```json
"usar_exclusoes_padrao": false
```

## Quais lojas respondem, e quais não

Medição de 10/09/2026, do seu PC:

| Loja | Resultado |
|---|---|
| **Kabum** | aberto, dados completos em JSON, `robots.txt` libera |
| **Americanas** | aberto pelo catálogo VTEX — ver abaixo |
| Mercado Livre | `robots.txt` libera a página de catálogo, mas a requisição cai num muro de verificação de conta — e a API oficial não entrega preço (abaixo) |
| Magalu | HTTP 403 |
| Amazon BR | HTTP 503 (anti-bot) |

O resto vem pelo **SerpApi**, que lê o Google Shopping e enxerga ML, Magalu e
Amazon de uma vez. A chave fica no `config_local.json`.

### O catálogo VTEX — a segunda loja direta

Sondagem de 11/09/2026, nove lojas, sempre com a nossa identidade:

| Loja | `robots.txt` | Resposta | |
|---|---|---|---|
| **Americanas** | libera | **206 com preço** | ✅ em uso |
| Carrefour | libera | 403 no `www`, 503 no `mercado` | ✗ |
| Fast Shop | libera | 503 "DNS failure" | ✗ |
| Casas Bahia | **403 no próprio robots.txt** | 403 | ✗ |
| Ponto | **403 no próprio robots.txt** | 403 | ✗ |
| Magalu | **403 no próprio robots.txt** | 403 | ✗ |
| Terabyte | **proíbe `/busca`** | 200 | ✗ (abaixo) |
| Pichau | proíbe | 403 Cloudflare | ✗ |
| Shopee | libera | 403 na API interna | ✗ |

Toda loja VTEX expõe o mesmo endereço público de catálogo, sem chave e sem
cota: `/api/catalog_system/pub/products/search?ft=termo`. O
`_buscar_vtex` do `fontes.py` é escrito em cima disso, e as lojas ficam num
dicionário (`LOJAS_VTEX`). **Loja nova é uma linha ali, não código novo.**

#### As sete lojas ligadas

Segunda sondagem em 11/09/2026, 28 lojas de 9 categorias. Entraram as que
liberam no `robots.txt` **e** entregam preço de verdade — conferido oferta a
oferta, não pelo código HTTP:

| Categoria | Loja | Conferido com |
|---|---|---|
| departamento | Americanas | fone a R$ 179,99 |
| construção | Telhanorte | furadeira a R$ 47,90 |
| farmácia | Drogaria SP | dipirona a R$ 2,76 |
| farmácia | Pague Menos | dipirona a R$ 2,99 |
| moda | C&A | camiseta a R$ 49,99 |
| pet | Cobasi | ração a R$ 11,90 |
| beleza | Época Cosméticos | perfume a R$ 99,90 |

As 21 que ficaram de fora, por motivo:

- **403 no próprio `robots.txt`** — recusam antes da pergunta: Centauro,
  Netshoes, Drogasil, Marisa, Petz, Havan, Extra, Leroy Merlin.
- **404 — não são VTEX**, usam outra plataforma: Decathlon, Panvel, Renner,
  Madeira Madeira, Mobly, Kalunga, Pão de Açúcar, Chipart. Não é bloqueio, é
  porta diferente — daria outra sondagem.
- **Caíram**: Riachuelo e Boticário dão ReadTimeout mesmo com 45s, Submarino
  recusa conexão, Shoptime responde 200 com algo que não é JSON.

A **Obramax** responde 206 com dados e o `robots.txt` dela devolve 403 para
nós. Está fora de propósito: 403 no robots é um não, e não se pergunta duas
vezes.

Seis dessas lojas **não servem para fone** — Cobasi e C&A nunca responderão
"Anker P20i". Elas estão ligadas para a tela de busca livre, e por isso cada
uma carrega as categorias que cobre. Estar registrada não faz loja nenhuma ser
consultada: **só entra na varredura a que o alvo pedir no `buscas`**.

Ainda descobertos: mercado/alimentos, esporte, móveis e papelaria.

#### Três coisas que parecem defeito e não são

- **A resposta certa é HTTP 206, não 200.** A API devolve uma faixa de
  resultados e diz no cabeçalho `resources` qual faixa é de quantas. Tratar 206
  como erro faria a fonte inteira parecer morta.
- **Preço `0` não é preço faltando — é vendedor sem estoque.** Numa busca por
  fones, dois dos quatro primeiros vinham assim, no mesmo lote de ofertas
  legítimas de R$ 229 e R$ 199. A fonte descarta esses. Foi por isso que o
  Anker P20i voltou com **24 produtos e 0 ofertas**: o Americanas tem o
  produto cadastrado e não tem nenhum à venda.
- **O campo `link` às vezes não é o link.** Na Época Cosméticos ele veio como
  `epocacosmeticos.vtexcommercestable.com.br/…`, que é o endereço de bastidor
  da plataforma — quem clicasse sairia da loja sem perceber. Quando o host não
  bate com o da loja, o `_link_do_produto` monta o endereço a partir do
  `linkText`, que é o padrão do VTEX.

### O convite falso do Terabyte

O `robots.txt` do Terabyte proíbe `/busca` com todas as letras, então busca
está fora. Eles publicam um `llms.txt` — arquivo feito para agentes — anunciando
"feeds de dados estruturados". Nenhum existe: `sitemap_produto.xml` devolve a
página inicial. E as categorias são falsas —
`/perifericos/fones-de-ouvido`, `/perifericos/headset` e até
`/perifericos/nao-existe-isto-aqui` devolvem os mesmos 911.321 caracteres de
`/perifericos`. O site convida o robô e não entrega nada.

### A API oficial do Mercado Livre não entrega preço

Medição de 11/09/2026, com aplicação registrada no DevCenter e o fluxo OAuth
completo — token de aplicação (`client_credentials`) **e** token de usuário
(`authorization_code`, com `refresh_token`) — contra `api.mercadolibre.com`:

| Endereço | Token de app | Token de usuário |
|---|---|---|
| `/oauth/token` | 200, vale 6h | 200, com `refresh_token` |
| `/users/me` | — | **200** |
| `/products/search` | 200 · 1.773 produtos · **sem preço** | — |
| `/products/{id}` | 200 · `buy_box_winner: null` | 200, idem |
| `/sites/MLB/search?q=` | 403 | **403** |
| `/sites/MLB/search?seller_id=` (os próprios anúncios) | — | **403** |
| `/sites/MLB/search?catalog_product_id=` | — | **403** |
| `/products/{id}/items` | 404 `No winners found` | 404 |
| `/products/{id}/prices` | — | **500** |

A conclusão é direta: **a API entrega o catálogo — nome, foto, ficha técnica —
e retém o preço.** Não é escopo faltando nem permissão mal marcada; o token é
válido e `/users/me` responde. Até a busca dos próprios anúncios volta 403.

Por isso o bloco `mercadolivre` do `config_local.json` está com
`"ativo": false`. As credenciais ficam guardadas caso um dia entre o programa
de afiliados, que é outro cadastro e esse sim dá link e preço. Nada em
`fontes.py` usa esse bloco — preço do ML continua vindo do SerpApi.

Duas armadilhas encontradas no caminho, para não se repetirem:

- **O DevCenter recusa `https://localhost:8000/callback`** ("o endereço deve
  ser válido") e aceita `https://127.0.0.1:8000/callback` — mas aí o firewall
  do próprio ML devolve **403 em qualquer URL de autorização que contenha
  `127.0.0.1`**. Medido variando só esse parâmetro: sem redirect, 302; com
  nome inventado, 302; com `127.0.0.1`, 403. O que funciona é um nome com
  ponto: usamos `https://buscador.local:8000/callback`. O `.local` é reservado
  pela IANA — ninguém pode registrar, então o código de autorização não tem
  para onde vazar. **Nunca** apontar o redirect para domínio de terceiro
  (`lvh.me`, `localtest.me`, encurtador): o código cairia no log de outra
  pessoa.
- Nas permissões do cadastro, a que serve é **Publicação e sincronização →
  Leitura**. "Sem acesso" em tudo faz o formulário recusar o envio.

### Como o SerpApi é usado

O plano gratuito dá **250 buscas por mês**. Sem trava, sete alvos de hora em
hora queimariam tudo em dois dias. Por isso:

- **Uma busca real por termo por dia.** O resto do dia sai do cache em
  `dados/cache_serpapi.json`.
- **A cota zera sozinha** na virada do mês.
- **Quando acaba, não quebra**: avisa no log, devolve o último resultado
  guardado e segue no Kabum.
- O rodapé da janela mostra `usadas de 250` o tempo todo.

Use o SerpApi só nos alvos que o Kabum não cobre — ele não tem cota e é mais
rápido.

**O termo de busca tem que ser só o nome do modelo.** Medido: `Anker
Soundcore P20i` devolveu 40 ofertas e `Anker Soundcore P20i fone bluetooth`
devolveu zero. Palavra de enfeite derruba o resultado inteiro — a janela
barra isso antes de cadastrar.

### Lojas de fora ficam de fora

O Google Shopping traz eBay, Microless, AliExpress e afins com o preço já
convertido em real — mas eles não entregam aqui, ou entregam com frete e
imposto que mudam tudo. Numa busca pelo P20i, **seis dos dez mais baratos
eram eBay, vários anunciados em japonês**. A lista de bloqueio está em
`LOJAS_BLOQUEADAS`, no `alvos.py`.

Para somar uma fonte nova, escreva a função em `fontes.py` e registre no
dicionário `FONTES` no fim do arquivo. O resto do programa não muda.

## Duas decisões de projeto que parecem detalhe e não são

**O User-Agent diz a verdade.** `fontes.py` se identifica como
`BuscadorPrecos/1.0` com um e-mail de contato — **troque pelo seu**. Medido:
o Kabum devolve exatamente a mesma página para essa identidade e para o
Chrome (414.381 caracteres nos dois); ele só recusa a string padrão
`python-requests`. Fingir navegador não traria nada, e tiraria da loja a
chance de falar com você antes de simplesmente bloquear.

**O `robots.txt` é lido com o nosso próprio cabeçalho.** O
`urllib.robotparser` baixa o arquivo com o user-agent padrão do Python, que
várias lojas recusam com 403 — e a regra interna dele é tratar 403 como *tudo
proibido*. Isso me fez concluir, errado, que o Mercado Livre proibia páginas
que na verdade libera.

**A cor da borda é calculada, não escolhida.** Os 30 temas do ttkbootstrap
trazem a borda entre 1,4 e 1,7:1 contra o fundo, quando o mínimo da WCAG para
contorno de campo é 3:1 — em todos os 30, sem exceção. A `janela.py` percorre
uma escala de cinzas e usa o primeiro que alcança 3:1 contra o fundo do tema
em uso. Medido: 3,45:1 no tema claro, 5,16:1 no escuro.

O tema é o `pydata`, escolhido por medição e não por gosto: era o único dos 15
pares com folga confortável em texto (14,8 e 12,1:1) e no verde de "abaixo do
alvo" (6,4 e 5,5:1) nos dois modos.

## O que ainda falta

- Decidir o **JBL Tune Beam**: no Kabum só existem Beam 2 e Wave Beam 2, que
  são outros aparelhos.
- Fonte para **Anker P20i** e **Edifier TWS1 Pro 2** — o Kabum não vende.
- As leituras da primeira rodada (antes da correção do filtro) ainda estão no
  banco. Não atrapalham o preço mínimo neste caso, mas se quiser limpar:
  `DELETE FROM leituras WHERE titulo LIKE '%True Wireless Bluetooth 5.1%'`.
