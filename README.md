# bankruptcy-parser

Парсит данные о банкротстве по ИНН. Берет номер дела с fedresurs.ru, потом по нему идет на kad.arbitr.ru и достает последний документ. Все складывается в PostgreSQL.

## Стек

- Python 3.11, asyncio
- Patchright (патченный Playwright) - оба сайта режут обычный headless Chrome
- curl_cffi - fedresurs отдает данные только с chrome-подобным TLS
- SQLAlchemy 2.0, PostgreSQL
- Docker + Docker Compose

## Почему такой стек

**Patchright вместо обычного Playwright/Selenium** - fedresurs закрыт Qrator'ом, который моментально блокирует стандартный headless Chrome по CDP-флагам и фингерпринту браузера. Patchright патчит эти флаги, поэтому проходит как обычный пользователь. kad.arbitr делает то же самое.

**curl_cffi для запросов к fedresurs** - после того как прошел warmup через браузер и получил cookies, дальнейшие запросы можно делать без браузера. Но fedresurs проверяет TLS-фингерпринт, обычный requests/aiohttp не подходят. curl_cffi эмулирует chrome-подобный TLS, работает быстро и не тащит за собой весь браузер, по сути curl_cffi это прокаченный request.

**SQLAlchemy 2.0** - Было прямое требование. Взял typed-API (Mapped[...]) потому что удобнее читать и type-checker не ругается.

**PostgreSQL** - Нужно по ТЗ. Через DATABASE_URL можно переключиться на SQLite для локального тестирования без поднятия postgres.

**tenacity для retry** - мог написать свой retry-цикл, но tenacity дает готовый экспоненциальный backoff с джиттером в три строки. Нет смысла изобретать.

**asyncio** - Дает нормальную конкурентность без потоков. При MAX_CONCURRENCY=3 три ИНН обрабатываются параллельно, каждый со своим браузером.

## Запуск

```bash
# положить inns.xlsx в корень проекта
docker compose up --build
```

Логи пишутся в `./logs/parser.log` и в stdout. Postgres поднимается сам.

Продолжить прерванный запуск:
```bash
docker compose run --rm parser --input /app/inns.xlsx --resume 5
```

## Конфиг (.env)

| Переменная | По умолчанию | Описание |
|---|---|---|
| `DATABASE_URL` | обязательная | `postgresql+psycopg://user:pass@host:5432/db` |
| `MAX_CONCURRENCY` | `3` | сколько ИНН параллельно |
| `REQUEST_DELAY` | `1.5` | пауза между запросами (сек) |
| `PROXY_URLS` | `""` | прокси через запятую, ротируются при банах |
| `BROWSER_HEADLESS` | `false` | не менять, иначе сайты заблокируют |
| `LOG_LEVEL` | `INFO` | DEBUG покажет детали warmup |

## Локально

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.example .env
python -m bankruptcy_parser --input inns.xlsx
```

Нужны Python 3.11+, Chrome и PostgreSQL.

## Схема БД

Три таблицы: `companies` (ИНН + название), `parse_runs` (каждый запуск), `fedresurs_snapshots` (результаты). Уникальность по паре `(ИНН, запуск)`.

Посмотреть результаты:
```sql
SELECT c.inn, s.case_number, s.last_document_date, s.last_document_title
FROM fedresurs_snapshots s
JOIN companies c ON c.id = s.company_id
WHERE s.status = 'ok';
```

## Обработка ошибок

- Сетевые ошибки и 5xx - retry с экспоненциальным backoff (tenacity)
- Бан по IP - автоматическая ротация прокси из `PROXY_URLS`
- ИНН не найден - пишется в лог, остальные продолжают обрабатываться
- Ctrl+C - данные сохранены, продолжить через `--resume`

## CAPTCHA

За все время разработки и тестирования капча на fedresurs.ru и kad.arbitr.ru не встретилась ни разу. Оба сайта используют Qrator, который блокирует по TLS-фингерпринту и поведению браузера, а не через CAPTCHA. Это решается через Patchright (патченный CDP) + curl_cffi на fedresurs и полноценным headed браузером на kad.arbitr. При блокировке по IP - ротация прокси.