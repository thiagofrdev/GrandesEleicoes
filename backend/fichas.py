"""Fichas, gossip e repulsão: como os superpares se espalham (requisito 2).

Existem N fichas, no máximo uma por nó. Cada portador espalha a posição da sua
ficha pelos vizinhos (gossip). Com o que sabe das outras fichas, ele calcula a
força de repulsão: se for grande, passa a ficha ao vizinho na direção da força
(Figura 6.22 do livro). Quem segura a ficha parada por 2 s vira SUPERPAR.
"""

import math
from time import time as agora

from config import ALTURA, LARGURA, TTL_GOSSIP


class Fichas:
    """Parte do nó (a classe No em no.py junta todas as partes)."""

    def receber_ficha(self, ficha):
        self.ficha = ficha
        self.ficha_desde = agora()
        self.timers["gossip"] = 0  # anuncia logo a nova posição

    def info_ficha(self):
        return {
            "ficha": self.ficha,
            "seq": agora(),
            "portador": self.id,
            "x": self.x,
            "y": self.y,
            "sp": self.papel == "superpar",
            "clientes": list(self.clientes),
            "coord": self.coordenador if self.papel == "superpar" else None,
            "ttl": TTL_GOSSIP,
        }

    def espalhar_ficha(self, info=None):
        info = info or self.info_ficha()
        self._anotar_ficha(info)
        for v in self.rede.vizinhos(self.id):
            self.rede.enviar(self.id, v, "FICHA", info)

    def _anotar_ficha(self, info):
        f = info["ficha"]
        self.vistos[f] = info["seq"]
        if info.get("fim"):
            self.tabela.pop(f, None)
        else:
            self.tabela[f] = {**info, "t": agora()}

    def limpar_tabela(self, t):
        validade = self.cfg.validade()
        for f in [f for f, e in self.tabela.items() if t - e["t"] > validade and f != self.ficha]:
            del self.tabela[f]
        if self.ficha:  # minha própria ficha está sempre atualizada
            self.tabela[self.ficha] = {**self.info_ficha(), "t": t}

    def calcular_forca(self, px, py, outras, raio):
        # As bordas do espaço também empurram: é como se houvesse um "reflexo" da
        # ficha do outro lado de cada parede. Sem isso, a repulsão jogaria todas as
        # fichas para os cantos, longe dos nós do meio (pior latência).
        reflexos = [(-px, py), (2 * LARGURA - px, py), (px, -py), (px, 2 * ALTURA - py)]
        fx = fy = energia = 0.0
        for qx, qy in list(outras) + reflexos:
            d = max(math.hypot(px - qx, py - qy), 5.0)
            if d < raio:
                intensidade = (raio / d) ** 2 - 1  # cresce muito quando as fichas se aproximam
                fx += intensidade * (px - qx) / d
                fy += intensidade * (py - qy) / d
                energia += (raio / d - 1) ** 2
        return fx, fy, energia

    async def mover_ficha(self):
        """Figura 6.22: se a força passa do limiar, a ficha vai para o vizinho na direção dela."""
        outras = [(e["x"], e["y"]) for f, e in self.tabela.items() if f != self.ficha]
        raio = self.cfg.raio_repulsao(len(outras) + 1)
        fx, fy, energia = self.calcular_forca(self.x, self.y, outras, raio)
        self.forca = (fx, fy)
        # Um superpar já estabelecido tem um grupo inteiro dependendo dele: só muda
        # de lugar se a força for bem maior (evita trocar de superpar à toa).
        limiar = self.cfg.limiar * (2 if self.papel == "superpar" else 1)
        if math.hypot(fx, fy) < limiar:
            return

        candidatos = []
        for v in self.rede.vizinhos(self.id):
            viz = self.rede.nos[v]  # coordenadas do vizinho (o "GPS")
            dx, dy = viz.x - self.x, viz.y - self.y
            if dx * fx + dy * fy <= 0:
                continue  # não está na direção da força
            _, _, e = self.calcular_forca(viz.x, viz.y, outras, raio)
            candidatos.append((e, v))
        if not candidatos:
            return
        melhor_energia, destino = min(candidatos)
        # Superpar só entrega a ficha se o ganho for grande (evita trocar de superpar à toa).
        fator = 0.5 if self.papel == "superpar" else 0.9
        if melhor_energia >= energia * fator:
            return

        ficha = self.ficha
        resposta = await self.rede.perguntar(self.id, destino, "PASSA_FICHA", {"ficha": ficha})
        if self.vivo and self.ficha == ficha and resposta and resposta.get("tipo") == "ACEITA":
            era_superpar = self.papel == "superpar"
            self.largar_ficha(novo=destino)
            if era_superpar:
                self.rede.evento(
                    f"Repulsão: o superpar {self.id} passou a ficha {ficha} para o nó {destino}.",
                    "ficha",
                )

    def largar_ficha(self, novo=None, fim=False):
        ficha = self.ficha
        self.ficha = None
        self.forca = (0.0, 0.0)
        if self.papel == "superpar":
            self.rebaixar(novo)
        if fim and ficha:
            info = {"ficha": ficha, "seq": agora(), "fim": True, "ttl": TTL_GOSSIP}
            self.espalhar_ficha(info)

    def promover(self, motivo="ficha"):
        self.papel = "superpar"
        if self.superpar is not None:
            self.rede.enviar(self.id, self.superpar, "SAIR")
        self.superpar = None
        self.membros = []
        self.clientes = {}
        self.timers["gossip"] = 0
        if motivo == "ficha":
            self.rede.evento(
                f"Nó {self.id} segurou a ficha {self.ficha} parada por "
                f"{self.cfg.tempo_estavel:.0f} s e se promoveu a superpar.",
                "superpar",
            )
        # Valentão entre superpares: quem chega convoca eleição, a menos que já
        # conheça um coordenador maior que ele.
        if self.coordenador is None or self.coordenador < self.id:
            self.disparar("eleicao_coord", self.eleicao_coordenador())

    def rebaixar(self, novo=None):
        for c in self.clientes:
            self.rede.enviar(self.id, c, "REBAIXADO", {"novo": novo})
        self.papel = "normal"
        self.clientes = {}
        self.coordenador = None if self.coordenador == self.id else self.coordenador

    # ---------- mensagens recebidas ----------

    def _msg_ficha(self, de, d):
        if d["seq"] <= self.vistos.get(d["ficha"], -1):
            return True  # já recebi esta notícia
        if d["ficha"] == self.ficha:
            self._resolver_duplicata(d)
            return True
        self._anotar_ficha(d)
        if d.get("sp") and d.get("coord") is not None and self.papel != "superpar":
            self.coordenador = d["coord"]
        elif (self.papel == "superpar" and self.coordenador == self.id and d.get("sp")
              and d.get("coord") == d["portador"] != self.id):
            # Dois superpares achando que são coordenador (um não sabia do outro).
            # Valentão: o maior fica; o menor cede.
            if d["portador"] > self.id:
                self.coordenador = d["portador"]
                self.rede.evento(
                    f"Superpar {self.id} soube pelo gossip que o superpar {d['portador']} também se "
                    f"declara coordenador e cedeu (o maior ID fica).", "coord")
            else:
                self.rede.enviar(self.id, d["portador"], "COORDENADOR")
        if d["ttl"] > 1:
            repasse = {**d, "ttl": d["ttl"] - 1}
            for v in self.rede.vizinhos(self.id):
                if v != de:
                    self.rede.enviar(self.id, v, "FICHA", repasse)
        return True

    def _resolver_duplicata(self, d):
        """Dois nós com a mesma ficha (pode acontecer com mensagens atrasadas): fica com uma só."""
        if d["portador"] == self.id or d.get("fim"):
            return
        if d["seq"] < self.ficha_desde + 2 * self.cfg.escala + 1:
            return  # notícia velha ou ficha ainda em trânsito: não é duplicata
        eu = (self.papel == "superpar", self.id)
        outro = (bool(d.get("sp")), d["portador"])
        if eu < outro:
            ficha = self.ficha
            self.largar_ficha()
            self.rede.evento(
                f"Nó {self.id} descobriu pelo gossip que o nó {d['portador']} também tem a ficha "
                f"{ficha} e devolveu a sua (só pode haver uma).",
                "ficha",
            )

    def _msg_passa_ficha(self, de, d):
        if self.ficha is None:
            self.receber_ficha(d["ficha"])
            return {"tipo": "ACEITA"}
        return {"tipo": "RECUSA"}  # nenhum nó pode ter mais de uma ficha

    def _msg_nova_ficha(self, de, d):
        return self._msg_passa_ficha(de, d)

    def _msg_dissolver(self, de, d):
        if self.papel == "superpar" and self.ficha:
            self.largar_ficha(fim=True)
        return {"tipo": "OK_DISSOLVER"}
