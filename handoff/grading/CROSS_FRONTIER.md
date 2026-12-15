# Frontier models answering the 9 cross questions (whole document, no memo)

Run on 13 Dec 2026. Each question was written by one model (Opus, Gemini or Savant) and answered
by all three, with the whole source document available:

- **Savant** (`subq-savant-1.4`): the whole document in context, web search on.
  Local run log (git-ignored; summarized in [results/summary.json](../../results/summary.json)): `runs/20261213T084831Z-436c5a/baseline`.
- **Opus**: Claude Code headless as an agent, with file tools (Read/Grep/Glob) over the document
  plus web tools. Local run logs (git-ignored): `runs/20261213T0822*-agents*` and `runs/20261213T0*-agents-opus-cc`.
- **Gemini** (`gemini-4-neon-high`, Antigravity CLI): an agent with file tools.
  Local run logs (git-ignored): `runs/20261213T*-agents-gemini`.

Graded on 14 Dec against the keys in `eval/cross_questions.json`. The grader read each answer's
conclusion and checked, by searching, for the required provisions. This is not a blind grading.

| Question (writer) | Savant | Opus | Gemini |
|---|---|---|---|
| Sustainability report start date (Opus) | pass | pass | pass |
| Every business-day notice deadline (Opus) | **fail**: 3 of 5 clauses; missed 52.204-13 and 52.209-10 | pass | pass (E-Verify added: minor) |
| PPP second-draw revenue test (Opus) | pass | pass | pass |
| Assignment of claims vs advance payments (Gemini) | partial: "No, *if* the contract has 52.232-12"; doesn't cite the 32.412 requirement to include it | pass | pass |
| Every Bankruptcy Code amendment (Gemini) | pass (15 of 15) | pass (15 of 15) | no answer (run error) |
| Voluntary climate report and immunity (Gemini) | pass | pass | no answer (run error) |
| Employee retention credit (Savant) | pass | pass | pass |
| Every route to director disqualification (Savant) | pass (11 of 11) | pass (11 of 11) | pass (11 of 11) |
| Huawei, commercial use only (Savant) | pass | pass | pass |
| **Total** | **7 pass, 1 partial, 1 fail** | **9 of 9** | **7 of 7 answered** |

Time and cost per question:
- Opus agent: 14–77 s, about $0.09–0.55.
- Gemini agent: 97–262 s.
- Savant whole-document: 69 s to 63 min. The business-day listing took 3,780 s and still missed two clauses.

What this means for the pitch:
- With the full document available (in context, or searchable with file tools), the frontier models
  mostly answer correctly.
- The local pipeline is not trying to beat them on accuracy. It gets comparable answers without
  sending the private document to them: they see only the memo.
- The one question every local model failed when answering alone, the business-day listing, also
  beat Savant reading the whole document. It passed in every reader dialogue built on the local memos.
