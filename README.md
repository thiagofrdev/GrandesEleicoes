# Grandes Eleições: eleições em sistemas de grande escala

> **Sistemas Distribuídos (IFBA)**
> Simulação interativa da seleção de superpares em redes peer-to-peer
> (Tanenbaum & van Steen, seção 6.5.3, com base em Lo et al., 2005).

## A ideia

Os algoritmos clássicos (Valentão, anel) elegem **um** líder e trocam mensagens com todo mundo: no pior caso o Valentão gasta perto de n² mensagens. Em sistemas grandes, o problema é outro: **escolher vários superpares**, cada um atendendo um grupo de nós normais, de modo que:

| Requisito (Lo et al.) | Como aparece no projeto |
|---|---|
| 1. Nós normais com **baixa latência** até o superpar | A latência é a distância no grafo. Cada nó entra no superpar mais próximo que tem vaga e troca de grupo se aparecer um bem mais perto. |
| 2. Superpares **bem distribuídos** | Fichas com **força de repulsão** (Figura 6.22). |
| 3. **Porção predefinida** de superpares | Por padrão, 1 superpar a cada 6 nós. O coordenador cria ou recolhe fichas para manter essa porção. |
| 4. **Limite** de nós por superpar | O superpar recusa novos nós quando está cheio (padrão: 8). |

O painel mostra esses quatro requisitos medidos ao vivo.

## Como funciona

### Fichas e repulsão (o algoritmo do texto)

1. Existem N fichas, distribuídas no início por N nós escolhidos ao acaso. Nenhum nó pode ter mais de uma.
2. Cada portador espalha a posição da sua ficha por **gossip**: manda aos vizinhos, que repassam aos vizinhos deles, e assim por diante.
3. Com o que recebeu pelo gossip, o portador calcula a **força de repulsão** das outras fichas. Se ela passar de um limiar, ele entrega a ficha ao vizinho que fica na direção da força (a seta laranja no painel).
4. Quem segura a ficha **parada por 2 s** se promove a **superpar** (o anel laranja em volta do nó mostra esse tempo).
5. Os nós normais pedem para entrar (`JUNTAR`) no superpar mais próximo que tenha vaga.

As bordas do espaço também empurram as fichas. Sem isso, a repulsão levaria todas para os cantos, longe dos nós do meio.

### Quando um superpar cai: eleição só no grupo dele

1. Os nós do grupo mandam `PING` ao superpar a cada 1 s. Sem resposta, o nó fica **órfão**.
2. Os órfãos fazem uma eleição **só entre eles**: um Valentão pela **aptidão** (maior capacidade, com o ID como desempate). As mensagens são `ELEICAO`, `OK` e `NOVO_SUPERPAR`.
3. O vencedor herda a ficha do superpar que caiu e vira o novo superpar. Se ele estiver mal posicionado, a repulsão ainda pode passar a ficha adiante.
4. **O resto da rede não troca nenhuma mensagem de eleição.** O painel compara o custo real com o de um Valentão envolvendo todos os nós.

A queda de um **nó normal** não provoca eleição: o superpar só percebe que parou de receber `PING` e o tira do grupo.

### O coordenador (mantém a porção de superpares)

Os superpares elegem entre si um **coordenador**, usando o Valentão pelo ID (`ELEICAO_SP`, `COORDENADOR`). A cada 2 s ele compara o número de fichas com o alvo:

- **faltam** superpares (entraram nós, ou alguém não achou vaga): cria uma ficha num nó aleatório, e a repulsão leva essa ficha a um bom lugar;
- **sobram** superpares (muitos nós caíram): pede ao superpar com o menor grupo que devolva a ficha (`DISSOLVER`).

Ele só age se a situação durar alguns segundos, porque o gossip demora para refletir quedas e promoções.

### A outra técnica do texto: DHT

A aba **Visão DHT** mostra a técnica baseada em DHT. Cada nó tem uma chave de 8 bits. Com N superpares desejados, os primeiros k = ⌈log₂ N⌉ bits definem a região. O superpar de um nó é o responsável por `chave AND máscara` (o sucessor dessa chave no anel). Derrube o superpar de uma região e a responsabilidade passa sozinha para o próximo nó vivo. Essa aba é calculada no navegador a partir dos nós vivos: serve para comparar as duas técnicas.

## Uma máquina ou duas

Cada nó é um ator independente: ele guarda o próprio estado e só fala com os outros por mensagens. A rede entrega essas mensagens com atraso proporcional à distância e não entrega nada para nó derrubado (quem perguntou espera um timeout). Nenhum nó lê o estado de outro. O que é "visão global" (métricas, contadores, eventos) serve só para o painel.

- **Uma máquina:** todos os nós rodam num processo só.
- **Duas máquinas na mesma rede:** a rede é dividida. Os nós da metade esquerda do mapa rodam no PC 1 e os da direita no PC 2. Mensagem entre nós do mesmo PC fica nele; entre PCs diferentes, vai pela rede de verdade (TCP, porta 9000). O painel de cada PC mostra a rede inteira, com a marca **PC1** ou **PC2** embaixo de cada nó, e o terminal de cada PC mostra o que acontece com os nós dele. Se um PC sai do ar, os nós dele aparecem como derrubados no outro, e quem sobrou se reorganiza sozinho.

## Como rodar

O projeto usa **só a biblioteca padrão do Python** (3.10 ou mais novo). Não precisa de `pip install`.

### Sem Docker

Na pasta do projeto:

```powershell
python backend/servidor.py
```

Abra http://localhost:8000. Para usar outra porta: `$env:PORTA="9000"; python backend/servidor.py` (no Linux/macOS: `PORTA=9000 python3 backend/servidor.py`).

### Com Docker

```powershell
docker compose up --build
```

Abra http://localhost:8000. Para desligar: `Ctrl+C` e depois `docker compose down`.

Mudou o backend? `docker compose restart` (ou pare e rode de novo o `python`). Mudou o front? Basta recarregar a página.

### Em dois PCs

Os dois precisam estar na mesma rede (mesmo Wi-Fi, por exemplo) e ter o projeto.

1. **PC 1:** rode normalmente, `python backend/servidor.py`. Descubra o IP dele com `ipconfig` (Windows) e anote o "Endereço IPv4", algo como `192.168.0.10`.
2. **PC 2:** rode apontando para o PC 1:
   ```powershell
   $env:PAR="192.168.0.10"; python backend/servidor.py
   ```
   (no Linux/macOS: `PAR=192.168.0.10 python3 backend/servidor.py`; com Docker: `$env:PAR="192.168.0.10"; docker compose up --build`).
3. Em cada PC, abra http://localhost:8000. Quando o PC 2 conecta, a rede é remontada e dividida entre os dois. O canto superior direito do painel mostra quantos nós rodam em cada PC.

Se o PC 2 fica em "procurando o PC 1": confira o IP e libere o Python no firewall do PC 1 (o Windows pergunta na primeira vez; marque "Redes privadas"). A porta usada entre os PCs é a 9000.

## Como usar o painel

- **Arrastar um nó** muda a posição dele, e portanto as latências. As fichas podem se mover e os nós podem trocar de grupo.
- **Clicar** seleciona um nó. **Arrastar no fundo** seleciona vários. **Delete** (ou o botão *Derrubar*) derruba os selecionados.
- **+ Adicionar nó** cria um nó novo no ponto em que você clicar.
- **Forças** mostra as setas de repulsão e a zona de cada ficha. **Vizinhos** mostra as ligações da rede de sobreposição. **Gossip** mostra as mensagens `FICHA` (são muitas). **Heartbeat** mostra os `PING`/`PONG` (desmarque para a tela ficar mais limpa). **PC** (em dois PCs) mostra onde cada nó roda.
- Os **parâmetros** (porção de superpares, limite por superpar e latência de ×0,25 a ×10) mudam com a simulação rodando. Latência alta deixa as mensagens lentas o bastante para acompanhar.

## Roteiro de demonstração

1. Abra o painel e espere uns 10 s: as fichas se espalham, viram superpares e os grupos se formam (requisitos 1 a 4 ficam com ✓).
2. **Derrube um superpar**: só os nós do grupo dele piscam em vermelho. O cartão "Última eleição" mostra quem percebeu a queda, quem venceu, o tempo e as mensagens, comparadas com um Valentão global.
3. **Derrube o coordenador**: os superpares fazem a eleição entre eles (roxo), e o grupo dele também elege um substituto.
4. **Derrube um nó normal**: não há eleição, o superpar apenas o tira do grupo.
5. **Arraste nós** para um canto vazio: os nós próximos trocam de superpar, e a repulsão pode criar um superpar ali.
6. Mude para **1 a cada 4 nós**: o coordenador cria fichas novas e a repulsão as posiciona.
7. Selecione vários nós com uma caixa e derrube todos de uma vez: o coordenador recolhe as fichas que sobraram.
8. Abra a **Visão DHT**, selecione um nó e veja a conta `chave AND máscara`. Derrube o superpar de uma região e veja o sucessor assumir.

## Estrutura

```
GrandesEleicoes/
├── README.md
├── docker-compose.yml
├── backend/              # simulação + servidor HTTP (Python puro)
│   ├── Dockerfile
│   ├── servidor.py       # rotas HTTP e entrada do programa
│   ├── rede.py           # entrega mensagens (latência = distância), métricas e eventos
│   ├── par.py            # ligação entre os dois PCs (quando roda em duas máquinas)
│   ├── no.py             # O NÓ: estado, ciclo de vida e entrada das mensagens (comece por aqui)
│   ├── fichas.py         # fichas, gossip e repulsão (quem vira superpar)
│   ├── grupo.py          # entrar no grupo do superpar mais próximo e heartbeat
│   ├── eleicao_grupo.py  # eleição quando o superpar do grupo cai
│   ├── coordenador.py    # coordenador que mantém a quantidade de superpares
│   └── config.py         # parâmetros
└── frontend/             # painel (HTML, CSS e JS puros)
    ├── index.html
    ├── estilo.css
    └── painel.js         # grafo SVG, animação das mensagens, visão DHT
```

## Mensagens

| Mensagem | De → para | Para quê |
|---|---|---|
| `FICHA` | portador → vizinhos (gossip) | Posição da ficha, se o portador é superpar, quantos clientes tem e quem é o coordenador |
| `PASSA_FICHA` / `ACEITA` / `RECUSA` | portador → vizinho | Mover a ficha na direção da força |
| `JUNTAR` / `ACEITO` / `RECUSADO` / `SAIR` | nó → superpar | Entrar ou sair de um grupo (recusa quando está cheio) |
| `PING` / `PONG` | nó → superpar | Heartbeat. O `PONG` traz a lista do grupo, usada na eleição |
| `REBAIXADO` | superpar → clientes | "Passei a ficha, procurem outro superpar" |
| `ELEICAO` / `OK` / `NAO` | órfão → órfãos mais aptos | Eleição no grupo que perdeu o superpar |
| `NOVO_SUPERPAR` / `CIENTE` | vencedor → órfãos | Anúncio do novo superpar |
| `ELEICAO_SP` / `COORDENADOR` / `PING_COORD` | superpar → superpares | Eleição e heartbeat do coordenador |
| `NOVA_FICHA` / `DISSOLVER` / `SEM_VAGA` | coordenador ↔ nós | Manter a porção de superpares |

## Rotas da API

| Rota | Para quê |
|---|---|
| `GET /estado?desde=N&gossip=0` | Tudo o que o painel desenha (nós, mensagens novas, métricas, eventos) |
| `POST /nos/{id}/derrubar`, `/reviver`, `/mover` (`{"x":..,"y":..}`) | Ações em um nó |
| `POST /nos` (`{"x":..,"y":..}`) | Adiciona um nó |
| `POST /derrubar`, `/reviver` (`{"ids":[..]}`) | Ações em vários nós |
| `POST /reviver-todos`, `/zerar`, `/reiniciar` (`{"total":30}`) | Controles gerais |
| `POST /config` (`{"proporcao":..,"limite":..,"escala":..}`) | Parâmetros |

## Simplificações (vale citar na apresentação)

- A posição de cada nó é dada, como se viesse de um sistema de coordenadas tipo GPS, citado no texto. Não calculamos coordenadas a partir de medições de latência.
- A rede de sobreposição liga cada nó aos 4 mais próximos e é refeita na hora quando um nó cai ou se move.
- O gossip é uma inundação com deduplicação (cada notícia é repassada uma vez por nó). No artigo original o gossip é periódico e parcial.
- A eleição dentro do grupo órfão usa o Valentão por aptidão, e o coordenador é um acréscimo nosso para manter o requisito 3. O texto não define esses dois pontos.

## Colaboradores

| Nome | GitHub |
|---|---|
| Thiago Ferreira Ribeiro | [@thiagofrdev](https://github.com/thiagofrdev) |
| Gabryelle Beatriz Duarte Moraes | [@GabryelleDart](https://github.com/GabryelleDart) |
