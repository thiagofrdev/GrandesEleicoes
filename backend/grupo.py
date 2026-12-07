"""Grupos: cada nó normal entra no superpar mais próximo que tem vaga.

- Requisito 1: o nó escolhe o superpar mais próximo (menor latência).
- Requisito 4: o superpar recusa novos nós quando o grupo está cheio.
- Heartbeat: o nó manda PING ao seu superpar a cada 1 s. Sem resposta, ele
  fica órfão e começa a eleição do grupo (veja eleicao_grupo.py).
"""

import math
from time import time as agora


class Grupo:
    """Parte do nó (a classe No em no.py junta todas as partes)."""

    def distancia_ate(self, entrada):
        return math.hypot(entrada["x"] - self.x, entrada["y"] - self.y)

    def superpares_conhecidos(self, com_vaga=True):
        lista = [
            e for e in self.tabela.values()
            if e["sp"] and e["portador"] != self.id
            and (not com_vaga or len(e["clientes"]) < self.cfg.limite or self.id in e["clientes"])
        ]
        return sorted(lista, key=self.distancia_ate)

    async def heartbeat(self):
        if self.superpar is None:
            await self.procurar_superpar()
            return
        sp = self.superpar
        resposta = await self.rede.perguntar(self.id, sp, "PING")
        if not self.vivo or self.superpar != sp:
            return
        if resposta is None:
            await self.ficar_orfao(sp)
        elif not resposta.get("conhece"):
            self.superpar = None  # ele não é mais superpar ou me esqueceu: procuro outro
        else:
            self.membros = resposta["membros"]
            self.ficha_do_grupo = resposta["ficha"]

    async def procurar_superpar(self):
        """Requisito 1: tenta o superpar mais próximo (menor latência) que tenha vaga."""
        candidatos = self.superpares_conhecidos()
        for e in candidatos[:3]:
            if await self.juntar(e["portador"]):
                return
        if not candidatos and any(e["sp"] for e in self.tabela.values()) and self.coordenador is not None:
            # Requisito 4: todos os superpares estão cheios. Aviso o coordenador.
            self.rede.enviar(self.id, self.coordenador, "SEM_VAGA")

    async def juntar(self, sp):
        resposta = await self.rede.perguntar(self.id, sp, "JUNTAR", {"cap": self.capacidade})
        if self.vivo and resposta and resposta.get("tipo") == "ACEITO":
            antigo = self.superpar
            self.superpar = sp
            # Se esse superpar cair um dia, é uma eleição nova (mesmo que o id dele
            # já tenha caído antes e voltado).
            self.resolvidos.discard(sp)
            self.membros = resposta["membros"]
            self.ficha_do_grupo = resposta["ficha"]
            if antigo is not None and antigo != sp:
                self.rede.enviar(self.id, antigo, "SAIR")
            return True
        return False

    async def reavaliar(self):
        """Se alguém moveu os nós, pode haver um superpar bem mais perto agora."""
        if self.superpar is None or self.em_eleicao:
            return
        atual = next((e for e in self.tabela.values() if e["portador"] == self.superpar), None)
        if atual is None:
            return
        d_atual = self.distancia_ate(atual)
        for e in self.superpares_conhecidos():
            if e["portador"] == self.superpar:
                break
            if self.distancia_ate(e) < 0.7 * d_atual:
                await self.juntar(e["portador"])
                break

    def podar_clientes(self, t):
        prazo = 3 * self.cfg.heartbeat + 3 * self.cfg.escala + 0.5
        for c in [c for c, info in self.clientes.items() if t - info["t"] > prazo]:
            del self.clientes[c]
            # Só para o texto do painel: o nó caiu mesmo ou só parou de mandar PING
            # (por exemplo, porque virou superpar ou entrou em outro grupo)?
            if self.rede.nos[c].vivo:
                continue
            self.rede.evento(
                f"Superpar {self.id} parou de receber PING do nó {c} e o tirou do grupo "
                f"(nó normal caiu: ninguém precisa de eleição).",
                "info",
            )

    def lista_membros(self):
        return [(self.id, self.capacidade)] + [(c, i["cap"]) for c, i in self.clientes.items()]

    # ---------- mensagens recebidas ----------

    def _msg_ping(self, de, d):
        conhece = self.papel == "superpar" and de in self.clientes
        if conhece:
            self.clientes[de]["t"] = agora()
        return {
            "tipo": "PONG",
            "conhece": conhece,
            "membros": self.lista_membros() if conhece else [],
            "ficha": self.ficha,
        }

    def _msg_juntar(self, de, d):
        if self.papel == "superpar" and (de in self.clientes or len(self.clientes) < self.cfg.limite):
            self.clientes[de] = {"cap": d.get("cap", 1), "t": agora()}
            return {"tipo": "ACEITO", "membros": self.lista_membros(), "ficha": self.ficha}
        return {"tipo": "RECUSADO"}

    def _msg_sair(self, de, d):
        self.clientes.pop(de, None)
        return True

    def _msg_rebaixado(self, de, d):
        if self.superpar == de:
            self.superpar = None
        return True
