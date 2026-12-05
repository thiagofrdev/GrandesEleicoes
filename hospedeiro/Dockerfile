# Imagem só com o Python e as bibliotecas. O código (pasta app/) entra pelo
# volume do docker-compose: assim o build não precisa copiar arquivos da pasta
# do OneDrive (o Docker no Windows não consegue copiá-los).
FROM python:3.10-slim
ENV PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir fastapi==0.141.1 "uvicorn[standard]==0.54.0" httpx==0.28.1

WORKDIR /app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--log-level", "warning"]
