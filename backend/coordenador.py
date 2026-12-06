"""Coordenador: mantém a quantidade certa de superpares (requisito 3).

Os superpares elegem entre si um coordenador (Valentão pelo ID). A cada 2 s
ele compara o número de fichas com o alvo (1 superpar a cada 6 nós):
- faltam superpares: cria uma ficha nova num nó ao acaso (NOVA_FICHA);
- sobram superpares: pede ao de menor grupo que devolva a ficha (DISSOLVER).

Mensagens: ELEICAO_SP, COORDENADOR, PING_COORD, NOVA_FICHA, DISSOLVER, SEM_VAGA.
"""

import asyncio
import random
from time import time as agora


class Coordenador:
    """Parte do nó (a classe No em no.py junta todas as partes)."""

    async def checar_coordenador(self):
        c = self.coordenador
        if c is None:
            await self.eleicao_coordenador()
            return
        if c == self.id:
            return
        resposta = await self.rede.perguntar(self.id, c, "PING_COORD")
        if self.vivo and self.papel == "superpar" and self.coordenador == c:
            if resposta is None or not resposta.get("coord"):
                motivo = "não responde" if resposta is None else "deixou de ser o coordenador"
                self.rede.evento(
                    f"Superpar {self.id} percebeu que o coordenador {c} {motivo}: "
                    f"eleição só entre os superpares.",
                    "eleicao",
                )
                await self.eleicao_coordenador()

    async def eleicao_coordenador(self):
        """Valentão pelo ID, só entre os superpares."""
        if self.em_eleicao or not self.vivo or self.papel != "superpar":
            return
        self.em_eleicao = "coord"
        self.ultima_eleicao = agora()
        anterior = self.coordenador
        self.coordenador = None
        try:
            outros = sorted(({e["portador"] for e in self.tabela.values() if e["sp"]} | self.outros_sp) - {self.id})
            maiores = [i for i in outros if i > self.id]
            respostas = await asyncio.gather(
                *(self.rede.perguntar(self.id, i, "ELEICAO_SP") for i in maiores)
            )
            if not self.vivo or self.papel != "superpar":
                return
            if not any(r and r.get("tipo") == "OK" for r in respostas):
                self.coordenador = self.id
                if anterior != self.id:
                    # Coordenador novo começa observando: zera o que sabia de antes.
                    self.coord_desde = agora()
                    self.pendencia = (None, 0.0)
                    self.contagens = []
                    self.rede.evento(f"Superpar {self.id} é o novo coordenador.", "coord")
                for i in outros:
                    self.rede.enviar(self.id, i, "COORDENADOR")
                self.timers["gossip"] = 0
            else:
                limite = agora() + 3 * self.cfg.escala + 2
                while self.vivo and self.coordenador is None and agora() < limite:
                    await asyncio.sleep(0.2)
        finally:
            self.em_eleicao = None
            self.ultima_eleicao = agora()

    def balancear(self, t):
        """Coordenador: mantém a porção predefinida de superpares (requisitos 3 e 4)."""
        fichas = list(self.tabela.values())
        superpares = [e for e in fichas if e["sp"]]
        self.sem_vaga = {i: ts for i, ts in self.sem_vaga.items() if t - ts < 10}
        # Conjunto (e não soma): durante uma troca o mesmo nó pode aparecer em dois grupos.
        conhecidos = {e["portador"] for e in fichas} | {c for e in superpares for c in e["clientes"]}
        n = len(conhecidos | set(self.sem_vaga))
        # Durante uma troca de superpar alguns nós ficam sem grupo por instantes e
        # somem da conta. Usamos a maior estimativa dos últimos 10 s.
        self.contagens = [(ts, k) for ts, k in self.contagens if t - ts < 10] + [(t, n)]
        n = max(k for _, k in self.contagens)
        alvo = self.cfg.alvo(n)
        if t - self.coord_desde < 8:
            return  # acabou de assumir: primeiro observa a rede

        if len(fichas) < alvo or (self.sem_vaga and len(fichas) <= alvo):
            situacao = "falta"
        elif len(fichas) > alvo:
            situacao = "sobra"
        else:
            situacao = None

        # Só age se a situação durar: o gossip demora para refletir quedas e promoções.
        if situacao != self.pendencia[0]:
            self.pendencia = (situacao, t)
            return
        espera = 2 * self.cfg.gossip + 2 * self.cfg.escala + 1
        if situacao is None or t - self.pendencia[1] < espera:
            return
        self.pendencia = (situacao, t)

        if situacao == "falta":
            portadores = {e["portador"] for e in fichas}
            candidatos = sorted({c for e in superpares for c in e["clientes"]} - portadores)
            candidatos += [i for i in self.sem_vaga if i not in portadores and i not in candidatos]
            if not candidatos:
                return
            faltam = max(1, alvo - len(fichas))
            escolhidos = random.sample(candidatos, min(faltam, len(candidatos)))
            novas = []
            for escolhido in escolhidos:
                ficha = self.rede.novo_id_ficha()
                novas.append(f"{ficha} no nó {escolhido}")
                self.rede.enviar(self.id, escolhido, "NOVA_FICHA", {"ficha": ficha})
            self.sem_vaga.clear()
            self.rede.evento(
                f"Coordenador {self.id}: {len(fichas)} fichas para {n} nós (alvo {alvo}). "
                f"Criou {', '.join(novas)} (nós escolhidos ao acaso); a repulsão vai posicioná-las.",
                "coord",
            )
        else:
            outros = [e for e in superpares if e["portador"] != self.id] or superpares
            menor = min(outros, key=lambda e: (len(e["clientes"]), e["portador"]))
            self.rede.enviar(self.id, menor["portador"], "DISSOLVER")
            self.rede.evento(
                f"Coordenador {self.id}: {len(fichas)} fichas para {n} nós (alvo {alvo}). "
                f"Pediu ao superpar {menor['portador']} (grupo menor) para devolver a ficha.",
                "coord",
            )

    # ---------- mensagens recebidas ----------

    def _msg_sem_vaga(self, de, d):
        if self.coordenador == self.id:
            self.sem_vaga[de] = agora()
        return True

    def _msg_eleicao_sp(self, de, d):
        if self.papel == "superpar":
            self.outros_sp.add(de)
            if self.coordenador == self.id:
                # Já sou o coordenador: só aviso quem perguntou.
                self.rede.enviar(self.id, de, "COORDENADOR")
            else:
                self.disparar("eleicao_coord", self.eleicao_coordenador())
            return {"tipo": "OK"}
        return {"tipo": "NAO"}

    def _msg_coordenador(self, de, d):
        if self.papel != "superpar" or de >= self.id:
            self.coordenador = de
        else:
            self.disparar("eleicao_coord", self.eleicao_coordenador())
        return True

    def _msg_ping_coord(self, de, d):
        return {"tipo": "PONG", "coord": self.papel == "superpar" and self.coordenador == self.id}
