# Draft: mapping whole chains (not used yet)

Status: for review. Nothing sends this. The app still maps with `build_slice_prompt` in `harness/build_map.py`.

Today a map holds pairs: one rule and one thing that changes it. `harness/chains.py` joins pairs that meet at the
same clause, so one missing pair breaks a chain. This draft asks the mapping model for the whole chain. It works
with any mapping model. `entries` and `groups` stay as they are, because the search index and the Override
Explorer read them; `chains` is added beside them.

## Added to the JSON shape

```json
"chains": [
  {
    "topic": "short plain-English name of what is at stake",
    "keywords": ["words a person would use to ask about it"],
    "steps": [
      {"ref": "provision reference", "document": "Document 1", "role": "term", "changes_step": null,
       "effect": "what this step says", "silent": false, "quote": "short verbatim quote"},
      {"ref": "provision reference", "document": "Document 2", "role": "change", "changes_step": 1,
       "effect": "how it changes that step", "silent": true, "quote": "short verbatim quote"},
      {"ref": "provision reference", "document": "Document 3", "role": "law", "changes_step": 2,
       "effect": "how the law limits that step", "silent": true, "quote": "short verbatim quote"}
    ]
  }
],
"unlinked_terms": [
  {"ref": "provision reference", "quote": "short verbatim quote", "looked_for": "what was looked for and not found"}
]
```

## Added to the entry rules

```text
Chain rules:
- A chain follows ONE right, duty, payment or restriction from where it first appears to everything that
  decides what it is worth now. Write the whole chain, however many steps it takes. Never stop at a pair when
  another provision changes the result again.
- Build a chain for every important term in the matter's own documents: every payment, deadline, condition,
  release, waiver, assignment, restriction, penalty and termination right.
- For each of those terms, look through ALL the documents for:
  1. earlier or later documents that repeat, replace, narrow, add a condition to or contradict the term,
     including e-mails and letters where a party states a position on it;
  2. law that forbids, voids, limits or penalizes the term, or what a party is doing with it;
  3. law that defines the words the term or that law depends on, such as what counts as a payment of that kind;
  4. law that decides who is covered, who is excluded, and whether a person's status or location matters;
  5. rules about whether that law can be waived, or changed by private agreement;
  6. exceptions to any law already in the chain, and deadlines or remedies that go with it.
- role is one of: term, change, position (what a party says, not a rule), law, definition, coverage, no_waiver,
  exception, remedy.
- changes_step is the number of the earlier step this one acts on. Two steps may act on the same step.
- Include provisions that hurt either side. Do not decide who is right or whether a payment, person or event
  falls within a law. If that is open, say what it depends on in effect.
- Put the same law in as many chains as it affects.
- If you found no law for an important term, list it in unlinked_terms. Never invent a link to fill a chain.
- Every step needs its own short verbatim quote from its own provision.
- Text such as [PLACE_1] or [PARTY_2] is a name that was removed. Copy it exactly. Never say or guess what it
  stands for, even when the rest of the matter seems to make it obvious.
```

## What has to change to use it

1. `build_map.py`: add the text above to the matter prompt; read `chains` when a reply is cut short.
2. `matters.py`: the leak check and the review screen use the exact prompt, so both follow the new text; restore
   the removed names inside `chains`.
3. `chains.py`: use the recorded chains, and join pairs only for maps made before this.
4. `rank_sections.py`: match questions against chain topics, then test the map's weight again.

## How to judge it

Map one matter again and compare it with the old map:

- chains that go from the matter's documents to law, and how many have three or more steps;
- links from the matter's documents to law;
- whether sections chosen beforehand appear in a chain that starts in the matter's own documents;
- share of quotes found word for word;
- any map note that names something a placeholder removed (there should be none).
