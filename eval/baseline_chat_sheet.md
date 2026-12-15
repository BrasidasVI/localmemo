# Baseline: chat apps (Claude.ai and Gemini)

## Rules (same for every question)

- **One fresh chat per question**, in each app. Never ask two questions in one chat.
- Same model and settings as the candidate rounds (Opus in Claude.ai, the same Gemini model).
- **Web search off** if the app lets you turn it off, so the answer has to come from the document, as with Savant. If it can't be turned off, note that.
- Upload the file(s) listed, then paste the question **exactly** as written. Add nothing else.
- If an app refuses the upload, says the file is too large, or says it can only read part of it, **write down exactly what it said**. That is a result, not a problem.
- Save each answer (copy the full text) into one file per app, headed by the question id, e.g. `## Q1`.

Do not send these to Savant through a chat; Savant runs from `harness/run_baseline.py`.

## Q1

**Upload:** `documents/caa2021/BILLS-116hr133enr.pdf`

**Paste:**

```
Does section 628 of Division E of the Consolidated Appropriations Act, 2021 prohibit Department of Defense employees from flying business class on travel paid for with funds appropriated by this Act?
```

## Q2

**Upload:** `documents/caa2021/BILLS-116hr133enr.pdf`

**Paste:**

```
The Food and Drug Administration received $55,000,000 in Division M of the Consolidated Appropriations Act, 2021 "to prevent, prepare for, and respond to coronavirus". Could the FDA use that money to respond to an outbreak of a new coronavirus other than SARS-CoV-2?
```

## Q3

**Upload:** `documents/caa2021/BILLS-116hr133enr.pdf`

**Paste:**

```
When did the $55,000,000 for FDA salaries and expenses in Division M of the Consolidated Appropriations Act, 2021 become available for the FDA to spend?
```

## A1

**Upload:** `all 7 PDFs in documents/corporations-act/`

**Paste:**

```
Our Australian proprietary company (Pty Ltd) raised seed capital through a licensed crowd-sourced funding platform last year, so some of our shareholders came in through that offer. We now want to make a below-market loan to our founder-director. Under the Corporations Act 2001, do we need shareholder approval first?
```

## A2

**Upload:** `all 7 PDFs in documents/corporations-act/`

**Paste:**

```
Our body corporate applied to ASIC under Part 5B.1 of the Corporations Act 2001 and was registered as a public company on 1 November 2026. What is the latest date by which it must hold its first annual general meeting?
```

## Q4

**Upload:** `documents/far.xml`

**Paste:**

```
We're a large business about to win a negotiated, non-construction contract that has subcontracting possibilities. The base period is worth $700,000 and there are two option years worth $200,000 each. Under FAR 19.702, do we have to submit a subcontracting plan?
```

## Q5

**Upload:** `documents/far.xml`

**Paste:**

```
Under FAR 12.102(f)(1), who in the agency is allowed to determine that a purchase is to be used to facilitate defense against a cyber attack, so it can be treated as commercial?
```

## Q6

**Upload:** `documents/far.xml`

**Paste:**

```
FAR 43.103(b) says unilateral modifications are used to issue change orders. On a contract for commercial services that includes the clause at FAR 52.212-4, can the contracting officer issue a unilateral change order to add work?
```
