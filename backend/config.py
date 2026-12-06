"""Parâmetros da simulação.

Os três primeiros podem ser mudados por variáveis de ambiente antes de
iniciar (veja o docker-compose.yml); o resto fica fixo aqui.
"""

import math
import os

# Tamanho do "espaço geométrico" onde os nós ficam (o mesmo do grafo no painel).
LARGURA = 1000
ALTURA = 620

# TTL do gossip: com a deduplicação, na prática a notícia de uma ficha chega a todos.
TTL_GOSSIP = 12


class Config:
    def __init__(self):
        self.total_inicial = int(os.environ.get("TOTAL_NOS", "30"))
        # Requisito 3 de Lo et al.: porção predefinida de superpares (1 a cada 6 nós).
        self.proporcao = float(os.environ.get("PROPORCAO", str(1 / 6)))
        # Requisito 4: cada superpar atende no máximo este número de nós normais.
        self.limite = int(os.environ.get("LIMITE_CLIENTES", "8"))
        # Multiplicador da latência (1 = normal; 2 = tudo duas vezes mais lento).
        self.escala = 1.0

        self.vizinhos = 4            # ligações de cada nó na rede de sobreposição
        self.ms_por_px = 1.2         # latência: 1 px de distância = 1,2 ms
        self.heartbeat = 1.0         # s entre PINGs do nó normal ao seu superpar
        self.gossip = 1.5            # s entre anúncios de cada ficha
        self.tempo_estavel = 2.0     # s segurando a ficha parada para virar superpar
        self.limiar = 0.35           # força mínima para a ficha se mover

    def latencia(self, dist):
        """Latência (s) de uma mensagem entre dois nós a `dist` px de distância."""
        return (0.01 + dist * self.ms_por_px / 1000) * self.escala

    def validade(self):
        """Depois de quanto tempo sem notícias uma ficha é esquecida."""
        return 3 * self.gossip + 3 * self.escala + 1

    def alvo(self, n):
        """Quantos superpares deveria haver para n nós (requisitos 3 e 4)."""
        if n <= 0:
            return 0
        return max(1, math.ceil(n * self.proporcao), math.ceil(n / (self.limite + 1)))

    @staticmethod
    def raio_repulsao(num_fichas):
        """Distância até onde uma ficha empurra as outras: o espaço dividido entre as fichas."""
        return math.sqrt(LARGURA * ALTURA / max(num_fichas, 1))

    def como_dict(self):
        return {
            "proporcao": self.proporcao,
            "limite": self.limite,
            "escala": self.escala,
            "heartbeat": self.heartbeat,
            "gossip": self.gossip,
            "tempo_estavel": self.tempo_estavel,
            "limiar": self.limiar,
            "largura": LARGURA,
            "altura": ALTURA,
        }
