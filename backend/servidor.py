"""Servidor do Grandes Eleições: roda a simulação e serve o painel.

Só usa a biblioteca padrão do Python (3.10 ou mais novo): não precisa de pip.

    python backend/servidor.py            # abre em http://localhost:8000
    PORTA=9000 python backend/servidor.py # outra porta
"""

import asyncio
import json
import mimetypes
import os
import sys
from pathlib import Path
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parent))

from rede import Rede  # noqa: E402

PORTA = int(os.environ.get("PORTA", "8000"))
HOST = os.environ.get("HOST", "0.0.0.0")
DIR_FRONTEND = Path(
    os.environ.get("DIR_FRONTEND") or Path(__file__).resolve().parents[1] / "frontend"
).resolve()

rede = Rede()


class ErroHttp(Exception):
    def __init__(self, status, mensagem):
        self.status = status
        self.mensagem = mensagem


def no_existente(id_texto):
    try:
        id_no = int(id_texto)
    except ValueError:
        raise ErroHttp(404, "Nó não existe.")
    if id_no not in rede.nos:
        raise ErroHttp(404, "Nó não existe.")
    return id_no


def rotear(metodo, caminho, query, corpo):
    """Devolve (status, objeto JSON) ou (status, (bytes, content-type)) para arquivos."""
    partes = [p for p in caminho.split("/") if p]

    if metodo == "GET" and caminho == "/estado":
        desde = int(query.get("desde", ["0"])[0] or 0)
        gossip = query.get("gossip", ["0"])[0] == "1"
        return 200, rede.estado(desde, gossip)

    if metodo == "POST":
        if partes[:1] == ["nos"] and len(partes) == 3:
            id_no = no_existente(partes[1])
            acao = partes[2]
            if acao == "derrubar":
                rede.derrubar(id_no)
            elif acao == "reviver":
                rede.reviver(id_no)
            elif acao == "mover":
                rede.mover(id_no, corpo.get("x", 0), corpo.get("y", 0))
            else:
                raise ErroHttp(404, "Ação inválida.")
            return 200, {"ok": True}
        if caminho == "/nos":
            no = rede.adicionar(corpo.get("x", 500), corpo.get("y", 300))
            return 200, {"ok": True, "id": no.id}
        if caminho == "/derrubar":
            for i in corpo.get("ids", []):
                rede.derrubar(no_existente(str(i)))
            return 200, {"ok": True}
        if caminho == "/reviver":
            for i in corpo.get("ids", []):
                rede.reviver(no_existente(str(i)))
            return 200, {"ok": True}
        if caminho == "/reviver-todos":
            for i in list(rede.nos):
                rede.reviver(i)
            return 200, {"ok": True}
        if caminho == "/zerar":
            rede.zerar()
            return 200, {"ok": True}
        if caminho == "/reiniciar":
            rede.iniciar(corpo.get("total"))
            return 200, {"ok": True}
        if caminho == "/config":
            cfg = rede.cfg
            if "proporcao" in corpo:
                cfg.proporcao = min(max(float(corpo["proporcao"]), 0.05), 0.5)
            if "limite" in corpo:
                cfg.limite = min(max(int(corpo["limite"]), 2), 30)
            if "escala" in corpo:
                cfg.escala = min(max(float(corpo["escala"]), 0.2), 4.0)
            rede.evento(
                f"Parâmetros: 1 superpar a cada {1 / cfg.proporcao:.0f} nós, "
                f"limite de {cfg.limite} nós por superpar, latência ×{cfg.escala:g}.",
                "info",
            )
            return 200, {"ok": True}

    if metodo == "GET":
        return 200, arquivo_estatico(caminho)

    raise ErroHttp(404, "Rota não encontrada.")


def arquivo_estatico(caminho):
    if caminho in ("", "/"):
        caminho = "/index.html"
    alvo = (DIR_FRONTEND / caminho.lstrip("/")).resolve()
    if DIR_FRONTEND not in alvo.parents or not alvo.is_file():
        raise ErroHttp(404, "Arquivo não encontrado.")
    tipo = mimetypes.guess_type(alvo.name)[0] or "application/octet-stream"
    if tipo.startswith("text/") or tipo in ("application/javascript",):
        tipo += "; charset=utf-8"
    return alvo.read_bytes(), tipo


async def tratar(reader, writer):
    try:
        linha = await reader.readline()
        if not linha:
            return
        metodo, alvo, _ = linha.decode("latin-1").split(" ", 2)
        tamanho = 0
        while True:
            cabecalho = await reader.readline()
            if cabecalho in (b"\r\n", b"\n", b""):
                break
            nome, _, valor = cabecalho.decode("latin-1").partition(":")
            if nome.strip().lower() == "content-length":
                tamanho = int(valor.strip())
        bruto = await reader.readexactly(tamanho) if tamanho else b""
        caminho, _, query = alvo.partition("?")
        try:
            corpo = json.loads(bruto) if bruto.strip() else {}
            status, resultado = rotear(metodo.upper(), caminho, parse_qs(query), corpo)
        except ErroHttp as e:
            status, resultado = e.status, {"detail": e.mensagem}
        except (ValueError, KeyError, TypeError) as e:
            status, resultado = 400, {"detail": f"Requisição inválida: {e}"}

        if isinstance(resultado, tuple):
            dados, tipo = resultado
        else:
            dados, tipo = json.dumps(resultado, ensure_ascii=False).encode(), "application/json; charset=utf-8"
        frase = {200: "OK", 400: "Bad Request", 404: "Not Found"}.get(status, "Erro")
        writer.write(
            f"HTTP/1.1 {status} {frase}\r\nContent-Type: {tipo}\r\nContent-Length: {len(dados)}\r\n"
            f"Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + dados
        )
        await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError, ValueError):
        pass
    finally:
        writer.close()


async def principal():
    rede.iniciar()
    servidor = await asyncio.start_server(tratar, HOST, PORTA)
    print(f"Grandes Eleições rodando: abra http://localhost:{PORTA}", flush=True)
    async with servidor:
        await servidor.serve_forever()


if __name__ == "__main__":
    try:
        asyncio.run(principal())
    except KeyboardInterrupt:
        print("\nEncerrado.")
