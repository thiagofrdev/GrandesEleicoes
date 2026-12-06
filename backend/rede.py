"""A rede: entrega as mensagens entre os nós e guarda o que o painel mostra.

Ela faz o papel do "mundo físico":
- a latência de cada mensagem é proporcional à distância entre os nós
  (o espaço geométrico do texto: distância = latência);
- nó derrubado não responde (quem perguntou espera um timeout);
- mantém a rede de sobreposição (cada nó ligado aos vizinhos mais próximos).

Nenhum nó lê o estado de outro: tudo passa por perguntar()/enviar().
O que está aqui de "visão global" (métricas, eventos, contadores) é só para o painel.
"""

import asyncio
import math
import random
import time
from collections import Counter, deque

from config import ALTURA, LARGURA, Config
from no import No

TIPOS_ELEICAO = {"ELEICAO", "OK", "NAO", "NOVO_SUPERPAR"}


def agora():
    return time.time()


class Rede:
    def __init__(self):
        self.cfg = Config()
        self.nos = {}
        self.contadores = Counter()
        self.mensagens = deque(maxlen=4000)  # (seq, de, para, tipo, t0, t1)
        self.seq_msg = 0
        self.eventos = deque(maxlen=80)
        self.eleicoes = {}        # grupo (id do superpar que caiu) -> registro
        self.ultimas = deque(maxlen=8)
        self.contador_fichas = 0
        self.versao = 0           # muda quando a topologia muda
        self._viz_versao = -1
        self._viz = {}
        self.tarefas = set()

    # ---------- criação ----------

    def iniciar(self, total=None):
        for no in self.nos.values():
            no.parar()
        self.nos = {}
        self.contadores.clear()
        self.mensagens.clear()
        self.eventos.clear()
        self.eleicoes.clear()
        self.ultimas.clear()
        self.contador_fichas = 0
        total = max(4, min(int(total or self.cfg.total_inicial), 120))
        self.cfg.total_inicial = total

        posicoes = espalhar_pontos(total)
        chaves = random.sample(range(256), total) if total <= 256 else list(range(total))
        for i, (x, y) in enumerate(posicoes):
            self.nos[i] = No(i, x, y, self, chave=chaves[i])
        self.versao += 1

        # Como no texto: N fichas distribuídas por N nós escolhidos aleatoriamente.
        alvo = self.cfg.alvo(total)
        for i in random.sample(list(self.nos), alvo):
            self.nos[i].receber_ficha(self.novo_id_ficha())
        self.evento(f"Rede iniciada com {total} nós e {alvo} fichas distribuídas ao acaso.", "info")
        for no in self.nos.values():
            no.iniciar()

    def novo_id_ficha(self):
        self.contador_fichas += 1
        return f"F{self.contador_fichas}"

    def adicionar(self, x, y):
        novo_id = max(self.nos, default=-1) + 1
        usadas = {n.chave for n in self.nos.values()}
        livres = [c for c in range(256) if c not in usadas]
        no = No(novo_id, clamp(x, 10, LARGURA - 10), clamp(y, 10, ALTURA - 10), self,
                chave=random.choice(livres) if livres else novo_id)
        self.nos[novo_id] = no
        self.versao += 1
        no.iniciar()
        self.evento(f"Nó {novo_id} entrou na rede (capacidade {no.capacidade}).", "info")
        return no

    # ---------- ações do painel ----------

    def derrubar(self, id_no):
        no = self.nos[id_no]
        if not no.vivo:
            return
        era_superpar = no.papel == "superpar"
        era_coord = era_superpar and no.coordenador == no.id
        clientes = len(no.clientes)
        no.derrubar()
        self.versao += 1
        if era_superpar:
            self.eleicoes[id_no] = {
                "grupo": id_no, "queda": agora(), "deteccao": None, "detector": None,
                "fim": None, "vencedor": None, "capacidade": None, "mensagens": 0,
                "participantes": set(), "tamanho": clientes,
                "vivos": sum(1 for n in self.nos.values() if n.vivo),
            }
            texto = f"Superpar {id_no} foi derrubado ({clientes} nós no grupo dele ficam órfãos)."
            if era_coord:
                texto += " Ele também era o coordenador."
            self.evento(texto, "queda")
        else:
            self.evento(f"Nó {id_no} foi derrubado.", "queda")

    def reviver(self, id_no):
        no = self.nos[id_no]
        if no.vivo:
            return
        no.reviver()
        self.versao += 1
        self.evento(f"Nó {id_no} voltou à rede.", "info")

    def mover(self, id_no, x, y):
        no = self.nos[id_no]
        no.x = clamp(x, 10, LARGURA - 10)
        no.y = clamp(y, 10, ALTURA - 10)
        self.versao += 1

    # ---------- entrega de mensagens ----------

    def latencia(self, a, b):
        return self.cfg.latencia(math.hypot(a.x - b.x, a.y - b.y))

    async def perguntar(self, de, para, tipo, dados=None):
        """Manda a mensagem e espera a resposta. Devolve None se o destino não respondeu."""
        origem, destino = self.nos.get(de), self.nos.get(para)
        if origem is None or destino is None or not origem.vivo:
            return None
        dados = dados or {}
        lat = self.latencia(origem, destino)
        self._registrar(de, para, tipo, lat, dados)
        await asyncio.sleep(lat)
        if not destino.vivo:
            # Nó morto não responde: quem perguntou só desiste depois de um timeout.
            await asyncio.sleep(lat + 0.3 * self.cfg.escala)
            return None
        resposta = destino.receber(de, tipo, dados)
        if isinstance(resposta, dict) and resposta.get("tipo"):
            lat = self.latencia(origem, destino)
            self._registrar(para, de, resposta["tipo"], lat, resposta)
            await asyncio.sleep(lat)
        if not origem.vivo:
            return None
        return resposta

    def enviar(self, de, para, tipo, dados=None):
        """Manda a mensagem sem esperar a resposta."""
        tarefa = asyncio.create_task(self.perguntar(de, para, tipo, dados))
        self.tarefas.add(tarefa)
        tarefa.add_done_callback(self.tarefas.discard)

    def _registrar(self, de, para, tipo, lat, dados):
        self.contadores[tipo] += 1
        self.seq_msg += 1
        t = agora()
        self.mensagens.append((self.seq_msg, de, para, tipo, t, t + lat))
        grupo = dados.get("grupo") if isinstance(dados, dict) else None
        if tipo in TIPOS_ELEICAO and grupo in self.eleicoes:
            registro = self.eleicoes[grupo]
            if registro["fim"] is None or t - registro["fim"] < 2:
                registro["mensagens"] += 1
                registro["participantes"].update((de, para))

    # ---------- rede de sobreposição ----------

    def vizinhos(self, id_no):
        if self._viz_versao != self.versao:
            self._viz = calcular_vizinhos(
                [n for n in self.nos.values() if n.vivo], self.cfg.vizinhos
            )
            self._viz_versao = self.versao
        return self._viz.get(id_no, [])

    # ---------- registro para o painel ----------

    def evento(self, texto, tipo="info"):
        self.eventos.append({"t": agora(), "texto": texto, "tipo": tipo})

    def eleicao_detectada(self, grupo, detector):
        registro = self.eleicoes.get(grupo)
        if registro is None:
            registro = self.eleicoes[grupo] = {
                "grupo": grupo, "queda": agora(), "deteccao": None, "detector": None,
                "fim": None, "vencedor": None, "capacidade": None, "mensagens": 0,
                "participantes": set(), "tamanho": None,
                "vivos": sum(1 for n in self.nos.values() if n.vivo),
            }
        if registro["deteccao"] is None:
            registro["deteccao"] = agora()
            registro["detector"] = detector
            espera = registro["deteccao"] - registro["queda"]
            self.evento(
                f"Nó {detector} percebeu que o superpar {grupo} caiu ({fmt(espera)} s depois) "
                f"e convocou eleição só no grupo de {grupo}.",
                "eleicao",
            )

    def eleicao_vencida(self, grupo, vencedor, capacidade):
        registro = self.eleicoes.get(grupo)
        if registro is None or registro["fim"] is not None:
            return
        registro["fim"] = agora()
        registro["vencedor"] = vencedor
        registro["capacidade"] = capacidade
        self.ultimas.append(registro)
        self.evento(
            f"Nó {vencedor} (capacidade {capacidade}) venceu a eleição do grupo {grupo} e é o "
            f"novo superpar, {fmt(registro['fim'] - registro['queda'])} s após a queda.",
            "eleito",
        )

    def estado(self, desde=0, gossip=False):
        vivos = [n for n in self.nos.values() if n.vivo]
        superpares = [n for n in vivos if n.papel == "superpar"]
        fichas = [n for n in vivos if n.ficha]
        raio = self.cfg.raio_repulsao(len(fichas))

        # Visão de "observador" (só para medir os requisitos de Lo et al.).
        latencias, sem_grupo = [], 0
        for n in vivos:
            if n.papel == "superpar":
                continue
            sp = self.nos.get(n.superpar) if n.superpar is not None else None
            if sp and sp.vivo and sp.papel == "superpar" and n.id in sp.clientes:
                latencias.append(self.latencia(n, sp) * 1000)
            else:
                sem_grupo += 1
        distancias_sp = [
            math.hypot(a.x - b.x, a.y - b.y)
            for i, a in enumerate(superpares) for b in superpares[i + 1:]
        ]
        votos = Counter(n.coordenador for n in superpares if n.coordenador is not None)
        coordenador = votos.most_common(1)[0][0] if votos else None

        mensagens = [
            m for m in self.mensagens
            if m[0] > desde and (gossip or m[3] != "FICHA")
        ][-500:]

        ultima = None
        if self.eleicoes:
            registro = max(self.eleicoes.values(), key=lambda r: r["queda"])
            ultima = {k: v for k, v in registro.items() if k != "participantes"}
            ultima["participantes"] = sorted(registro["participantes"])

        return {
            "agora": agora(),
            "config": self.cfg.como_dict(),
            "nos": [n.estado() for n in sorted(self.nos.values(), key=lambda n: n.id)],
            "vizinhos": sorted({tuple(sorted((a, b))) for a in self._todos_viz() for b in self.vizinhos(a)}),
            "mensagens": mensagens,
            "seq": self.seq_msg,
            "contadores": dict(self.contadores),
            "eventos": list(self.eventos)[-40:],
            "eleicao": ultima,
            "coordenador": coordenador,
            "metricas": {
                "vivos": len(vivos),
                "total": len(self.nos),
                "superpares": len(superpares),
                "fichas": len(fichas),
                "alvo": self.cfg.alvo(len(vivos)),
                "raio": raio,
                "latencia_media": sum(latencias) / len(latencias) if latencias else None,
                "latencia_max": max(latencias) if latencias else None,
                "menor_distancia_sp": min(distancias_sp) if distancias_sp else None,
                "maior_grupo": max((len(s.clientes) for s in superpares), default=0),
                "sem_grupo": sem_grupo,
            },
        }

    def _todos_viz(self):
        self.vizinhos(-1)  # garante o cálculo
        return list(self._viz)

    def zerar(self):
        self.contadores.clear()


# ---------- funções auxiliares ----------

def clamp(v, a, b):
    return max(a, min(b, float(v)))


def fmt(segundos):
    return f"{segundos:.1f}".replace(".", ",")


def espalhar_pontos(total):
    """Posições aleatórias, mas sem nós grudados um no outro."""
    margem = 40
    minimo = 0.6 * math.sqrt(LARGURA * ALTURA / total)
    pontos = []
    tentativas = 0
    while len(pontos) < total:
        x = random.uniform(margem, LARGURA - margem)
        y = random.uniform(margem, ALTURA - margem)
        tentativas += 1
        if tentativas > 20000 or all(math.hypot(x - a, y - b) >= minimo for a, b in pontos):
            pontos.append((round(x, 1), round(y, 1)))
            if tentativas > 20000:
                minimo *= 0.9
    return pontos


def calcular_vizinhos(vivos, k):
    """Cada nó se liga aos k mais próximos; depois ligamos os pedaços soltos, se houver."""
    viz = {n.id: set() for n in vivos}
    for a in vivos:
        perto = sorted((math.hypot(a.x - b.x, a.y - b.y), b.id) for b in vivos if b is not a)
        for _, b in perto[:k]:
            viz[a.id].add(b)
            viz[b].add(a.id)

    # Liga componentes desconexos pelo par de nós mais próximo (manutenção da sobreposição).
    pos = {n.id: (n.x, n.y) for n in vivos}
    while True:
        componentes = componentes_conexos(viz)
        if len(componentes) <= 1:
            break
        a_comp = componentes[0]
        resto = [i for c in componentes[1:] for i in c]
        _, a, b = min(
            (math.dist(pos[a], pos[b]), a, b) for a in a_comp for b in resto
        )
        viz[a].add(b)
        viz[b].add(a)
    return {i: sorted(v) for i, v in viz.items()}


def componentes_conexos(viz):
    vistos, componentes = set(), []
    for inicio in viz:
        if inicio in vistos:
            continue
        pilha, comp = [inicio], []
        vistos.add(inicio)
        while pilha:
            atual = pilha.pop()
            comp.append(atual)
            for v in viz[atual]:
                if v not in vistos:
                    vistos.add(v)
                    pilha.append(v)
        componentes.append(comp)
    return componentes
