# Grandes Eleições: eleições em sistemas de grande escala

> **Sistemas Distribuídos (IFBA)**
> Simulação da seleção de superpares em redes peer-to-peer
> (Tanenbaum & van Steen, "Eleições em sistemas de grande escala", com base em Lo et al., 2005).

## A ideia em uma frase

Numa rede grande, em vez de eleger **um** líder para todos (caro: o Valentão gasta perto de n² mensagens), alguns nós viram **superpares** e cada um cuida de um grupo. Quando um superpar cai, **só o grupo dele** faz eleição, e o resto da rede nem fica sabendo.

## Os 4 requisitos do livro

| Requisito (Lo et al.) | Como o projeto atende |
|---|---|
| 1. Cada nó com **baixa latência** até o seu superpar | A latência é a distância. Cada nó entra no superpar **mais próximo** que tem vaga. |
| 2. Superpares **bem espalhados** | **Fichas com força de repulsão**: uma ficha empurra a outra até ficarem afastadas. |
| 3. **Quantidade certa** de superpares | 1 superpar a cada 6 nós, definido ao iniciar. Quem vence uma eleição herda a ficha, então a quantidade se mantém. |
| 4. **Limite** de nós por superpar | O superpar recusa novos nós quando o grupo está cheio (8). |

O painel mostra os 4 com ✓ ao vivo.

## Como funciona

### 1. Fichas e repulsão: quem vira superpar

1. Ao iniciar, existem N fichas, entregues a N nós escolhidos ao acaso (no máximo uma por nó).
2. Cada portador de ficha avisa a posição dela aos vizinhos, que repassam aos vizinhos deles (**gossip**). Assim todo mundo sabe onde estão as fichas.
3. Cada portador calcula a **força de repulsão** das outras fichas. Se ela for grande, ele passa a ficha para o vizinho na direção da força (a seta laranja no painel).
4. Quem segura a ficha **parada por 2 s** vira **superpar** (o anel laranja em volta do nó enche nesse tempo).
5. Os nós normais pedem para entrar (`JUNTAR`) no superpar mais próximo que tenha vaga.

As bordas também empurram as fichas; sem isso, a repulsão jogaria todas para os cantos.

### 2. Quando um superpar cai: eleição só no grupo dele

1. Os nós do grupo mandam `PING` ao superpar a cada 1 s. Sem resposta, o nó percebe que o superpar caiu.
2. Os nós do grupo fazem um **Valentão só entre eles**: vence quem tem a maior **capacidade** (o número "cap" embaixo de cada nó); no empate, o maior ID. As mensagens são `ELEICAO`, `OK` e `NOVO_SUPERPAR`.
3. O vencedor **herda a ficha** e vira o novo superpar. Se ele estiver mal posicionado, a repulsão ainda pode passar a ficha adiante.
4. O cartão "Última eleição" compara as mensagens gastas com as de um Valentão envolvendo a rede toda.

A queda de um **nó normal** não provoca eleição: o superpar só percebe que parou de receber `PING` e o tira do grupo.

## Precisa de duas máquinas?

**Não.** Tudo roda em uma máquina e em um único processo. Cada nó é independente: guarda o próprio estado e só fala com os outros por mensagens. A rede entrega as mensagens com atraso proporcional à distância e não entrega nada para nó derrubado (quem perguntou espera um tempo e desiste). Nenhum nó lê o estado de outro.

## Como rodar

Usa **só a biblioteca padrão do Python** (3.10 ou mais novo). Não precisa de `pip install`.

### Sem Docker

Na pasta do projeto:

```powershell
python backend/servidor.py
```

Abra http://127.0.0.1:8000. Para usar outra porta: `$env:PORTA="9000"; python backend/servidor.py`.

> Use `127.0.0.1` em vez de `localhost`: o servidor só escuta IPv4, e alguns navegadores tentam IPv6 primeiro.

### Com Docker

```powershell
docker compose up --build
```

Abra http://127.0.0.1:8000. Para desligar: `Ctrl+C` e depois `docker compose down`.

Mudou o backend? Pare e rode de novo (ou `docker compose restart`). Mudou o front? Basta recarregar a página.

## Como usar o painel

- **Clique num nó** para derrubar ou reviver.
- **Derrubar um superpar** escolhe um superpar ao acaso e derruba.
- **Reviver todos** traz de volta os nós derrubados (eles voltam como nós normais).
- **Recomeçar** cria uma rede nova com o número de nós escolhido.

## Estrutura

```
GrandesEleicoes/
├── README.md
├── APRESENTACAO.md        # roteiro da demonstração e perguntas prováveis
├── docker-compose.yml
├── backend/               # simulação + servidor HTTP (Python puro)
│   ├── Dockerfile
│   ├── servidor.py        # rotas HTTP e entrada do programa
│   ├── rede.py            # entrega as mensagens (latência = distância) e guarda o que o painel mostra
│   ├── no.py              # O NÓ: fichas, repulsão, gossip, grupos e a eleição (comece por aqui)
│   └── config.py          # parâmetros
└── frontend/              # painel (HTML, CSS e JS puros)
    ├── index.html
    ├── estilo.css
    └── painel.js          # desenha o grafo e as mensagens andando
```

## Mensagens

| Mensagem | De → para | Para quê |
|---|---|---|
| `FICHA` | portador → vizinhos (gossip) | Onde está a ficha, se o portador é superpar e quantos nós ele tem |
| `PASSA_FICHA` / `ACEITA` / `RECUSA` | portador → vizinho | Mover a ficha na direção da força |
| `JUNTAR` / `ACEITO` / `RECUSADO` / `SAIR` | nó → superpar | Entrar ou sair de um grupo (recusa quando está cheio) |
| `PING` / `PONG` | nó → superpar | Heartbeat. O `PONG` traz a lista do grupo, usada na eleição |
| `REBAIXADO` | superpar → nós do grupo | "Passei a ficha adiante, procurem outro superpar" |
| `ELEICAO` / `OK` / `NAO` | nó do grupo → nós mais aptos | Eleição no grupo que perdeu o superpar |
| `NOVO_SUPERPAR` / `CIENTE` | vencedor → nós do grupo | Anúncio do novo superpar |

## Rotas da API

| Rota | Para quê |
|---|---|
| `GET /estado?desde=N` | Tudo o que o painel desenha (nós, mensagens novas, métricas, eventos) |
| `POST /nos/{id}/derrubar` e `/nos/{id}/reviver` | Derruba ou revive um nó |
| `POST /reviver-todos` | Revive todos |
| `POST /reiniciar` (`{"total": 30}`) | Recomeça com uma rede nova |

## Configuração

| Variável | Para quê | Padrão |
|---|---|---|
| `TOTAL_NOS` | Quantos nós ao iniciar | `30` |
| `PROPORCAO` | Superpares por nó (requisito 3) | `0.1666667` (1 a cada 6) |
| `LIMITE_CLIENTES` | Máximo de nós por superpar (requisito 4) | `8` |

Os outros tempos (heartbeat, gossip, repulsão) ficam em `backend/config.py`.

## Simplificações (vale citar na apresentação)

- A posição de cada nó é dada, como se viesse de um sistema de coordenadas tipo GPS (citado no texto).
- A rede de sobreposição liga cada nó aos 4 mais próximos.
- O gossip é uma inundação: cada notícia é repassada uma vez por nó.
- A eleição dentro do grupo (Valentão pela capacidade) é escolha nossa: o texto não diz como o grupo escolhe o substituto.
- A quantidade de superpares é definida ao iniciar e se mantém porque o vencedor herda a ficha. Não há ajuste automático se muitos nós entrarem ou saírem. Se um superpar cai **sem nenhum nó no grupo**, ninguém herda a ficha e a quantidade cai em 1 (o botão Recomeçar resolve).

## Colaboradores

| Nome | GitHub |
|---|---|
| Thiago Ferreira Ribeiro | [@thiagofrdev](https://github.com/thiagofrdev) |
| Gabryelle Beatriz Duarte Moraes | [@GabryelleDart](https://github.com/GabryelleDart) |
