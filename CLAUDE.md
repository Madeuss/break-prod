# Quebre a Produção

Jogo web em 3D, projeto de portfólio público. O visitante sabota um sistema de pedidos de verdade (isolado e com limites) e vê o Kafka se recuperar. Se o robô caiu na tela, é porque um consumer caiu no servidor.

Público: recrutador, que precisa entender em 30 segundos, e entrevistador técnico, que vai querer ver a arquitetura.

Converse em português do Brasil. Código e README público em inglês; textos da interface em português por enquanto.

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
ferramentas/          inspecionar.py, tratar.py, banco.py, nucleo.py
prototipo/            jogo simulado no navegador, sem Kafka
```

Protótipo, na raiz do projeto (precisa de internet, o Three.js vem de CDN):

```sh
python3 -m http.server 8000
# abrir http://localhost:8000/prototipo/
```

A central fica na ponta das esteiras, com as três portas da frente viradas para elas: a escala (`KAFKA` em `cena.js`) é a que põe as portas a 2,4 m uma da outra, como as partições. As esteiras começam no fundo dos túneis. A caixa sai da porta da loja, que fica ao lado da central, entra pela parede dela e reaparece no fundo do túnel da sua partição (`CAMINHO` e `SAIDA` em `simulacao.js`). O bug só aparece depois que uma mensagem podre entra na quarentena e corre na diagonal até o vão entre as estações e o banco.

Cada robô trabalha em pé na base da sua estação, de costas para a torre. Quando assume outra partição ele anda até a outra base e a estação fica parada. O robô derrubado cai no vão entre as esteiras, para deixar a base livre.

`prototipo/simulacao.js` tem as regras, sem Three.js. No produto, é ele que sai e dá lugar ao estado vindo do servidor. `?manual` na URL para o relógio e libera `window.avancar(segundos)`, útil para testes. `?vista=cima` e `?vista=perto` abrem com outra câmera.

## Git

- `git init`, branch `main`, primeiro commit com esta pasta inteira. São uns 20 MB, não precisa de Git LFS.
- Depois, perguntar nome e se o repositório começa privado ou público, e criar com `gh repo create`. Sugestão: privado até ter demo no ar.
- Antes de deixar público, conferir nos termos do Tripo se o plano usado permite publicar os modelos e se exige crédito.
- Commits pequenos, no padrão Conventional Commits.
- CI no GitHub Actions: type-check, lint, testes e build.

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
- Quando um consumer morre sem avisar, o grupo só percebe depois do `session.timeout.ms`, 45 s por padrão. No jogo tem que ser bem menor: confira o mínimo aceito pelo broker.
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

Ideias para virar jogo, ainda **proposta**: energia que limita as sabotagens, combos (banco lento + pico), fases, e o bug que foge da quarentena e corre pela cena.

### MVP (proposta)

Um fluxo de pedidos, quatro sabotagens, mapa ao vivo e um único broker.

- **Front:** Next.js com App Router, TypeScript, React Three Fiber ou Three.js puro, WebSocket.
- **Serviços:** Python com FastAPI. Produtor, consumers e um serviço que junta o estado (lag, donos das partições, processados) e transmite por WebSocket.
- **Infra local:** Docker Compose com Kafka em modo KRaft e Postgres.
- **Tópicos:** `pedidos` com 3 partições e chave por cliente, `pedidos.dlq`. Consumer idempotente, com chave única no Postgres.
- **Observabilidade:** OpenTelemetry e Grafana, com link público somente leitura.

Para a parte de segurança: o visitante só dispara ações de uma lista fechada, com limite por IP e por sessão. Nenhum texto dele chega ao shell, ao Docker ou ao Kafka. A sabotagem de consumer deve encerrar o processo por um comando interno, sem expor o socket do Docker.

### Decisões em aberto

1. Todos jogam no mesmo sistema ou cada visitante tem o seu? Muda custo, isolamento e o próprio jogo.
2. Onde hospedar e qual o teto de custo por mês.
3. React Three Fiber ou Three.js puro.
4. Nome final em inglês, para vagas de fora.

### O que precisa estar pronto para publicar

Demo no ar, README em inglês com GIF e diagrama, teste de carga com números reais, custo mensal e um ADR curto: por que Kafka, e não Redis ou Postgres.
