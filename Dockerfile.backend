FROM python:3.12-alpine

WORKDIR /app
RUN adduser -D -h /app app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

COPY docker-entrypoint.sh /docker-entrypoint.sh
RUN chmod +x /docker-entrypoint.sh

COPY apps/api/requirements.txt ./requirements.txt
COPY apps/api/requirements-dev.txt ./requirements-dev.txt

RUN pip install --no-cache-dir -r requirements-dev.txt

USER app

ENTRYPOINT [ "/docker-entrypoint.sh" ]
