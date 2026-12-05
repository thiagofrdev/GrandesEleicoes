# Grandes Eleições: eleições em sistemas de grande escala

> **Sistemas Distribuídos (IFBA)**
> Demonstração de eleição de líder entre nós espalhados em dois PCs.

## O que é

Vários **nós** (16, por padrão) divididos entre **dois PCs**, alternando:

| PC | Nós |
|---|---|
| PC do Thiago (ímpares) | 1, 3, 5, 7, 9, 11, 13, 15 |
| PC da colega (pares) | 0, 2, 4, 6, 8, 10, 12, 14 |

Os nós escolhem um **líder** sozinhos, sem ninguém de fora decidir. Quando o líder cai, eles percebem e elegem outro. Um **painel web** mostra tudo ao vivo (em construção, veja [`frontend/README.md`](frontend/README.md)).

**Fase 0 (atual):** um único **Valentão (Bully)** entre todos os nós. Ele funciona, mas gera muitas mensagens, e é esse problema que a Fase 1 (superpeers) resolve.

## Como funciona

### As mensagens

Toda mensagem é uma **pergunta que recebe resposta**. Nó morto não responde.

| Mensagem | Significado | Resposta |
|---|---|---|
| `ELEICAO` | "Estou convocando uma eleição. Você, que tem ID maior, está vivo?" | `OK` |
| `COORDENADOR` | "Eu sou o novo líder." | (recebido) |
| `PING` | "Você ainda é o líder?" (heartbeat) | sim / não |

### O algoritmo do Valentão

1. A cada 3 s, cada nó manda `PING` ao líder. Sem resposta, ele convoca uma eleição.
2. Na eleição, o nó manda `ELEICAO` para **todos os IDs maiores** que o seu.
3. **Ninguém maior respondeu?** Ele vence e manda `COORDENADOR` para todos.
4. **Alguém maior respondeu `OK`?** Esse nó maior assume a eleição (volta ao passo 2), e o menor só espera o anúncio.
5. No fim, **o maior nó vivo** sempre vira o líder.
6. Quando um nó **volta à vida**, ele convoca uma eleição. Se for o maior, toma a liderança.

### Mesmo PC ou outro PC

O nó não sabe onde o outro está. Ele chama `rede.enviar(...)`, e a rede decide:

- Destino **no mesmo PC**: chama o nó direto.
- Destino **no outro PC**: faz um `POST /mensagem` para o outro PC.

Como os IDs alternam entre os PCs, **toda eleição passa pela rede**.

## Estrutura

```
GrandesEleicoes/
├── README.md
├── docker-compose.yml        # simula os dois PCs nesta máquina (um container para cada)
├── hospedeiro/               # BACKEND: o programa que roda em cada PC
│   ├── Dockerfile            # Python + bibliotecas (o código entra por volume)
│   ├── requirements.txt      # para rodar sem Docker
│   └── app/
│       ├── main.py           # rotas HTTP e criação dos nós deste PC
│       ├── no.py             # O NÓ E O ALGORITMO DO VALENTÃO (comece por aqui)
│       └── rede.py           # entrega a mensagem: direto ou por HTTP
└── frontend/                 # FRONT: o painel (HTML, CSS e JS puros)
    └── README.md             # o que o painel precisa mostrar e como usar a API
```

### Rotas de cada PC

| Rota | Para quê |
|---|---|
| `GET /` | Painel (o `index.html` da pasta `frontend/`) |
| `GET /docs` | Testar todas as rotas pelo navegador |
| `POST /mensagem` | Recebe uma mensagem do outro PC: `{"de": 3, "para": 14, "tipo": "ELEICAO"}` |
| `GET /estado` | Nós deste PC (vivo, líder, em eleição) e contadores de mensagens |
| `GET /estado-geral` | Junta os dois PCs (é o que o painel usa) |
| `POST /nos/{id}/derrubar` e `/reviver` | Derruba ou revive um nó (repassa ao outro PC se o nó for de lá) |
| `POST /reviver-todos` e `/zerar` | Revive todos os nós ou zera os contadores (nos dois PCs) |

## Como rodar (um PC, com Docker)

Cada container faz o papel de um PC.

1. Abra o Docker Desktop e espere o motor iniciar.
2. Na pasta do projeto:
   ```powershell
   docker compose up --build
   ```
3. Abra no navegador:
   - http://localhost:8001 (PC ímpar)
   - http://localhost:8002 (PC par)

   Os dois mostram a mesma coisa, porque cada um pergunta o estado do outro. Enquanto o painel não fica pronto, use http://localhost:8001/docs.
4. Desligar: `Ctrl+C` e depois `docker compose down`.

**Mudou o backend?** Não precisa de rebuild: `docker compose restart`. **Mudou o front?** Só recarregar a página.

> O código entra no container por **volume**, não por cópia. O OneDrive transforma os arquivos da pasta num tipo especial que o Docker no Windows não consegue copiar no build.

### Sem Docker (dois terminais)

```powershell
cd hospedeiro
pip install -r requirements.txt

# terminal 1
$env:PARIDADE="impar"; $env:OUTRO_URL="http://localhost:8002"; uvicorn app.main:app --port 8001

# terminal 2
$env:PARIDADE="par"; $env:OUTRO_URL="http://localhost:8001"; uvicorn app.main:app --port 8002
```

## Como demonstrar

Pelo painel (quando estiver pronto) ou pelo `/docs`:

1. Em poucos segundos, todos os nós apontam para o **15** como líder.
2. **Derrube o líder** (`POST /nos/15/derrubar`): em 1 a 4 s os nós percebem, fazem a eleição e o **14** vira o líder.
3. Derrube o 14: o 13 assume.
4. **Reviva todos** (`POST /reviver-todos`): o 15 volta e toma a liderança.
5. Derrube um nó que não seja o líder: nada acontece, porque ninguém precisa dele para eleger.
6. Desligue um "PC" inteiro (`docker compose stop pc-impar`): os nós pares elegem o 14. Religue (`docker compose start pc-impar`): o 15 retoma.

## Branches

| Branch | Para quê |
|---|---|
| `main` | Versão que **funciona**. Só recebe merge de `backend` e `frontend` quando a mudança estiver testada |
| `backend` | Mudanças em `hospedeiro/` (e `docker-compose.yml`) |
| `frontend` | Mudanças em `frontend/` |

O backend e o front se encontram só pela API (as rotas acima). Se precisar mudar uma rota ou um campo do `/estado-geral`, combine antes e atualize o `frontend/README.md`.

Antes de começar o dia: `git pull origin main` na sua branch, para pegar o que já foi juntado.

## Variáveis

| Variável | Para quê | Padrão |
|---|---|---|
| `PARIDADE` | `impar` ou `par`: quais nós este PC roda | `impar` |
| `OUTRO_URL` | Endereço do outro PC (IP, nome do container ou link do túnel) | (vazio) |
| `NOME_HOSPEDEIRO` | Nome que aparece no painel | `PC impar` / `PC par` |
| `TOTAL_NOS` | Quantos nós no total (os dois PCs precisam usar o mesmo valor) | `16` |

## Próximas fases

- **Fase 1:** superpeers. Os nós são divididos em grupos, cada grupo elege o seu superpeer, e só os superpeers elegem o líder geral. Quando um superpeer cai, só o grupo dele reage.
- **Fase 2:** dois PCs de verdade, pelo túnel da Cloudflare.

## Colaboradores

| Nome | GitHub |
|---|---|
| Thiago Ferreira Ribeiro | [@thiagofrdev](https://github.com/thiagofrdev) |
| (colega) | |
