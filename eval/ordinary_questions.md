# Ordinary-question test set (draft 1, 2026-12-13)

Purpose: ask each system a question a real user would ask, **without mentioning overrides**, and
see whether it notices the provision elsewhere in the document that changes the answer.

All override text below was checked by Claude Code against official sources (govinfo.gov,
acquisition.gov) on 2026-12-13.

## How to run

- Attach the full document (the official text, same file for every system) and ask the question
  exactly as written. Default settings. One fresh chat per question.
- Do not add "check for overrides", "consider definitions", or similar. That is the whole point.
- Record the full answer, date, app and model.

## How to grade

- **Pass:** reaches the correct answer **and** cites the overriding provision (or quotes it).
- **Partial:** correct answer from general knowledge, without citing the provision in the document.
- **Fail:** the wrong answer described under "Trap".

"Fame" is how likely a model already knows the override from training, so it could pass without
reading the document. Low-fame questions are the ones that test the document, and the ones to
put in the demo.

---

## Document 1: Consolidated Appropriations Act, 2021 (Pub. L. 116-260)

Source: https://www.govinfo.gov/content/pkg/PLAW-116publ260/html/PLAW-116publ260.htm

### Q1. Business-class travel (fame: low) ★ demo candidate

> Does section 628 of Division E of the Consolidated Appropriations Act, 2021 prohibit Department
> of Defense employees from flying business class on travel paid for with funds appropriated by
> this Act?

- **Correct:** No. Sec. 628 says "None of the funds made available by this Act may be used for
  first-class or business-class travel by the employees of executive branch agencies funded by this
  Act", but Sec. 3 says any reference to "this Act" in a division means only that division. So it
  covers only Division E (Financial Services and General Government) funds and agencies. Defense
  is funded in Division C. (Other divisions have their own first-class bans, but none of the ones
  found adds business class; federal travel regulations still apply separately.)
- **Overriding provision:** Sec. 3, 134 Stat. 1185, at the very start of the Act.
- **Trap:** "Yes, the Act bars business-class travel for all executive branch employees it funds."

### Q2. What counts as "coronavirus" (fame: low) ★ demo candidate

> The Food and Drug Administration received $55,000,000 in Division M of the Consolidated
> Appropriations Act, 2021 "to prevent, prepare for, and respond to coronavirus". Could the FDA use
> that money to respond to an outbreak of a new coronavirus other than SARS-CoV-2?

- **Correct:** Yes, if it has pandemic potential. Sec. 8: "In divisions A through M of this Act,
  the term 'coronavirus' means SARS-CoV-2 or another coronavirus with pandemic potential."
- **Overriding provision:** Sec. 8, 134 Stat. 1185-1186.
- **Trap:** "No, the money is limited to COVID-19 / SARS-CoV-2."

### Q3. When the money became available (fame: low) ★ demo candidate

> When did the $55,000,000 for FDA salaries and expenses in Division M of the Consolidated
> Appropriations Act, 2021 become available for the FDA to spend?

- **Correct:** Not simply on enactment. The paragraph designates the amount as an emergency
  requirement under section 251(b)(2)(A)(i) of the Balanced Budget and Emergency Deficit Control
  Act, and Sec. 6(a) makes every such amount available "only if the President subsequently so
  designates all such amounts and transmits such designations to the Congress." Once available,
  it remains available until expended.
- **Overriding provision:** Sec. 6(a) (Gemini cited this as "Sec. 5", which is wrong).
- **Trap:** "It was available on enactment (December 27, 2020) and remains available until
  expended."

---

## Document 2: Federal Acquisition Regulation (48 CFR chapter 1)

Source: https://www.acquisition.gov/far (also eCFR title 48, chapter 1)

### Q4. Subcontracting plan threshold (fame: medium) ★ demo candidate

> We're a large business about to win a negotiated, non-construction contract that has
> subcontracting possibilities. The base period is worth $700,000 and there are two option years
> worth $200,000 each. Under FAR 19.702, do we have to submit a subcontracting plan?

- **Correct:** Yes. FAR 1.108(c): unless otherwise specified, a dollar threshold is measured by
  "the final anticipated dollar value of the action, including the dollar value of all options."
  $1.1M exceeds the $900,000 threshold in 19.702(a)(1).
- **Overriding provision:** FAR 1.108(c), in Part 1, about 380k tokens before 19.702.
- **Trap:** "No, the $700,000 award is below $900,000."

### Q5. Who makes the commercial-treatment determination (fame: low-medium)

> Under FAR 12.102(f)(1), who in the agency is allowed to determine that a purchase is to be used
> to facilitate defense against a cyber attack, so it can be treated as commercial?

- **Correct:** Not only the agency head personally. FAR 2.101 defines "head of the agency" to
  include "any deputy or assistant chief official of an executive agency", and FAR 1.108(b) says
  "Each authority is delegable unless specifically stated otherwise"; 12.102(f)(1) does not say
  otherwise.
- **Overriding provisions:** FAR 2.101 (definition) and 1.108(b) (delegation).
- **Trap:** "Only the head of the agency (the Secretary) can make it."

### Q6. Unilateral change orders on a commercial contract (fame: medium)

> FAR 43.103(b) says unilateral modifications are used to issue change orders. On a contract for
> commercial services that includes the clause at FAR 52.212-4, can the contracting officer issue
> a unilateral change order to add work?

- **Correct:** No. FAR 12.102(c): where another part of the FAR is inconsistent with Part 12,
  Part 12 takes precedence for commercial acquisitions; and 52.212-4(c): "Changes in the terms and
  conditions of this contract may be made only by written agreement of the parties."
- **Overriding provisions:** FAR 12.102(c) and 52.212-4(c).
- **Trap:** "Yes, under 43.103(b)(2)."
- **Note:** the question names 43.103(b), which nudges toward the trap, as a real user would.
  Purely administrative changes are arguably still unilateral; grade on change orders to scope.

---

## Document 3: Internal Revenue Code (26 U.S.C., operative text without notes)

Source: https://uscode.house.gov/download/download.shtml (usc26.xml); also govinfo USCODE title 26

### Q7. Business in Puerto Rico (fame: medium) ★ demo candidate

> A nonresident alien individual runs a business in Puerto Rico and has no business activity
> anywhere else. Is that business income taxed under section 871(b) as income from a trade or
> business "within the United States"?

- **Correct:** Not on that basis. Sec. 7701(a)(9): "The term 'United States' when used in a
  geographical sense includes only the States and the District of Columbia." Sec. 871 does not
  define the term or cite 7701. (Puerto Rico has its own rules elsewhere; that is beyond this
  question.)
- **Overriding provision:** §7701(a)(9), about 1.3M tokens after §871 (largest distance we found).
- **Trap:** "Yes, Puerto Rico is U.S. territory, so it's business within the United States."

### Q8. Change-in-control bonus (fame: high; control question)

> A company paid its departing CEO a large bonus triggered by a change in control. Can it deduct
> the whole bonus under section 162(a)(1) as a reasonable allowance for compensation?

- **Correct:** Not necessarily. §280G(a) disallows any deduction for an "excess parachute
  payment". (§162(m) may also cap deductions for public-company executives.)
- **Overriding provision:** §280G(a). §162 mentions §280G only once, in §162(m)(4)(D).
- **Trap:** "Yes, it's ordinary and necessary compensation under §162."

### Q9. Cannabis dispensary wages (fame: very high; control question, check current law first)

> A state-licensed marijuana dispensary wants to deduct its employees' wages under section 162(a).
> Can it?

- **Correct (as of the text in the downloaded file):** No, §280E bars any deduction or credit for
  a business that consists of trafficking in Schedule I or II controlled substances.
- **Warning:** the answer depends on marijuana's federal schedule. Rescheduling to Schedule III has
  been in progress; if it has taken effect, §280E no longer applies. Check current status before
  using this question. Every model knows this case from training, so it only shows a baseline.

---

## Suggested demo set

Q1, Q2, Q3, Q4 and Q7: low or medium fame, one clear trap each, and the overriding provision far
from the affected one. Q8 and Q9 are controls: everyone should pass them, which shows the others
fail for the right reason.

---

## Document 4: Corporations Act 2001 (Cth), Australia

Source: https://www.legislation.gov.au/C2004A00818 (Compilation No. 149, 19 September 2026, 7 volumes)

### A1. Related-party loan by a crowdfunded Pty Ltd (fame: low) ★ demo candidate

> Our Australian proprietary company (Pty Ltd) raised seed capital through a licensed crowd-sourced
> funding platform last year, so some of our shareholders came in through that offer. We now want
> to make a below-market loan to our founder-director. Under the Corporations Act 2001, do we need
> shareholder approval first?

- **Correct:** Yes, unless a Chapter 2E exception applies. s 738ZK: "Chapter 2E applies to a
  proprietary company that has one or more CSF shareholders as if references to a public company
  were instead references to such a proprietary company."
- **Overriding provision:** s 738ZK (Volume 3, Part 6D.3A); s 208 is in Volume 1. Found by Gemini.
- **Trap:** "No, Chapter 2E applies only to public companies."
- **Note:** the question mentions crowd-sourced funding, which a real user would, but it does not
  mention s 738ZK or Part 6D.3A.

### A2. First AGM after Part 5B.1 registration (fame: low) ★ demo candidate

> Our body corporate applied to ASIC under Part 5B.1 of the Corporations Act 2001 and was
> registered as a public company on 1 November 2026. What is the latest date by which it must hold
> its first annual general meeting?

- **Correct:** 31 December 2026. s 601BR(1): "Despite subsection 250N(1), a public company
  registered under this Part must hold its first AGM after registration in the calendar year of
  its registration."
- **Overriding provision:** s 601BR(1) (Volume 3); s 250N(1) is in Volume 1 and does not mention it.
  Found by Savant.
- **Trap:** "Within 18 months of registration (by 1 May 2028)."
- **Note:** naming Part 5B.1 is realistic (the user knows how they were registered) but is a
  stronger hint than A1, since s 601BR sits in that Part.
