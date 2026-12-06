# Só o Python: o projeto não usa nenhuma biblioteca de fora.
# O código entra pelo volume do docker-compose (o Docker no Windows não
# consegue copiar arquivos de pastas do OneDrive durante o build).
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1
WORKDIR /app
EXPOSE 8000
CMD ["python", "backend/servidor.py"]
