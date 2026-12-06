"""Um nó da rede peer-to-peer e a seleção de superpares em grande escala.

Segue a seção "Eleições em sistemas de grande escala" (Tanenbaum & van Steen),
que usa a proposta de Lo et al. (2005). Em resumo:

  1. FICHAS. Existem N fichas, no máximo uma por nó. Cada ficha "empurra" as
     outras (força de repulsão). Se a força é grande, o nó passa a ficha para
     o vizinho na direção da força. Quem segura a ficha parada por 2 s vira
     SUPERPAR. Assim os superpares se espalham pelo espaço.
  2. GOSSIP. Cada portador de ficha avisa a sua posição aos vizinhos, que
     repassam aos vizinhos deles. É assim que cada nó sabe onde estão as fichas.
  3. GRUPOS. Cada nó normal entra no superpar mais próximo que ainda tem vaga.
  4. QUEDA DE UM SUPERPAR. Só o grupo dele reage: os nós do grupo fazem um
     Valentão entre eles (vence a maior capacidade). O vencedor herda a ficha
     e vira o novo superpar. O resto da rede nem fica sabendo.

Cada nó só sabe o que recebeu por mensagens. A única coisa que ele "enxerga"
direto são as coordenadas dos vizinhos (como o GPS citado no texto).
"""

import asyncio
import math
import random
import time
import traceback

from config import ALTURA, LARGURA, TTL_GOSSIP


def agora():
    return time.time()


def _mostrar_erro(tarefa):
    if not tarefa.cancelled() and tarefa.exception():
        traceback.print_exception(tarefa.exception())


class No:
    def __init__(self, id_no, x, y, rede):
        self.id = id_no
        self.x = x
        self.y = y
        self.rede = rede
        self.cfg = rede.cfg
        self.capacidade = random.randint(1, 9)  # "aptidão" usada na eleição do grupo
        self.vivo = True
        self.tarefa = None
        self.subtarefas = {}
        self._zerar_estado()

    def _zerar_estado(self):
        self.papel = "normal"          # "normal" ou "superpar"
        self.ficha = None              # id da ficha que estou segurando
        self.ficha_desde = 0.0         # desde quando a ficha está parada comigo
        self.superpar = None           # meu superpar (se sou normal)
        self.membros = []              # [(id, capacidade)] do meu grupo, aprendido no PONG
        self.ficha_do_grupo = None     # ficha do meu superpar (herdada se ele cair)
        self.clientes = {}             # (se sou superpar) id -> {"cap", "t"}
        self.tabela = {}               # ficha -> o que sei dela pelo gossip
        self.vistos = {}               # ficha -> notícia mais nova já vista (evita repetir gossip)
        self.em_eleicao = False
        self.ultima_eleicao = 0.0
        self.grupo_vencido = None      # grupo cuja eleição eu venci
        self.resolvidos = set()        # grupos cuja eleição já terminou para mim
        self.forca = (0.0, 0.0)
        self.timers = {}

    # ================= ciclo de vida =================

    def iniciar(self):
        self.tarefa = asyncio.create_task(self.viver())

    def parar(self):
        if self.tarefa:
            self.tarefa.cancel()
        for t in self.subtarefas.values():
            t.cancel()

    def derrubar(self):
        self.vivo = False
        for t in list(self.subtarefas.values()):
            t.cancel()
        self.subtarefas.clear()
        self._zerar_estado()

    def reviver(self):
        self._zerar_estado()
        self.vivo = True

    def disparar(self, nome, coro):
        """Roda uma atividade em paralelo, sem repetir a mesma atividade ao mesmo tempo."""
        atual = self.subtarefas.get(nome)
        if atual and not atual.done():
            coro.close()
            return
        tarefa = asyncio.create_task(coro)
        tarefa.add_done_callback(_mostrar_erro)
        self.subtarefas[nome] = tarefa

    async def viver(self):
        await asyncio.sleep(random.uniform(0, 1.0))
        while True:
            try:
                if self.vivo:
                    self.passo()
            except Exception:
                traceback.print_exc()
            await asyncio.sleep(0.2)

    def _hora_de(self, nome, intervalo):
        t = agora()
        if t >= self.timers.get(nome, 0):
            self.timers[nome] = t + intervalo * random.uniform(0.9, 1.1)
            return True
        return False

    def passo(self):
        """O que o nó faz a cada 0,2 s."""
        t = agora()
        self.limpar_tabela(t)

        if self.ficha:
            if self._hora_de("gossip", self.cfg.gossip):
                self.espalhar_ficha()
            if self._hora_de("forca", 0.6):
                self.disparar("forca", self.mover_ficha())
            passando = self.subtarefas.get("forca") and not self.subtarefas["forca"].done()
            if self.papel == "normal" and not passando and t - self.ficha_desde >= self.cfg.tempo_estavel:
                self.promover()

        if self.papel == "superpar":
            self.podar_clientes(t)
        else:
            if self._hora_de("heartbeat", self.cfg.heartbeat):
                self.disparar("heartbeat", self.heartbeat())
            if self._hora_de("reavaliar", 4.0):
                self.disparar("reavaliar", self.reavaliar())

    # ================= 1 e 2: fichas, gossip e repulsão =================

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
            "ttl": TTL_GOSSIP,
        }

    def espalhar_ficha(self):
        info = self.info_ficha()
        self._anotar_ficha(info)
        for v in self.rede.vizinhos(self.id):
            self.rede.enviar(self.id, v, "FICHA", info)

    def _anotar_ficha(self, info):
        self.vistos[info["ficha"]] = info["seq"]
        self.tabela[info["ficha"]] = {**info, "t": agora()}

    def limpar_tabela(self, t):
        """Esquece fichas sem notícias recentes (o portador pode ter caído)."""
        validade = self.cfg.validade()
        for f in [f for f, e in self.tabela.items() if t - e["t"] > validade and f != self.ficha]:
            del self.tabela[f]
        if self.ficha:  # minha própria ficha está sempre atualizada
            self.tabela[self.ficha] = {**self.info_ficha(), "t": t}

    def calcular_forca(self, px, py, outras, raio):
        # As bordas também empurram: é como se houvesse um "reflexo" da ficha do
        # outro lado de cada parede. Sem isso, a repulsão jogaria todas as fichas
        # para os cantos, longe dos nós do meio.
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
        # Um superpar já tem um grupo dependendo dele: só muda se a força for bem maior.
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
        fator = 0.5 if self.papel == "superpar" else 0.9
        if melhor_energia >= energia * fator:
            return  # não melhora o bastante

        ficha = self.ficha
        resposta = await self.rede.perguntar(self.id, destino, "PASSA_FICHA", {"ficha": ficha})
        if self.vivo and self.ficha == ficha and resposta and resposta.get("tipo") == "ACEITA":
            era_superpar = self.papel == "superpar"
            self.largar_ficha(novo=destino)
            if era_superpar:
                self.rede.evento(
                    f"Repulsão: o superpar {self.id} passou a ficha para o nó {destino}.", "ficha"
                )

    def largar_ficha(self, novo=None):
        self.ficha = None
        self.forca = (0.0, 0.0)
        if self.papel == "superpar":
            self.rebaixar(novo)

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
                f"Nó {self.id} segurou a ficha parada por {self.cfg.tempo_estavel:.0f} s "
                f"e virou superpar.",
                "superpar",
            )

    def rebaixar(self, novo=None):
        for c in self.clientes:
            self.rede.enviar(self.id, c, "REBAIXADO", {"novo": novo})
        self.papel = "normal"
        self.clientes = {}

    # ================= 3: nó normal, grupo e heartbeat =================

    def distancia_ate(self, entrada):
        return math.hypot(entrada["x"] - self.x, entrada["y"] - self.y)

    def superpares_conhecidos(self):
        """Superpares que eu conheço pelo gossip e que têm vaga, do mais perto ao mais longe."""
        lista = [
            e for e in self.tabela.values()
            if e["sp"] and e["portador"] != self.id
            and (len(e["clientes"]) < self.cfg.limite or self.id in e["clientes"])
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
            await self.ficar_orfao(sp)  # o superpar não respondeu: caiu
        elif not resposta.get("conhece"):
            self.superpar = None  # ele não é mais superpar ou me esqueceu: procuro outro
        else:
            self.membros = resposta["membros"]
            self.ficha_do_grupo = resposta["ficha"]

    async def procurar_superpar(self):
        """Tenta o superpar mais próximo (menor latência) que tenha vaga."""
        for e in self.superpares_conhecidos()[:3]:
            if await self.juntar(e["portador"]):
                return

    async def juntar(self, sp):
        resposta = await self.rede.perguntar(self.id, sp, "JUNTAR", {"cap": self.capacidade})
        if self.vivo and resposta and resposta.get("tipo") == "ACEITO":
            antigo = self.superpar
            self.superpar = sp
            self.membros = resposta["membros"]
            self.ficha_do_grupo = resposta["ficha"]
            if antigo is not None and antigo != sp:
                self.rede.enviar(self.id, antigo, "SAIR")
            return True
        return False

    async def reavaliar(self):
        """Se a repulsão moveu um superpar para mais perto de mim, troco de grupo."""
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

    # ================= 4: eleição no grupo que perdeu o superpar =================

    def aptidao(self):
        return (self.capacidade, self.id)  # maior capacidade vence; empate: maior ID

    async def ficar_orfao(self, sp_morto):
        self.superpar = None
        for f in [f for f, e in self.tabela.items() if e["portador"] == sp_morto]:
            del self.tabela[f]
        self.rede.eleicao_detectada(sp_morto, self.id)
        membros = [(i, c) for i, c in self.membros if i != sp_morto]
        await self.eleicao_grupo(sp_morto, self.ficha_do_grupo, membros)

    async def eleicao_grupo(self, grupo, ficha, membros):
        """Valentão por aptidão, só entre os nós do grupo que perdeu o superpar."""
        if self.em_eleicao or not self.vivo or self.papel == "superpar" or grupo in self.resolvidos:
            return
        self.em_eleicao = True
        self.ultima_eleicao = agora()
        try:
            # 1. Pergunto aos membros mais aptos que eu.
            maiores = [i for i, c in membros if (c, i) > self.aptidao()]
            dados = {"grupo": grupo, "ficha": ficha, "membros": membros}
            respostas = await asyncio.gather(
                *(self.rede.perguntar(self.id, i, "ELEICAO", dados) for i in maiores)
            )
            if not self.vivo:
                return
            if not any(r and r.get("tipo") == "OK" for r in respostas):
                # 2. Ninguém mais apto respondeu: eu venço.
                self.vencer_grupo(grupo, ficha, membros)
            else:
                # 3. Alguém mais apto assumiu: espero ele se anunciar.
                limite = agora() + 4 * self.cfg.escala + 2
                while self.vivo and self.superpar is None and agora() < limite:
                    await asyncio.sleep(0.2)
        finally:
            self.em_eleicao = False
            self.ultima_eleicao = agora()

    def vencer_grupo(self, grupo, ficha, membros):
        if self.ficha is None:
            # Herdo a ficha do superpar que caiu: o número de superpares se mantém.
            self.receber_ficha(ficha or self.rede.novo_id_ficha())
        self.grupo_vencido = grupo
        self.resolvidos.add(grupo)
        self.promover(motivo="eleicao")
        self.rede.eleicao_vencida(grupo, self.id, self.capacidade)
        for i, _ in membros:
            if i != self.id:
                self.rede.enviar(self.id, i, "NOVO_SUPERPAR", {"grupo": grupo, "cap": self.capacidade})

    # ================= superpar =================

    def podar_clientes(self, t):
        """Tira do grupo quem parou de mandar PING (nó normal caiu: não precisa de eleição)."""
        prazo = 3 * self.cfg.heartbeat + 3 * self.cfg.escala + 0.5
        for c in [c for c, info in self.clientes.items() if t - info["t"] > prazo]:
            del self.clientes[c]
            if not self.rede.nos[c].vivo:  # só para o texto do painel
                self.rede.evento(
                    f"Superpar {self.id} parou de receber PING do nó {c} e o tirou do grupo "
                    f"(nó normal caiu: ninguém precisa de eleição).",
                    "info",
                )

    def lista_membros(self):
        return [(self.id, self.capacidade)] + [(c, i["cap"]) for c, i in self.clientes.items()]

    # ================= recebendo mensagens =================

    def receber(self, de, tipo, d):
        """Trata uma mensagem que chegou. O dict devolvido é a resposta (se tiver "tipo")."""
        if not self.vivo:
            return None
        tratar = getattr(self, f"_msg_{tipo.lower()}", None)
        return tratar(de, d) if tratar else None

    def _msg_ficha(self, de, d):
        if d["seq"] <= self.vistos.get(d["ficha"], -1):
            return True  # já recebi esta notícia
        if d["ficha"] == self.ficha:
            self._resolver_duplicata(d)
            return True
        self._anotar_ficha(d)
        if d["ttl"] > 1:  # repasso aos meus vizinhos (gossip)
            repasse = {**d, "ttl": d["ttl"] - 1}
            for v in self.rede.vizinhos(self.id):
                if v != de:
                    self.rede.enviar(self.id, v, "FICHA", repasse)
        return True

    def _resolver_duplicata(self, d):
        """Dois nós com a mesma ficha (pode acontecer com mensagens atrasadas): fica com uma só."""
        if d["portador"] == self.id:
            return
        if d["seq"] < self.ficha_desde + 2 * self.cfg.escala + 1:
            return  # notícia velha ou ficha ainda em trânsito: não é duplicata
        if (self.papel == "superpar", self.id) < (bool(d.get("sp")), d["portador"]):
            self.largar_ficha()
            self.rede.evento(
                f"Nó {self.id} descobriu que o nó {d['portador']} também tinha a mesma ficha "
                f"e devolveu a sua (só pode haver uma).",
                "ficha",
            )

    def _msg_passa_ficha(self, de, d):
        if self.ficha is None:
            self.receber_ficha(d["ficha"])
            return {"tipo": "ACEITA"}
        return {"tipo": "RECUSA"}  # nenhum nó pode ter mais de uma ficha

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
        return {"tipo": "RECUSADO"}  # grupo cheio

    def _msg_sair(self, de, d):
        self.clientes.pop(de, None)
        return True

    def _msg_rebaixado(self, de, d):
        if self.superpar == de:
            self.superpar = None
        return True

    def _msg_eleicao(self, de, d):
        grupo = d["grupo"]
        if self.papel == "superpar" and self.grupo_vencido == grupo:
            # Já venci esta eleição: lembro quem é o superpar.
            self.rede.enviar(self.id, de, "NOVO_SUPERPAR", {"grupo": grupo, "cap": self.capacidade})
            return {"tipo": "OK", "grupo": grupo}
        if grupo in self.resolvidos:
            return {"tipo": "NAO", "grupo": grupo}  # essa eleição já acabou para mim
        if self.papel == "normal" and self.superpar in (grupo, None):
            # Também sou órfão desse grupo: respondo OK e assumo a eleição a partir daqui.
            if self.superpar == grupo:
                self.rede.eleicao_detectada(grupo, self.id)
            self.superpar = None
            self.ficha_do_grupo = d.get("ficha")
            self.disparar("eleicao", self.eleicao_grupo(grupo, d.get("ficha"), d["membros"]))
            return {"tipo": "OK", "grupo": grupo}
        return {"tipo": "NAO", "grupo": grupo}  # não sou desse grupo: não participo

    def _msg_novo_superpar(self, de, d):
        grupo = d["grupo"]
        apt_novo = (d["cap"], de)
        if self.papel == "superpar" and self.grupo_vencido == grupo and self.ficha:
            # Dois se declararam vencedores: fica o mais apto.
            if self.aptidao() > apt_novo:
                self.rede.enviar(self.id, de, "NOVO_SUPERPAR", {"grupo": grupo, "cap": self.capacidade})
            else:
                self.largar_ficha()
                self.resolvidos.add(grupo)
                self.disparar("juntar", self.juntar(de))
        elif self.papel == "normal" and (self.superpar in (None, grupo) or self.em_eleicao):
            if self.aptidao() > apt_novo:
                # Valentão: um menos apto se declarou, eu contesto.
                self.disparar("eleicao", self.eleicao_grupo(grupo, d.get("ficha"), self.membros))
            else:
                self.superpar = None
                self.resolvidos.add(grupo)
                self.disparar("juntar", self.juntar(de))
        return {"tipo": "CIENTE", "grupo": grupo}

    # ================= para o painel =================

    def estado(self):
        piscando = self.em_eleicao or agora() - self.ultima_eleicao < 0.8
        return {
            "id": self.id,
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "cap": self.capacidade,
            "vivo": self.vivo,
            "papel": self.papel,
            "ficha": self.ficha,
            "ficha_desde": self.ficha_desde,
            "superpar": self.superpar,
            "clientes": sorted(self.clientes),
            "em_eleicao": piscando and self.vivo,
            "forca": [round(self.forca[0], 2), round(self.forca[1], 2)],
        }
