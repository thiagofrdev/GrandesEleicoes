"""Um nó da rede peer-to-peer e a seleção de superpares em grande escala.

Segue a seção "Eleições em sistemas de grande escala" (Tanenbaum & van Steen),
que usa a proposta de Lo et al. (2005):

  * Fichas com força de repulsão. Existem N fichas, no máximo uma por nó.
    Cada ficha empurra as outras. Se a força total sobre a ficha passa de um
    limiar, o nó passa a ficha para o vizinho na direção da força. Quem segura
    a ficha parada por um tempo se promove a SUPERPAR. Assim os superpares se
    espalham pelo espaço (requisito 2).
  * Gossip. A posição de cada ficha é espalhada de vizinho em vizinho, para
    que cada portador saiba onde estão as outras fichas.
  * Nós normais se ligam ao superpar mais próximo (menor latência, requisito 1)
    que ainda tenha vaga (requisito 4).

E quando um superpar cai?
  * Só o grupo dele reage. Os órfãos fazem uma eleição entre eles (Valentão
    pela aptidão: maior capacidade, desempate pelo ID). O vencedor recebe a
    ficha do superpar que caiu e vira o novo superpar. Depois, a repulsão
    ainda pode deslocar essa ficha se ela ficou mal posicionada.
  * Os superpares elegem entre si um coordenador (Valentão pelo ID), que
    mantém a porção de superpares (requisito 3): cria ficha nova em um nó
    aleatório quando faltam superpares e dissolve um quando sobram.

Cada nó só sabe o que recebeu por mensagens. A única coisa que ele "enxerga"
direto são as coordenadas dos vizinhos, como o GPS citado no texto.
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
    def __init__(self, id_no, x, y, rede, chave=0, capacidade=None):
        self.id = id_no
        self.x = x
        self.y = y
        self.rede = rede
        self.cfg = rede.cfg
        self.chave = chave  # identificador de 8 bits (só para a visão DHT)
        self.capacidade = capacidade or random.randint(1, 9)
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
        self.ficha_do_grupo = None     # ficha do meu superpar
        self.clientes = {}             # (se sou superpar) id -> {"cap", "t"}
        self.tabela = {}               # ficha -> o que sei dela pelo gossip
        self.vistos = {}               # ficha -> maior seq já vista (evita repetir gossip)
        self.coordenador = None
        self.em_eleicao = None         # None, "grupo" ou "coord"
        self.ultima_eleicao = 0.0
        self.grupo_vencido = None      # grupo cuja eleição eu venci
        self.resolvidos = set()
        self.outros_sp = set()         # superpares que me procuraram (ainda fora do meu gossip)        # grupos órfãos cuja eleição já terminou para mim
        self.forca = (0.0, 0.0)
        self.sem_vaga = {}             # (se coordenador) nós que não acharam vaga
        self.pendencia = (None, 0.0)   # (se coordenador) falta/sobra de fichas e desde quando
        self.contagens = []            # (se coordenador) [(t, n)] estimativas recentes do total de nós
        self.coord_desde = 0.0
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
            if self._hora_de("coord", self.cfg.heartbeat * 1.5):
                self.disparar("coord", self.checar_coordenador())
            if self.coordenador == self.id and self._hora_de("balancear", 2.0):
                self.balancear(t)
        else:
            if self._hora_de("heartbeat", self.cfg.heartbeat):
                self.disparar("heartbeat", self.heartbeat())
            if self._hora_de("reavaliar", 4.0):
                self.disparar("reavaliar", self.reavaliar())

    # ================= fichas, gossip e repulsão =================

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

    # ================= nó normal: grupo e heartbeat =================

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

    # ================= eleição no grupo órfão =================

    def aptidao(self):
        return (self.capacidade, self.id)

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
        self.em_eleicao = "grupo"
        self.ultima_eleicao = agora()
        try:
            maiores = [i for i, c in membros if (c, i) > self.aptidao()]
            dados = {"grupo": grupo, "ficha": ficha, "membros": membros}
            respostas = await asyncio.gather(
                *(self.rede.perguntar(self.id, i, "ELEICAO", dados) for i in maiores)
            )
            if not self.vivo:
                return
            if not any(r and r.get("tipo") == "OK" for r in respostas):
                self.vencer_grupo(grupo, ficha, membros)
            else:
                # Alguém mais apto assumiu: espero ele se anunciar.
                limite = agora() + 4 * self.cfg.escala + 2
                while self.vivo and self.superpar is None and agora() < limite:
                    await asyncio.sleep(0.2)
        finally:
            self.em_eleicao = None
            self.ultima_eleicao = agora()

    def vencer_grupo(self, grupo, ficha, membros):
        if self.ficha is None:
            # Recebo a ficha do superpar que caiu (assim o número de fichas se mantém).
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
        prazo = 3 * self.cfg.heartbeat + 3 * self.cfg.escala + 0.5
        for c in [c for c, info in self.clientes.items() if t - info["t"] > prazo]:
            del self.clientes[c]
            self.rede.evento(
                f"Superpar {self.id} parou de receber PING do nó {c} e o tirou do grupo "
                f"(nó normal caiu: ninguém precisa de eleição).",
                "info",
            )

    def lista_membros(self):
        return [(self.id, self.capacidade)] + [(c, i["cap"]) for c, i in self.clientes.items()]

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
                self.rede.evento(
                    f"Superpar {self.id} percebeu que o coordenador {c} não responde: "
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

    def _msg_sem_vaga(self, de, d):
        if self.coordenador == self.id:
            self.sem_vaga[de] = agora()
        return True

    # ----- eleição no grupo -----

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

    # ----- coordenador -----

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

    # ================= para o painel =================

    def estado(self):
        piscando = self.em_eleicao or agora() - self.ultima_eleicao < 0.8
        return {
            "id": self.id,
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "cap": self.capacidade,
            "chave": self.chave,
            "vivo": self.vivo,
            "papel": self.papel,
            "ficha": self.ficha,
            "ficha_desde": self.ficha_desde,
            "superpar": self.superpar,
            "clientes": sorted(self.clientes),
            "coordenador": self.coordenador,
            "em_eleicao": (self.em_eleicao or "grupo") if piscando and self.vivo else None,
            "forca": [round(self.forca[0], 2), round(self.forca[1], 2)],
        }
