# Scenario questions: chat apps

Same rules as before: one fresh chat per question, web search on (the app's default), paste only the question, record any upload trouble.

## Faster way to run these

Upload each document **once** instead of eight times:

- **Claude.ai:** create one Project per document (CAA 2021, Corporations Act, FAR) and add the file(s) to the project's knowledge. Then open a **new chat inside that project** for each question and paste only the question.
- **Gemini:** create one Gem per document with the file(s) attached as knowledge, then start a **new chat with that Gem** for each question.
- Caveat: projects and Gems may search their files instead of reading them whole, which can differ from attaching files in a plain chat. It is still how a busy user would work; note which method you used.

Save answers in one file with `## S1` style headings, like last time.

## S1

**Document:** `all 7 PDFs in documents/corporations-act/`

```
We're an Australian Pty Ltd. Last year we raised part of our seed round from the public through a licensed equity crowdfunding platform. Our founder, who is also a director, needs $200,000 and we'd like to lend it to her interest-free. What do we need to do before making the loan?
```

## S2

**Document:** `all 7 PDFs in documents/corporations-act/`

```
Our organisation was incorporated under a state law as a body corporate, not as a company. We applied to ASIC to be registered as a company under the Corporations Act, and on 1 November 2026 we were registered as a public company limited by guarantee. When do we have to hold our first annual general meeting?
```

## S3

**Document:** `documents/caa2021/BILLS-116hr133enr.pdf`

```
The FDA got an extra $55 million for coronavirus response in the December 2020 omnibus spending law. Could the FDA start spending it as soon as the President signed the bill?
```

## S4

**Document:** `documents/caa2021/BILLS-116hr133enr.pdf`

```
I'm a civilian employee at the Department of Defense. Does the December 2020 omnibus spending law stop me from flying business class on official travel?
```

## S5

**Document:** `documents/far.xml`

```
Our agency wants to buy cyber-defense equipment using the simpler commercial buying procedures, which needs a formal determination that the purchase is for defense against a cyber attack. Our Deputy Secretary wants to sign that determination. Can the Deputy Secretary sign it, or does it have to be the Secretary personally?
```

## S6

**Document:** `documents/far.xml`

```
We hold a government contract for commercial services on the standard commercial terms. The statement of work attached to the contract says reports are due monthly, but the schedule of services in the contract says quarterly. Which one controls?
```

## S7

**Document:** `documents/far.xml`

```
We have a government contract for commercial services on the standard commercial terms. The contracting officer just sent us a modification signed only by her, adding a new task, and says we have to perform it. Do we?
```
