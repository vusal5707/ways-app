# 1) фронтенд
FROM node:22-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# 2) сервер
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
# ffmpeg — нарезка и склейка роликов; шрифты с кириллицей — для субтитров (список в app/style.py FONTS)
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg fonts-dejavu-core \
    fonts-montserrat fonts-roboto-unhinted fonts-open-sans fonts-paratype fonts-bebas-neue fonts-comfortaa \
    && rm -rf /var/lib/apt/lists/*
RUN useradd -u 10001 -m app
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/ ./
COPY --from=frontend /src/dist /app/frontend/dist
RUN mkdir -p /app/media /app/state && chown -R app:app /app/media /app/state
USER app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
