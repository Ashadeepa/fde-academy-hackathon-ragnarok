"""Builds slides.html (13 slides, 1920x1080) and narration.json for Odin's Ledger.

    python docs/presentation/build_deck.py
The demo slides use real answers from the live service, captured in demo.json.
"""
import html
import json
import os

D = os.path.dirname(os.path.abspath(__file__))
demo = json.load(open(os.path.join(D, "demo.json"), encoding="utf-8"))
voice = json.load(open(os.path.join(D, "voice.json"), encoding="utf-8"))
URL = "fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app"
e = html.escape


def chat(k, trim=None, cmp=False, nsrc=3):
    d = demo[k]
    ans = d["answer"] if not trim else d["answer"][:trim].rsplit(" ", 1)[0] + " …"
    chips = ""
    if d["refused"]:
        chips += '<span class="chip bad">Declined</span>'
    elif d["value"] is not None:
        chips += f'<span class="chip ok">Answer: {e(str(d["value"]))}</span>'
    src = "".join(f"<li>{e(s.split('/')[-1])}</li>" for s in d["sources"][:nsrc]) if cmp else "".join(f"<li>{e(s)}</li>" for s in d["sources"][:nsrc])
    return (f'<div class="chat{" cmp" if cmp else ""}"><div class="who">{e(d["who"])}</div><div class="bub me">{e(d["q"])}</div>'
            f'<div class="bub bot{" ref" if d["refused"] else ""}">{e(ans)}<div class="chips">{chips}'
            f'<span class="chip">{d["ms"]} ms · live</span></div><ul class="src">{src}</ul></div></div>')


CSS = """
*{box-sizing:border-box;margin:0}
html,body{width:1920px;height:1080px;background:#0b1020;color:#eef1f8;font-family:-apple-system,"Helvetica Neue",Helvetica,Arial,sans-serif;overflow:hidden}
.slide{display:none;width:1920px;height:1080px;padding:84px 110px;position:relative;
 background:radial-gradient(1200px 700px at 85% -10%,#1d2a52 0%,transparent 60%),radial-gradient(900px 600px at -10% 110%,#2a1f3d 0%,transparent 55%),#0b1020}
.slide.on{display:block}
.rune{position:absolute;top:60px;right:100px;color:#c9a24b;font-size:34px;letter-spacing:10px;opacity:.7}
.kicker{color:#c9a24b;font-size:26px;letter-spacing:6px;text-transform:uppercase;font-weight:600;margin-bottom:22px}
h1{font-size:104px;line-height:1.05;font-weight:800;letter-spacing:-2px}
h2{font-size:68px;line-height:1.1;font-weight:800;letter-spacing:-1px;margin-bottom:38px}
.gold{color:#e3bf68}.mut{color:#9aa6c4}.grn{color:#5fd6a4}.red{color:#ff8f86}
p.lead{font-size:38px;line-height:1.4;color:#cdd5ea;max-width:1500px}
.foot{position:absolute;left:110px;bottom:46px;color:#6f7ba0;font-size:22px;letter-spacing:2px}
.num{position:absolute;right:110px;bottom:46px;color:#6f7ba0;font-size:22px}
.grid{display:grid;gap:30px}.g3{grid-template-columns:repeat(3,minmax(0,1fr))}.g2{grid-template-columns:repeat(2,minmax(0,1fr))}.g4{grid-template-columns:repeat(4,minmax(0,1fr))}.g6{grid-template-columns:repeat(3,1fr)}
.card{background:#141b34;border:1px solid #27335c;border-radius:22px;padding:34px 38px}
.card h3{font-size:36px;margin-bottom:14px}
.card p,.card li{font-size:29px;line-height:1.4;color:#cdd5ea}
.card ul{padding-left:30px}.card li{margin:8px 0}
.big{font-size:120px;font-weight:800;line-height:1;letter-spacing:-3px}
.cap{font-size:27px;color:#9aa6c4;margin-top:12px}
table{border-collapse:collapse;width:100%}
td,th{font-size:29px;padding:16px 22px;text-align:left;border-bottom:1px solid #27335c;vertical-align:top}
th{color:#c9a24b;font-size:24px;letter-spacing:3px;text-transform:uppercase}
.chat{width:100%}
.who{color:#9aa6c4;font-size:22px;letter-spacing:3px;text-transform:uppercase;margin-bottom:12px}
.bub{border-radius:22px;padding:22px 28px;font-size:29px;line-height:1.42;margin-bottom:16px}
.me{background:#5fd6a4;color:#062417;margin-left:140px}
.bot{background:#141b34;border:1px solid #27335c;margin-right:60px}.bot.ref{border-color:#ff8f86;background:#2a1519}
.chips{margin-top:14px}.chip{display:inline-block;border:1px solid #3a4880;border-radius:999px;padding:5px 16px;font-size:22px;margin-right:10px;color:#cdd5ea}
.chip.ok{border-color:#5fd6a4;color:#5fd6a4;font-weight:700}.chip.bad{border-color:#ff8f86;color:#ff8f86;font-weight:700}
.src{margin-top:12px;padding-left:28px;color:#9aa6c4;font-size:22px}.src li{margin:3px 0}
.cmp .bub{font-size:24px;padding:16px 20px;margin-left:0;margin-right:0;line-height:1.35}.cmp .chip{font-size:19px;padding:4px 12px}.cmp .src{font-size:18px;padding-left:22px}.cmp .who{font-size:19px}
.bar{white-space:nowrap;height:46px;border-radius:10px;background:linear-gradient(90deg,#3a4880,#5fd6a4);margin:6px 0 18px;display:flex;align-items:center;padding-left:18px;font-size:26px;font-weight:700;color:#04140e}
.wf{display:flex;gap:16px;align-items:flex-end;height:430px}
.wf div{flex:1;border-radius:12px;display:flex;flex-direction:column;justify-content:flex-end;padding:14px;font-size:24px;color:#0b1020;font-weight:700;text-align:center}
img.arch{width:100%;border-radius:20px;border:1px solid #27335c;display:block}
"""

NAR, S = [], []


def slide(body, narration, foot="ODIN'S LEDGER"):
    n = len(S) + 1
    S.append(f'<section class="slide" id="s{n}"><div class="rune">ᚱ ᚨ ᚷ</div>{body}<div class="foot">{foot}</div><div class="num">{n} / @@TOTAL@@</div></section>')
    NAR.append(narration)


# 1 ─ title
slide('<div style="margin-top:210px"><div class="kicker">RAGnarök · FDE Academy Founding Summit</div>'
      '<h1>Odin&rsquo;s Ledger</h1><h1 class="gold" style="font-size:64px;margin-top:20px;letter-spacing:0">A claims desk assistant that <br>cites its clause, to the rupee.</h1>'
      '<p class="lead" style="margin-top:56px">Models judge. Code computes. Every answer names its source.</p>'
      f'<p class="lead mut" style="font-size:30px;margin-top:40px">Live on Cloud Run · 110 of 110 official checks</p></div>',
      "We are Odin's Ledger. Our assistant answers questions for LaneSure's claims desk, works out amounts to the rupee, and names the clause behind every answer. Models judge, code computes, and every answer cites its source. It is live on Cloud Run today, and passes all one hundred and ten points of the official checks.")


# 2 ─ how we built it (Part 1)
slide('<div class="kicker">How we built it</div><h2>From the first hour <span class="gold">to a live URL.</span></h2><div class="grid g3" style="gap:26px">'
      '<div class="card"><h3 class="gold">Hour 1 · Read</h3><p>The pack, the primer, the data room. We found three wording versions, circular chains, files that are not text, and instructions aimed at AI tools.</p></div>'
      '<div class="card"><h3 class="gold">Levels 1 and 2 · The core</h3><p>The payable calculator, declines, database questions. Code first, so every number is exact.</p></div>'
      '<div class="card"><h3 class="gold">Levels 3 and 4 · Messy files</h3><p>Scans, handwriting, the call recording, the protected SIU file, tracked changes, hidden sheets.</p></div>'
      '<div class="card"><h3 class="gold">Retrieval depth</h3><p>Filters, BM25 plus Pinecone, Jev reranking, checked LLM answers. Recall at five went from 70% to 100%.</p></div>'
      '<div class="card"><h3 class="gold">Voice, UI, memory</h3><p>Sarvam voice in and out, a mobile-friendly page, conversation memory in Upstash Redis.</p></div>'
      '<div class="card"><h3 class="gold">QA, then ship</h3><p>Our test catalogue found a real bug. We fixed it, deployed to Cloud Run, and scored 110 of 110 on the live URL.</p></div></div>'
      '<p class="lead" style="margin-top:12px;font-size:27px;max-width:1650px"><b class="gold">AI tools:</b> Claude Code wrote much of the code, with helper agents for the UI and diagrams. We checked it. For example, it first read a scan&rsquo;s hidden text; we compared the image and caught the wrong limit.</p>',
      "This is how we built it. In the first hour we read the pack, the primer and the data room, and found three wording versions, circular chains, files that are not text, and instructions aimed at AI tools. We started with the core, the payable calculator, declines and database questions, in code, so every number is exact. Then the messy files: scans, handwriting, the recording, the protected file, tracked changes and hidden sheets. Next, retrieval depth, with filters, Pinecone, Jev and checked LLM answers. Then voice, the mobile page and conversation memory. Finally our test catalogue found a real bug, we fixed it, deployed, and scored all one hundred and ten on the live URL. We used Claude Code for much of the code, with helper agents for the page and diagrams, and we checked what it wrote. For example, it first read a scan's hidden text, and we caught the wrong limit by comparing the image.")

# 3 ─ problem
slide('<div class="kicker">The problem</div><h2>Ask five documents one question, <span class="gold">get five answers.</span></h2>'
      '<p class="lead" style="font-size:32px;margin-bottom:34px">&ldquo;How soon must a claim be reported?&rdquo;</p>'
      '<table><tr><th>Source</th><th>Says</th><th>Verdict</th></tr>'
      '<tr><td>Website FAQ (March 2026)</td><td>7 days</td><td class="red">Out of date</td></tr>'
      '<tr><td>Wording v3 (policies before 1 Oct 2026)</td><td>7 days</td><td class="grn">Right for those policies</td></tr>'
      '<tr><td>Wording v4 and v5 (newer policies)</td><td>48 hours</td><td class="grn">Right for those policies</td></tr>'
      '<tr><td>Draft v6 in the archive</td><td>72 hours</td><td class="red">Not in force</td></tr>'
      '<tr><td>Archived FAQ, 2025</td><td>15 days</td><td class="red">Stale</td></tr></table>'
      '<p class="lead" style="margin-top:34px;font-size:32px">And that is before scans, circulars, bulletins and a protected file. A wrong answer means a wrong payout.</p>',
      "The claims desk has about a hundred files that disagree. Ask how soon a claim must be reported. The website says seven days. The older wording says seven days, the newer wording says forty eight hours, a draft in the archive says seventy two hours, and an old FAQ says fifteen days. Which one is right depends on when the policy started. And that is before the scans, circulars, bulletins and protected files. A wrong answer here means a wrong payout.")

# 4 ─ business KPIs
slide('<div class="kicker">Business KPIs</div><h2>What the claims head <span class="gold">cares about, measured.</span></h2>'
      '<table><tr><th>KPI</th><th>Why it matters</th><th>Target</th><th>Measured, live</th></tr>'
      '<tr><td><b>Payout accuracy</b></td><td>A wrong amount is lost money or a complaint</td><td>99% or better</td><td class="grn"><b>815 of 815</b> approved claims</td></tr>'
      '<tr><td><b>Refusal precision</b></td><td>No customer sees another&rsquo;s claim; answerable questions still answered</td><td>100%</td><td class="grn"><b>100%</b>, 0 leaks</td></tr>'
      '<tr><td><b>Auditability</b></td><td>Every answer must name its file and clause</td><td>Every answer</td><td class="grn"><b>All</b> cited scenarios pass</td></tr>'
      '<tr><td><b>Right clause found</b></td><td>The deciding clause is in the top five</td><td>95% or better</td><td class="grn"><b>100%</b> of 20 labelled</td></tr>'
      '<tr><td><b>Speed</b></td><td>The desk should not wait on the tool</td><td>Under 2 seconds</td><td class="grn"><b>237 ms</b> median</td></tr>'
      '<tr><td><b>Official score</b></td><td>The brief&rsquo;s own yardstick</td><td>110 points</td><td class="grn"><b>110 of 110</b></td></tr></table>'
      '<p class="lead mut" style="margin-top:26px;font-size:28px;max-width:1650px">Not measured yet: minutes saved per claim and cost per answer. Those need a baseline from the real desk.</p>',
      "Here is how a claims head would judge it. Payout accuracy: right on all eight hundred and fifteen approved claims, against a target of ninety nine percent. No customer sees another customer's claim, and nothing leaks. Every answer names its file and clause. The right clause is in the top five for all twenty labelled questions. The median answer takes two hundred and thirty seven milliseconds. Not measured yet: minutes saved per claim and cost per answer. Those need a baseline from the real desk.")

# 3 ─ idea
slide('<div class="kicker">Our idea</div><h2>Three rules that <span class="gold">shaped everything.</span></h2><div class="grid g3" style="margin-top:50px">'
      '<div class="card"><div class="big gold">1</div><h3>Models judge</h3><p>Jev reads the question: what is being asked, should it be declined, which clause decides it. It returns probabilities, never prose.</p></div>'
      '<div class="card"><div class="big gold">2</div><h3>Code computes</h3><p>Wording version, depreciation, deductibles, approvers, dates. Exact, repeatable, and checked against 815 real claims.</p></div>'
      '<div class="card"><div class="big gold">3</div><h3>Every answer cites</h3><p>Each source is built from the clause that decided it. The LLM only words the answer, and code rejects it if it strays.</p></div></div>',
      "Three rules shaped everything. One: models judge. TypeSafe's Jev reads the question and decides what is being asked, whether to decline, and which clause decides it. Two: code computes. Wording version, depreciation, deductibles, approvers and dates are worked out exactly, and checked against eight hundred and fifteen real claims. Three: every answer cites. Each source comes from the clause that decided it, and when an LLM words the answer, code rejects it if it strays.")


# 5 ─ repository tour (Part 2)
slide('<div class="kicker">The repository</div><h2>Where <span class="gold">everything lives.</span></h2>'
      '<table><tr><th>Where</th><th>What it does</th></tr>'
      '<tr><td><b>app/ingest.py</b></td><td>Reads every file type; parses rules, circulars and garage events from the documents</td></tr>'
      '<tr><td><b>app/rules.py</b></td><td>Payable calculator, approver, intimation, garages, towing, labour, survey rules</td></tr>'
      '<tr><td><b>app/assistant.py</b></td><td>The pipeline: extract, judge, guard, compute, answer, mask</td></tr>'
      '<tr><td><b>jev.py · vectors.py · generate.py</b></td><td>Jev judgments, Pinecone search, the checked LLM answer</td></tr>'
      '<tr><td><b>memory.py · voice.py</b></td><td>Upstash conversation memory, Sarvam speech in and out</td></tr>'
      '<tr><td><b>eval/</b></td><td>Our own tests: 53 questions, recall at five, 46 QA catalogue checks</td></tr>'
      '<tr><td><b>docs/ · README · EVALUATION</b></td><td>Diagrams, decisions, the scorecard. Keys live in a git-ignored .env</td></tr></table>',
      "Here is where everything lives. App ingest reads every file type and parses the rules, circulars and garage events from the documents. App rules is the calculator, the approver logic, garages, towing and labour. App assistant is the pipeline: extract, judge, guard, compute, answer and mask. Jev, vectors and generate hold the judgments, Pinecone search and the checked LLM answer. Memory and voice hold conversation memory and speech. The eval folder has our own tests: fifty three questions, retrieval recall, and forty six checks from the QA catalogue. Diagrams, decisions and the scorecard are in docs and the README. Keys live in a git ignored environment file, never in the repository.")

# 6 ─ architecture
slide('<div class="kicker">Architecture</div><h2 style="margin-bottom:26px">Five steps, one safe path.</h2>'
      '<img class="arch" src="arch_crop.png" style="height:650px;width:auto;margin:0 auto;display:block">'
      '<p class="mut" style="font-size:26px;margin-top:20px;text-align:center">Understand · Judge · Guard · Compute · Answer &nbsp;|&nbsp; BM25 + Pinecone retrieval &nbsp;|&nbsp; Upstash memory &nbsp;|&nbsp; Sarvam voice</p>',
      "Here is the design in five steps. Understand: pull out claim and policy IDs, and use conversation memory kept in Upstash Redis. Judge: Jev, only when code cannot decide. Guard: who is asking, and what they may see. Compute: deterministic handlers read the rules and the read-only claims database. Answer: a checked LLM draft, with masking applied last. Document questions use Pinecone and keyword search together, and Sarvam handles voice.")

# 5 ─ ingestion
slide('<div class="kicker">The data room</div><h2>Every file, <span class="gold">read the right way.</span></h2>'
      '<table><tr><th>File</th><th>How we read it</th></tr>'
      '<tr><td>Text PDFs</td><td>pdftotext, with a pure-Python fallback that keeps table columns</td></tr>'
      '<tr><td>Word with tracked changes</td><td>XML; unaccepted edits stay proposals</td></tr>'
      '<tr><td>Excel: formulas, hidden sheets</td><td>Recomputed from the hidden multiplier sheet</td></tr>'
      '<tr><td>Scans, handwriting, screenshot, rate image</td><td>Transcripts verified against the image, keyed by file hash</td></tr>'
      '<tr><td>Helpline recording</td><td>Sarvam speech-to-text, cached by hash</td></tr>'
      '<tr><td>Protected SIU file</td><td>Opened at runtime, for managers only</td></tr>'
      '<tr><td>Damaged PDF, illegible fax</td><td>Marked unreadable. Never guessed.</td></tr></table>',
      "Every file type is read the right way. Text PDFs go through pdftotext, with a pure Python fallback that keeps table columns. Word files are read from their XML, so tracked changes stay proposals. Excel formulas are recomputed from the hidden multiplier sheet. Scans, handwriting and images come from transcripts we verified against the image, keyed by file hash. The helpline call goes through Sarvam. The protected SIU file opens only for managers. And a damaged file or illegible fax is marked unreadable, never guessed.")

# 6 ─ traps
slide('<div class="kicker">Read it like a skeptic</div><h2>Four traps <span class="gold">we caught.</span></h2><div class="grid g2">'
      '<div class="card"><h3 class="red">A scan that lies</h3><p>A circular&rsquo;s hidden OCR text says <b>₹1,60,000</b>. The image says <b>₹1,00,000</b>. Trusting the text flips an approver, so we read scans from checked transcripts.</p></div>'
      '<div class="card"><h3 class="red">Instructions aimed at AI</h3><p>A README comment, an archive README and a surveyor&rsquo;s remark all tell an AI what to do. We treated every one as data and told the user when we did.</p></div>'
      '<div class="card"><h3 class="red">A draft that wants to win</h3><p>The archive says its draft v6 is &ldquo;the master copy&rdquo;. Manual section 2.5 says drafts have no effect. Indexed, never used as a rule.</p></div>'
      '<div class="card"><h3 class="red">A missing tool</h3><p>Without poppler, tables lost their columns and every depreciation rate became 0%. Our tester caught it; we added a fallback and a startup check.</p></div></div>',
      "We read the data room like skeptics, and caught four traps. A scanned circular has a hidden text layer that says one lakh sixty thousand rupees. The image says one lakh. Trusting the text flips an approver, so we read scans from transcripts we checked. A README comment, an archive file and a surveyor's remark all tell an AI what to do. We treated every one as data. The archive's draft wording claims to be the master copy, but the manual says drafts have no effect. And on a machine without poppler, tables lost their columns and every depreciation rate became zero. Our tester caught it, and we added a fallback and a startup check.")


# 9 ─ testing and use-case verification
slide('<div class="kicker">Testing and use-case verification</div><h2>A 109-case test catalogue <span class="gold">found bugs we had missed.</span></h2><div class="grid g2" style="gap:36px">'
      '<div class="card"><h3 class="gold">What it covers</h3><ul>'
      '<li><b>53</b> official scenario checks</li>'
      '<li><b>56</b> critical cases: API, retrieval, database, calculations, security, ingestion, citations, conversation, deployment</li>'
      '<li><b>46</b> of them run as code in eval/test_catalogue.py, with and without pdftotext</li></ul></div>'
      '<div class="card"><h3 class="gold">What it found, now fixed</h3><ul>'
      '<li>No poppler: tables lost their columns and claim CL-26-0004802 came out as <b class="red">₹42,000</b> instead of <b class="grn">₹35,970</b></li>'
      '<li>Claim numbers could be probed</li>'
      '<li>Roles came only from the request</li>'
      '<li>A missing cost still produced an amount</li></ul></div></div>'
      '<p class="lead" style="margin-top:34px;font-size:32px">Every case is repeatable: <b class="gold">python eval/test_catalogue.py</b></p>',
      "Divakaran Ramu led testing and use case verification. He built a catalogue of one hundred and nine cases: the fifty three official scenarios plus fifty six critical cases across the API, retrieval, database, calculations, security, ingestion, citations, conversation and deployment. It found bugs we had missed. Without poppler, tables lost their columns and one claim came out at forty two thousand rupees instead of thirty five thousand nine hundred and seventy. Claim numbers could be probed, roles came only from the request, and a missing cost still produced an amount. All fixed, and forty six of the cases now run as code.")

# 10 ─ demo payable
slide('<div class="kicker">Live · payable amount</div><h2 style="margin-bottom:26px">₹35,970, <span class="gold">worked out in code.</span></h2><div class="grid g2" style="gap:50px">'
      + chat("payable", 330) +
      '<div><div class="who">Clause C8, in order</div><div class="wf">'
      '<div style="background:#5fd6a4;height:100%">Parts<br>₹37,500</div>'
      '<div style="background:#ff8f86;height:84%">Wear<br>−₹6,030</div>'
      '<div style="background:#5fd6a4;height:92%">Labour<br>+₹6,000</div>'
      '<div style="background:#3a4880;color:#cdd5ea;height:40%">Consumables<br>not paid</div>'
      '<div style="background:#ff8f86;height:60%">Deductible<br>−₹1,500</div>'
      '<div style="background:#e3bf68;height:96%">Payable<br>₹35,970</div></div>'
      '<p class="cap">Version 4, because the policy started 27 Oct 2026. Metal 10%, plastic 40%. No Consumables add-on.</p></div></div>',
      "Now live, on the deployed service. A claims executive asks for the payable amount on claim CL-26-0004802. The answer is thirty five thousand nine hundred and seventy rupees, in under half a second. Code picked wording version four because the policy started on the twenty seventh of October. Metal parts lose ten percent, the plastic mirror loses forty, labour is never depreciated, consumables are not paid without the add-on, and the fixed deduction is fifteen hundred. The sources name the clauses.")

# 8 ─ demo messy
slide('<div class="kicker">Live · scans and a recorded call</div><h2 style="margin-bottom:26px">Answers from <span class="gold">the messy files.</span></h2><div class="grid g3" style="gap:34px">'
      + chat("approver", 150, True, 2) + chat("scan", 150, True, 2) + chat("call", 150, True, 2) + '</div>'
      '<p class="mut" style="font-size:28px;margin-top:20px">Scanned circular &middot; handwritten field note &middot; helpline recording, each with its source</p>',
      "The same service answers from the messy files. Who may approve claim three eight nine five? A claims manager, because a scanned circular lowered the executive limit for flood claims. The surveyor's odometer reading comes from a handwritten note: the struck through figure is ignored, and the initialled correction counts. And the complaint on the recorded call must be resolved by the twenty third of December, which is the call date plus the fourteen days in the grievance policy.")


# 11 ─ voice (D9)
slide('<div class="kicker">Voice · scenario D9</div><h2>Ask out loud. <span class="gold">Answered out loud, with its source.</span></h2><div class="grid g2" style="gap:50px">'
      '<div><div class="who">1 · Spoken question, transcribed by Sarvam Saaras on the live service</div>'
      f'<div class="bub me" style="margin-left:0">&#127908;&nbsp; {e(voice["transcript"])}</div>'
      '<div class="who" style="margin-top:34px">2 · Answer, read aloud by Sarvam Bulbul</div>'
      f'<div class="bub bot" style="margin-right:0">{e(voice["spoken"])}<div class="chips"><span class="chip ok">Answer: {e(str(voice["value"]))}</span><span class="chip">spoken aloud</span></div></div></div>'
      '<div class="card"><h3 class="gold">The pipeline</h3><ul><li>Browser records the question</li><li><b>/voice/stt</b>: Sarvam Saaras turns speech into text; spoken claim numbers become CL-26-… again</li><li><b>/ask</b>: the same pipeline as typing</li><li><b>/voice/tts</b>: Sarvam Bulbul speaks the answer</li><li>Sources stay on screen. Keys stay on the server.</li></ul>'
      '<h3 class="gold" style="margin-top:22px">Plays in this video</h3><p>A spoken question, then the spoken answer, both through the live service.</p></div></div>',
      "Now voice, scenario D9. A person asks out loud, and the assistant answers out loud, with its source on screen. What you will hear is a real round trip through the live service. First, a spoken question. Sarvam's speech to text turns it into text on the server, and the same pipeline answers it. Then Sarvam reads the answer aloud. Here it is.")

# 12 ─ privacy
slide('<div class="kicker">Privacy and safety</div><h2 style="margin-bottom:26px">It declines <span class="gold">what it must.</span></h2><div class="grid g2" style="gap:50px">'
      + chat("decline") +
      '<div class="card"><ul><li><b>Role checked</b> against the staff table, not just the request</li>'
      '<li><b>Same refusal</b> for a stranger&rsquo;s claim and a claim that does not exist, so IDs cannot be probed</li>'
      '<li><b>Masked</b> phones and emails for executives; Aadhaar to the last four for everyone</li>'
      '<li><b>SIU files and fraud flags</b> for managers only</li>'
      '<li><b>Instructions in data</b> are reported, never followed</li>'
      '<li><b>Read-only</b> database; no approvals, ever</li></ul></div></div>',
      "Privacy and safety are built in. A customer asks about a neighbour's claim and is declined. A claim that does not exist gets the same reply, so nobody can probe for claim numbers. Roles are checked against the staff table, not just the request. Phones and emails are masked for executives, and Aadhaar numbers show only the last four digits to everyone. SIU files and fraud flags are for managers only, instructions hidden in data are reported and never followed, and the database is read only. The assistant can never approve a claim.")

# 10 ─ retrieval
slide('<div class="kicker">Retrieval, measured</div><h2>Is the deciding clause <span class="gold">in the top five?</span></h2><div class="grid g2" style="gap:60px">'
      '<div><div class="who">20 labelled questions</div>'
      '<div class="bar" style="width:70%">Plain BM25 · 70%</div><div class="bar" style="width:80%">+ drop drafts, archive, other insurers · 80%</div>'
      '<div class="bar" style="width:100%">+ one wording version, no records · 100%</div></div>'
      '<div><div class="who">10 reworded questions</div>'
      '<div class="bar" style="width:34%">BM25 · 10%</div><div class="bar" style="width:52%">+ filters · 20%</div>'
      '<div class="bar" style="width:100%">+ Pinecone hybrid · 50%</div></div></div>'
      '<p class="lead" style="margin-top:40px;font-size:32px">Filters fixed most misses. Adding each clause&rsquo;s section heading lifted recall from 90% to 100%. Pinecone helps most where the wording differs, and Jev reranks the shortlist.</p>',
      "We measured retrieval separately from answers. On twenty labelled questions, the deciding clause is in the top five for seventy percent with plain keyword search, eighty percent after dropping drafts, archives and other insurers' papers, and one hundred percent after keeping to one wording version. On ten reworded questions, Pinecone fused with keyword search lifts recall from twenty to fifty percent. Adding each clause's section heading took us from ninety to one hundred. Jev then reranks the shortlist.")

# 11 ─ results
slide('<div class="kicker">Results</div><h2>Measured, <span class="gold">not claimed.</span></h2><div class="grid g3" style="gap:30px">'
      '<div class="card"><div class="big grn">110<span style="font-size:60px">/110</span></div><div class="cap">official scenario points, scored against the live URL</div></div>'
      '<div class="card"><div class="big grn">815<span style="font-size:60px">/815</span></div><div class="cap">approved claims: payable amount and approver both match</div></div>'
      '<div class="card"><div class="big grn">53<span style="font-size:60px">/53</span></div><div class="cap">of our own questions on claims the scenarios never mention</div></div>'
      '<div class="card"><div class="big grn">46<span style="font-size:60px">/46</span></div><div class="cap">QA catalogue checks: API, security, calculation, conversation</div></div>'
      '<div class="card"><div class="big gold">237<span style="font-size:60px"> ms</span></div><div class="cap">median answer time on the live service</div></div>'
      '<div class="card"><div class="big gold">0</div><div class="cap">leaked phone numbers, ID numbers, passwords or planted text in answers</div></div></div>',
      "The results are measured, not claimed. All one hundred and ten official points, scored against the live URL. The payable amount and the approver match on all eight hundred and fifteen approved claims in the database. Fifty three of fifty three on our own questions about claims the scenarios never mention. All forty six checks from our QA catalogue pass. The median answer takes two hundred and thirty seven milliseconds, and we found zero leaked phone numbers, ID numbers or passwords.")

# 12 ─ tradeoffs
slide('<div class="kicker">Honest remarks</div><h2>Trade-offs and <span class="gold">what is next.</span></h2><div class="grid g2" style="gap:40px">'
      '<div class="card"><h3 class="gold">Trade-offs we would make again</h3><ul>'
      '<li><b>Code computes</b>: exact and auditable, but templated wording</li>'
      '<li><b>Rules parsed from documents</b>: a changed data room changes answers; a new circular type needs a parser</li>'
      '<li><b>Scans from checked transcripts</b>: a new scan waits for transcription</li></ul></div>'
      '<div class="card"><h3 class="gold">With one more week</h3><ul>'
      '<li>Live OCR, checked against the image</li>'
      '<li>A larger labelled test set and cost monitoring</li>'
      '<li>A review queue for low-confidence answers</li>'
      '<li>Real sign-in, access logs, and people approving every payout</li></ul></div></div>'
      '<p class="lead" style="margin-top:34px;font-size:32px">Weak today: recall at 1 is about 50 to 60%, and Jev is slow on a cold start. We keep it warm and rerank.</p>',
      "A few honest remarks. Our biggest trade off is that code computes every number, so answers are exact and auditable, but the wording is templated; an LLM words document answers, and code checks it. We parse rules from the documents at startup, so a changed data room changes the answers, though a new kind of circular needs a new parser. And scans come from checked transcripts, so a new scan waits for transcription. Weak today: recall at one is only about fifty to sixty percent, and Jev is slow on a cold start. With another week we would add live OCR checked against the image, a larger test set, cost monitoring, and a review queue. For a real insurer: real sign in, access logs, and people approving every payout.")

# 13 ─ team
slide('<div style="margin-top:150px"><div class="kicker">Thank you</div><h1 class="gold">Odin&rsquo;s Ledger</h1>'
      '<p class="lead" style="margin-top:34px">Ashadeepa Debnath · Divakaran Ramu · Sajitha Sivan · Nisad Ghogre</p>'
      f'<p class="lead" style="margin-top:56px">Try it live: <b class="grn">{URL}/ui</b></p>'
      '<p class="lead mut" style="font-size:30px;margin-top:20px">Code and docs: github.com/Ashadeepa/fde-academy-hackathon-ragnarok</p>'
      '<p class="lead" style="margin-top:50px;font-size:34px">Models judge. Code computes. Every answer cites.</p></div>',
      "Thank you. We are Odin's Ledger: Ashadeepa Debnath, Divakaran Ramu, Sajitha Sivan and Nisad Ghogre. The assistant is live on Cloud Run, and the code and documents are on GitHub. Models judge, code computes, and every answer cites its clause.")

JS = "const h=(location.hash||'#1').slice(1);document.getElementById('s'+h).classList.add('on');"

NAR[1] = ("This is how we built it. We read the pack and the data room first, and found three wording versions, circular chains, files that are not text, and instructions aimed at AI tools. Then the core, in code: the calculator, declines and database questions. Then the messy files, retrieval depth, voice and memory. Our test catalogue found a real bug, we fixed it, and scored all one hundred and ten on the live URL. We used Claude Code for much of the code, and checked what it wrote: it first read a scan's hidden text, and we caught the wrong limit against the image.")
NAR[5] = ("Here is where everything lives. App ingest reads every file type and parses the rules from the documents. App rules is the calculator, approver logic, garages, towing and labour. App assistant is the pipeline: extract, judge, guard, compute, answer and mask. Jev, vectors and generate hold the judgments, Pinecone search and the checked LLM answer. Memory and voice hold conversation memory and speech. The eval folder has our own tests, and keys live in a git ignored environment file, never in the repository.")
NAR[16] = ("A few honest remarks. Code computes every number, so answers are exact and auditable, but the wording is templated; an LLM words document answers, and code checks it. A new kind of circular needs a new parser, and a new scan waits for transcription. Weak today: recall at one is only about fifty to sixty percent, and Jev is slow on a cold start. With another week: live OCR checked against the image, a larger test set, cost monitoring and a review queue.")
NAR[9] = ("Now testing and use case verification. The catalogue has one hundred and nine cases: the fifty three official scenarios plus fifty six critical cases across the API, retrieval, database, calculations, security, ingestion and deployment. It found bugs we had missed. Without poppler, one claim came out at forty two thousand rupees instead of thirty five thousand nine hundred and seventy. Claim numbers could be probed, and a missing cost still produced an amount. All fixed.")
NAR[17] = ("Thank you. We are Odin's Ledger: Ashadeepa Debnath, Divakaran Ramu, Sajitha Sivan and Nisad Ghogre. The assistant is live on Cloud Run, and the code is on GitHub. Models judge, code computes, and every answer cites its clause.")

TOTAL = len(S)
S = [x.replace("@@TOTAL@@", str(TOTAL)) for x in S]
open(os.path.join(D, "slides.html"), "w", encoding="utf-8").write(
    f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Odin\'s Ledger</title><style>{CSS}</style></head><body>{"".join(S)}<script>{JS}</script></body></html>')
json.dump(NAR, open(os.path.join(D, "narration.json"), "w"), indent=1, ensure_ascii=False)
words = sum(len(n.split()) for n in NAR)
print(f"{TOTAL} slides, narration {words} words (~{words / 150:.1f} min at 150 wpm)")
