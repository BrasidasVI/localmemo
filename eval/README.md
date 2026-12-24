# Evaluation Question Sets & Audit Notes (`eval/`)

Question sets, writer prompts, and quote-verification audits used to test LocalMemo across the three public-law corpora (CAA 2021, Corporations Act 2001, and FAR).

## Canonical Evaluation Sets

| File | Description |
|---|---|
| `cross_questions.json` | 9 cross-model evaluation questions (3 written by Claude Opus, 3 by Google Gemini, 3 by SubQ Savant) covering silent overrides, completeness listings, and general questions. |
| `fresh_questions.json` | 9 fresh evaluation questions written by Savant *after* the memo pipeline was finalized (3 per corpus). |
| `fresh_questions_audit.md` | Line-by-line quote and legal accuracy audit of all 9 fresh questions against the extracted source texts (documents the `s 849BB` rubric correction). |
| `research_gold.json` | The sections each question's memo must show, split into tuning (`dev`) and `test` questions. |
| `compare_research.py` | Scores the code-only ranker against `research_gold.json`. |
| `run_routed.py` | Runs the app's whole path (split, type, route, memo) on the 18 test questions and saves each memo, for comparing with the model-only memos. |
| `score_routed.py` | Compares two folders of memos on the 18 test questions: required sections quoted, deciding words quoted, how close the order is to importance, and irrelevant sections per relevant one (`routed_key_phrases.json`, chosen before any routed memo was read). |
| `research_compare_results.md` | Local model vs code only vs code + embeddings, 24 Dec 2026. |
| `route_questions.json` | 68 questions labelled ordinary or list, for the router. |
| `test_routing.py` | Scores the router on them. On 24 Dec 2026 qwen3.5:4b got 46 of 48 test questions right. |
| `route_answer_questions.json` | 28 single and 12 compound questions labelled by the kind of answer they need. |
| `test_routing_by_answer.py` | Compares the two routers. On 24 Dec 2026, on the 28 single questions: first router 26, pretend answers 19. Splitting found the right number of questions in 11 of 12 compound messages. |
| `route_type_questions.json` | 50 single and 12 compound questions labelled for the type router. |
| `test_routing_by_type.py` | Scores the type router. On 24 Dec 2026, on the 50 new questions: 24 of 24 for code and 24 of 26 for the model (first router: 24 and 21). |
| `route_unclear_questions.json` | Vague, short clear and combined questions for the type router. On 24 Dec 2026: 15 of 20 vague ones flagged, 1 of 184 clear ones wrongly flagged; in 12 fresh combined messages 19 of 24 questions routed right and no list sent to code. |
| `writer_prompts.json` | Prompts used to generate the cross-model question set. |
| `fresh_writer_prompts.json` | Prompts used to generate the fresh post-pipeline question set. |
| `_sample_question_format.json` | Schema template for structured evaluation questions and answer keys. |

## Earlier Development & Exploratory Sets

| File | Description |
|---|---|
| `candidates.md` | Candidate corpus selection notes from Test 1 (comparing 1M–4M token public legal documents). |
| `baseline_questions.json` | Early baseline question set used to test whole-document retrieval. |
| `baseline_chat_sheet.md` | Copy-paste chat sheet for manual baseline checks. |
| `scenario_questions.json` | Scenario-framed legal questions used during early pipeline design. |
| `scenario_chat_sheet.md` | Copy-paste chat sheet for scenario questions. |
| `completeness_questions.json` | Early completeness-listing questions ("list every..."). |
| `local_questions.json` | Consolidated question set used to benchmark early local-only runners (`harness/run_local.py`). |
| `ordinary_questions.md` | Notes on ordinary vs. silent-override legal questions. |

*(Note: `eval/chat answers.txt` is a local working scratch file and is git-ignored.)*
