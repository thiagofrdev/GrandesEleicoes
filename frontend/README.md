# Front: o painel

Esta pasta é do **front**. O backend já funciona: falta o painel que mostra a eleição acontecendo.

Trabalhe na branch **`frontend`** e mexa só nesta pasta.

> **Protótipo:** abra o [`prototipo.html`](prototipo.html) direto no navegador (duplo clique) para ver mais ou menos como o painel pode ficar. Ele usa **dados simulados** e não precisa do backend. No fim do arquivo, a "Parte 2" mostra o que o painel de verdade faz e onde entram os `fetch` para a API. Fique à vontade para mudar o visual; ele é só uma referência.

## O que o painel precisa mostrar

1. **Os 16 nós numa grade** (8 por linha fica bom), cada um com:
   - o número do nó;
   - quem ele acha que é o líder (`lider`), ou "?" se for `null`;
   - de qual PC ele é: **ímpares = PC do Thiago**, **pares = PC da colega** (por exemplo, a cor da borda).
2. **O estado de cada nó**, com cores diferentes:
   - **líder** (o nó cujo `id` é igual a `lider_atual`);
   - **em eleição** (`em_eleicao: true`);
   - **derrubado** (`vivo: false`).
3. **O líder atual** em destaque, e se todos os nós concordam (`todos_concordam`).
4. **Contadores de mensagens:** `ELEICAO`, `OK`, `COORDENADOR` e a soma dos três (o custo da eleição). `PING` e `PONG` são o heartbeat; mostre separado e mais discreto.
5. **Botões:**
   - **Derrubar líder**: zera os contadores e derruba o líder atual.
   - **Reviver todos**.
   - **Zerar contadores**.
   - **Clicar num nó** derruba o nó (se estiver vivo) ou revive (se estiver derrubado).
6. **Resultado da última troca de líder:** "derrubado 15 → novo líder 14, em 1,8 s, com 159 mensagens".

## Arquivos

- Crie o `index.html` aqui nesta pasta. O backend serve ele em `http://localhost:8001/`.
- CSS e JS também ficam aqui (ex.: `estilo.css`, `painel.js`) e são chamados pelo HTML com caminho relativo: `<link rel="stylesheet" href="estilo.css">`.
- HTML, CSS e JavaScript puros (sem framework), como no FileSync.

## Como rodar o backend para testar

Precisa do Docker Desktop aberto. Na pasta raiz do projeto:

```powershell
docker compose up --build
```

- http://localhost:8001: painel servido pelo PC ímpar
- http://localhost:8002: painel servido pelo PC par (os dois mostram a mesma coisa)
- http://localhost:8001/docs: dá para testar todas as rotas pelo navegador

Mudou o front? **Só recarregar a página (F5)**, sem reiniciar nada.

## A API

### `GET /estado-geral`: tudo o que o painel precisa

Chame a cada ~400 ms para o painel ficar "ao vivo".

```json
{
  "total_nos": 16,
  "pcs": [
    {"nome": "PC Thiago (ímpares)", "paridade": "impar"},
    {"nome": "PC colega (pares)", "paridade": "par"}
  ],
  "outro_ok": true,
  "nos": [
    {"id": 0, "vivo": true,  "lider": 15,   "em_eleicao": false},
    {"id": 3, "vivo": false, "lider": null, "em_eleicao": false},
    {"id": 7, "vivo": true,  "lider": null, "em_eleicao": true}
  ],
  "lider_atual": 15,
  "todos_concordam": true,
  "contadores": {"ELEICAO": 78, "OK": 66, "COORDENADOR": 15, "PING": 120, "PONG": 118}
}
```

| Campo | O que é |
|---|---|
| `total_nos` | Quantos nós existem (IDs de 0 a `total_nos - 1`) |
| `pcs` | Os PCs que responderam |
| `outro_ok` | `false` se o outro PC está fora do ar. Os nós dele **não aparecem** em `nos`; mostre-os apagados |
| `nos` | Um item por nó: `vivo`, `lider` (quem ele acha que é o líder) e `em_eleicao` |
| `lider_atual` | O líder que a maioria dos nós vivos aponta (`null` se ninguém tem líder) |
| `todos_concordam` | `true` quando todos os nós vivos apontam para o mesmo líder, ou seja, a eleição terminou |
| `contadores` | Mensagens enviadas desde o último "zerar". **Um tipo pode não aparecer** se ainda for 0 |

### Ações (todas `POST`, sem corpo)

| Rota | O que faz |
|---|---|
| `/nos/{id}/derrubar` | Derruba o nó `{id}` |
| `/nos/{id}/reviver` | Revive o nó `{id}` |
| `/reviver-todos` | Revive todos |
| `/zerar` | Zera os contadores |

Todas respondem `{"ok": true}`. Em caso de erro, vem `{"detail": "mensagem"}` com status 404 ou 502; mostre essa mensagem na tela.

Exemplo:

```js
await fetch(`/nos/${id}/derrubar`, { method: "POST" });
```

## Dicas

- **"Derrubar líder"** não tem rota própria. No front: confira se `todos_concordam` é `true`, guarde o `lider_atual`, chame `/zerar` e depois `/nos/{lider}/derrubar`.
- **Tempo da troca de líder:** guarde `performance.now()` ao derrubar. Quando chegar um `/estado-geral` com `todos_concordam: true` e um `lider_atual` diferente do derrubado, a diferença é o tempo. O total de mensagens é a soma `ELEICAO + OK + COORDENADOR` nesse momento.
- **Em eleição:** o nó fica com `em_eleicao: true` por pelo menos 0,8 s, então dá para ver ele "piscar".
- **Para testar:** derrube o líder (15). Em 1 a 4 s o 14 assume. Clique em "Reviver todos" e o 15 volta a ser o líder.
- **Na Fase 1** (superpeers) vão entrar campos novos, como o grupo de cada nó e o superpeer do grupo. Vale deixar o código fácil de mexer.
