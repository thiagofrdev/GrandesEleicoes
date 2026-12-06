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
import random
import time
import traceback

from coordenador import Coordenador
from eleicao_grupo import EleicaoGrupo
from fichas import Fichas
from grupo import Grupo


def agora():
    return time.time()


def _mostrar_erro(tarefa):
    if not tarefa.cancelled() and tarefa.exception():
        traceback.print_exception(tarefa.exception())


class No(Fichas, Grupo, EleicaoGrupo, Coordenador):
    """Um nó da rede. Cada parte do algoritmo fica num arquivo:

    fichas.py        fichas, gossip e repulsão (quem vira superpar)
    grupo.py         entrar no grupo do superpar mais próximo e heartbeat
    eleicao_grupo.py eleição quando o superpar do grupo cai
    coordenador.py   coordenador que mantém a quantidade de superpares

    Aqui ficam só o estado do nó, o ciclo de vida e a entrada das mensagens.
    """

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
        self.resolvidos = set()        # grupos órfãos cuja eleição já terminou para mim
        self.outros_sp = set()         # superpares que me procuraram (ainda fora do meu gossip)
        self.forca = (0.0, 0.0)
        self.sem_vaga = {}             # (se coordenador) nós que não acharam vaga
        self.pendencia = (None, 0.0)   # (se coordenador) falta/sobra de fichas e desde quando
        self.contagens = []            # (se coordenador) [(t, n)] estimativas recentes do total de nós
        self.coord_desde = 0.0
        self.timers = {}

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

    def receber(self, de, tipo, d):
        """Trata uma mensagem que chegou. O dict devolvido é a resposta (se tiver "tipo")."""
        if not self.vivo:
            return None
        tratar = getattr(self, f"_msg_{tipo.lower()}", None)
        return tratar(de, d) if tratar else None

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
