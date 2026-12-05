"""Um nó do sistema e o algoritmo do Valentão (Bully).

Cada PC roda vários nós dentro do mesmo programa. Um nó não sabe se o outro
está no mesmo PC ou no outro: ele só chama rede.enviar(...).

Toda mensagem é uma pergunta que recebe resposta:
  - ELEICAO     "Você está vivo? Tenho ID menor que o seu."  Resposta = OK.
  - COORDENADOR "Eu sou o novo líder."
  - PING        "Você ainda é o líder?"  (o heartbeat que os nós mandam ao líder)
Se o destino está morto (ou o outro PC não responde), a resposta é False.
"""

import asyncio
import random
import time

HEARTBEAT_SEGUNDOS = 3  # de quanto em quanto tempo cada nó confere se o líder está vivo
ESPERA_COORDENADOR = 10  # quanto tempo espera o anúncio do líder depois de receber um OK

# Tarefas em segundo plano (guardadas aqui para o Python não descartá-las antes de terminar).
tarefas = set()


def em_paralelo(coro):
    tarefa = asyncio.create_task(coro)
    tarefas.add(tarefa)
    tarefa.add_done_callback(tarefas.discard)


class No:
    def __init__(self, id_no, rede, todos_ids):
        self.id = id_no
        self.rede = rede
        self.todos_ids = todos_ids

        self.vivo = True
        self.lider = None
        self.em_eleicao = False
        self.ultima_eleicao = 0.0  # para o painel "acender" o nó

    # ---------- recebendo mensagens ----------

    async def receber(self, de, tipo):
        """Responde a uma mensagem. Devolve True se respondeu (nó morto não responde)."""
        if not self.vivo:
            return False

        if tipo == "ELEICAO":
            # Um nó menor convocou eleição: respondo OK...
            self.rede.contar("OK")
            if self.lider == self.id:
                # ...e, se eu já sou o líder, só lembro a ele quem manda.
                em_paralelo(self.rede.enviar(self.id, de, "COORDENADOR"))
            else:
                # ...e assumo a eleição a partir daqui.
                em_paralelo(self.eleicao())
            return True

        if tipo == "COORDENADOR":
            if de > self.id:
                self.lider = de
            else:
                # Um nó menor se declarou líder, mas eu estou vivo e sou maior: contesto.
                em_paralelo(self.eleicao())
            return True

        if tipo == "PING":
            # Responde "sim" se ainda é o líder (ou se está no meio de uma eleição).
            # Assim, quem ficou apontando para um líder errado percebe e convoca eleição.
            self.rede.contar("PONG")
            return self.lider == self.id or self.em_eleicao

        return False

    # ---------- o algoritmo do Valentão ----------

    async def eleicao(self):
        if self.em_eleicao or not self.vivo:
            return
        self.em_eleicao = True
        self.lider = None
        self.ultima_eleicao = time.time()
        try:
            # 1. Manda ELEICAO para todos os IDs maiores que o meu.
            maiores = [i for i in self.todos_ids if i > self.id]
            respostas = await asyncio.gather(
                *(self.rede.enviar(self.id, i, "ELEICAO") for i in maiores)
            )
            if not self.vivo:
                return

            # 2. Ninguém maior respondeu: eu venço e aviso todo mundo.
            if not any(respostas):
                self.lider = self.id
                print(f"nó {self.id} venceu a eleição e é o novo líder", flush=True)
                outros = [i for i in self.todos_ids if i != self.id]
                await asyncio.gather(
                    *(self.rede.enviar(self.id, i, "COORDENADOR") for i in outros)
                )

            # 3. Alguém maior respondeu OK: ele continua a eleição. Eu fico esperando
            #    o COORDENADOR dele (sem convocar outra eleição enquanto isso).
            #    Se ele morrer no meio, o heartbeat percebe que estou sem líder e recomeça.
            else:
                espera = 0.0
                while self.lider is None and self.vivo and espera < ESPERA_COORDENADOR:
                    await asyncio.sleep(0.2)
                    espera += 0.2
        finally:
            self.em_eleicao = False

    # ---------- heartbeat: perceber que o líder caiu ----------

    async def heartbeat(self):
        # Começo aleatório para os nós não conferirem todos no mesmo instante.
        await asyncio.sleep(random.uniform(0, HEARTBEAT_SEGUNDOS))
        while True:
            if self.vivo and not self.em_eleicao:
                if self.lider is None:
                    await self.eleicao()
                elif self.lider != self.id:
                    lider = self.lider
                    respondeu = await self.rede.enviar(self.id, lider, "PING")
                    if not respondeu and self.vivo and self.lider == lider:
                        print(f"nó {self.id} percebeu que o líder {lider} caiu", flush=True)
                        await self.eleicao()
            await asyncio.sleep(HEARTBEAT_SEGUNDOS)

    # ---------- ações do painel ----------

    def derrubar(self):
        self.vivo = False
        self.lider = None

    def reviver(self):
        if not self.vivo:
            self.vivo = True
            self.lider = None
            # No Valentão, quem volta convoca uma eleição (se for o maior, vira líder).
            em_paralelo(self.eleicao())

    def estado(self):
        return {
            "id": self.id,
            "vivo": self.vivo,
            "lider": self.lider,
            "em_eleicao": self.em_eleicao or time.time() - self.ultima_eleicao < 0.8,
        }
