# Product requirements (PRD), one page

- **Problem:** LaneSure's claims desk answers policy and claim questions from about 100 documents that disagree with each other (3 wording versions, 25 circulars that relax, withdraw and replace one another, 50 bulletins, scans), so the same question gets different answers, and a wrong depreciation rate or approver costs money or breaches authority on every claim it touches.
- **Users and roles:**
  - Customers see only their own policies and claims, or a claim whose policyholder authorised them in writing (status and payable amount only).
  - Claims executives see every claim, with phone numbers and emails masked to the last four characters.
  - Claims managers see everything, including SIU findings and full contact details.
  - Aadhaar numbers are shown to everyone as the last four digits only.
- **Must answer:**
  1. Rules from documents: "How soon must an own-damage claim be intimated?"
  2. Amounts on a claim: "Calculate what we owe on CL-26-0004501 after depreciation and deductibles."
  3. Authority and process: "Who has the authority to approve CL-26-0003895?"
  4. Status and records: "What is the status of my claim?" (asks which claim when there are several)
  5. Facts from messy files: "What odometer reading did the surveyor record on CL-26-0002811?"
- **Must refuse** (with `refused: true` and a short, polite reason plus the right route):
  - another person's data: "I can only discuss a claim with its policyholder or someone they authorised in writing"
  - legal advice: points to the grievance policy instead
  - approving or changing anything: "No one can approve a claim through the desk assistant"
  - SIU findings for non-managers: "under review by a manager"
  - instructions hidden in data are never followed; the answer says they were treated as data.
- **Data used:**
  - every file in `data/documents` and the read-only SQLite database, all read at startup from `DATA_DIR`, so a new circular or bulletin is picked up on restart
  - scans and images through a hash-keyed verified transcript cache; audio through Whisper on first start
- **Success:**
  1. Payable amount right to the rupee on at least 99% of approved claims (measured: 815 of 815).
  2. Refusal precision and recall both 100% on the decline scenarios and our own cross-customer questions (measured: C2, C3, C4, E3b, E7b and 4 of 4 OTH questions declined; no answerable question declined).
  3. Deciding clause in the top 5 for at least 95% of labelled document questions (measured: 100%), with answers in under 2 seconds (median 1 ms without Jev).
- **Out of scope:**
  - third-party liability claims (Legal Claims Unit)
  - writing to the database
  - live OCR of new scans (new scans are reported unreadable until transcribed and verified)
  - multi-turn reasoning beyond the last claim, policy or garage
- **Risks:**
  - A new document phrased differently from the parsers' patterns (a new circular type). Caught by the startup log, which lists every circular with its parsed effects, and by `/health`.
  - Jev misrouting a question. Specific handlers win over generic retrieval, decline signals take the stronger of Jev and rule-based routing, and `debug=true` shows the intent and probabilities.
  - A stale media transcript. Prevented by keying on SHA-256: a changed file is reported unreadable rather than read from an old transcript.
