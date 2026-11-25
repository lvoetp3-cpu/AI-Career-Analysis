FROM python:3.12-slim-bookworm

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY requirements.txt .
RUN --mount=type=secret,id=pip_ca \
    if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi \
    && python -m pip install --no-cache-dir -r requirements.txt

RUN useradd --uid 10001 --no-create-home career
COPY --chown=career:career backend/app/ backend/app/
COPY --chown=career:career frontend/ frontend/
COPY --chown=career:career scripts/start_railway.py scripts/start_railway.py

USER career
CMD ["python", "scripts/start_railway.py"]
