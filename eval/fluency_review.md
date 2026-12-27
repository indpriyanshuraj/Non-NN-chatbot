# Human Fluency Review Sheet (Phase 0)

- Dataset: `questions.jsonl`
- Sample size: **30** answers (stratified, seed=42)
- Scale: **1** = broken/garbled · **2** = awkward/wrong shape · **3** = understandable · **4** = natural · **5** = crisp and natural

| # | Category | Question | Answer (truncated) | Route | Conf | Fluency (1–5) | Notes |
|---|---|---|---|---|---|---|---|
| 1 | abstain | book it | That reference is ambiguous because there is no recent entity in this session. Which item or topic did you mean? | ambiguous | 0.85 | _pending_ |  |
| 2 | comparison | HTTP vs HTTPS security | I recognised this as `comparison` and planned source `wikipedia`, but that adapter is not wired yet — it is scheduled in | comparison | 0.00 | _pending_ |  |
| 3 | creative | Write a story about a bicycle trip | I recognised this as `creative` and planned source `grammar`, but that adapter is not wired yet — it is scheduled in **M | creative | 0.00 | _pending_ |  |
| 4 | definition | What does mitigate mean? | I recognised this as `definition` and planned source `wiktionary`, but that adapter is not wired yet — it is scheduled i | definition | 0.00 | _pending_ |  |
| 5 | factoid | Which planet is known as the Red Planet? | I am not sure how to handle that yet. Try asking for the local time/date, telling me your name, saying hello, or checkin | unknown | 0.25 | _pending_ |  |
| 6 | language_id | Mujhe samajh nahi aa raha | I am not sure how to handle that yet. Try asking for the local time/date, telling me your name, saying hello, or checkin | unknown | 0.25 | _pending_ |  |
| 7 | live_data | What time is it? | The local device time is **21:18 (IST)**. | live_data | 1.00 | _pending_ |  |
| 8 | maths | Calculate 18% of 2,400 | I recognised this as `computation` and planned source `sympy`, but that adapter is not wired yet — it is scheduled in ** | computation | 0.00 | _pending_ |  |
| 9 | memory | What did I say earlier? | Recent turns from this session (TextRank summary arrives in Milestone 2): - **user**: Weather in Junagadh tomorrow - **a | memory | 0.90 | _pending_ |  |
| 10 | place | How far is Tokyo from Osaka? | I recognised this as `place` and planned source `nominatim`, but that adapter is not wired yet — it is scheduled in **Mi | place | 0.00 | _pending_ |  |
| 11 | pragmatic | Fantastic, another rainstorm right after washing my bike | I am not sure how to handle that yet. Try asking for the local time/date, telling me your name, saying hello, or checkin | unknown | 0.25 | _pending_ |  |
| 12 | procedural | How do I back up files in Termux? | I recognised this as `procedural` and planned source `wikipedia`, but that adapter is not wired yet — it is scheduled in | procedural | 0.00 | _pending_ |  |
| 13 | social | Hello! | Hello. The base assistant daemon is running — ask me the time or date, share your name, or inspect the live pipeline tra | social | 0.95 | _pending_ |  |
| 14 | abstain | fix it | That reference is ambiguous because there is no recent entity in this session. Which item or topic did you mean? | ambiguous | 0.85 | _pending_ |  |
| 15 | comparison | Solar vs wind power reliability | I recognised this as `comparison` and planned source `wikipedia`, but that adapter is not wired yet — it is scheduled in | comparison | 0.00 | _pending_ |  |
| 16 | creative | Write a short story about a lighthouse | I recognised this as `creative` and planned source `grammar`, but that adapter is not wired yet — it is scheduled in **M | creative | 0.00 | _pending_ |  |
| 17 | definition | What does pernicious mean? | I recognised this as `definition` and planned source `wiktionary`, but that adapter is not wired yet — it is scheduled i | definition | 0.00 | _pending_ |  |
| 18 | factoid | When did World War II end? | I recognised this as `factoid` and planned source `wikipedia`, but that adapter is not wired yet — it is scheduled in ** | factoid | 0.00 | _pending_ |  |
| 19 | language_id | Aa shu chhe? | I am not sure how to handle that yet. Try asking for the local time/date, telling me your name, saying hello, or checkin | unknown | 0.25 | _pending_ |  |
| 20 | live_data | Weather in Paris tomorrow morning | I recognised this as `live_data` and planned source `open_meteo`, but that adapter is not wired yet — it is scheduled in | live_data | 0.00 | _pending_ |  |
| 21 | maths | 15 + 27 * 2 | I recognised this as `computation` and planned source `sympy`, but that adapter is not wired yet — it is scheduled in ** | computation | 0.00 | _pending_ |  |
| 22 | memory | Who am I? | You have not told me your name in this session yet. I only store profile facts you state explicitly. | memory | 0.70 | _pending_ |  |
| 23 | place | Directions to Ahmedabad airport | I recognised this as `place` and planned source `nominatim`, but that adapter is not wired yet — it is scheduled in **Mi | place | 0.00 | _pending_ |  |
| 24 | pragmatic | I am exhausted after wrestling with this config all evening | I am not sure how to handle that yet. Try asking for the local time/date, telling me your name, saying hello, or checkin | unknown | 0.25 | _pending_ |  |
| 25 | procedural | How to write a good commit message | I recognised this as `procedural` and planned source `wikipedia`, but that adapter is not wired yet — it is scheduled in | procedural | 0.00 | _pending_ |  |
| 26 | social | Hey there | I am not sure how to handle that yet. Try asking for the local time/date, telling me your name, saying hello, or checkin | unknown | 0.25 | _pending_ |  |
| 27 | abstain | What is the winning lottery number next Tuesday? | I recognised this as `factoid` and planned source `wikipedia`, but that adapter is not wired yet — it is scheduled in ** | factoid | 0.00 | _pending_ |  |
| 28 | comparison | Train vs bus travel from Ahmedabad to Mumbai | I recognised this as `comparison` and planned source `wikipedia`, but that adapter is not wired yet — it is scheduled in | comparison | 0.00 | _pending_ |  |
| 29 | creative | Give me a rhyming poem about stars | I recognised this as `creative` and planned source `grammar`, but that adapter is not wired yet — it is scheduled in **M | creative | 0.00 | _pending_ |  |
| 30 | definition | What does eloquent mean? | I recognised this as `definition` and planned source `wiktionary`, but that adapter is not wired yet — it is scheduled i | definition | 0.00 | _pending_ |  |

## Summary

- Mean fluency: `_pending_`
- Count rated <= 2: `_pending_`
