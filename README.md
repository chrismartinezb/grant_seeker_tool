# Grant Seeker

Every Monday this tool looks for new grants and subsidies in Spain and the EU, uses Claude to
judge which ones suit a small climate communication association, and sends the best to a
Telegram chat with the deadline, the official link and a one-sentence reason in Spanish.

People make every decision. The tool only finds and explains calls.

## How it works

1. **Collect** from two official public sources: Spain's national subsidies database
   ([BDNS](https://www.infosubvenciones.es)) and the
   [EU Funding & Tenders Portal](https://ec.europa.eu/info/funding-tenders/opportunities/portal/).
2. **Filter** with plain rules: closed calls, direct awards and calls that exclude legal
   entities are dropped before any AI is used.
3. **Score** each remaining call from 0 to 10 against the association's profile.
4. **Send** calls scoring 6 or more to Telegram, and remember which calls were checked.

There is no vector database or agent framework: the profile fits in one prompt, and matching a
call to it is a classification task.

## Keeping private data private

This repository is public, so its code, history, workflow logs and artifacts are too.

- Keys, the chat id and the real profile are GitHub encrypted secrets. `.env` is ignored by git.
- Logs show counts only, never titles, scores or reasons.
- The stored state holds only public ids of calls already checked.
- Telegram errors are rewritten, because the bot token is part of the request URL.
- Workflows have read-only permissions, and actions are pinned to exact commits.

## Try it locally

This uses a made-up association, `profile.example.md`, and prints the digest without sending it.

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt pytest
cp .env.example .env            # add your ANTHROPIC_API_KEY
set -a; source .env; set +a
python -m grant_digest --dry-run
python -m pytest
```

## Run it every week

Add these under **Settings > Secrets and variables > Actions**:

| Secret | What it is |
|---|---|
| `ANTHROPIC_API_KEY` | A key from the Claude Console |
| `TELEGRAM_BOT_TOKEN` | From [@BotFather](https://t.me/BotFather) |
| `TELEGRAM_CHAT_ID` | The chat that receives the digest; add the bot to it first |
| `ORG_PROFILE` | The association's profile, in the style of `profile.example.md` |

Then start **Weekly digest** once from the Actions tab to test it.

## Limits

- Scores use the summary data from each portal. Rules found only in the official PDF, such as
  minimum years of existence, are not checked yet, so always read the official text.
- GitHub pauses scheduled workflows in public repositories after 60 days without activity.

## License

MIT
