"""Hospedeiro: o programa que roda em cada PC e mantém metade dos nós.

PC ímpar (Thiago): nós 1, 3, 5, ...
PC par  (colega):  nós 0, 2, 4, ...
"""

import asyncio
import os
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .no import No
from .rede import Rede

PARIDADE = os.environ.get("PARIDADE", "impar").strip().lower()
if PARIDADE not in ("impar", "par"):
    raise SystemExit("PARIDADE deve ser 'impar' ou 'par'")
NOME = os.environ.get("NOME_HOSPEDEIRO") or f"PC {PARIDADE}"
OUTRO_URL = os.environ.get("OUTRO_URL", "").strip().rstrip("/")
TOTAL_NOS = int(os.environ.get("TOTAL_NOS", "16"))

# Pasta do front (index.html, css, js). No Docker ela é montada em /frontend.
DIR_FRONTEND = Path(os.environ.get("DIR_FRONTEND") or Path(__file__).resolve().parents[2] / "frontend")

todos_ids = list(range(TOTAL_NOS))
rede = Rede(PARIDADE, OUTRO_URL)
rede.nos = {i: No(i, rede, todos_ids) for i in todos_ids if rede.e_local(i)}


@asynccontextmanager
async def ciclo_de_vida(app):
    print(f"{NOME}: nós {sorted(rede.nos)} | outro PC: {OUTRO_URL or '(nenhum)'}", flush=True)
    tarefas = [asyncio.create_task(no.heartbeat()) for no in rede.nos.values()]
    yield
    for t in tarefas:
        t.cancel()
    await rede.cliente.aclose()


app = FastAPI(title=f"Grandes Eleições - {NOME}", lifespan=ciclo_de_vida)


# ---------- comunicação entre os PCs ----------

class Mensagem(BaseModel):
    de: int
    para: int
    tipo: str


@app.post("/mensagem")
async def receber_mensagem(msg: Mensagem):
    no = rede.nos.get(msg.para)
    respondeu = no is not None and await no.receber(msg.de, msg.tipo)
    return {"respondeu": respondeu}


@app.get("/estado")
def estado():
    return {
        "nome": NOME,
        "paridade": PARIDADE,
        "nos": [no.estado() for no in rede.nos.values()],
        "contadores": dict(rede.contadores),
    }


# ---------- painel ----------

@app.get("/", include_in_schema=False)
def painel():
    index = DIR_FRONTEND / "index.html"
    if index.exists():
        return FileResponse(index)
    return HTMLResponse(
        "<h1>Grandes Eleições</h1><p>O painel ainda não foi feito (veja <code>frontend/README.md</code>).</p>"
        '<p>Enquanto isso, teste a API em <a href="/docs">/docs</a>.</p>'
    )


@app.get("/estado-geral")
async def estado_geral():
    """Junta o estado deste PC com o do outro, para o painel mostrar tudo."""
    pcs = [estado()]
    outro_ok = False
    if OUTRO_URL:
        try:
            resposta = await rede.cliente.get(f"{OUTRO_URL}/estado")
            pcs.append(resposta.json())
            outro_ok = True
        except Exception:
            pass

    nos = sorted((n for pc in pcs for n in pc["nos"]), key=lambda n: n["id"])
    contadores = Counter()
    for pc in pcs:
        contadores.update(pc["contadores"])

    # Líder atual = aquele que a maioria dos nós vivos aponta.
    vivos = [n for n in nos if n["vivo"]]
    votos = Counter(n["lider"] for n in vivos if n["lider"] is not None)
    lider_atual = votos.most_common(1)[0][0] if votos else None
    todos_concordam = bool(vivos) and all(n["lider"] == lider_atual for n in vivos)

    return {
        "total_nos": TOTAL_NOS,
        "pcs": [{"nome": pc["nome"], "paridade": pc["paridade"]} for pc in pcs],
        "outro_ok": outro_ok,
        "nos": nos,
        "lider_atual": lider_atual,
        "todos_concordam": todos_concordam,
        "contadores": contadores,
    }


async def repassar(caminho):
    """Manda a mesma ação para o outro PC."""
    if not OUTRO_URL:
        return
    try:
        await rede.cliente.post(f"{OUTRO_URL}{caminho}", params={"repassado": "true"})
    except Exception:
        raise HTTPException(502, "O outro PC não respondeu.")


@app.post("/nos/{id_no}/{acao}")
async def mudar_no(id_no: int, acao: str, repassado: bool = False):
    if acao not in ("derrubar", "reviver"):
        raise HTTPException(404, "Ação inválida.")
    no = rede.nos.get(id_no)
    if no is not None:
        no.derrubar() if acao == "derrubar" else no.reviver()
    elif not repassado and 0 <= id_no < TOTAL_NOS:
        await repassar(f"/nos/{id_no}/{acao}")  # o nó é do outro PC
    else:
        raise HTTPException(404, "Nó não existe.")
    return {"ok": True}


@app.post("/reviver-todos")
async def reviver_todos(repassado: bool = False):
    for no in rede.nos.values():
        no.reviver()
    if not repassado:
        await repassar("/reviver-todos")
    return {"ok": True}


@app.post("/zerar")
async def zerar(repassado: bool = False):
    rede.contadores.clear()
    if not repassado:
        await repassar("/zerar")
    return {"ok": True}


# Os outros arquivos do front (css, js, imagens). Fica por último para não esconder as rotas acima.
app.mount("/", StaticFiles(directory=DIR_FRONTEND, check_dir=False), name="frontend")
