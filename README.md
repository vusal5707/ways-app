# Ways App

Сервис для генерации роликов через Higgsfield с ИИ‑помощником (Claude, GPT, Gemini), библиотекой, бюджетом и админкой.

Этап 1: вход владельца, каталог моделей Higgsfield (форма строится по схеме модели), помощник промптов, очередь генераций, библиотека, учёт расходов и лимиты, «Стоп всё», админка (ключи с проверкой, модели ИИ, бюджет, каталог и цены, состояние, обновление в один клик).

## Стек

- Backend: FastAPI, SQLAlchemy (async) + PostgreSQL, Alembic, отдельный воркер.
- Frontend: React + TypeScript + Vite + Tailwind.
- Видео хранятся на диске сервера (том `media`).
- Docker Compose: `db`, `migrate`, `web`, `worker`, `updater`.

## Сервер

Минимум: 2 vCPU, 4 ГБ RAM, 80 ГБ NVMe, Ubuntu 24.04, Docker с compose‑плагином, домен с HTTPS (nginx или Caddy перед портом 8010).

## Установка

```bash
git clone https://github.com/vusal5707/ways-app /opt/ways-app
cd /opt/ways-app
cp .env.example .env
nano .env            # SECRET_KEY, OWNER_EMAIL, OWNER_PASSWORD, PUBLIC_BASE_URL, POSTGRES_PASSWORD
docker compose up -d --build
```

Сайт слушает `127.0.0.1:8010` (порт меняется через `WEB_PORT`). Пример nginx:

```nginx
server {
  server_name ways.example.com;
  client_max_body_size 250m;
  location / {
    proxy_pass http://127.0.0.1:8010;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
}
```

`PUBLIC_BASE_URL` должен быть внешним https‑адресом: по нему Higgsfield скачивает загруженные кадры.

## На одном сервере с CyberWays

Можно. Проекты не мешают друг другу: свои контейнеры (`name: ways`), своя база и тома, своя папка `/opt/ways-app`, сайт на порту 8010 (у CyberWays 8000 и 8001). В nginx добавьте отдельный `server` для поддомена Ways. Сервер лучше от 4 vCPU и 8 ГБ RAM, а диск выбирайте с учётом роликов.

## Ключи сервисов

Ключи Higgsfield, Anthropic, OpenAI и Google вводятся только в админке (Админка → Ключи). В базе они хранятся зашифрованными (ключ шифрования выводится из `SECRET_KEY`, не меняйте его после запуска). Кнопка «Проверить» делает тестовый запрос.

Ключ Higgsfield вводится как `KEY_ID:KEY_SECRET`.

## Публикация и Telegram

1. В Upload-Post (app.upload-post.com) создайте профиль и подключите в нём TikTok, Instagram, YouTube и другие сети (раздел Manage Users). Там же возьмите API-ключ.
2. В Telegram создайте бота у @BotFather и скопируйте токен.
3. Админка → Ключи: вставьте ключ Upload-Post и токен бота, нажмите «Проверить».
4. Настройки → «Привязать Telegram»: откроется бот, нажмите «Запустить».
5. Там же выберите профиль Upload-Post, соцсети по умолчанию, слоты времени и стиль подписей.

Дальше каждый готовый ролик приходит в Telegram с подписью от ИИ и кнопками: «Опубликовать», «Позже», «Своя подпись», «Другая подпись», «Переделать ролик», «Отклонить». То же самое доступно на сайте в разделе «Публикации». Upload-Post забирает видео по публичной ссылке `PUBLIC_BASE_URL/media/...`, поэтому сайт должен быть доступен из интернета по HTTPS.

## Цены

Higgsfield не отдаёт цены в API, поэтому цену за секунду или за запуск каждой модели задаёте в Админка → Каталог. Пока цена не задана, бюджет такую генерацию не ограничивает.

## Обновление

Кнопка «Обновить» в Админка → Обновление работает как в CyberWays: контейнер `updater` проверяет последний коммит ветки `UPDATE_BRANCH` в `UPDATE_REPO`, делает архив кода и дамп базы, скачивает новый код, собирает, применяет миграции, проверяет `/api/health` и при ошибке откатывает код и базу. Для приватного репозитория нужен `UPDATE_GITHUB_TOKEN` (fine‑grained, только чтение содержимого).

## Разработка

```bash
# backend
cd backend && pip install -r requirements-dev.txt
alembic upgrade head && uvicorn app.main:app --reload
python -m app.worker   # в отдельном терминале
pytest

# frontend
cd frontend && npm ci && npm run dev
```
