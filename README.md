# Grant Seeker

Every week this tool looks for new grants and subsidies in Spain and the EU and uses Claude to
judge which ones suit a small climate communication association. Once a month it sends the best to
a Telegram chat, in Spanish: why each one fits, what to watch out for, how to apply, which documents
it asks for and what to do next, with the official link.

People make every decision. The tool only finds and explains calls.

## How it works

1. **Collect** from three official public searches: Spain's national subsidies database
   ([BDNS](https://www.infosubvenciones.es)), the EU's own calls, and the small grants that
   EU-funded projects pass on themselves (the "type 8" search in
   [the EU Funding & Tenders Portal](https://ec.europa.eu/info/funding-tenders/opportunities/portal/)).
   Every open EU call is read; BDNS is searched by topic words.
   A handful of Madrid associations-and-volunteering searches run on BDNS every time, even when
   the search has been changed from Telegram. Horizon Europe calls are dropped before scoring,
   since the association could only ever join one as a minor partner (`eu.DROP_HORIZON`).
2. **Filter** with plain rules: closed calls, direct awards, calls that exclude legal entities
   and calls whose title shows they are scholarships or internships are dropped before any AI is
   used. So are pass-through grants whose title names only companies (`prefilter.py`).
3. **Score** each remaining call from 0 to 10 against the association's profile. For EU calls,
   Claude also reads the first 3,000 characters of the official description. A general grant
   for local associations can score well even with no environmental angle; a grant limited to one
   city district scores 0 if the profile names a different district (6, with that reason, if the
   profile names none); a large research consortium is capped at 4; a call limited to a country
   the association isn't in scores 0.
4. **Remember** each call checked: the date, score, reason, deadline and when it was sent. It is
   not scored again unless the search, the profile, the model or the prompt changes.
5. **Explain** the calls about to be sent, and only those (see below).
6. **Send** calls scoring 6 or more to Telegram, each of them once, plus a short list of private
   funders that aren't searched for (see below).

Scoring runs on up to 6 calls at once. If the per-run spending limit is hit while several are in
flight, a call waits for one of the others to finish — which may free up its reserved share of the
budget — and tries again, rather than giving up just because they overlapped.

### How the details of a grant are written

Scoring uses each portal's summary, which rarely says how to apply. So for each call about to be
sent, the tool reads the full official text: the PDFs and bulletin extract on BDNS, or the EU
portal's page and the call document it links to (`official.py`). Claude then writes the details from it (`guide.py`).

- **Every fact needs proof.** Conditions, amounts, closing time, steps and documents must each come
  with a quote. Code checks that the quote is really in the official text and holds every figure
  stated. A fact that fails is left out, and the message says that something is missing. This proves
  that the quote exists, not that Claude understood it, so the official text still decides.
- **Unknown means unknown.** What the text doesn't say is listed as "No consta en el texto oficial".
  If a file is missing or couldn't be read, such as a scan, or the text passed 100,000 characters, the message says so.
- **Advice is separate.** Why it fits, what to watch out for and what to do next compare the call with
  the profile. They are Claude's suggestions, and aren't checked against quotes.
- **Cost:** up to about $0.20 for a long PDF (an estimate, not measured yet). Scoring leaves 30% of the
  spending limit for this. If the money runs out, the grant is still sent, without details. They are
  saved in `guides.json` next to the history, so a failed send doesn't pay twice.

Try it on one call, without sending anything: `python -m grant_digest.guide bdns:952162`

### Why check weekly for a monthly digest?

Some calls open and close within a month. In a year of matching BDNS calls (December 2025 to
December 2026, the 56 with an end date), checking every 30 days would have missed about 14%,
and every 7 days under 1%. So the first run of each month sends the digest, and the other weekly
runs stay silent unless a good call closes before the next digest or within a week after it, the
search changed, or something failed. Deadlines published only as text are sent straight away.

There is no vector database or agent framework: the profile fits in one prompt, and matching a
call to it is a classification task.

## Change the search from Telegram

Pin a message like this in the bot's chat. Both headings are optional, and the next run uses it.

```
Quiénes somos: asociación de comunicación climática en Madrid, creada en 2026
Qué buscamos: ayudas para podcasts, educación ambiental y juventud
```

- **Quiénes somos** is added to the saved profile and wins where they differ.
- **Qué buscamos** replaces the built-in topics. Claude turns it into search words for BDNS in one
  small call, and the digest shows them so the team can check. EU calls are all read anyway, and
  the scoring takes the topics into account.
- With nothing pinned, the search can come from the saved profile, if it ends with these sections:
  `Qué buscamos:` (the topics), `Palabras de búsqueda:` (one BDNS search per line, so Claude doesn't
  have to choose them) and `Tipos de solicitante:` (`asociación`, `empresa`, `persona`; only
  associations if left out).
- The profile can also hold the team's own rules, such as what share of the costs a grant must pay.
  They win over the built-in scoring guide.
- When either changes, open calls are checked again. Calls already sent are not sent again.
- To change it later, edit the message, or pin a new one if Telegram no longer allows editing.
  Telegram gives the bot only the newest pinned message, so an unrelated newer one hides it.
  With no such message pinned, the built-in topics are used.
- It applies at the next run because there is no server listening. The regions searched, national
  and Madrid, are still set in `bdns.py`. The fixed associations-and-volunteering searches
  (`bdns.FIXED_SEARCHES`) run no matter what is pinned.

## Watch for the next edition

A grant that suits the association but leaves too little time to apply is marked in the history. So is
one whose comment in the feedback sheet gives `PLAZO` as a reason or asks for the "próxima edición".
Once it has closed, a new call with the same EU identifier or nearly the same title, years aside, is
sent straight away, whatever its score. Titles can repeat between towns, so check that it is the same one.

## Learn from the team's feedback

Optionally, the team can say which grants were good or bad, and why, in a private Google Sheet.

1. After each check, up to 10 new calls scoring 3 or more are added to the sheet. That includes near
   misses that Telegram doesn't show. The private funders below are all added too, whatever their score: Claude scores each one
   once, when it goes in. A column says which are public and which private.
2. The team picks **sí**, **quizás** or **no** and writes the reason.
3. At the next check, up to 12 of those answers are shown to Claude as examples when it scores new
   calls. Nothing is trained.

- **Cost:** a comment only affects calls that haven't been scored yet. The examples are limited to
  4,000 characters, about half a cent per call, and count towards the spending limit.
- **Untrusted text:** comments are passed as data, and can't change the eligibility rules in the
  prompt. The model can only answer with a score and a reason.
- **Failures:** if the sheet can't be read, the last saved copy of the answers is used and the
  message says so. The digest is sent either way.
- **Testing:** once there are 30 answers, a fixed third is never shown to Claude, so that it can
  later be used to test it. That test isn't built yet.

## Private funders

A short, hand-checked list in `grant_digest/private_funders.py` — Lush Charity Pot, Guerrilla
Foundation, The Pollination Project, Patagonia, EU Solidarity Projects, Erasmus+ small-scale
partnerships and Journalismfund's Sustainable Media for Democracy fund, to start. There is no
scraping, and the digest shows them without a score: Claude only explains how each one suits the
association, from the facts in that list. Each one is shown once a year, in its own section of the monthly
digest, and not again for about a year, even if the search changes meanwhile. If the official page
didn't confirm it is currently open, it says "Comprueba las fechas" (check the dates) rather than
claiming it is open. A deadline that has passed is no longer shown, and a page checked more than
180 days ago is not reported as open. This reuses the same history as everything else — there is no second file
tracking what has been shown.

## Does the model choose well?

`evals/calls.jsonl` holds 44 real calls from both portals, each labelled as worth sending or not
to the made-up association in `profile.example.md`. Six are worth sending. Many of the others are
lookalikes chosen to be hard: environmental grants for another town, for schools, for irrigation
works, for a different city district, or large research consortia the association could only join
as a minor partner.

The evaluation uses the same prompt and score threshold as the digest. It reports:

- **Precision:** of the calls sent, how many were worth sending.
- **Recall:** of the calls worth sending, how many were sent. A missed grant costs more than an
  extra message, so this matters most.
- **Consistency:** how often three repeated runs give the same answer.
- **Cost and speed** for each model.

| System | Precision | Recall | Same answer every run | Cost per 100 calls | Median time |
|---|---|---|---|---|---|
| Keyword baseline | 11% (4% to 27%) | 50% (19% to 81%) | n/a | none | instant |
| Claude Sonnet 5 | 100% (44% to 100%) | 50% (19% to 81%) | 98% | $0.36 | 1.7 s |
| Claude Haiku 5.5 | 80% (38% to 96%) | 67% (30% to 90%) | 95% | $0.02 | 1.2 s |
| Claude Opus 5.6 (used by the digest) | 100% (51% to 100%) | 67% (30% to 90%) | 100% | $0.73 | 1.8 s |
| Claude Fable 5.2 | 100% (57% to 100%) | 83% (44% to 97%) | 100% | $2.05 | 2.6 s |

Measured in December 2026, three runs per model. Brackets show 95% intervals. With only six calls
worth sending, one call moves recall by 17 points, so this does not show which model is better.

All four models beat the keyword baseline on precision. Of the six calls worth sending, Sonnet
finds three, Haiku and Opus four, and Fable five. All four miss the LIFE call on nature
governance, so its label deserves a second look. Fable costs almost six times as much as Sonnet.
The digest uses Opus: it found a public science communication call that Sonnet missed, and the
one call Fable found beyond it is a large LIFE project, hard for a small association to apply to.

### An AI judge for the written reasons

Labels show whether the right calls were sent, but not whether the one-sentence reason can be
trusted. A second pass by Claude Opus 5.6 grades each reason on two yes/no questions:

- **Grounded:** is every claim supported by the call or the profile? This catches made-up
  amounts and requirements.
- **Useful:** does it name what actually decides the fit, or could it be pasted under any call?

A judge can be wrong too, so it is tested in two ways. It first grades 16 reasons in
`evals/judge_checks.jsonl` whose right answers are known, half of them written to fail. Then a
person can grade the same reasons in a spreadsheet, and the tool reports the agreement and
Cohen's kappa, which discounts agreement by luck.

| Model | Grounded | Useful |
|---|---|---|
| Claude Sonnet 5 | 68% (53% to 80%) | 100% (92% to 100%) |
| Claude Haiku 5.5 | 68% (53% to 80%) | 100% (92% to 100%) |
| Claude Opus 5.6 (used by the digest, and the judge) | 75% (61% to 85%) | 100% (92% to 100%) |
| Claude Fable 5.2 | 73% (58% to 84%) | 100% (92% to 100%) |

The judge got all 16 known answers right on both questions. **Between a quarter and a third of
reasons state something the call doesn't say**, usually as a firm requirement: that a town's grant is only for
its own residents, or that a large programme only allows a small association as a minor partner.
These are often reasonable guesses, but read the official text before relying on a reason. No person
has checked the judge's grades yet. Opus grades its own reasons here, which may favour it.

```bash
python -m evals.run --models claude-opus-5-6 claude-sonnet-5 --judge --sheet reasons.csv
# hide the last two columns, fill in the two "your_" columns, then:
python -m evals.judge reasons.csv
```

It also runs from the Actions tab as **Evaluate the model**.

**Measured before the latest change:** these results come from before Claude was sent the official
EU descriptions, told to use only the supplied text and set to medium effort for every model. The
EU calls in the evaluation set have no description yet, so it can't show whether that helps.

**How the labels were made:** Claude drafted them from each call's title and summary data, without
seeing any scores, and wrote the 16 judge tests. Both are awaiting human review. Until then, treat results as provisional: a
Claude model may agree with labels drafted by Claude more than a person would.

## Keeping private data private

This repository is public, so its code, history, workflow logs and artifacts are too.

- Keys, the chat id and the real profile are GitHub encrypted secrets. `.env` is ignored by git.
- Logs show counts only, never titles, scores or reasons.
- The pinned message is never logged or stored. It is sent to Claude, like the profile.
- The digest and its history run in a separate private repository. The workflow refuses to run in
  a public one. The history doesn't contain the profile or the pinned message, only a keyed
  fingerprint that shows when they changed.
- The feedback sheet is reached with a Google service account that can open only what is shared with it. GitHub
  signs in without a stored key, and access expires after an hour. The answers, without names, are
  copied next to the history.
- Telegram errors are rewritten, because the bot token is part of the request URL.
- Workflows here have read-only permissions. The private one can write only to its own repository,
  to save the history. Actions are pinned to exact commits.

## Keeping costs under control

- **Who can spend:** only the weekly schedule and people with write access to the private repository
  can start a digest. People with write access here can start the evaluation, if its key is set. During a run the bot reads one thing, the pinned message, and
  only follows it if a group admin (or the person in a private chat) wrote it. Pinning never starts
  a run. A fork doesn't get the secrets.
- **Limit per run:** a digest stops before it could spend more than $2.50. Change that with a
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

## Run it without your computer

1. Create a **private** repository and copy `deploy/digest.yml` to `.github/workflows/digest.yml`
   in it. It runs the code on this repository's `main` branch.
2. In the private repository, add these under **Settings > Secrets and variables > Actions**:

| Secret | What it is |
|---|---|
| `ANTHROPIC_API_KEY` | A key from the Claude Console |
| `TELEGRAM_BOT_TOKEN` | From [@BotFather](https://t.me/BotFather) |
| `TELEGRAM_CHAT_ID` | The chat that receives the digest; add the bot to it first |
| `ORG_PROFILE` | The association's profile, in the style of `profile.example.md` |

3. Start **Grant digest** once from its Actions tab. The first run always sends a digest.

4. Optional, for the feedback sheet: create a Google service account with no roles and no key, and
   share an empty sheet with it as an editor. Then
   [let GitHub Actions use it](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines),
   with a condition on the private repository's `repository_id` and its `main` branch. Add three
   repository variables: `FEEDBACK_SHEET_ID` (the part of the link after `/d/`), `GOOGLE_PROVIDER`
   (`projects/…/providers/…`) and `GOOGLE_ROBOT` (the account's email).

The history is saved there as `data/history.csv`, which GitHub shows as a searchable table.

## Limits

- Scores use the summary data from each portal. Rules found only in the official PDF, such as
  minimum years of existence, don't change the score. They can appear in the details of a call that
  is sent, so always read the official text.
- Rules that a call only refers to, such as a separate law or a programme guide, are not read. On
  2026-12-29, 85 of the 151 open EU calls outside Horizon linked a call document; for the others the
  details say that part of the text is missing.
- A deadline that is extended after a call was checked is not noticed.

## License

MIT
