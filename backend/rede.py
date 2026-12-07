"""A rede: entrega as mensagens entre os nós e guarda o que o painel mostra.

Ela faz o papel do "mundo físico":
- a latência de cada mensagem é proporcional à distância entre os nós
  (o espaço geométrico do texto: distância = latência);
- nó derrubado não responde (quem perguntou espera um timeout);
- mantém a rede de sobreposição (cada nó ligado aos vizinhos mais próximos).

Nenhum nó lê o estado de outro: tudo passa por perguntar()/enviar().
O que está aqui de "visão global" (métricas, eventos, contadores) é só para o painel.

Em dois PCs (veja par.py), cada PC roda os seus nós. Os nós do outro PC aparecem
aqui como "Remoto": uma cópia do estado deles, só para o painel e para as
coordenadas (o GPS). Mensagem para um nó do outro PC vai pela rede de verdade.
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


class Remoto:
    """Um nó que roda no outro PC. Aqui só fica a última cópia do estado dele."""

    def __init__(self, dados):
        self.atualizar(dados)

    def atualizar(self, dados):
        self.dados = dados
        self.id = dados["id"]
        self.x, self.y = dados["x"], dados["y"]
        self.vivo = dados["vivo"]
        self.papel = dados["papel"]
        self.ficha = dados["ficha"]
        self.superpar = dados["superpar"]
        self.clientes = dados["clientes"]
        self.coordenador = dados["coordenador"]
        self.capacidade = dados.get("cap")

    def estado(self):
        return self.dados

    def parar(self):
        pass


class Rede:
    def __init__(self, pc=1):
        self.cfg = Config()
        self.pc = pc              # 1 ou 2: em qual PC este processo roda
        self.ligacao = None       # par.Ligacao, quando roda em dois PCs
        self.dividida = False     # True quando os nós estão repartidos entre os dois PCs
        self.dono = {}            # id do nó -> PC onde ele roda
        self.nos = {}
        self.contadores = Counter()
        self.contadores_par = {}
        self.mensagens = deque(maxlen=4000)  # (seq, de, para, tipo, t0, t1)
        self.seq_msg = 0
        self.eventos = deque(maxlen=80)
        self.eleicoes = {}        # grupo (id do superpar que caiu) -> registro
        self.eleicoes_par = {}    # o mesmo, visto pelo outro PC
        self.ultimas = deque(maxlen=8)
        self.prox_ficha = 1
        self.passo_ficha = 1
        self.versao = 0           # muda quando a topologia muda
        self._viz_versao = -1
        self._viz = {}
        self.tarefas = set()
        self.saida_msgs = []      # o que ainda não mandei para o painel do outro PC
        self.saida_eventos = []

    @property
    def conectado(self):
        return self.ligacao is not None and self.ligacao.conectado

    @property
    def outro_pc(self):
        return 2 if self.pc == 1 else 1

    def local(self, id_no):
        return self.dono.get(id_no, self.pc) == self.pc

    def pc_por_posicao(self, x):
        """Na rede dividida, a metade esquerda do mapa roda no PC 1 e a direita no PC 2."""
        return 1 if x < LARGURA / 2 else 2

    # ---------- criação ----------

    def iniciar(self, total=None):
        """Sorteia uma rede nova. Se o outro PC está conectado, ela é dividida entre os dois."""
        total = max(4, min(int(total or self.cfg.total_inicial), 120))
        dividida = self.conectado
        posicoes = espalhar_pontos(total)
        chaves = random.sample(range(256), total) if total <= 256 else list(range(total))
        nos = [
            {"id": i, "x": x, "y": y, "chave": chaves[i], "cap": random.randint(1, 9),
             "pc": self.pc_por_posicao(x) if dividida else self.pc}
            for i, (x, y) in enumerate(posicoes)
        ]
        # Como no texto: N fichas distribuídas por N nós escolhidos aleatoriamente.
        alvo = self.cfg.alvo(total)
        passo = 2 if dividida else 1
        primeiro = self.pc if dividida else 1
        fichas = {
            str(i): f"F{primeiro + passo * k}"
            for k, i in enumerate(random.sample(range(total), alvo))
        }
        layout = {"total": total, "nos": nos, "fichas": fichas, "dividida": dividida,
                  "cfg": {"proporcao": self.cfg.proporcao, "limite": self.cfg.limite,
                          "escala": self.cfg.escala}}
        self.montar(layout)
        if dividida:
            self.ligacao.avisar({"op": "montar", "layout": layout})

    def montar(self, layout):
        """Cria os nós de uma rede sorteada (aqui ou no outro PC)."""
        for no in self.nos.values():
            no.parar()
        self.nos = {}
        self.dono = {}
        self.contadores.clear()
        self.contadores_par = {}
        self.mensagens.clear()
        self.eventos.clear()
        self.eleicoes.clear()
        self.eleicoes_par = {}
        self.ultimas.clear()
        self.saida_msgs.clear()
        self.saida_eventos.clear()
        self.dividida = layout["dividida"]
        self.cfg.total_inicial = layout["total"]
        for chave, valor in layout.get("cfg", {}).items():
            setattr(self.cfg, chave, valor)

        self.passo_ficha = 2 if self.dividida else 1
        self.prox_ficha = self.pc if self.dividida else 1
        for nome in layout["fichas"].values():
            n = int(nome[1:])
            if n % self.passo_ficha == self.prox_ficha % self.passo_ficha:
                self.prox_ficha = max(self.prox_ficha, n + self.passo_ficha)

        for d in layout["nos"]:
            self.dono[d["id"]] = d["pc"]
            if d["pc"] == self.pc:
                self.nos[d["id"]] = No(d["id"], d["x"], d["y"], self, chave=d["chave"], capacidade=d["cap"])
            else:
                self.nos[d["id"]] = Remoto({
                    "id": d["id"], "x": d["x"], "y": d["y"], "cap": d["cap"], "chave": d["chave"],
                    "vivo": True, "papel": "normal", "ficha": None, "ficha_desde": 0.0,
                    "superpar": None, "clientes": [], "coordenador": None, "em_eleicao": None,
                    "forca": [0.0, 0.0],
                })
        self.versao += 1

        meus = [no for no in self.nos.values() if isinstance(no, No)]
        for id_texto, nome in layout["fichas"].items():
            no = self.nos[int(id_texto)]
            if isinstance(no, No):
                no.receber_ficha(nome)
        total, alvo = len(self.nos), len(layout["fichas"])
        if self.dividida:
            self.evento(
                f"Rede iniciada com {total} nós divididos entre os dois PCs: {len(meus)} rodam neste "
                f"PC e {total - len(meus)} no PC {self.outro_pc}. {alvo} fichas distribuídas ao acaso.",
                "info",
            )
        else:
            self.evento(f"Rede iniciada com {total} nós e {alvo} fichas distribuídas ao acaso.", "info")
        for no in meus:
            no.iniciar()

    def novo_id_ficha(self):
        # Na rede dividida o PC 1 usa números ímpares e o PC 2 pares: nunca repetem.
        n = self.prox_ficha
        self.prox_ficha += self.passo_ficha
        return f"F{n}"

    def adicionar(self, x, y):
        x, y = clamp(x, 10, LARGURA - 10), clamp(y, 10, ALTURA - 10)
        dono = self.pc_por_posicao(x) if self.dividida and self.conectado else self.pc
        if dono != self.pc:
            self.ligacao.avisar({"op": "acao", "acao": "adicionar", "x": x, "y": y})
            return None
        novo_id = max(self.nos, default=-1) + 1
        if self.dividida:
            while novo_id % 2 != self.pc % 2:  # PC 1 cria ids pares e PC 2 ímpares: nunca repetem
                novo_id += 1
        usadas = {n.dados["chave"] if isinstance(n, Remoto) else n.chave for n in self.nos.values()}
        livres = [c for c in range(256) if c not in usadas]
        no = No(novo_id, x, y, self, chave=random.choice(livres) if livres else novo_id)
        self.nos[novo_id] = no
        self.dono[novo_id] = self.pc
        self.versao += 1
        no.iniciar()
        self.evento(f"Nó {novo_id} entrou na rede (capacidade {no.capacidade}).", "info")
        return no

    # ---------- ações do painel ----------

    def derrubar(self, id_no):
        if not self.local(id_no):
            self.ligacao and self.ligacao.avisar({"op": "acao", "acao": "derrubar", "id": id_no})
            return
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
        if not self.local(id_no):
            self.ligacao and self.ligacao.avisar({"op": "acao", "acao": "reviver", "id": id_no})
            return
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
        if not self.local(id_no) and self.ligacao:
            self.ligacao.avisar({"op": "acao", "acao": "mover", "id": id_no, "x": no.x, "y": no.y})

    def configurar(self, corpo, propagar=True):
        cfg = self.cfg
        if "proporcao" in corpo:
            cfg.proporcao = min(max(float(corpo["proporcao"]), 0.05), 0.5)
        if "limite" in corpo:
            cfg.limite = min(max(int(corpo["limite"]), 2), 30)
        if "escala" in corpo:
            cfg.escala = min(max(float(corpo["escala"]), 0.2), 10.0)
        if propagar:
            self.evento(
                f"Parâmetros: 1 superpar a cada {1 / cfg.proporcao:.0f} nós, "
                f"limite de {cfg.limite} nós por superpar, latência ×{cfg.escala:g}.",
                "info",
            )
            if self.conectado:
                self.ligacao.avisar({"op": "acao", "acao": "config", "corpo": corpo})

    def zerar(self, propagar=True):
        self.contadores.clear()
        self.contadores_par = {}
        if propagar and self.conectado:
            self.ligacao.avisar({"op": "acao", "acao": "zerar"})

    # ---------- entrega de mensagens ----------

    def latencia(self, a, b):
        return self.cfg.latencia(math.hypot(a.x - b.x, a.y - b.y))

    async def perguntar(self, de, para, tipo, dados=None, quer_resposta=True):
        """Manda a mensagem e espera a resposta. Devolve None se o destino não respondeu."""
        origem, destino = self.nos.get(de), self.nos.get(para)
        if origem is None or destino is None or not origem.vivo:
            return None
        dados = dados or {}
        lat = self.latencia(origem, destino)
        self._registrar(de, para, tipo, lat, dados)
        await asyncio.sleep(lat)

        if isinstance(destino, Remoto):
            # O destino roda no outro PC: a mensagem vai pela rede de verdade.
            pacote = {"op": "msg", "de": de, "para": para, "tipo": tipo, "dados": dados}
            if not quer_resposta:
                if self.conectado:
                    self.ligacao.avisar(pacote)
                return None
            volta = await self.ligacao.pedir(pacote) if self.conectado else None
            if volta is None or volta.get("morto"):
                await asyncio.sleep(lat + 0.3 * self.cfg.escala)
                return None
            resposta = volta.get("r")
        else:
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
        tarefa = asyncio.create_task(self.perguntar(de, para, tipo, dados, quer_resposta=False))
        self.tarefas.add(tarefa)
        tarefa.add_done_callback(self.tarefas.discard)

    def _registrar(self, de, para, tipo, lat, dados):
        self.contadores[tipo] += 1
        self.seq_msg += 1
        t = agora()
        self.mensagens.append((self.seq_msg, de, para, tipo, t, t + lat))
        if self.conectado:
            self.saida_msgs.append((de, para, tipo, t, t + lat))
        grupo = dados.get("grupo") if isinstance(dados, dict) else None
        if tipo in TIPOS_ELEICAO and grupo in self.eleicoes:
            registro = self.eleicoes[grupo]
            if registro["fim"] is None or t - registro["fim"] < 2:
                registro["mensagens"] += 1
                registro["participantes"].update((de, para))

    # ---------- conversa com o outro PC (par.py) ----------

    def par_conectou(self, endereco):
        self.evento(f"PC {self.outro_pc} conectado ({endereco}).", "info")
        if self.pc == 1:
            self.iniciar(self.cfg.total_inicial)  # divide a rede entre os dois PCs

    def par_caiu(self):
        caidos = 0
        for no in self.nos.values():
            if isinstance(no, Remoto) and no.vivo:
                no.atualizar({**no.dados, "vivo": False, "papel": "normal", "ficha": None,
                              "clientes": [], "em_eleicao": None})
                caidos += 1
        self.versao += 1
        self.evento(
            f"PC {self.outro_pc} desconectou: os {caidos} nós que rodavam nele caíram.", "queda"
        )

    def tratar_par(self, p):
        op = p.get("op")
        if op == "msg":
            no = self.nos.get(p["para"])
            if no is None or isinstance(no, Remoto) or not no.vivo:
                return {"morto": True}
            return {"morto": False, "r": no.receber(p["de"], p["tipo"], p["dados"])}
        if op == "estado":
            self._receber_estado(p)
        elif op == "montar":
            self.montar(p["layout"])
        elif op == "acao":
            acao = p["acao"]
            if acao == "derrubar" and p["id"] in self.nos:
                self.derrubar(p["id"])
            elif acao == "reviver" and p["id"] in self.nos:
                self.reviver(p["id"])
            elif acao == "mover" and p["id"] in self.nos:
                self.mover(p["id"], p["x"], p["y"])
            elif acao == "adicionar":
                self.adicionar(p["x"], p["y"])
            elif acao == "zerar":
                self.zerar(propagar=False)
            elif acao == "config":
                self.configurar(p["corpo"], propagar=False)
        return None

    def pacote_estado(self):
        """O que o painel do outro PC precisa saber dos meus nós."""
        meus = [no.estado() for no in self.nos.values() if isinstance(no, No)]
        eleicoes = sorted(self.eleicoes.values(), key=lambda r: r["queda"])[-5:]
        pacote = {
            "op": "estado",
            "agora": agora(),
            "nos": meus,
            "msgs": self.saida_msgs,
            "eventos": self.saida_eventos,
            "contadores": dict(self.contadores),
            "eleicoes": [{**r, "participantes": sorted(r["participantes"])} for r in eleicoes],
        }
        self.saida_msgs, self.saida_eventos = [], []
        return pacote

    def _receber_estado(self, p):
        desvio = agora() - p["agora"]  # diferença entre os relógios dos dois PCs
        mudou = False
        for d in p["nos"]:
            atual = self.nos.get(d["id"])
            if atual is None:
                self.nos[d["id"]] = Remoto(d)
                self.dono[d["id"]] = self.outro_pc
                mudou = True
            elif isinstance(atual, Remoto):
                if (atual.x, atual.y, atual.vivo) != (d["x"], d["y"], d["vivo"]):
                    mudou = True
                atual.atualizar(d)
        if mudou:
            self.versao += 1
        for de, para, tipo, t0, t1 in p["msgs"]:
            self.seq_msg += 1
            self.mensagens.append((self.seq_msg, de, para, tipo, t0 + desvio, t1 + desvio))
        for e in p["eventos"]:
            self.eventos.append({**e, "t": e["t"] + desvio})
        self.contadores_par = p["contadores"]
        self.eleicoes_par = {
            r["grupo"]: {**r, **{k: r[k] + desvio for k in ("queda", "deteccao", "fim") if r.get(k)}}
            for r in p["eleicoes"]
        }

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
        e = {"t": agora(), "texto": texto, "tipo": tipo, "pc": self.pc}
        self.eventos.append(e)
        if self.conectado:
            self.saida_eventos.append(e)
        if self.ligacao is not None:  # rodando em dois PCs: o terminal mostra o que acontece aqui
            print(f"[PC {self.pc} {time.strftime('%H:%M:%S')}] {texto}", flush=True)

    def _atual(self, registro):
        """Um registro de eleição ainda vale se ela não acabou ou acabou agora há pouco."""
        return registro if registro and (registro.get("fim") is None or agora() - registro["fim"] < 5) else None

    def eleicao_detectada(self, grupo, detector):
        registro = self._atual(self.eleicoes.get(grupo))
        if registro is None:
            # O superpar pode ter caído no outro PC: a hora da queda vem de lá.
            queda = (self._atual(self.eleicoes_par.get(grupo)) or {}).get("queda") or agora()
            registro = self.eleicoes[grupo] = {
                "grupo": grupo, "queda": queda, "deteccao": None, "detector": None,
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
        if self.dividida and self._atual(registro) is None:
            # Quem percebeu a queda roda no outro PC: registro a vitória aqui também.
            par = self._atual(self.eleicoes_par.get(grupo)) or {}
            registro = self.eleicoes[grupo] = {
                "grupo": grupo, "queda": par.get("queda") or agora(),
                "deteccao": None, "detector": None, "fim": None, "vencedor": None,
                "capacidade": None, "mensagens": 0, "participantes": set(), "tamanho": None,
                "vivos": sum(1 for n in self.nos.values() if n.vivo),
            }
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

    def ultima_eleicao(self):
        """A eleição mais recente, juntando o que cada PC viu dela."""
        grupos = set(self.eleicoes) | set(self.eleicoes_par)
        if not grupos:
            return None
        juntas = []
        for g in grupos:
            partes = [r for r in (self.eleicoes.get(g), self.eleicoes_par.get(g)) if r]
            # O mesmo superpar pode ter caído antes: junta só o que é desta queda.
            recente = max(r["queda"] for r in partes)
            partes = [r for r in partes if r["queda"] >= recente - 15]
            def menor(campo):
                valores = [r[campo] for r in partes if r.get(campo) is not None]
                return min(valores) if valores else None
            com_fim = [r for r in partes if r.get("fim") is not None]
            com_det = sorted((r for r in partes if r.get("deteccao") is not None), key=lambda r: r["deteccao"])
            juntas.append({
                "grupo": g,
                "queda": menor("queda"),
                "deteccao": menor("deteccao"),
                "detector": com_det[0]["detector"] if com_det else None,
                "fim": menor("fim"),
                "vencedor": com_fim[0]["vencedor"] if com_fim else None,
                "capacidade": com_fim[0]["capacidade"] if com_fim else None,
                "mensagens": sum(r["mensagens"] for r in partes),
                "tamanho": next((r["tamanho"] for r in partes if r.get("tamanho") is not None), None),
                "vivos": max(r["vivos"] for r in partes),
                "participantes": sorted({i for r in partes for i in r["participantes"]}),
            })
        return max(juntas, key=lambda r: r["queda"])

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

        contadores = Counter(self.contadores)
        contadores.update(self.contadores_par)
        por_pc = Counter(self.dono.get(i, self.pc) for i in self.nos)

        return {
            "agora": agora(),
            "config": self.cfg.como_dict(),
            "nos": [
                {**n.estado(), "pc": self.dono.get(n.id, self.pc)}
                for n in sorted(self.nos.values(), key=lambda n: n.id)
            ],
            "vizinhos": sorted({tuple(sorted((a, b))) for a in self._todos_viz() for b in self.vizinhos(a)}),
            "mensagens": mensagens,
            "seq": self.seq_msg,
            "contadores": dict(contadores),
            "eventos": sorted(self.eventos, key=lambda e: e["t"])[-40:],
            "eleicao": self.ultima_eleicao(),
            "coordenador": coordenador,
            "pc": self.pc,
            "par": {
                "ativo": self.ligacao is not None,
                "conectado": self.conectado,
                "dividida": self.dividida,
                "endereco": self.ligacao.remoto if self.conectado else None,
                "nos_por_pc": {str(k): v for k, v in sorted(por_pc.items())},
            },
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
