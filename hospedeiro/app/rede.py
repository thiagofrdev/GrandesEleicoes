"""Entrega as mensagens entre os nós.

- Destino neste PC: chama o nó direto.
- Destino no outro PC: faz um POST /mensagem para o outro PC.

Também conta quantas mensagens de cada tipo este PC enviou.
"""

from collections import Counter

import httpx


class Rede:
    def __init__(self, paridade, outro_url):
        self.resto = 1 if paridade == "impar" else 0  # ímpar: IDs com resto 1
        self.outro_url = outro_url
        self.nos = {}  # id -> No (só os deste PC)
        self.contadores = Counter()
        # Até 20 conexões com o outro PC, reaproveitadas. Sem resposta em 5 s = nó morto.
        self.cliente = httpx.AsyncClient(timeout=5, limits=httpx.Limits(max_connections=20))

    def e_local(self, id_no):
        return id_no % 2 == self.resto

    def contar(self, tipo):
        self.contadores[tipo] += 1

    async def enviar(self, de, para, tipo):
        """Manda a mensagem e devolve True se o destino respondeu."""
        self.contar(tipo)

        if self.e_local(para):
            no = self.nos.get(para)
            return no is not None and await no.receber(de, tipo)

        try:
            resposta = await self.cliente.post(
                f"{self.outro_url}/mensagem", json={"de": de, "para": para, "tipo": tipo}
            )
            return resposta.json()["respondeu"]
        except Exception:
            return False  # o outro PC não respondeu: é como se o nó estivesse morto
