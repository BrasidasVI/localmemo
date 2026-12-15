# Candidate documents (checked 2026-12-13)

"Verified" means Claude Code found the quoted text of both provisions in an official copy.
Token ranges are words x 1.3 to characters / 4 unless noted.

| Document | Found by | Size | Verified overrides | Status |
|---|---|---|---|---|
| Consolidated Appropriations Act, 2021 (Pub. L. 116-260) | all four (rounds 1) | ~0.9M words, ~1.2-1.5M tokens | Sec. 3 / Div. E §628; Sec. 8 / Div. M FDA; Sec. 6(a) / Div. M FDA; Sec. 8129-8130 | **Strong** |
| Corporations Act 2001 (Cth), Australia, 7 volumes | Gemini + Savant (round 2, independently) | 1.29M words, 4,838 pp, ~1.7-2.1M tokens | s 738ZK / s 208 (Gemini); s 601BR(1) / s 250N(1) (Savant) | **Strong, non-US** |
| Federal Acquisition Regulation (48 CFR ch. 1) | Gemini, Opus, Savant (round 1) | ~1.0M words, ~1.3-1.6M tokens | 1.108(c) / 19.702; 2.101 + 1.108(b) / 12.102(f)(1); 12.102(c) + 52.212-4(c) / 43.103(b); 52.212-4(s) | **Strong** |
| Income Tax Act (Canada), R.S.C. 1985 c. 1 (5th Supp.) | Opus (round 2) | 1.27M words (Opus, tokenizer: ~1.6M tokens) | s 257 / s 118(1)(a); s 248(7)(a) / s 150(1)(d)(i) | Strong, non-US |
| UK Income Tax Acts (ITA 2007 + ITTOIA 2005 + ITEPA 2003) | Savant (round 2) | 1.32M words, ~1.7-1.8M tokens | ITA s 980 / s 874 (s 874(3) lists exceptions and omits s 980); ITTOIA Sch 2 para 6 / s 532(5) | Good; three Acts bundled |
| Internal Revenue Code (26 U.S.C., operative text) | Gemini, Opus (round 1) | ~2.0M words, ~2.9M tokens (Opus); 4.37M words with notes | §7701(a)(9) / §871(b); §280E / §162; §280G / §162(a)(1) | Good; needs notes stripped; some overrides famous |
| 38 U.S.C. (Veterans' Benefits), 2023 ed. | Savant (round 2) | 1.42M words incl. notes, ~1.9-2.2M tokens | §1722C / §1710(g) (sunsets Dec 29, 2027); §1961 / §1944(b) | Good; US federal again |
| 17 CFR (securities and commodities) | Savant (round 1) | 2.43M words, ~3.2-3.9M tokens | §39.34(a) / §39.18(c)(2) | Backup; near 4M limit |
| 45, 31, 19 CFR | Savant leads (round 1) | 2.1M / 1.4M / 1.4M words | none found yet | Size only |
| California Insurance Code | Gemini (round 2) | not measured (Gemini estimate 1.1-1.2M words) | §10384.17 / §331 not verified: leginfo.legislature.ca.gov refuses scripts | Unverified; owner can check in a browser |
| USMCA full text | Gemini (round 2) | 0.62M words (trade.gov PDF), ~0.8-0.9M tokens | Art. 32.6(2) / Art. 19.12, both quoted correctly | **Too small** |
| D.C. Code Title 47 | Opus (round 2) | 0.45M words statutory text (Opus) | §47-412.01 (official site now says "Chief Financial Officer", Opus quoted "Office of Tax and Revenue") | **Too small** without annotations |

## Errors found in the models' answers

- Gemini, round 1: cited CAA "Sec. 5" for the emergency-designation rule; it is Sec. 6. CAA size estimate ~55% high.
- Gemini, round 2: USMCA size estimate (1.1-1.5M tokens) is above the measured ~0.8-0.9M.
- Opus, round 1: "31 divisions" (there are 32, A-FF).
- Opus, round 2: D.C. §47-412.01 quotation differs from the current official site.
- Savant, round 1: wrong division labels (8129/8130 are in Div. C, §7035 in Div. K).
- Savant, round 2: none found.
