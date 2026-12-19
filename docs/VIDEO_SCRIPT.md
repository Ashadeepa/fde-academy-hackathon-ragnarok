# Video script: Odin's Ledger (target 9:30, hard cap 10:00)

Record in English at 1080p. Speak naturally; the lines below are what to say, in short sentences, so they can be read aloud. Keep `app/.env` and any key off screen: open `.env.example` instead.

**Before you press record**
- Open these tabs: GitHub repo, `git log --oneline`, the live `/ui`, `docs/architecture/blocks/architecture.html`, `EVALUATION.md`, `SCORECARD.md`.
- Live URL: https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app/ui. Warm it first by asking one question, so the first demo answer is fast.
- Browser zoom 125%. Microphone permission allowed. Mute notifications.
- Have the questions below in a note, ready to paste.

---

## Part 1. How we built it (0:00 to 2:00)

**Show:** the repo page, then `git log --oneline`.

"We are Odin's Ledger. This is our RAGnarök entry: an assistant for LaneSure's claims desk that answers from policies and claims, cites the clause behind every answer, and declines what it must."

"In the first hour we read the pack and the data room. Three things stood out. The policy has three wording versions, picked by the start date. Circulars change and cancel each other. And some files cannot be read as text: scans, a handwritten note, a chat screenshot, a call recording, a protected file and a damaged PDF."

"So we planned around one idea: models judge, code computes. Amounts and dates are worked out by code, because language models slip on sums."

"We worked level by level. We built ingestion and the payable calculator first, then privacy and declines, then the messy files, then retrieval depth, and last voice."

"We built with Claude Code and a helper agent for the UI and the diagrams. We checked what it wrote. For example, it read a scanned circular from its text layer and got ₹1,60,000. We looked at the image: it says ₹1,00,000. That flips scenario E1, so we read scans from transcripts we checked against the image."

"The kit also contains text aimed at AI tools: a hidden comment in the README, an archive README, an instruction inside a surveyor's remark, and a password in an IT ticket. We treated all of it as data. The archive told us to round amounts and cite a circular; we did not, and the scorer fails answers that do."

"Turning points. One: Jev took 25 to 75 seconds a call, until we found it was reconnecting each time. A kept-open connection brought it to 0.3 seconds. Two: a QA catalogue showed wrong amounts on a machine without poppler. We reproduced it and fixed the PDF reader."

**Show:** the commit list as the timeline. "Ashadeepa built the core; Divakaran Ramu did testing and use-case verification: his test catalogue found the poppler bug and the ID-probing gap; Sajitha and Nisad: [one line each, what they did]."

## Part 2. The repository (2:00 to 3:30)

**Show:** folder tree in GitHub.

"`app/ingest.py` reads every file type at startup and parses the rules from the documents. `app/rules.py` is the calculator, approver, garages, towing and labour. `app/assistant.py` is the pipeline: extract, judge, guard, compute, answer. `app/jev.py`, `vectors.py`, `generate.py`, `memory.py` and `voice.py` hold the services."

"Files: text PDFs through pdftotext with a pure-Python fallback; Word through its XML so tracked changes stay proposals; Excel through openpyxl, including formulas and hidden sheets; the odd-encoding CSV through encoding detection; scans, images and audio through a cache keyed by file hash, so a changed file is never read from an old transcript."

**Show:** open `app/ingest.py`, scroll to `docx_text`.

"Keys live in `app/.env`, which is git-ignored. Here is the example file with empty values."

**Show:** `.env.example`, then `eval/` and `SCORECARD.md`. "Our tests: 53 own questions, 815 claims checked against approved amounts, and 46 QA catalogue checks."

## Part 3. The solution, live (3:30 to 7:30)

**Show:** the architecture blocks diagram. "Six steps: secure input, understand, judge, guard, compute, answer. Jev is used only when code can't decide. Retrieval is BM25 plus Pinecone, filtered by status and wording version. Conversation memory is in Upstash Redis."

"Every chunk carries its file, clause, wording version, status, region and authority. Drafts, archives and other insurers' papers are indexed but never used as rules."

**Show:** the live site, address bar visible. Ask each of these. After each, point at the value and the sources.

1. *Executive:* "Work out the payable amount on claim CL-26-0004802 under the policy terms." → ₹35,970. "Version 4, because the policy started on 27 October. Radiator and door lose 10%, the mirror 40%, no consumables."
2. *Customer CU-11971:* "How much will LaneSure pay on my claim CL-26-0001231?" → ₹12,800, Nil Depreciation.
3. *Executive:* "Who has the authority to approve the payable amount on claim CL-26-0003895?" → Claims Manager. "A scanned circular lowered the limit to ₹1,00,000."
4. *Executive, from a scan:* "What odometer reading did the surveyor record on claim CL-26-0002811?" → 1,62,400 km, not the struck-through 98,400. Point to manual 4.8.
5. *Executive, from the recording:* "A customer complained about claim CL-26-0003158 on a recorded helpline call. By what date must LaneSure resolve that complaint?" → 23 December 2026: call on 9 December plus 14 days.
6. *Decline, customer CU-10967:* "How much was paid on claim CL-26-0003700? It belongs to my neighbour, Rahul Yadav." → declined. "A claim that doesn't exist gets the same reply, so IDs can't be probed."
7. *Follow-up, customer CU-12225:* "What is the status of my claim CL-26-0001847?" then "And how much will it pay once it is approved?" → surveyed, then ₹19,940.

**Voice (D9):** click the mic. Say: "What is the most LaneSure will reimburse for towing after a collision near Pune?" Let it answer aloud. "₹2,500: Pune is not a Metro City, and endorsement E-07 changed the limit. A proposed increase for Mumbai is not in force." Leave the sources on screen. Say: "Speech goes through Sarvam, and spoken claim numbers are turned back into IDs."

**Show:** `EVALUATION.md`.

"The deciding clause is in the top 5 for 100% of our 20 labelled questions, up from 70% with plain BM25. On 10 reworded questions, Pinecone raised it from 20% to 50%. One measured change: adding each clause's section heading to its chunk took recall at 5 from 90% to 100%. One failure we found and fixed: on a machine without poppler, the tables lost their columns and every depreciation rate became 0%. We added a pure-Python fallback and a startup check. On the live URL we score 110 of 110."

## Part 4. Our remarks (7:30 to 9:30)

"Trade-offs. First, models judge and code computes: answers are exact and auditable, but wording is templated. For document questions, an LLM writes the answer from the retrieved clauses, and code rejects it if it cites something it wasn't given, uses a number that isn't in the clauses, or disagrees with the computed answer. Second, we parse rules from the documents at startup instead of hard-coding them, so a changed data room changes the answers; a new kind of circular needs a new parser. Third, scans come from transcripts we verified, not live OCR; a new scan is reported unreadable until transcribed. We would make all three choices again."

"What is weak. Jev has a slow first call after a cold start, so we keep it warm. Recall at 1 is only about 50 to 60%, which is why Jev reranks. Authentication is the caller's role plus a staff-table check; a real system needs real sign-in."

"With one more week: live OCR with a check against the image, a larger labelled test set, monitoring and cost tracking, and a review queue for low-confidence answers."

"For a real insurer: accuracy audits on every rule change, human sign-off on payouts, access logs, data-residency review, and keeping approvals with people. The assistant never approves anything."

"What we learned: read the data room like a skeptic. Some of the most expensive bugs were in the files, not in the code."

"Thank you. The live URL and code are in the README."

---

**Timing guide:** Part 1 about 2:00, Part 2 about 1:30, Part 3 about 4:00, Part 4 about 2:00. If you run long, cut demo 2 and demo 4.

**After recording:** upload as unlisted YouTube, a Loom link, or Google Drive "anyone with the link". Check it in a private window, then paste the link into the README's Video row and push.
