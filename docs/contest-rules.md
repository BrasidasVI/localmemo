# Contextmaxxing contest: rules worth knowing

Summarised from https://subq.ai/contextmax and https://subq.ai/contextmax/rules (read 2026-12-14). The rules page is the authority; check it if anything here matters to a decision.

## Deadline

- **Tuesday, Dec 15, 2026, 11:59 p.m. PT** (Wed 1:59 a.m. CST). Sponsor's clock is official.
- Both the X post and the entry form must be in by then.

## How to enter (§4)

1. **Build** a project that uses SubQ Savant through the SubQ API, OpenCode or Vercel.
2. **Push the code to a public repo** (e.g. GitHub), any licence. The README must say **how the project uses Savant**.
3. **Post on X** from a public account. The post must include:
   - the repo link;
   - a demo video or screenshots;
   - a tag of **@subquadratic**;
   - **#BuiltWithSavant #contest**.
4. **Fill in the entry form** at subq.ai/contextmax. It asks for:
   - full name, email, X handle and country;
   - project name and a short description (500 characters or fewer);
   - the X post link and the repo link;
   - team member names;
   - an 18+ and rules-agreement box.

Up to 3 projects per person, each with its own post and form.

## Who can enter (§3)

- 18 or older, and the age of majority where you live.
- Not in a sanctioned country or region:
  - Cuba, Iran, North Korea, Russia, Belarus, Syria;
  - Crimea, Donetsk or Luhansk.
- Not on a U.S. restricted-party list.
- Not a resident of Quebec, Italy or Brazil.
- Not staff, a contractor or an intern of Subquadratic or anyone running or judging the contest, or their family or household.
- If a government employee, not barred by your employer's rules from taking part or accepting a prize.
- If entering for an employer, you need its permission.

## What the entry must be (§5)

- **Original work.** Third-party and open-source code is fine if its licence allows that use and **it is credited**.
- **A public repo, kept public until winners are announced** (the week of Dec 21).
- **Meaningful use of Savant for the core long-context work.** Other models alongside it are allowed.
- **Follows** SubQ's Terms and Usage Policy, X's rules and the law.
- **No** malware, infringement, privacy invasion, or **confidential information or other people's personal data**. **No** trademarks used to suggest endorsement.

For this project, that means:
- Never commit `.env` or any key.
- Check `runs/` and logs for personal details before publishing.
- Credit Qwen, Ollama and the public-law sources.

## Judging (§7)

Scores are on four criteria, with no weights given:

- **Use of long context.** "Does the project depend on Savant seeing a large context in one request, in a way a short-context model with retrieval couldn't match?"
  - The landing page adds: "If your project would work just as well on a small context model, it won't win."
  - Ties are broken by this score.
- **Technical execution:** does it work, and is it well built?
- **Usefulness:** would people actually use it?
- **Originality:** is it new?

**Most Viral** is judged on:
- how clearly the post and demo show what the project does;
- the creativity and quality of the post;
- reach (views, likes and shares) as of **Dec 18, 2026, 11:59 p.m. PT**.

Only the original post counts toward reach, and paid or bought views are void.

## Prizes ($40,000; each paid half cash, half API credits; one prize per entry)

| Prize | Amount | Description |
|---|---|---|
| Grand Prize | $20,000 | Best overall project |
| Best Coding Application | $5,000 | Repository-scale coding |
| **Best Document Intelligence** | $5,000 | "Find insight across massive amounts of information" (our closest fit) |
| Best Agent Workflow | $5,000 | Harnesses, multi-agent systems and long-horizon workflows |
| Most Viral | $5,000 | Best launch post |

- **Taxes:** a W-9 for U.S. winners, a W-8BEN otherwise.

## After entering

Winners are contacted by email and X DM the week of Dec 21.

- Reply within 5 days.
- Within 10 days after that, return:
  - a signed eligibility statement;
  - a liability release;
  - tax forms.

## Rights (§9)

- You keep all rights to the project.
- SubQ may show and repost the entry, the demo and the X post for 12 months after winners are announced.
- Winners are named by X handle unless they agree otherwise.

## The example post on the contest page

> "Pointed @subquadratic Savant at our entire 2.3M-token monorepo in one request and had it map every auth path. No chunking, no RAG." Repo: github.com/you/repo-xray #BuiltWithSavant #contest

- It has a **0:42 video** showing one striking result graphic, "41 paths · 1 unguarded POST /login".
- It is short and concrete, and leads with the context size and "one request".
