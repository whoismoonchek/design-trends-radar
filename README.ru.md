![design-trends-radar](docs/images/banner.webp)

[English](README.md) | Русский

**design-trends-radar читает новости дизайна за тебя и каждое воскресенье присылает в Telegram один понятный выпуск.** Он просматривает дизайн-медиа, Google News, YouTube и GitHub, оставляет полезное для работы и объясняет, как это применить.

Он сделан для начинающих графических дизайнеров: логотипы и айдентика, шрифты, плакаты, соцсети, баннеры, превью, Adobe, Figma, Canva, Blender и ИИ-инструменты.

<img src="docs/images/example-ru.png" width="420" alt="Пример сообщения: заголовок выпуска, три коротких вывода и ссылка на полный выпуск">

Настоящие выпуски лежат в [архиве](archive/README.md).

## Что умеет

- **Главное за неделю:** что изменилось и почему это важно для работы.
- **Графический дизайн:** логотипы, айдентика, типографика, цвет, плакаты, упаковка и чему на них научиться.
- **Соцсети и превью:** новые форматы, баннеры и что общего у популярных превью.
- **Инструменты:** обновления Adobe, Figma, Canva, Blender и ИИ-сервисов.
- **Бесплатное и полезное:** шрифты, мокапы, плагины, проекты с GitHub и конкурсы.
- **Для собеседования:** одна тема недели с аргументами за и против.
- **Попробуй на этой неделе:** два-три упражнения для портфолио.

Бот помнит прошлые выпуски. Тема, которая уже была, не вернётся, а если в ней изменилось что-то важное, придёт одна строка.

Ему велено давать ссылку на источник для каждого факта и пропускать раздел, если для него нет новостей. Поэтому в тихую неделю выпуск короче.

## Как начать

Программировать не нужно, всё делается в браузере. Понадобятся аккаунт GitHub и Telegram.

**1. Сделай свою копию.** Нажми [Use this template](https://github.com/whoismoonchek/design-trends-radar/generate), придумай название и выбери **Private**, если не хочешь показывать свои настройки.

**2. Создай бота в Telegram.** Открой [@BotFather](https://t.me/BotFather), отправь `/newbot` и ответь на вопросы. В конце придёт длинный **токен**. Потом открой своего бота и нажми **Start**, иначе он не сможет тебе писать.

**3. Узнай номер чата.** Напиши своему боту что угодно, затем открой в браузере этот адрес, подставив токен вместо `TOKEN`:

`https://api.telegram.org/botTOKEN/getUpdates`

Найди `"chat":{"id":123456789`. Это число и есть **ID чата**.

**4. Получи бесплатный ключ Gemini** на [aistudio.google.com/apikey](https://aistudio.google.com/apikey). Это ИИ, который всё читает и отбирает.

**5. Добавь ключи в свою копию.** Открой **Settings → Secrets and variables → Actions → New repository secret** и создай:

| Название | Что вставить |
|---|---|
| `TELEGRAM_BOT_TOKEN` | токен из шага 2 |
| `TELEGRAM_CHAT_ID` | число из шага 3 |
| `GEMINI_API_KEY` | ключ Gemini из шага 4 |

Храни ключи только здесь. Не вставляй их в файлы и чаты.

**6. Расскажи боту, кто ты.** Скопируй этот пример в любой текстовый редактор и поменяй под себя:

```json
{
  "language": "ru",
  "reader": "начинающий графический дизайнер из Польши. Делает посты для соцсетей, баннеры и логотипы, хочет научиться моушн-дизайну.",
  "not_interested": "архитектура, книжный дизайн, бизнес-новости без связи с дизайном."
}
```

Потом сохрани его одним из двух способов:

- **Если копия Private:** открой в ней `settings.json`, нажми карандаш ✏️, замени всё своим текстом и нажми **Commit changes**.
- **Если копия Public:** добавь ещё один секрет, как в шаге 5. Название: `SETTINGS_JSON`, значение: весь твой текст. Секреты никто не видит, а `settings.json` не трогай.

### Проверка и запуск

1. Открой **Actions → Check my setup → Run workflow**. В Telegram придёт приветствие, а на странице запуска будет видно, что работает и что поправить.
2. Открой **Actions → Design Trends Radar → Run workflow**, это первый настоящий запуск. Дальше новый выпуск приходит сам каждое воскресенье.

### Добавь источники

Бот работает и без этих ключей, но с ними выпуск богаче. Добавляются так же, как в шаге 5.

| Что добавляет | Название секрета | Где взять ключ |
|---|---|---|
| Самые популярные видео недели о дизайне и больше превью для разбора | `YOUTUBE_API_KEY` | [Google Cloud Console](https://console.cloud.google.com/apis/library/youtube.googleapis.com): включи YouTube Data API v3 и создай API key |
| Новые инструменты для дизайнеров | `PRODUCTHUNT_TOKEN` | [Кабинет Product Hunt API](https://www.producthunt.com/v2/oauth/applications): добавь приложение и создай токен |

## Настрой под себя

| Где | Что можно поменять |
|---|---|
| настройки из шага 6: `language` | Язык выпуска: `ru`, `uk`, `pl` или `en` |
| настройки из шага 6: `reader` | Кто ты и чем занимаешься. Бот подбирает новости для этого человека |
| настройки из шага 6: `not_interested` | Темы, которые пропускать |
| `sources.json` | Сайты (`rss`), YouTube-каналы (`youtube`), поисковые фразы (`news_queries`, `youtube_search`) и темы GitHub (`github_topics`) |

## Приватность

- Описание, кто ты, лежит в секрете GitHub или в твоей закрытой копии. В этом репозитории только пример.
- Бот отправляет это описание в Google Gemini, чтобы подобрать новости. Имя и контакты туда не пиши, они не нужны.
- Готовые выпуски открыты: они публикуются в Telegraph, а в публичной копии видны и в папке `archive/`.

## Если что-то не так

**В Telegram ничего не пришло**

Запусти **Check my setup**. Он назовёт ключ, который нужно поправить.

**Запуск красный ❌**

Открой его и прочитай последние строки. Частая причина — закончился дневной лимит Gemini: попробуй завтра.

**Бот запускается позже расписания**

GitHub может задерживать запуски, когда перегружен. Как настроить точное время, написано в разделе [Расписание](docs/HOW_IT_WORKS.ru.md#расписание).

**Выпуск не о том**

Опиши себя подробнее в `reader` и добавь любимые сайты и каналы в `sources.json`.

**Можно удалить старые выпуски из `archive/`?**

Да. Это выпуски автора, они лежат как примеры. Свои оставь: по ним бот следит, чтобы не повторяться.

Интересно, что происходит внутри? Читай [Как это работает](docs/HOW_IT_WORKS.ru.md).

## Кто это сделал

Я [whoismoonchek](https://github.com/whoismoonchek), графический дизайнер. Сделал этого бота с помощью ИИ для себя, а потом переделал так, чтобы им мог пользоваться каждый.

## Другие мои инструменты

Небольшие бесплатные инструменты для дизайнеров. Все они есть в [моём профиле](https://github.com/whoismoonchek).

| | Проект | Что делает |
|---|---|---|
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/design-jobs-radar.png" width="40" alt=""> | **[design-jobs-radar](https://github.com/whoismoonchek/design-jobs-radar/blob/main/README.ru.md)** | Telegram-бот: ищет свежие вакансии графического дизайнера в Польше и сравнивает их с твоими навыками |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/design-trends-radar.png" width="40" alt=""> | **[design-trends-radar](https://github.com/whoismoonchek/design-trends-radar/blob/main/README.ru.md)** | Telegram-бот: собирает главное за неделю в дизайне |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/design-channel-finder.png" width="40" alt=""> | **[design-channel-finder](https://github.com/whoismoonchek/design-channel-finder/blob/main/README.ru.md)** | Программа для Windows: находит YouTube-каналы, которым может пригодиться дизайнер, и их рабочую почту |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/clienttime.png" width="40" alt=""> | **[clienttime](https://github.com/whoismoonchek/clienttime/blob/main/README.ru.md)** | Программа для Windows: показывает, сколько времени у каждого клиента |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/chat-folders-for-gemini.png" width="40" alt=""> | **[chat-folders-for-gemini](https://github.com/whoismoonchek/chat-folders-for-gemini/blob/main/README.ru.md)** | Расширение для Firefox: папки для чатов Gemini |

[Лицензия MIT](LICENSE)
