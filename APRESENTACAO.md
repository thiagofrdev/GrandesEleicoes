# Guia da apresentação

## A teoria em 5 linhas

1. Algoritmos clássicos (Valentão, anel) elegem **um líder para todos**. Com muitos nós isso fica caro: o Valentão gasta perto de **n²** mensagens.
2. Em sistemas grandes (redes P2P), a saída é eleger **vários superpares**, cada um responsável por um grupo de nós.
3. Os superpares precisam ficar **perto dos seus nós**, **espalhados**, em **quantidade certa** e com **grupos de tamanho limitado** (os 4 requisitos de Lo et al.).
4. Para espalhar os superpares, o livro usa **fichas que se repelem**: quem segura uma ficha parada vira superpar.
5. Quando um superpar cai, **só o grupo dele** elege um substituto. A eleição fica pequena, não importa o tamanho da rede.

## Roteiro da demonstração (uns 5 minutos)

1. **Abra o painel e espere ~10 s.** Mostre as fichas (losangos laranja) andando, empurradas pelas setas, e os anéis enchendo até os nós virarem superpares (bolas grandes). Os grupos ganham cores. No cartão "Os 4 requisitos do livro", tudo fica com ✓.
2. **Clique em "Derrubar um superpar".** Só os nós do grupo dele piscam em vermelho, e as mensagens `ELEICAO` / `OK` / `NOVO_SUPERPAR` andam só entre eles. O resto da rede segue normal.
3. **Mostre o cartão "Última eleição".** Quem percebeu a queda, quem venceu (o de maior "cap"), o tempo, quantos nós participaram (ex.: 5 de 29) e a comparação: "27 mensagens nesta eleição × 840 de um Valentão com todos". **Esse é o ponto principal do trabalho.**
4. **Clique num nó normal** (bolinha pequena) para derrubá-lo. Não há eleição: o "O que aconteceu" mostra que o superpar só o tirou do grupo.
5. **Clique em "Reviver todos"** e, se sobrar tempo, **recomece com 60 nós**: mais superpares surgem sozinhos (1 a cada 6), e uma eleição continua pequena.

## Onde está cada coisa no código

| O que | Onde |
|---|---|
| O que um nó faz a cada 0,2 s | `backend/no.py`, função `passo()` |
| Repulsão das fichas | `no.py`, `calcular_forca()` e `mover_ficha()` |
| Virar superpar | `no.py`, `promover()` |
| Entrar num grupo | `no.py`, `procurar_superpar()` e `juntar()` |
| Perceber que o superpar caiu | `no.py`, `heartbeat()` → `ficar_orfao()` |
| A eleição do grupo (Valentão) | `no.py`, `eleicao_grupo()`, `vencer_grupo()` e `_msg_eleicao()` |
| Entrega das mensagens com atraso | `backend/rede.py`, `perguntar()` |

## Perguntas que o professor pode fazer

**Por que não usar o Valentão normal com todos os nós?**
Porque o custo cresce com o quadrado do número de nós e todo mundo é afetado por cada queda. Aqui, uma queda só mexe com um grupo de ~6 nós, tenha a rede 30 ou 3.000 nós.

**Como cada nó sabe onde estão as fichas, se ninguém tem a visão global?**
Pelo gossip: cada portador avisa os vizinhos, que repassam aos vizinhos deles. É uma informação que chega com atraso, como numa rede de verdade.

**Por que a eleição do grupo usa a capacidade e não o ID?**
Porque o superpar trabalha mais que um nó normal (atende o grupo inteiro), então faz sentido escolher o nó mais forte. O ID só desempata. O livro não define como o grupo escolhe o substituto; essa é uma escolha nossa.

**E se dois nós acharem que venceram ao mesmo tempo?**
Quem recebe `NOVO_SUPERPAR` de alguém menos apto contesta (regra do Valentão), e entre dois "vencedores" fica o mais apto: o outro devolve a ficha e entra no grupo dele (`_msg_novo_superpar` no `no.py`).

**Isso é distribuído mesmo, se roda num computador só?**
Sim no sentido que importa: cada nó tem estado próprio e só fala com os outros por mensagens, com atraso e sem resposta de nó morto. Nenhum nó lê a memória de outro. Rodar em várias máquinas não mudaria o algoritmo.

**O que é a latência no projeto?**
A distância entre os nós no plano: 1 px equivale a 1,2 ms. Por isso as mensagens entre nós distantes demoram mais para andar no painel.

**O que o livro tem que vocês não fizeram?**
A outra técnica, baseada em DHT: os primeiros k bits do identificador definem a região, e o superpar é o nó responsável pela chave `ID AND máscara`. Também não ajustamos a quantidade de superpares automaticamente quando muitos nós entram ou saem.
