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

## Change the search from Telegram

Pin a message like this in the bot's chat. Both headings are optional, and the next run uses it.

```
Quiénes somos: asociación de comunicación climática en Madrid, creada en 2026
Qué buscamos: ayudas para podcasts, educación ambiental y juventud
```

- **Quiénes somos** is added to the saved profile and wins where they differ.
- **Qué buscamos** replaces the built-in topics. Claude turns it into search words for each portal
  in one small call, and the digest shows them so the team can check.
- When either changes, open calls are checked again, so some may be sent twice.
- To change it later, edit the message, or pin a new one if Telegram no longer allows editing.
  Telegram gives the bot only the newest pinned message, so an unrelated newer one hides it.
  With no such message pinned, the built-in topics are used.
- It applies at the next run because there is no server listening. The regions searched, national
  and Madrid, are still set in `bdns.py`.

## Does the model choose well?

`evals/calls.jsonl` holds 42 real calls from both portals, each labelled as worth sending or not
to the made-up association in `profile.example.md`. Ten are worth sending. Many of the others are
lookalikes chosen to be hard: environmental grants for another town, for schools, or for
irrigation works.

The evaluation uses the same prompt and score threshold as the weekly digest. It reports:

- **Precision:** of the calls sent, how many were worth sending.
- **Recall:** of the calls worth sending, how many were sent. A missed grant costs more than an
  extra message, so this matters most.
- **Consistency:** how often three repeated runs give the same answer.
- **Cost and speed** for each model.

| System | Precision | Recall |
|---|---|---|
| Keyword baseline | 25% (13% to 43%) | 70% (40% to 89%) |

Brackets show 95% intervals, which are wide because the set is small. Model results will be added
after the first real run.

### An AI judge for the written reasons

Labels show whether the right calls were sent, but not whether the one-sentence reason can be
trusted. A second, stronger model (Claude Opus 5.6) grades each reason on two yes/no questions:

- **Grounded:** is every claim supported by the call or the profile? This catches made-up
  amounts and requirements.
- **Useful:** does it name what actually decides the fit, or could it be pasted under any call?

A judge can be wrong too, so it is tested in two ways. It first grades 16 reasons in
`evals/judge_checks.jsonl` whose right answers are known, half of them written to fail. Then a
person can grade the same reasons in a spreadsheet, and the tool reports the agreement and
Cohen's kappa, which discounts agreement by luck.

```bash
python -m evals.run --models claude-sonnet-5 claude-haiku-5-5 --judge --sheet reasons.csv
# hide the last two columns, fill in the two "your_" columns, then:
python -m evals.judge reasons.csv
```

It also runs from the Actions tab as **Evaluate the model**.

**How the labels were made:** Claude drafted them from each call's title and summary data, without
seeing any scores, and wrote the 16 judge tests. Both are awaiting human review. Until then, treat results as provisional: a
Claude model may agree with labels drafted by Claude more than a person would.

## Keeping private data private

This repository is public, so its code, history, workflow logs and artifacts are too.

- Keys, the chat id and the real profile are GitHub encrypted secrets. `.env` is ignored by git.
- Logs show counts only, never titles, scores or reasons.
- The pinned message is never logged or stored. It is sent to Claude, like the profile.
- The stored state holds only public ids of calls already checked, and a keyed fingerprint that
  shows when the settings changed but not what they say.
- Telegram errors are rewritten, because the bot token is part of the request URL.
- Workflows have read-only permissions, and actions are pinned to exact commits.

## Keeping costs under control

- **Who can spend:** only the weekly schedule and people with write access to this repository can
  start a run that uses the API key. During a run the bot reads one thing, the pinned message, and
  only follows it if a group admin (or the person in a private chat) wrote it. Pinning never starts
  a run. A fork doesn't get the secrets.
- **Limit per run:** a digest stops before it could spend more than $1.00. Change that with a
  repository variable named `MAX_USD_PER_RUN`. Calls it didn't reach are scored next time, and the
  message says how many are left. The evaluation has its own limit, `--max-usd`, of $4.00.
- **Usage:** each message ends with the number of API calls and their estimated cost.
- **The hard stop:** these limits are estimates made by this code. Also set a monthly
  [spend limit in the Claude Console](https://platform.claude.com/settings/spend-limits), which
  applies even if the key leaks.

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
