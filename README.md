![design-trends-radar](docs/images/banner.webp)

English | [Русский](README.ru.md)

**design-trends-radar reads the design news for you and sends one clear digest to your Telegram every Sunday.** It goes through design media, Google News, YouTube and GitHub, keeps what's useful for your work and explains how to use it.

It's made for graphic designers who are starting out: logos and identity, type, posters, social media, banners, thumbnails, Adobe, Figma, Canva, Blender and AI tools.

<img src="docs/images/example-en.png" width="420" alt="Example message: issue title, three short highlights and a link to the full issue">

See real issues in the [archive](archive/README.md). The author's are in Russian, yours will be in the language you choose.

## What it does

- **This week's highlights:** what changed and why it matters for your work.
- **Graphic design:** logos, identity, type, color, posters and packaging, and what to learn from them.
- **Social media and thumbnails:** new formats, banners and what popular thumbnails have in common.
- **Tools:** updates of Adobe, Figma, Canva, Blender and AI services.
- **Free and useful:** fonts, mockups, plugins, GitHub projects and contests.
- **For your next interview:** one topic of the week with arguments for and against.
- **Try this week:** two or three exercises for your portfolio.

The bot remembers its past issues. A story that was already there doesn't come back, and if something important changed, you get one line about it.

It's told to link every fact to its source and to skip a section when there's no news for it, so a quiet week means a shorter issue.

## How to start

No coding: everything happens in the browser. You need a GitHub account and Telegram.

**1. Make your own copy.** Press [Use this template](https://github.com/whoismoonchek/design-trends-radar/generate), give the copy any name and choose **Private** if you don't want others to see your settings.

**2. Create your Telegram bot.** Open [@BotFather](https://t.me/BotFather), send `/newbot` and answer the questions. You get a long **token**. Then open your new bot and press **Start**, otherwise it can't write to you.

**3. Find your chat number.** Send your bot any message, then open this address in the browser with your token in place of `TOKEN`:

`https://api.telegram.org/botTOKEN/getUpdates`

Look for `"chat":{"id":123456789`. That number is your **chat ID**.

**4. Get a free Gemini key** at [aistudio.google.com/apikey](https://aistudio.google.com/apikey). This is the AI that reads and sorts everything.

**5. Add the keys to your copy.** Go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the token from step 2 |
| `TELEGRAM_CHAT_ID` | the number from step 3 |
| `GEMINI_API_KEY` | the Gemini key from step 4 |

Keep keys only here. Never paste them into files or chats.

**6. Tell the bot who you are.** Copy this example to any text editor and change it to fit you:

```json
{
  "language": "en",
  "reader": "a junior graphic designer from Poland. Makes social media posts, banners and logos, wants to learn motion design.",
  "not_interested": "architecture, book design, business news without a link to design."
}
```

Then save it in one of two ways:

- **If your copy is Private:** open `settings.json` in it, press the pencil ✏️, replace everything with your text and press **Commit changes**.
- **If your copy is Public:** add one more secret, like in step 5. Name: `SETTINGS_JSON`, value: your whole text. Nobody can see secrets, and `settings.json` stays as it is.

### Check and run

1. Open **Actions → Check my setup → Run workflow**. You get a hello message in Telegram, and the run page shows what works and what to fix.
2. Open **Actions → Design Trends Radar → Run workflow** for the first real run. After that a new issue comes by itself every Sunday.

### Add more sources

The bot works without these keys, but the issues are richer with them. Add them the same way as in step 5.

| What it adds | Secret name | Where to get the key |
|---|---|---|
| The week's most watched design videos and more thumbnails to study | `YOUTUBE_API_KEY` | [Google Cloud Console](https://console.cloud.google.com/apis/library/youtube.googleapis.com): enable YouTube Data API v3, then create an API key |
| New design tools | `PRODUCTHUNT_TOKEN` | [Product Hunt API dashboard](https://www.producthunt.com/v2/oauth/applications): add an application, then create a token |

## Make it yours

| Where | What you can change |
|---|---|
| settings from step 6: `language` | Language of the digest: `en`, `pl`, `uk` or `ru` |
| settings from step 6: `reader` | Who you are and what you do. The bot picks news for this person |
| settings from step 6: `not_interested` | Topics to skip |
| `sources.json` | Websites (`rss`), YouTube channels (`youtube`), search phrases (`news_queries`, `youtube_search`) and GitHub topics (`github_topics`) |

## Privacy

- The text about who you are stays in a GitHub secret or in your private copy. This repository holds only an example.
- The bot sends that text to Google Gemini to pick the news. Leave your name and contacts out, they aren't needed.
- Finished issues are open: they are published on Telegraph, and in a public copy they are also in the `archive/` folder.

## If something goes wrong

**Nothing came to Telegram**

Run **Check my setup**. It names the exact key that needs fixing.

**The run is red ❌**

Open it and read the last lines. One common reason is the daily Gemini limit: try again tomorrow.

**The bot starts later than planned**

GitHub can delay scheduled runs when it's busy. For an exact time see [Schedule](docs/HOW_IT_WORKS.md#schedule).

**The issue is about the wrong things**

Describe yourself in more detail in `reader` and add your favorite sites and channels to `sources.json`.

**Can I delete the old issues in `archive/`?**

Yes. They are the author's and serve as examples. Keep your own: the bot uses them to avoid repeating itself.

Curious what happens inside? Read [How it works](docs/HOW_IT_WORKS.md).

## Who made this

I'm [whoismoonchek](https://github.com/whoismoonchek), a graphic designer. I built this bot with the help of AI for myself, and then made it usable for everyone.

## More of my tools

Small free tools for designers. You can find all of them on [my profile](https://github.com/whoismoonchek).

| | Project | What it does |
|---|---|---|
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/design-jobs-radar.png" width="40" alt=""> | **[design-jobs-radar](https://github.com/whoismoonchek/design-jobs-radar)** | Telegram bot: finds fresh graphic design jobs in Poland and compares them with your skills |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/design-trends-radar.png" width="40" alt=""> | **[design-trends-radar](https://github.com/whoismoonchek/design-trends-radar)** | Telegram bot: sums up the design week |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/design-channel-finder.png" width="40" alt=""> | **[design-channel-finder](https://github.com/whoismoonchek/design-channel-finder)** | Windows app: finds YouTube channels that may need a designer, with their work email |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/clienttime.png" width="40" alt=""> | **[clienttime](https://github.com/whoismoonchek/clienttime)** | Windows app: shows what time it is for each of your clients |
| <img src="https://raw.githubusercontent.com/whoismoonchek/whoismoonchek/main/assets/icons/chat-folders-for-gemini.png" width="40" alt=""> | **[chat-folders-for-gemini](https://github.com/whoismoonchek/chat-folders-for-gemini)** | Firefox extension: folders for your Gemini chats |

[MIT license](LICENSE)
