"""Eleição no grupo que perdeu o superpar (a parte principal do trabalho).

Quando um superpar cai, SÓ os nós do grupo dele fazem eleição: um Valentão
entre eles pela aptidão (maior capacidade; empate pelo ID). O vencedor herda
a ficha do superpar que caiu e vira o novo superpar. O resto da rede não
troca nenhuma mensagem de eleição.

Mensagens: ELEICAO / OK / NAO e NOVO_SUPERPAR / CIENTE.
"""

import asyncio
from time import time as agora


class EleicaoGrupo:
    """Parte do nó (a classe No em no.py junta todas as partes)."""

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

    # ---------- mensagens recebidas ----------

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
