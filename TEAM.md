# Who built what (teams of two)

**Team: Odin's Ledger**

| Person | GitHub handle | What they built | Key commits |
|---|---|---|---|
| Ashadeepa Debnath | [Ashadeepa](https://github.com/Ashadeepa) | The whole assistant, working with Claude Code as the AI coding tool: ingestion and rule parsing, the deterministic calculator and approver logic, Jev judgments, Pinecone hybrid retrieval, the checked LLM answer step, Sarvam voice, Upstash conversation memory, the mobile UI, the evaluation scripts, the architecture diagrams and the Cloud Run deployment | `de90999` first assistant, `853302a` LLM answers and Pinecone, `9a6f99d` QA catalogue fixes, `70a699f` Redis memory, `2ba8379` deploy |
| Divakaran Ramu | (add handle) | Testing and use-case verification. Built the QA test catalogue: the 53 official checks, plus critical tests for the API, retrieval, database, calculations, security, ingestion, citations, conversation and non-functional behaviour. Ran it against the assistant and logged defects with expected and actual results. Those findings led to fixes in `9a6f99d`: PDF tables that failed to parse without poppler (wrong amounts and 0% depreciation), claim IDs that could be probed, role checks, and invalid cost data. Re-verified the fixes afterwards. | `9a6f99d` |
| Sajitha Sivan | (add handle) | Discovery: studied the brief, the data kit and the business problem, and found the requirements, risks and tricky cases (conflicting documents, planted instructions, access rules) that shaped the design. | |
| Nisad Ghogre | [ghogrenishad](https://github.com/ghogrenishad) | Improved the MVP version, updated the code and ran end-to-end testing: built a modular version of the assistant with its own test suite, and his questions and merge notes exposed the gaps and shared defects that were then fixed here (see EVALUATION.md section 7 and DECISIONS.md decision 6). | [his repository](https://github.com/ghogrenishad/fde-academy-hackathon-ragnarok/commits/main) |
