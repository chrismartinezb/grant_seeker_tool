# Grant Seeker

[![Tests](https://github.com/chrismartinezb/grant_seeker_tool/actions/workflows/tests.yml/badge.svg)](https://github.com/chrismartinezb/grant_seeker_tool/actions/workflows/tests.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

**An LLM pipeline that finds public and private funding for a small climate communication
association, and explains each match in terms a volunteer can act on.**

Every week it reads Spain's and the EU's official grant portals, drops what can't apply with plain
rules, and asks Claude to score the rest against the association's profile. Once a month the best
arrive in a Telegram chat, in Spanish: why each one fits, what to watch out for, how to apply, which
documents it asks for and what to do next, with the official link.

People make every decision. The tool only finds and explains calls.

## Highlights

- **Grounded output.** Every stated condition, amount, date, step and document needs a quote, and
  code checks that the quote and its figures are in the official text. Unproven facts are dropped.
- **Measured, not assumed.** A labelled set of real calls compares four Claude models with a keyword
  baseline on precision, recall, consistency, cost and speed. An LLM judge, itself tested against
  known answers, grades the written reasons.
- **Cost-bounded.** Each model call reserves its worst-case price before it runs, so the limit per
  run holds even with calls in parallel.
- **Private by design.** The code is public; the profile, history and results are not.
- **Small on purpose.** No server, database, vector store or agent framework: a scheduled GitHub
  Actions job, a CSV history and a few Python modules.

**Stack:** Python 3.13 · Claude API with structured outputs (Pydantic) and prompt caching, with
Gemini as a backup · GitHub Actions · Telegram Bot API · Google Sheets API · pypdf · pytest

## Architecture

```mermaid
flowchart TB
    subgraph sources["Sources"]
        bdns["BDNS<br/>Spain's subsidies database"]
        eu["EU Funding and Tenders Portal<br/>EU calls and pass-through grants"]
        private["Private funders<br/>hand-checked list"]
        pages["Private funders' pages<br/>read when they change"]
    end

    filter["Rule filters<br/>closed, not eligible, individuals"]
    score["Score the summary, 0 to 5<br/>Claude, in parallel"]
    history[("History<br/>history.csv")]
    read["Read the official rules<br/>PDFs and portal pages"]
    rescore["Score again, with quotes<br/>Claude, limits set by code"]
    due{"Due now?"}
    explain["Explain<br/>Claude"]
    check["Quote check<br/>plain code"]
    telegram["Telegram digest"]
    sheet["Google Sheet<br/>team feedback, optional"]

    bdns --> filter
    eu --> filter
    filter --> score
    pages --> score
    score --> history
    private --> score
    history -- 3 or more --> read
    read --> rescore
    rescore --> history
    backup["Gemini<br/>backup, optional"] -. if Claude fails .-> score
    backup -. if Claude fails .-> rescore
    backup -. if Claude fails .-> explain
    history --> due
    due -- yes --> explain
    explain --> check
    check --> telegram
    history -- proposals --> sheet
    sheet -- examples for new calls --> score
```

The model is used where judgement is needed (scoring and explaining). Filtering, scheduling,
remembering, checking quotes and limiting spend are ordinary, tested code.

### Deployment

```mermaid
flowchart LR
    subgraph public["Public repository"]
        code["Code, tests, evaluation"]
    end
    subgraph private["Private repository"]
        job["Weekly GitHub Actions job"]
        data[("History and saved details")]
        secrets["Encrypted secrets<br/>keys and profile"]
        mail["Issue with the digest<br/>emailed by GitHub"]
    end

    code -- checked out at run time --> job
    secrets --> job
    job <--> data
    job -. "association's copy only" .-> mail
    job --> claude["Claude API"]
    job -. if Claude fails .-> gemini["Gemini API"]
    job --> chat["Telegram"]
    job <-- short-lived token, no stored key --> sheets["Google Sheets"]
```

### The two repositories

This repository is the tool. A second, private one runs it: it holds the schedule, the secrets and
everything the tool has found. Each Monday its workflow checks out this repository's `main` branch,
runs `python -m grant_digest`, and commits the results back to itself. So merging here is deploying.

The association's copy starts from [`deploy/digest.yml`](deploy/digest.yml) and adds:

- **Email:** after a digest, a script turns what was just sent into a GitHub issue, which GitHub
  emails. It compares the new history with the last committed one, and words the details with the
  same code as Telegram (`guide.sections`). It also lists any new funders suggested.
- **Feedback sheet upkeep:** manual, free runs that test the connection or import earlier answers.
- **Search words:** its own list, in `SEARCH_WORDS`.

Its workflow and scripts depend on this repository, and no test here covers them. Check them when
changing any of these:

- **How it is run:** `requirements.txt`, the `--data` and `--digest` options, and the names of the
  environment variables.
- **Files it reads:** `history.csv`, `guides.json`, `funders.csv` and `last_digest.txt`, including
  their column and field names.
- **Code it imports:** `guide.Guide` and `guide.sections`.
- **Feedback sheet:** the `ID`, `Decisión` and `Por qué` columns, and the answers `sí`, `quizás`
  and `no`.

## Design decisions

| Decision | Why | Trade-off |
|---|---|---|
| Rules before the model | Closed or ineligible calls cost nothing and can't be misjudged | A title rule must be conservative, or it loses real grants |
| Check weekly, send monthly | Some calls open and close within a month | Needs a rule for what can't wait |
| Re-score only when the profile, model, prompt or inputs change | A keyed fingerprint avoids paying twice without storing the profile | A deadline extended later is not noticed |
| Quotes verified by code | An invented requirement is the costliest mistake | Proves the quote exists, not that it was understood |
| Feedback as examples, not training | A few answers can't train a model, and this needs no infrastructure | Its effect on scores is not measured yet |
| Scheduled job, CSV history | Nothing to host or maintain | Not built for many users |
| Public code, private runner | The code can be shown while the data stays closed | No staging step: `main` is what runs |

## Code map

| Module in `grant_digest/` | Responsibility |
|---|---|
| `__main__.py` | Runs one check from collection to sending |
| `models.py` | A funding call, in the same shape for every source |
| `profile.py` | Search settings and free filters read from the profile |
| `bdns.py`, `eu.py` | Portal clients, with retries and paging |
| `prefilter.py` | Title rules that drop calls before scoring |
| `scoring.py` | First score, from the summary, and fingerprint |
| `rules.py` | Second score, from the official rules, with proof |
| `official.py` | Reads the full official text of a call |
| `guide.py` | Writes the details and verifies the quotes |
| `usage.py` | Prices and the spending limit |
| `backup.py` | Gemini, for when Claude can't answer |
| `state.py`, `timing.py` | History, and what is due when |
| `editions.py` | Recognises the next edition of a grant that came too late |
| `feedback.py` | The optional Google Sheet |
| `private_funders.py` | The hand-checked funder list |
| `pages.py`, `webpage.py` | Watches private funders' pages for new calls |
| `discover.py` | Monthly web search that suggests more funders to watch |
| `telegram.py` | Builds and sends the messages |

`evals/` holds the labelled calls and the judge, and `tests/` runs in CI on every pull request.

## Evaluation: does the model choose well?

`evals/calls.jsonl` holds 44 real calls from both portals, each labelled as worth sending or not
to the made-up association in `profile.example.md`. Six are worth sending. Many of the others are
lookalikes chosen to be hard: environmental grants for another town, for schools, for irrigation
works, for a different city district, or large research consortia the association could only join
as a minor partner.

The evaluation covers the first score, from the summary: "sent" below means that its official rules
would be read. The second score has no evaluation yet. It reports:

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

**Measured before the latest changes:** these results come from the earlier scale of 0 to 10, and from before Claude was sent the official
EU descriptions, told to use only the supplied text and set to medium effort for every model. The
EU calls in the evaluation set have no description yet, so it can't show whether that helps.

**How the labels were made:** Claude drafted them from each call's title and summary data, without
seeing any scores, and wrote the 16 judge tests. Both are awaiting human review. Until then, treat results as provisional: a
Claude model may agree with labels drafted by Claude more than a person would.

## The pipeline in detail

1. **Collect** from three official public searches: Spain's national subsidies database
   ([BDNS](https://www.infosubvenciones.es)), the EU's own calls, and the small grants that
   EU-funded projects pass on themselves (the "type 8" search in
   [the EU Funding & Tenders Portal](https://ec.europa.eu/info/funding-tenders/opportunities/portal/)).
   Every open EU call is read; BDNS is searched by topic words.
   A handful of Madrid associations-and-volunteering searches run on BDNS too
   (`bdns.FIXED_SEARCHES`). Horizon Europe calls are dropped before scoring,
   since the association could only ever join one as a minor partner (`eu.DROP_HORIZON`).
2. **Filter** with plain rules: closed calls, direct awards, calls that exclude legal entities
   and calls whose title shows they are scholarships or internships are dropped before any AI is
   used. So are pass-through grants whose title names only companies (`prefilter.py`).
3. **Score the summary** of each remaining call, from 0 to 5: how good it could be if what the
   summary doesn't say turns out well. For EU calls, Claude also reads the first 3,000 characters of the
   official description. A grant limited to one city district scores 0 if the profile names a
   different one; a large research consortium is capped at 2; a call limited to a country the
   association isn't in scores 0. If the team has left comments in the optional feedback sheet, Claude
   sees some of them as examples (see below).
   **Read the official rules** of the calls that scored 3 or more, and score them again (see below).
4. **Remember** each call checked: the date, score, reason, deadline and when it was sent. It is
   not scored again unless the profile, the model, the prompt or what each portal supplies changes.
5. **Explain** the calls about to be sent, and only those (see below).
6. **Send** calls scoring 3 or more to Telegram, each of them once, and at most 5 for each week. The
   next best ones wait for the next check.

Scoring runs on up to 6 calls at once. If the per-run spending limit is hit while several are in
flight, a call waits for one of the others to finish — which may free up its reserved share of the
budget — and tries again, rather than giving up just because they overlapped.

### Why each call can be scored twice

A summary rarely says what share of the costs is paid, or when, and that often matters more than the
topic. Reading every call's rules would cost far too much, so the first score only picks which to
read, up to 15 a run, best first (`rules.py`).

Claude then has to quote the rules for each fact: the share paid, any advance, whether the
applicant's own work can be paid, minimum age, partners and amount. It checks every applicant in the
profile and names the project the grant would pay for. Code checks the quotes and caps the score:

| What was found | Highest score |
|---|---|
| Everything is met, and it fits a project | 5 |
| One doubt that can be settled by asking | 3 |
| No proof of the share paid, no project that fits, or several doubts | 2 |
| Rules not read yet | 2 |
| A fixed rule of the profile is broken, with a quote, or nobody can apply | 1 |

So nothing is proposed before its rules are read. The monthly digest names calls with a good topic
that stayed at 2. Reading one call costs about $0.10 to $0.20 (an estimate, not measured yet).

### How the details of a grant are written

For each call about to be sent, the tool reads the full official text: the PDFs and bulletin extract on BDNS, or the EU
portal's page and the call document it links to (`official.py`). Claude then writes the details from it (`guide.py`).

- **Every fact needs proof.** Conditions, amounts, closing time, steps and documents must each come
  with a quote. Code checks that the quote is really in the official text and holds every figure
  stated. A fact that fails is left out, and the message says that something is missing. This proves
  that the quote exists, not that Claude understood it, so the official text still decides.
- **Unknown means unknown.** What the text doesn't say is listed as "No consta en el texto oficial".
  If a file is missing or couldn't be read, such as a scan, or the text passed 100,000 characters, the message says so.
- **Advice is separate.** Why it fits, what to watch out for and what to do next compare the call with
  the profile. They are Claude's suggestions, and aren't checked against quotes.
- **Cost:** up to about $0.20 for a long PDF (an estimate, not measured yet). Scoring leaves 20% of the
  spending limit for this. If the money runs out, the grant is still sent, without details. They are
  saved in `guides.json` next to the history, so a failed send doesn't pay twice.

Try it on one call, without sending anything: `python -m grant_digest.guide bdns:952162`

### Why check weekly for a monthly digest?

Some calls open and close within a month. In a year of matching BDNS calls (December 2025 to
December 2026, the 56 with an end date), checking every 30 days would have missed about 14%,
and every 7 days under 1%. So the first run of each month sends the digest, and the other weekly
runs stay silent unless a good call closes before the next digest or within three weeks after it, the
profile or the scoring changed, or something failed. Deadlines published only as text are sent straight away.

There is no vector database or agent framework: the profile fits in one prompt, and matching a
call to it is a classification task.

## Change what it looks for

- **The association:** edit the `ORG_PROFILE` secret. At the next run open calls are scored again,
  and calls already sent are not sent again.
- **Topics and rules:** the profile can say what the association is looking for and give rules of its
  own, such as what share of the costs a grant must pay. They win over the built-in scoring guide.
- **BDNS search words:** end the profile with `Palabras de búsqueda:` and one search per line or
  between commas, or set them in `SEARCH_WORDS`, which wins and doesn't make old calls be scored again. Leave both out to use `KEYWORDS` in `grant_digest/bdns.py`. `FIXED_SEARCHES` and the regions, national
  and Madrid, are set there too. EU calls are all read, so they need no search words.
- **Free filters:** a line such as `Descartar si el título dice: fiestas patronales, becas` rules out calls
  by their title, and `Importe mínimo: 3000` those whose whole budget is smaller. Neither uses AI.
- **Who applies:** a line such as `Tipos de solicitante: asociación, empresa, persona` after the
  description also keeps BDNS calls for small companies and individuals. Without it, only
  associations.

## Watch for the next edition

A grant that suits the association but leaves too little time to apply is marked in the history. So is
one whose comment in the feedback sheet gives `PLAZO` as a reason or asks for the "próxima edición".
Once it has closed, a new call with the same EU identifier or nearly the same title, years aside, is
sent straight away, whatever its score. Titles can repeat between towns, so check that it is the same one.

## Learn from the team's feedback

Optionally, the team can say which grants were good or bad, and why, in a private Google Sheet.

1. After each check, up to 5 new calls scoring 3 or more are added to the sheet. A column says which are
   public and which private.
2. The team picks **sí**, **quizás** or **no** and writes the reason.
3. At the next check, up to 12 of those answers are shown to Claude as examples when it scores new
   calls. Nothing is trained.

- **After a re-score**, the score, reason, deadline and type of the calls already in the sheet are updated. The team's own columns are never
  touched.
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
partnerships and Journalismfund's Sustainable Media for Democracy fund, to start. They are scored like
any other call, with the facts in that list as their official rules. One that was sent is scored and can
be sent again about a year later. If the official page didn't confirm that it is open, or was checked more
than 180 days ago, it says "Comprueba las fechas" (check the dates). To have a funder scored again,
update its facts and its `checked` date.

### Watching funders' pages

There is no single database of private calls, so the tool watches the pages where funders announce
them (`PAGES` in `grant_digest/pages.py`).

1. Every check downloads each page, which is free, and compares its text with the last time.
2. Claude reads only the pages that changed and lists the calls that are open, or that open on a date
   the page gives. A call is dropped unless a quote from the page proves that it exists.
3. Those calls are scored, sent and explained like public ones, with `FUNDACIONES` as their source, or `WEB PÚBLICA` for the few pages of public prizes and grants (`public=True`).

What each page said is kept in `pages.json`, next to the history. Reading stops at 20% of the spending
limit, and the pages left are read at the next check, so the first ones may take a few weeks.
Some sites block automated visits, so they can't be watched. Pages often don't say whether a call is
open; the score then says that it needs checking.

### Finding more funders

Once a month, with the digest (but not within three weeks of the last search), Claude searches the web for funders that aren't watched yet
(`discover.py`). It uses general topics, never the association's profile. A second call, without web
access, compares each funder's page with the profile and picks up to 8.

They are only suggestions. The digest lists them, and `funders.csv`, next to the history, keeps them.
Write `sí` in the `watch` column to watch one. A funder already in the file isn't suggested again.

The search has a limit of its own, $3.00 a month, set with `MAX_USD_PER_SEARCH`. It is softer than the
others: the length of the search results isn't known beforehand, so the last search can pass it.

## If Claude is unavailable

Set `GEMINI_API_KEY`, and any request that Claude can't answer, because of an outage or a rejected
key, goes to `gemini-3.8-flash` instead (`backup.py`). Each request tries Claude first, so it takes
over again as soon as it works. The message says how many answers came from the backup, and the
spending limit covers both.

- **It over-sends.** On the 44 labelled calls (31 December 2026, three runs, first score only) it
  found all 6 worth sending, but only 6 of the 13 it sent were right (precision 46%), mostly
  because of grants limited to another town or district, or to schools. About $0.61 per 100 calls.
  Its written details and second score are not evaluated. Repeat with
  `python -m evals.run --models gemini-3.8-flash`.
- **Its scores are kept.** Calls scored by the backup aren't scored again when Claude is back.
- **No web search.** The monthly search for new funders needs Claude.
- **Data.** The backup receives the profile and the team's comments. Use a paid key: Google may use
  what is sent on the free tier to improve its products.

## Keeping private data private

This repository is public, so its code, history, workflow logs and artifacts are too.

- Keys, the chat id and the real profile are GitHub encrypted secrets. `.env` is ignored by git.
- Logs show counts only, never titles, scores or reasons.
- The profile is sent to Claude, and to Gemini if the backup is set and used. The team's comments, if
  used, are too.
- The digest and its history run in a separate private repository. The workflow refuses to run in
  a public one. The history doesn't contain the profile, only a keyed
  fingerprint that shows when the profile or the scoring changed.
- The feedback sheet is reached with a Google service account that can open only what is shared with it. GitHub
  signs in without a stored key, and access expires after an hour. The answers, without names, are
  copied next to the history.
- Telegram errors are rewritten, because the bot token is part of the request URL.
- Workflows here have read-only permissions. The private one can write only to its own repository,
  to save the history and, in the association's copy, to open the issue that is emailed. Actions are
  pinned to exact commits.

## Keeping costs under control

- **Who can spend:** only the weekly schedule and people with write access to the private repository
  can start a digest. People with write access here can start the evaluation, if its key is set.
  Nothing written in the chat changes or starts anything. A fork doesn't get the secrets.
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

The code follows PEP 8 and PEP 257. CI checks it:

```bash
pip install ruff mypy types-requests
ruff check . && ruff format --check . && mypy
```

## Run it without your computer

1. Create a **private** repository and copy `deploy/digest.yml` to `.github/workflows/digest.yml`
   in it. It runs the code on this repository's `main` branch.
2. In the private repository, add these under **Settings > Secrets and variables > Actions**:

| Secret | What it is |
|---|---|
| `ANTHROPIC_API_KEY` | A key from the Claude Console |
| `GEMINI_API_KEY` | Optional backup, from Google AI Studio |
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
