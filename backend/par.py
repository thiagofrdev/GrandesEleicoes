"""Ligação entre os dois PCs (quando a simulação roda dividida).

O PC 1 espera o PC 2 na porta 9000. O PC 2 se conecta a ele (variável PAR com
o IP do PC 1). Pela mesma conexão TCP passam, uma por linha, em JSON:

  msg      mensagem de um nó para um nó do outro PC (com resposta)
  estado   a cada 0,25 s, o estado dos meus nós, para o painel do outro PC
  montar   a rede nova, quando alguém clica em Reiniciar
  acao     derrubar, reviver, mover, adicionar, zerar ou mudar parâmetros
           de um nó que pertence ao outro PC

Se a conexão cai, os nós do outro PC passam a aparecer como derrubados.
"""

import asyncio
import itertools
import json

LIMITE_LINHA = 16 * 1024 * 1024
INTERVALO_ESTADO = 0.25


class Ligacao:
    def __init__(self, rede, porta, endereco_par=None):
        self.rede = rede
        self.porta = porta
        self.endereco_par = endereco_par   # só o PC 2 tem: é ele quem conecta
        self.writer = None
        self.remoto = None                 # "ip:porta" do outro PC
        self.pendentes = {}
        self.ids = itertools.count(1)

    @property
    def conectado(self):
        return self.writer is not None

    async def iniciar(self):
        if self.endereco_par:
            asyncio.create_task(self._conectar_sempre())
        else:
            await asyncio.start_server(self._aceitar, "0.0.0.0", self.porta, limit=LIMITE_LINHA)
            print(f"[PC 1] Esperando o PC 2 na porta {self.porta}.", flush=True)
        asyncio.create_task(self._enviar_estado_sempre())

    # ---------- conexão ----------

    async def _conectar_sempre(self):
        avisou = False
        while True:
            try:
                reader, writer = await asyncio.open_connection(self.endereco_par, self.porta, limit=LIMITE_LINHA)
            except OSError:
                if not avisou:
                    print(f"[PC 2] Tentando conectar ao PC 1 em {self.endereco_par}:{self.porta}...", flush=True)
                    avisou = True
                await asyncio.sleep(2)
                continue
            avisou = False
            await self._sessao(reader, writer)
            await asyncio.sleep(2)

    async def _aceitar(self, reader, writer):
        if self.conectado:  # só um PC 2 por vez: o novo substitui o antigo
            self.writer.close()
        await self._sessao(reader, writer)

    async def _sessao(self, reader, writer):
        endereco = writer.get_extra_info("peername")
        self.writer = writer
        self.remoto = f"{endereco[0]}:{endereco[1]}" if endereco else "?"
        self.rede.par_conectou(self.remoto)
        try:
            while True:
                linha = await reader.readline()
                if not linha:
                    break
                try:
                    pacote = json.loads(linha)
                except ValueError:
                    continue
                if pacote.get("op") == "resp":
                    futuro = self.pendentes.pop(pacote.get("id"), None)
                    if futuro and not futuro.done():
                        futuro.set_result(pacote)
                    continue
                try:
                    resposta = self.rede.tratar_par(pacote)
                except Exception as erro:  # um pacote ruim não derruba a ligação
                    print(f"Erro tratando pacote do outro PC: {erro!r}", flush=True)
                    resposta = None
                if "id" in pacote:
                    self._mandar({"op": "resp", "id": pacote["id"], **(resposta or {})})
        except (ConnectionError, asyncio.IncompleteReadError, ValueError):
            pass
        finally:
            if self.writer is writer:
                self.writer = None
                for futuro in self.pendentes.values():
                    if not futuro.done():
                        futuro.set_result(None)
                self.pendentes.clear()
                self.rede.par_caiu()
            writer.close()

    # ---------- envio ----------

    def _mandar(self, pacote):
        if self.writer is None:
            return False
        try:
            self.writer.write(json.dumps(pacote, ensure_ascii=False).encode() + b"\n")
            return True
        except (ConnectionError, RuntimeError):
            return False

    def avisar(self, pacote):
        """Manda sem esperar resposta."""
        return self._mandar(pacote)

    async def pedir(self, pacote, espera=5.0):
        """Manda e espera a resposta. Devolve None se o outro PC não respondeu."""
        if self.writer is None:
            return None
        id_pacote = next(self.ids)
        futuro = asyncio.get_running_loop().create_future()
        self.pendentes[id_pacote] = futuro
        if not self._mandar({**pacote, "id": id_pacote}):
            self.pendentes.pop(id_pacote, None)
            return None
        try:
            return await asyncio.wait_for(futuro, espera)
        except asyncio.TimeoutError:
            self.pendentes.pop(id_pacote, None)
            return None

    async def _enviar_estado_sempre(self):
        while True:
            await asyncio.sleep(INTERVALO_ESTADO)
            if self.writer is None:
                continue
            self._mandar(self.rede.pacote_estado())
            try:
                await self.writer.drain()
            except (ConnectionError, AttributeError):
                pass
