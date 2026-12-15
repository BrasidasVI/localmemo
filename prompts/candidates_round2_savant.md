I'm preparing a test of long-context legal document analysis. I already have these candidate
documents and do not need them again:

- Consolidated Appropriations Act, 2021 (Pub. L. 116-260)
- Federal Acquisition Regulation (48 CFR chapter 1)
- Internal Revenue Code (26 U.S.C.)
- 12, 17, 19, 31 and 45 CFR (whole titles)

I need three more real, publicly available legal documents (each a single document, or a set that
naturally belongs together, such as one statute, one regulation title, or one transaction's full
set of agreements). Each must meet all of these requirements:

1. Size: between 1 million and 4 million tokens. Explain how you convert pages or words to
   tokens, and give your estimate for each candidate.
2. Availability: the full text is freely available from an official source. Give the exact source
   and identifier (for example, a public law number, a CFR title/part, or an SEC EDGAR filing).
3. Silent overrides: the document contains provisions whose plain meaning is changed, limited, or
   displaced by another provision elsewhere in the same document, ideally far away, and ideally
   where the affected provision gives no signal that it is being overridden (it does not
   cross-reference the overriding provision). A reader who sees only the affected provision would
   reach the wrong conclusion.
4. Variety: the list above is almost all U.S. federal statutes and regulations. Prefer other kinds
   of legal documents, for example: one transaction's complete set of agreements filed publicly
   (such as a credit agreement with its amendments and schedules, or a merger agreement with its
   ancillary agreements, on SEC EDGAR), a state code or state regulations, court rules, a treaty
   or EU legislation, insurance policy forms filed with a regulator, or a collective bargaining
   agreement. At most one of your three may be another U.S. federal statute or CFR title.
5. Obscurity: prefer overrides that a lawyer would not already know from general knowledge.
   Famous examples are less useful, because a reader could answer correctly from memory without
   reading the document.

You have these tools: web search; fetch_url (downloads a document, including PDFs with a text
layer and zip archives of HTML/XML/text files, and returns its size and opening text);
measure_document (word, character and estimated token counts); search_document (pattern search
with surrounding text); read_document (read a slice of a downloaded document). Use them to verify
your candidates rather than relying on memory.

For each of your three candidates, give:
- Name, official citation, and the URL of the full text you used
- Measured or estimated pages, words, and tokens, and how you got them
- Why this document is likely to contain silent overrides
- One to three specific overrides you verified: the affected provision, the overriding provision
  (with section numbers and short quotations from the text), how the override works, and what a
  reader would get wrong without seeing both
- For each override, your confidence (high / medium / low) and whether you verified it in the
  text
- For each override, one question an ordinary user might ask about the affected provision, worded
  without mentioning the override or the overriding provision, with the wrong answer the affected
  provision alone suggests and the correct answer

Do not invent section numbers or quotations. A short list of verified candidates is more useful
than a long list of uncertain ones.
