FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

RUN groupadd --system tomato && \
    useradd --system --gid tomato --no-create-home tomato

COPY --chown=tomato:tomato app ./app

COPY --chown=tomato:tomato alembic.ini .
COPY --chown=tomato:tomato migrations ./migrations
COPY --chown=tomato:tomato scripts ./scripts

USER tomato

EXPOSE 8000

CMD ["python", "-m", "uvicorn", "app.main:app", \
     "--host", "0.0.0.0", "--port", "8000"]
