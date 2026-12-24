![Design Trends Radar](docs/images/banner.png)

English | [Русский](README.ru.md)

**Design Trends Radar reads the design news for you and sends one clear digest to your Telegram every Sunday.** It goes through design media, Google News and YouTube, keeps what's useful for your work and explains how to use it.

It's made for graphic designers who are starting out: thumbnails, social media, ads, Adobe, Figma, Canva, AI tools and Blender.

<img src="docs/images/example-en.png" width="420" alt="Example message: issue title, three short highlights and a link to the full issue">

See real issues in the [archive](archive/README.md). The author's are in Russian, yours will be in the language you choose.

## What's in an issue

- **This week's highlights:** what changed and why it matters for your work.
- **Thumbnails and YouTube:** the bot looks at popular thumbnails and counts what they have in common.
- **Tools:** updates of Adobe, Figma, Canva, Blender and AI services.
- **For your next interview:** one topic of the week with arguments for and against.
- **Try this week:** two or three exercises for your portfolio.

The bot is told to link every fact to its source and to skip a section when there's no news for it.

## Start in 6 steps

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

**6. Tell the bot who you are.** Open `settings.json` in your copy, press the pencil ✏️, replace everything with this example, change it to fit you and press **Commit changes**:

```json
{
  "language": "en",
  "reader": "a junior graphic designer from Poland. Makes social media posts, banners and logos, wants to learn motion design.",
  "not_interested": "architecture, book design, business news without a link to design."
}
```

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
| `settings.json`, `language` | Language of the digest: `en`, `pl`, `uk` or `ru` |
| `settings.json`, `reader` | Who you are and what you do. The bot picks news for this person |
| `settings.json`, `not_interested` | Topics to skip |
| `sources.json` | Websites (`rss`), YouTube channels (`youtube`) and search phrases (`news_queries`, `youtube_search`) |

## If something goes wrong

**Nothing came to Telegram**

Run **Check my setup**. It names the exact key that needs fixing.

**The run is red ❌**

Open it and read the last lines. One common reason is the daily Gemini limit: try again tomorrow.

**The bot starts later than planned**

GitHub can delay scheduled runs when it's busy. For an exact time see [Schedule](docs/HOW_IT_WORKS.md#schedule).

**The issue is about the wrong things**

Describe yourself in more detail in `reader` and add your favourite sites and channels to `sources.json`.

**Can I delete the old issues in `archive/`?**

Yes. They are the author's and serve as examples.

Curious what happens inside? Read [How it works](docs/HOW_IT_WORKS.md).

## Part of Design Radar

[Design Radar](https://github.com/whoismoonchek/design-radar) is a small family of Telegram bots for designers. They are set up the same way, so after one you already know the others.

Next one to try: [Design Jobs Radar](https://github.com/whoismoonchek/design-jobs-radar). It finds fresh graphic design jobs in Poland and compares them with your skills. You can use the same Telegram bot for both. Make a separate Gemini key in a new Google AI Studio project, so they don't share one daily limit.

## License

[MIT](LICENSE): use it, change it, share it.
