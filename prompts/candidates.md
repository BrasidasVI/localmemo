I'm preparing a test of long-context legal document analysis. I need three real, publicly
available legal documents (each a single document, or a set that naturally belongs together, such
as one statute or one deal's full agreement package). Each must meet all of these requirements:

1. Size: between 1 million and 4 million tokens. Explain how you convert pages or words to
   tokens, and give your estimate for each candidate.
2. Availability: the full text is freely available from an official source. Give the exact source
   and identifier (for example, a public law number, a CFR title/part, or an SEC EDGAR filing).
3. Silent overrides: the document contains provisions whose plain meaning is changed, limited, or
   displaced by another provision elsewhere in the same document, ideally far away, and ideally
   where the affected provision gives no signal that it is being overridden (it does not
   cross-reference the overriding provision). A reader who sees only the affected provision would
   reach the wrong conclusion.

You have these tools: web search; fetch_url (downloads a document and returns its size and
opening text); measure_document (word, character and estimated token counts); search_document
(pattern search with surrounding text); read_document (read a slice of a downloaded document).
Use them to verify your candidates rather than relying on memory.

For each of your three candidates, give:
- Name, official citation, and the URL of the full text you used
- Measured or estimated pages, words, and tokens, and how you got them
- Why this document is likely to contain silent overrides
- One to three specific overrides you verified: the affected provision, the overriding provision
  (with section numbers and short quotations from the text), how the override works, and what a
  reader would get wrong without seeing both
- For each override, your confidence (high / medium / low) and whether you verified it in the
  downloaded text

Do not invent section numbers or quotations. A short list of verified candidates is more useful
than a long list of uncertain ones.
