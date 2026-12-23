# Quebre a Produção

Jogo web em 3D, projeto de estudo para mostrar num post no LinkedIn. Roda na máquina, com `docker compose up`: **não vai ser hospedado** (decidido em 22/12/2026), então o post leva vídeo ou GIF do jogo e o link do repositório. O jogador sabota um sistema de pedidos de verdade (isolado e com limites) e vê o Kafka se recuperar. Se o robô caiu na tela, é porque um consumer caiu no servidor.

Público: quem vê o post, que precisa entender em 30 segundos pelo vídeo, e quem abre o repositório, que vai querer ver a arquitetura e rodar.

Converse em português do Brasil. **Todo o código em inglês**: nomes de arquivos e pastas, identificadores, variáveis de ambiente, tabelas, tópicos, comentários, docstrings e documentação técnica (README, ADR). **A interface do jogo também é em inglês** (decidido em 22/12/2026): botões, avisos, apelidos e as telas desenhadas nos modelos. Código antigo em português (`ferramentas/`, os nomes dos arquivos e nós dos modelos) não é motivo para continuar em português.

## Regras de trabalho

- **Créditos do Tripo são dinheiro.** Mostre o custo e espere um "sim" antes de CADA geração ou textura. Nunca repita sozinho uma tarefa que falhou ou ficou incerta: consulte a tarefa original, porque reenviar cobra de novo.
- **Malha primeiro, textura depois.** Só proponha a textura depois que a malha passar no `inspecionar.py` e o dono aprovar a forma.
- Confirme antes de publicar qualquer coisa: criar repositório remoto, primeiro push, deploy.
- Nenhuma chave, senha ou token no repositório.
- O que está marcado como **proposta** ainda não foi decidido. Pergunte antes de construir em cima.

## Primeiras tarefas, nesta ordem

1. Rodar o protótipo (comando abaixo) e conferir se abre.
2. Criar o repositório (seção Git).
3. Conectar o MCP do Tripo e ler o schema das ferramentas, sem gastar nada (seção Tripo).
4. Gerar as peças que faltam: `kafka` e `bug`.
5. Fechar com o dono as decisões em aberto e só então começar o MVP.

## O que já existe

```
assets/modelos/       robo.glb, loja.glb, banco.glb, kafka.glb, quarentena.glb, estacao.glb, bug.glb (prontos)
assets/referencias/   quatro vistas aprovadas de cada peça (frente, esquerda, costas, direita)
assets/tripo/<peca>/  malha.glb e textura.glb como saíram do Tripo
docs/adr/             decisões de arquitetura
ferramentas/          inspecionar.py, tratar.py, banco.py, nucleo.py
web/                  o jogo no navegador: ao vivo pelo servidor do jogo, ou simulado no modo offline
```

O jogo ao vivo é servido pelo próprio servidor do jogo, na mesma origem da API: com a pilha no ar (seção Fase 2), abra http://127.0.0.1:8090/. Precisa de internet, o Three.js vem de CDN.

Só o modo offline, sem a pilha, na raiz do projeto:

```sh
python3 -m http.server 8000
# abrir http://localhost:8000/web/   (sem servidor do jogo, a página entra no modo offline e avisa na tela)
```

A central fica na ponta das esteiras, com as três portas da frente viradas para elas: a escala (`KAFKA` em `scene.js`) é a que põe as portas a 2,4 m uma da outra, como as partições. As esteiras começam no fundo dos túneis. A caixa sai da porta da loja, que fica ao lado da central, entra pela parede dela e reaparece no fundo do túnel da sua partição (`PATH` e `TUNNEL_EXIT_X` em `simulation.js`). O bug só aparece depois que uma mensagem podre entra na quarentena e corre na diagonal até o vão entre as estações e o banco.

Cada robô trabalha em pé na base da sua estação, de costas para a torre. Quando assume outra partição ele anda até a outra base e a estação fica parada. O robô derrubado cai no vão entre as esteiras, para deixar a base livre.

Arquivos de `web/`:
- `scene.js`: a cena em Three.js. Desenha o mesmo "mundo" nos dois modos.
- `belt.js`: a mecânica comum, ou seja, esteiras, voos das caixas e o que o robô faz com a caixa que pegou.
- `simulation.js`: o modo offline, com regras inventadas no navegador.
- `live-world.js`: o modo ao vivo. Transforma o estado do servidor no mundo. Testado com `node --test "web/tests/*.test.js"` (Node 22, sem dependências).
- `live.js`: sessão, WebSocket com reconexão e sabotagens.
- `hud.js`: textos, rodada, placar e botões.

A página é ao vivo por padrão. `?offline` força a simulação, e `?manual` também, porque para o relógio e libera `window.advance(seconds)`, útil para testes. O modo offline sempre aparece escrito na tela: no ao vivo, robô caído é consumer caído de verdade, nunca simulado. `?view=top` e `?view=close` abrem com outra câmera. Os arquivos dos modelos e os nomes dos nós dentro deles (`tela`, `tampa`, `bracoE`…) continuam em português, porque vêm do `tratar.py`.

## Git

- `git init`, branch `main`, primeiro commit com esta pasta inteira. São uns 20 MB, não precisa de Git LFS.
- Depois, perguntar nome e se o repositório começa privado ou público, e criar com `gh repo create`. Sugestão: privado até o post sair.
- **Termos do Tripo, conferidos em 22/12/2026** (Terms of User Agreement de 13/11/2026):
  - O que se gera com assinatura paga é seu e pode ser publicado e distribuído, até para uso comercial (seção 5.2.2). O que se gera no plano grátis fica em domínio público (5.2.1). Crédito ao Tripo não é exigido em nenhum dos dois.
  - **Não se pode remover a etiqueta de conteúdo gerado por IA** (3.2). O Tripo grava um campo `AIGC` no `asset.extras` do GLB, e o trimesh o descarta ao exportar. Por isso, o `tratar.py` chama `ferramentas/ai_label.py` no fim, que devolve a etiqueta sem mexer nos dados binários. Para conferir os modelos prontos: `python ferramentas/ai_label.py`.
- As imagens de `assets/referencias/` vieram do Gemini. O Google não reivindica a autoria do conteúdo gerado (termos adicionais de IA generativa). As imagens não têm marca d'água visível. A marca invisível (SynthID) fica nos pixels, então não recorte nem reprocesse as imagens com a intenção de removê-la.
- Commits pequenos, no padrão Conventional Commits.
- CI no GitHub Actions (`.github/workflows/ci.yml`), em todo push no `main` e em todo pull request, com três jobs em paralelo:
  - `web`: os testes do front, no Node 22.
  - `services`: o lint com `ruff` e os testes de unidade e de integração. Os de integração sobem os próprios containers. Na CI, sem Docker eles falham em vez de serem pulados.
  - `stack`: monta a imagem, sobe a pilha inteira com um `.env` descartável e roda o `test_stack.py` com `REQUIRE_STACK=1`, que também transforma o pulo em falha. Se falhar, mostra os logs da pilha.
  - Ainda não há checagem de tipos: os serviços não usam um verificador, e o front é JavaScript puro.

## Peças

| Peça | Origem | Malha | Polígonos a pedir | Textura | Situação |
|---|---|---|---|---|---|
| `robo` | Tripo P2.0 | Quad | 10000 | 2K | Pronto, 20.570 triângulos |
| `loja` | Tripo P2.0 | Quad | 6000 | 2K | Pronta, 11.092 triângulos |
| `banco` | Código (`banco.py`) | Triângulo | não se aplica | em código | Pronto, 8.992 triângulos |
| `kafka` (central) | Tripo P2.0 | Quad | 6000 | 2K | Pronta, 10.462 triângulos |
| `bug` | Tripo P2.0 | Quad | 4000 | 2K | Pronto, 8.828 triângulos |
| `estacao` (recarga) | Tripo P2.0 | Quad | 4000 | 2K | Pronta, 7.878 triângulos |
| `quarentena` (DLQ) | Tripo P2.0 | Quad | 4000 | 2K | Pronta, 7.751 triângulos |
| placar, poste, cone, pallets, árvore | Código | Triângulo | até 3000 triângulos cada | em código | A fazer |
| chão, esteiras, caixas | Código | Triângulo | caixa com até 100 | em código | Versão simples no protótipo |

Contagem em quad dobra ao virar triângulo. O contorno dobra de novo e pode ser desligado no celular escondendo os nós `contorno_*`.

Todos: altura de 1 metro, frente para +z, GLB. Sem rig: os movimentos são feitos girando nós.

### Nós dos modelos

- `robo`: `corpo`, `cabeca`, `visor`, `telaMochila`, `bracoE`, `bracoD`, `pernaE`, `pernaD`. Cabeça e visor giram juntos. `visor` recebe os olhos e `telaMochila` o número, por `CanvasTexture` com `flipY = false`.
- `loja`: `loja`, `tela`. A porta é pintada, não é um buraco.
- `banco`: `banco`, `tela`, `fenda`, `luz1`, `luz2`, `luz3`.
- `quarentena`: `corpo`, `tela`, `dobradicas` e `tampa`, que gira no eixo das dobradiças (`rotation.x` negativo abre). `fundo` e `fundoTampa` fecham a caixa, que é oca.
- `estacao`: `estacao`, `tela`. A malha veio com buracos na torre e uma vala no piso: `blocoBaixo`, `blocoCima` e `pisoVala` tapam, e são criados pelo `tratar.py`. O Tripo pintou o piso de marrom: `piso_verde` repinta de verde-água e deixa a borda laranja.
- `kafka`: `kafka`, `tela`, `tunel1`, `tunel2`, `tunel3` e `faixaPorta`. As portas da frente vieram como buracos numa base oca, e por elas se via o outro lado: `tuneis_kafka`, no `tratar.py`, põe atrás de cada uma um túnel escuro com as faces para dentro, encaixado na moldura. A de trás veio como placa pintada, com uma fresta embaixo que `faixaPorta` fecha.
- `bug`: `bug` e `casco`, com o pivô no meio da área em que a carapaça encosta nas costas, para balançar. Anima com pulo, esticada e balanço. O Tripo projetou olhos e bochechas dos perfis também na frente: `rosto_bug`, no `tratar.py`, limpa os olhos fantasmas e redesenha as bochechas.

### Visual

Cartoon com contorno escuro, peças gordinhas, poucos detalhes. Creme `#EFE6D2`, verde-água `#7EB1A5`, laranja `#E87B2E`, marrom `#8A6240`, telas `#17202B` com luz `#6FE3F0`, contorno `#33291F`. **Roxo `#9B7CC0` é reservado para o que é "podre"**: bug, caixa ruim e quarentena. Nos modelos do Tripo, `igualar_roxo` leva o tom médio para `#A592D2`, que sob a luz quente da cena aparece perto de `#AD90C5`, o roxo das referências. Sem logotipo do Kafka nos modelos, é marca da Apache.

## Tripo

### Conexão

```sh
claude mcp add --transport http --scope user tripo https://msapi.tripo3d.ai/mcp
claude mcp login tripo
```

O login abre o navegador e quem faz é o dono da conta. Vale instalar também a skill oficial, com os comandos dentro do Claude Code:

```
/plugin marketplace add Tripo-Developer/Tripo-Studio-MCP
/plugin install tripo-studio-mcp@tripo-studio
```

### Plano da conta: Starter (pago)

Pelas regras de crédito da skill oficial (lidas em 17/12/2026), o Starter:

- **pode** gerar com várias vistas e usar o P2.0 pelo MCP, a 100 créditos por malha;
- **tem limite de 45 downloads por mês**. Cada peça usa dois (malha e textura), então não baixe de novo sem motivo;
- **não tem** Smart UV. Não precisamos dele.

Testes e novas tentativas grátis do site não valem no MCP.

O MCP aceitou o P2.0 nesta conta (quarentena, 17/12/2026). Se recusar, pare e avise. O plano B é o dono gerar pelo site com a mesma receita. **Não troque para o P1.0 por conta própria.**

### Receita que funcionou

- `tripo_multiview_to_model`, `family: smart_mesh`, P2 (a skill chama de "Nexus v2"). `model_version: Nexus-v2.0-20260801`.
- Quad, polígonos da tabela, **sem textura**: `quad: true`, `face_limit`, `texture: false`. `idempotency_key` fixa por peça, para recuperar a tarefa sem cobrar de novo.
- Enviar cada imagem com `tripo_create_image_upload_grant` (PNG, até 20 MiB) e mapear `front`, `left`, `back`, `right` para `frente`, `esquerda`, `costas`, `direita`. "Esquerda" é o lado esquerdo do personagem, e os arquivos já seguem isso.
- Baixar na hora para `assets/tripo/<peca>/malha.glb`. Os links expiram e os modelos do MCP não aparecem na biblioteca do site.
- Rodar `inspecionar.py`, que avisa de malha picada e de buracos que deixam ver por dentro, mostrar a malha e esperar aprovação. Ele não detecta valas no piso nem vãos que atravessam a peça: olhe também.
- Textura com `tripo_texture_model`, usando as mesmas quatro imagens: `texture_quality: standard` (2K) e `delight: true`. O PBR é outra ferramenta, não use. Salvar em `textura.glb`.
- Rodar `tratar.py` e conferir o resultado dentro do protótipo.

Os GLB do MCP vêm com `EXT_meshopt_compression` (as ferramentas decodificam sozinhas, precisam do Node.js), com a frente em +x (use `giro=-90` em `tratar.py`) e com as faces da textura em outra ordem que as da malha (separe pela malha pintada, com `soldar`).

### Custos de referência

| Item | Créditos |
|---|---|
| Malha P2.0 | 100 |
| Textura 2K | 10 na tabela do MCP; o site cobrou 20 |
| Uma peça | 110 a 120 |
| As duas que faltam | 220 a 240 |

O saldo estimado em 17/12 era de uns 855 créditos. Confira com o dono antes de gastar.

### O que deu errado, para não repetir

- **P1.0 com uma imagem só:** o banco veio com 293 pedaços soltos e a pintura borrou nas emendas. O robô tem 55 e a loja 24.
- Imagem vista de cima ou em perspectiva misturada com vistas retas.

## Ferramentas

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -r ferramentas/requirements.txt
python ferramentas/inspecionar.py assets/tripo/kafka/malha.glb
python ferramentas/tratar.py kafka
```

`inspecionar.py` também roda no modelo pronto (`assets/modelos/<peca>.glb`), sem contar o contorno, que é do avesso de propósito: depois de tapar buracos, rode de novo.

`tratar.py` iguala o creme, corrige o preto que vaza nas emendas, separa telas e partes móveis em nós e cria o contorno. Todas as peças foram validadas. As funções de cada peça usam medidas da malha atual: se gerar outra, meça de novo. Se a textura projetar detalhes das vistas de lado na frente, como no bug, conserte com `retocar`.

## O jogo

Cada caixa vale mil pedidos, cada esteira é uma partição, cada robô é um consumer do mesmo grupo.

### Kafka que o jogo precisa respeitar

- Uma partição pertence a um consumer só dentro do grupo. Consumer ocioso **não** ajuda o vizinho.
- A divisão é por quantidade de partições, não pelo tamanho da fila. Com 3 partições e 2 consumers, fica 2 e 1. Mais partições que consumers deixa a redistribuição mais justa.
- Quando um consumer morre sem avisar, o grupo só percebe depois do session timeout, que é de 45 s por padrão. No jogo esse tempo precisa ser bem menor. Na documentação do Kafka 4.3, o controle depende do protocolo do grupo:
  - **Protocolo novo** (`group.protocol=consumer`, KIP-848): o consumer não pode definir `session.timeout.ms` nem `heartbeat.interval.ms`. Quem decide é o broker:
    - `group.consumer.session.timeout.ms` tem padrão de 45 s;
    - o piso é `group.consumer.min.session.timeout.ms`, também de 45 s;
    - o teto é `group.consumer.max.session.timeout.ms`, de 60 s;
    - o intervalo de heartbeat segue as configurações `group.consumer.*heartbeat.interval.ms`, com padrão e mínimo de 5 s.
    - Dá para trocar o valor de um grupo só com as configurações de grupo `consumer.session.timeout.ms` e `consumer.heartbeat.interval.ms`.
  - **Protocolo clássico:** o consumer define o `session.timeout.ms` dentro dos limites do broker. O piso é `group.min.session.timeout.ms`, de 6 s.
  - **Medido no Kafka 4.4.0 em 18/12/2026:**
    - O broker sobe com qualquer valor a partir de 1, desde que o heartbeat seja menor que o timeout. O mínimo aceito é timeout de 2 ms e heartbeat de 1 ms.
    - No grupo, o broker recusa com `INVALID_CONFIG` valores abaixo dos pisos `group.consumer.min.*` e timeout que não seja maior que o heartbeat.
    - Com `services/measure_session.py` (3 consumers, 40 ms por mensagem, 45 s de observação), a troca de dono após uma queda levou, aproximadamente, o tempo do timeout, com variação de até um heartbeat para mais ou para menos:

      | Heartbeat | Timeout | Troca de dono |
      |---|---|---|
      | 25 ms | 100 ms | 0,13 s |
      | 100 ms | 500 ms | 0,43 s |
      | 250 ms | 1 s | 0,99 s |
      | 500 ms | 2 s | 1,84 s |
      | 1 s | 3 s | 2,36 s |

      Não houve nenhuma queda falsa em nenhum par.
    - O jogo usa timeout de 3 s e heartbeat de 1 s (decidido em 18/12/2026), com pisos de 1 s e 0,5 s no broker. Pode ser mudado por grupo, pelo AdminClient. Com 3 s, a esteira do robô caído fica uns 2 a 3 s sem dono, tempo para o visitante ver o lag subir.
  - **Por que o padrão de produção é 45 s** (vai para o README): um timeout baixo derruba consumers saudáveis. Basta uma pausa de GC ou um soluço de rede maior que o timeout para o broker dar o consumer como morto. Cada queda falsa gera um rebalanceamento sem necessidade: partições trocam de dono, o processamento para nelas e o consumer volta logo depois, provocando outro rebalanceamento. No jogo o timeout é baixo de propósito, porque a queda é o espetáculo e o sistema é pequeno e controlado.
- Share groups permitem vários consumers na mesma partição, sem garantia de ordem. Boa fase avançada.

### Sabotagens

| Sabotagem | Conceito | Fase |
|---|---|---|
| Derrubar um consumer | Rebalanceamento | MVP |
| Mandar 50 mil pedidos | Lag e backpressure | MVP |
| Mensagem podre | Retry e dead letter queue | MVP |
| Duplicar pedido | Idempotência | MVP |
| Banco lento | Timeout e circuit breaker | Depois |
| Cliente viciado | Chave e hot partition | Depois |
| Deploy com bug | Rollback e replay | Depois |
| Derrubar um broker | Replicação, exige três brokers | Por último |

### Rodadas (decidido, `docs/adr/001-shared-system-with-rounds.md`)

Todos jogam no mesmo sistema, em rodadas. Regras iniciais:

- **Duração:** 3 minutos por rodada, com todos no mesmo sistema.
- **Cota:** 5 sabotagens por pessoa a cada rodada.
- **Espera:** cada tipo de sabotagem tem uma espera global: 15 s para derrubar um consumer, 10 s para a rajada, 5 s para a mensagem podre e para o duplicado.
- **Recuperação:** 20 s entre uma rodada e outra, sem sabotagem. As rodadas seguem sem parar no relógio do servidor, mesmo sem ninguém jogando.
- **Placar:** conta o estrago medido de verdade, ou seja, o lag, as mensagens na quarentena e os duplicados barrados. A sessão de quem sabotou vai no cabeçalho de cada mensagem. Os pesos fazem cada sabotagem típica valer uns 100 pontos: lag da rajada ÷ 6, lag da queda × 5, e 100 por mensagem na DLQ e por duplicado barrado.
- **Acesso:** apelido aleatório, sem login. Há limite por sessão (5) e por IP (10 por rodada), e só são aceitas ações de uma lista fechada.

Ideias para virar jogo, ainda **proposta**: energia que limita as sabotagens, combos (banco lento + pico), fases, e o bug que foge da quarentena e corre pela cena.

### MVP (proposta)

Um fluxo de pedidos, quatro sabotagens, mapa ao vivo e um único broker.

- **Front:** Next.js com App Router, TypeScript, React Three Fiber ou Three.js puro, WebSocket.
- **Serviços:** Python com FastAPI. Produtor, consumers e um serviço que junta o estado (lag, donos das partições, processados) e transmite por WebSocket.
- **Infra local:** Docker Compose com Kafka em modo KRaft e Postgres.
- **Tópicos:** `orders` com 3 partições e chave por cliente, `orders.dlq`. Consumer idempotente, com chave única no Postgres.
- **Observabilidade:** OpenTelemetry e Grafana, rodando junto da pilha local.

Para a parte de segurança: o visitante só dispara ações de uma lista fechada, com limite por IP e por sessão. Nenhum texto dele chega ao shell, ao Docker ou ao Kafka. A sabotagem de consumer deve encerrar o processo por um comando interno, sem expor o socket do Docker.

### Fase 2: o Kafka de verdade (plano aprovado em 18/12/2026)

```sh
cp .env.example .env                    # e troque a senha
docker compose up -d --build            # Kafka em 127.0.0.1:9094, Postgres em 127.0.0.1:5433, produtor, 3 consumers e o jogo em 127.0.0.1:8090
pip install -r services/requirements-dev.txt
python -m pytest services               # uns 40 s sem a pilha, uns 2 min com ela (test_stack.py)
ruff check services                     # o lint, o mesmo da CI
node --test "web/tests/*.test.js"       # o modo ao vivo do front, sem navegador
# jogar: http://127.0.0.1:8090/
```

O código dos serviços fica em `services/`, numa imagem só:
- `common/order.py`: a mensagem, a leitura estrita do pedido, os tópicos e os cabeçalhos `sabotage` e `session`.
- `common/group_state.py`: dono de cada partição, offsets (fim e confirmado) e lag, lidos pelo AdminClient.
- `producer/`: ritmo normal de 20 pedidos/s. Comandos internos na porta 8081: `POST /burst`, `/poison` e `/duplicate`, todos com `{"session"}`.
- `consumer/`: grupo `order-processors`, protocolo novo, sem `group.instance.id`. Comandos internos na porta 8082: `GET /health` e `POST /kill`.
- `game/`: o servidor do jogo, em FastAPI, na porta 8090. É o único serviço publicado no host.
  - `POST /api/session` cria o jogador: um apelido aleatório e um cookie `session` HttpOnly, SameSite=Strict.
  - `POST /api/sabotage {"kind", "target"}` aceita `kill_consumer`, `burst`, `poison` e `duplicate`. O `target` é o nome do consumer e é opcional.
  - `GET /api/state` e o WebSocket `/ws` entregam o estado, 10 vezes por segundo. Por partição, o estado traz o dono, o lag, os offsets, as mensagens que ela mandou para a DLQ (pelo cabeçalho `source`) e os duplicados barrados nela. Ele também traz as 20 últimas sabotagens com o apelido de quem fez, e a pontuação do próprio jogador em `you.score`.
  - Com `WEB_DIR`, serve também a página e os modelos, com `Cache-Control: no-cache`. No Compose são dois volumes só de leitura, `web/` e `assets/modelos/`, e nunca a raiz do repositório, onde fica o `.env`.
  - `rules.py` tem a rodada, as cotas e as esperas, puras e testadas com relógio falso.
  - `monitor.py` consulta o Kafka e o Postgres 4 vezes por segundo. A saúde dos consumers roda num laço separado, para o robô cair na hora mesmo se o Kafka demorar.
  - `scoreboard.py` é o placar.

Nenhuma porta de comando é publicada no host.

Os testes rodam em duas camadas:
- **Integração** (`test_infra`, `test_producer`, `test_consumer`, `test_monitor`): o `conftest.py` sobe um Kafka e um Postgres próprios com testcontainers, uma vez por execução e só se algum teste pedir. Os dois saem do `docker-compose.yml`: a imagem, as variáveis do broker e o script do serviço `topics`. Mudou o Compose, o teste mudou junto. Só precisam do Docker, sem a pilha e sem `.env`. Cada teste usa tópicos e bancos temporários. Sem Docker, são pulados.
- **Ponta a ponta** (`test_stack.py`): roda contra a pilha do Compose no ar, com os serviços de verdade, e é pulado se ela estiver fora.

Medido em 19/12/2026, com os containers:
- **Rajada:** o padrão é de 600 mensagens. Com 3 consumers, o lag zera em uns 13 s. Em uma de umas 15 medições levou 23 s, sem causa achada: a folga dentro dos 20 s não é grande. Com 2, leva de 33 a 61 s, conforme os clientes sorteados caem nas partições. Uma rajada de 1000 já passa de 20 s com 3 consumers.
- **Mensagem podre:** vai para a `orders.dlq` depois de 5 tentativas, em uns 1,5 s. Se o Postgres cair, o consumer espera ele voltar, em vez de mandar pedidos bons para a DLQ.
- **Queda:** a partição do consumer derrubado muda de dono em uns 3,6 s, e ele volta ao grupo em uns 11,4 s.

As etapas vão em ordem, e cada uma só fecha quando o teste dela passar.

1. **Docker Compose**
   - Kafka em modo KRaft, com um broker.
   - Postgres.
   - Os tópicos `orders`, com 3 partições e chave por cliente, e `orders.dlq`.
   - O broker aceita session timeout baixo.
2. **Produtor em Python**
   - Tem um ritmo normal e uma rajada.
   - O cabeçalho de cada mensagem diz qual sessão a sabotou.
3. **Três consumers no mesmo grupo**
   - São idempotentes no Postgres.
   - Atrasam cada mensagem de propósito, com um tempo configurável que começa em 40 ms.
   - A rajada tem o tamanho certo para que, com 3 consumers, o lag zere em menos de 20 s, e com 2 fique bem maior.
   - Antes de mandar uma mensagem para a DLQ, tentam de novo, e todas as tentativas somam menos de 2 s.
   - O `/kill` fica só na rede interna. Ele grava um aviso num volume e encerra o processo na hora.
   - O Docker reinicia o consumer. Na partida, se o aviso for recente, ele espera uns 10 s, também configuráveis, antes de entrar no grupo.
   - **Teste:** a partição muda de dono antes de o consumer voltar.
4. **Servidor em FastAPI**
   - Recebe as sabotagens e aplica as regras da rodada.
   - Consulta o Kafka umas 4 vezes por segundo.
   - Manda o estado pelo WebSocket 10 vezes por segundo.
   - Os pontos por derrubar um consumer vêm do registro do próprio servidor, não do cabeçalho.
   - **Decidido em 22/12/2026:** esperas de 10 s para a rajada e 5 s para a mensagem podre e o duplicado, 10 sabotagens por IP em cada rodada, rodadas seguidas mesmo sem ninguém jogando. Os pesos do placar estão abaixo.
   - **Placar:**
     - Rajada: ganha o lag que somou. Se duas estiverem abertas ao mesmo tempo, o lag é dividido pelo tamanho de cada uma.
     - Queda: ganha o lag que se acumulou nas partições do consumer derrubado até ele voltar.
     - Mensagem podre: conta as mensagens da sessão na DLQ.
     - Duplicado: conta os duplicados da sessão barrados no Postgres.
     - **Pesos (22/12/2026):** medido na pilha, uma rajada de 600 soma uns 590 de lag e uma queda uns 22 (três medições: 22, 22 e 21). Para cada sabotagem típica valer uns 100 pontos: lag da rajada ÷ 6, lag da queda × 5, mensagem na DLQ 100, duplicado 100. Só com o estrago bruto, a rajada seria a única sabotagem que vale a pena. Na pilha, uma rajada rendeu 98 pontos.
   - **Medido em 19/12/2026:** pelo WebSocket, o robô aparece caído em até 0,6 s depois do comando, a partição muda de dono uns 2 a 3 s depois e o consumer volta uns 11 s depois do comando. Uma rajada de 600 marca uns 590 de lag.
5. **Front**
   - Usa o estado do WebSocket e suaviza os números.
   - A `simulation.js` continua disponível como modo offline.
   - **Como ficou (20/12/2026):**
     - Cada caixa vale 10 mensagens (`MESSAGES_PER_BOX`).
     - Uma caixa sai da loja quando o offset final da partição anda, e vai para o banco quando o grupo confirma.
     - O dono da partição é quem carrega. Mensagem na DLQ e duplicado barrado ganham caixa própria, roxa ou verde.
     - Quando a animação fica para trás, as caixas devidas saem sozinhas, no máximo 8 por esteira. Isso cobre a rajada drenando rápido e a aba escondida.
     - No ritmo normal, a esteira mostra o fluxo: as caixas levam uns 3 s da loja ao robô, mas o consumer confirma em milissegundos. Por isso pode haver caixas na esteira com o contador perto de zero.
   - **Medido no navegador:** a queda aparece 0,1 s depois do clique, a partição muda de dono 2,5 s depois e o consumer volta aos 11 s. A caixa roxa chega às mãos do robô 1,6 s depois do clique.
6. **Testes de integração** com o Kafka de verdade, usando testcontainers.
   - **Como ficou (21/12/2026):** os testes de produtor, consumer, infraestrutura e monitor não dependem mais da pilha. O broker do teste sobe com a configuração do Compose, então o `test_infra` confere o timeout de 3 s e os tópicos que o jogo usa de verdade. O monitor ganhou um teste próprio contra Kafka e Postgres reais: offsets, DLQ por partição de origem, duplicados por partição e o corte da rodada.
   - **Medido:** sem a pilha, 60 testes em 38 s, sendo uns 15 s para subir os dois containers. Com a pilha no ar, 68 em 2 min 9 s, sem conflito de porta.

**Não use `group.instance.id`.** Com ele, o consumer vira membro estático. O grupo segura as partições dele até o session timeout vencer e, se ele voltar antes disso com o mesmo id, devolve as mesmas partições sem nenhum rebalanceamento. A troca de dono é justamente o que o jogo mostra: com membro estático, ela dependeria do tempo da queda e às vezes nem aconteceria.

### Decisões em aberto

1. React Three Fiber ou Three.js puro.
2. ~~Nome final em inglês~~: **Kafkaesque** (decidido em 22/12/2026). A palavra é do inglês comum, o trocadilho é com o caos. Evitar "Kafka" sozinho no nome, que é marca da Apache: o README traz o aviso de marca no fim.

### O que precisa estar pronto para o post

- README em inglês, com GIF, diagrama e como rodar com `docker compose up`. Feito, o GIF é `docs/media/demo.gif`.
- Vídeo curto do jogo: uma sabotagem de cada tipo e o Kafka se recuperando. Feito em 22/12/2026: `media-src/demo-linkedin.mp4` (41 s, 1280×720, interface em inglês, fora do Git). Para gravar de novo, com a pilha no ar: `python media-src/record.py <pasta>`. Ele abre um Chrome sem janela, espera uma rodada com tempo, clica nos quatro botões e salva os quadros com `frames.txt` para o `ffmpeg -f concat`.
- Um ADR curto: por que Kafka, e não Redis ou Postgres. Feito: `docs/adr/002-why-kafka.md`.
- Repositório público. Feito em 22/12/2026, depois de conferir os termos do Tripo (seção Git) e o histórico sem segredos.

Sem hospedagem, o limite por IP, as cotas e as esperas globais não protegem nada em produção. Ficam no código porque não atrapalham, mostram o cuidado de segurança e voltam a valer se um dia houver demo no ar.
