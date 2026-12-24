# Finding the right sections: local model, code only, code + embeddings

Run 24 Dec 2026 on the 18 `test` questions in `research_gold.json`. The share is the mean over questions of
the required sections found. The ranker's weights were set on the `dev` questions only.

| | Local model (qwen3.5:4b) | Code only | Code + EmbeddingGemma |
|---|---|---|---|
| First 10 sections | 77% | 79% | 78% |
| First 20 sections | 90% | 82% | 84% |
| In as many sections as the local model showed (mean 9) | 90% | 67% | 72% |
| 12 ordinary questions, first 10 | 83% | 88% | 88% |
| 12 ordinary questions, first 20 | 88% | 88% | 93% |
| 6 "list every" questions, first 10 | 64% | 60% | 56% |
| 6 "list every" questions, first 20 | 94% | 69% | 65% |

Time per question: local model 259 s on average (other work shared the machine for part of the run); code about 1 s.
This measures finding sections, not whether a legal conclusion is right.
