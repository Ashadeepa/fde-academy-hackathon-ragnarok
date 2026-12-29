# Odin's Ledger: LaneSure claims desk assistant

**Models judge. Code computes. Every answer cites its clause.**

An assistant for an insurance claims desk. Customers and claims staff ask questions in plain words, by text or voice. It answers from the policy documents and the claims database, shows the clause behind every answer, and refuses what it must.

Built by team **Odin's Ledger** at the FDE Academy Hackathon RAGnarök (Goa, 18 to 19 December 2026), where it was shortlisted for the final 15 of 41 entries.

| | |
|---|---|
| **Try it** | [Live app](https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app/ui) (sign-in required, ask the team for a demo account) · [API docs](https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app/docs) |
| **Watch** | [Video walkthrough](https://drive.google.com/file/d/1kUtufsP6N0WXVNt1vIsJUHQM2Np1Fg2T/view) (10 min) |
| **Slides** | [Open the 18-slide deck](https://docs.google.com/presentation/d/1jHFmklK6ysczQoTa6Z9v4MguV15LLqhUrosv6Q96v-I/view) |
| **Team** | Ashadeepa Debnath ([@Ashadeepa](https://github.com/Ashadeepa)), Divakaran Ramu ([@divakaranr](https://github.com/divakaranr)), Sajitha Sivan ([@Saji-Lab](https://github.com/Saji-Lab)), Nisad Ghogre ([@ghogrenishad](https://github.com/ghogrenishad)) · [TEAM.md](TEAM.md) |

## What it does

- **Works out payouts to the rupee.** The payable amount on any claim, calculated in code from the policy wording. It matches the stored amount on all 815 approved claims.
- **Follows the rules actually in force.** Circulars, endorsements and garage bulletins change the answer, and it reads scanned documents from checked transcripts.
- **Protects data.** Customers only see their own claims, phone numbers are masked for staff below manager, and instructions hidden in documents are never followed.

## How it works

1. **Sign in.** Your role comes from LaneSure's staff and customer records.
2. **Understand.** TypeSafe Jev works out what is being asked, and whether it should be refused.
3. **Guard.** Access is checked before any record is read.
4. **Compute.** Plain code does every lookup and every sum. For document questions, an LLM drafts the answer from the retrieved clauses and code checks it.
5. **Answer.** With the value, the sources, and personal data masked for the role.

The full detail is in [docs/HOW_IT_WORKS.md](docs/HOW_IT_WORKS.md), with [architecture diagrams](docs/architecture/architecture.html).

## Results

| Check | Result |
|---|---|
| Official RAGnarök scenarios, live | **110 / 110** |
| Payouts vs the claims database | **815 / 815** to the rupee |
| Approver vs the recorded approver | **815 / 815** |
| Deciding clause in the top 5 results | **100%** |

How these were measured: [EVALUATION.md](EVALUATION.md).

## Run it locally

```bash
pip install -r app/requirements.txt
cp app/.env.example app/.env                     # add your API keys
python tools/set_password.py --demo ST-003 ST-031 CU-11971   # demo sign-ins
python app/app.py                                # open http://localhost:8000/ui
```

## Since the hackathon

The panel judged the version submitted on 19 December 2026. Added since, partly in response to its feedback:

- A guided demo, a view of how each answer was made, and light and dark themes
- Sign-in and a KPI dashboard for claims managers
- Tracing in LangSmith, and keys in Google Secret Manager
- A rule coverage report, which found and fixed one missed rule

---

*LaneSure General Insurance is fictional. Every name, number and record here is synthetic.*
