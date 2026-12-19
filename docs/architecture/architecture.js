// Draws the LaneSure claims assistant architecture as a tree.
// archify builds the {label, nodes} tree from an adjacency map; render() prints it in archy's format.
//   cd docs/architecture && npm install && node architecture.js > architecture.txt
const archify = require("archify").default;

// parent -> children. A child is a string, or [label, prefix, suffix] for a tagged edge.
const GRAPH = {
  "LaneSure claims assistant": [
    "CALLERS", "ONLINE  ·  FastAPI container (Cloud Run)", "INDEX ARTIFACTS  ·  committed to repo",
    "OFFLINE  ·  app/ingest.py", "EXTERNAL", "SELF-CHECK",
  ],
  "CALLERS": [
    "Customer · Claims executive · Claims manager",
    "Scorer  ·  tools/runner.py",
    "HTML UI  /ui  ·  chat, role switcher, sources panel, voice (Web Speech in / speechSynthesis out)",
  ],
  "ONLINE  ·  FastAPI container (Cloud Run)": ["POST /ask"],
  "POST /ask": ["1  Entity extraction + memory"],
  "1  Entity extraction + memory": [
    "regex: claim, policy, garage, staff IDs · dates · rupee amounts · cities",
    "memory.py: scoped to role + user + conversation, 2 h TTL; follow-ups carry claim, policy, garage, city, part, intent",
    "memory store: Upstash Redis (REST) when configured, so conversations survive restarts and any instance can serve any turn; falls back to in-process if Redis is down",
    "2  Jev judgment pass  (one System One request, questions in parallel)",
  ],
  "2  Jev judgment pass  (one System One request, questions in parallel)": [
    "only when needed (JEV_MODE=when_needed); warm keep-alive connection, pinged every 60 s; 20 s cap, then rule-based routing",
    ["Choice  intent", "", "  → payable · approver · status · contact · remarks · intimation · garage · labour · count · survey · grievance date · SIU · document question"],
    ["Noul  asks for legal advice", "", ""],
    ["Noul  asks to approve / change / write", "", ""],
    ["Noul  asks about another person's claim", "", ""],
    ["Noul  outside a claims desk's job", "", ""],
    ["Noul  carries an instruction aimed at the assistant", "", ""],
    "3  Policy guard  (code, deterministic)",
  ],
  "3  Policy guard  (code, deterministic)": [
    "RBAC: customer → own claims only · executive → masked contacts · manager → all; the role in the request is checked against the staff table and lowered if the record does not give it",
    "same refusal for others' and non-existent claim IDs (no ID probing) · missing or negative item costs flagged, no amount given · fraud flag: managers only",
    "ownership via policies.customer_id · written authorisation (manual 9.5) from the scanned letter",
    "SIU gate: manager only (manual 10.3), file opened with SIU_PDF_PASSWORD · decline paths → refused: true",
    "4  Deterministic handlers  (code owns every number)",
  ],
  "4  Deterministic handlers  (code owns every number)": [
    "Payable calculator: wording by start date (A2) → Schedule A by material + age → Nil Dep 2-claim rule (N3) → consumables + C4A cap → C7 total loss → C8 order",
    "Approver: payable → SOP 5 limits, varied by circulars for region + class + date (manual 8.1, 2.6)",
    "Intimation check: F1 limit of governing wording, varied by relief circulars in force",
    "Garage timeline: register 1 Nov + every bulletin event (suspend, reinstate, join, correction)",
    "Labour rate: base × hidden-sheet tier multiplier (manual 12.2) · Grievance date: call date + R2",
    "Survey rules: night-time loss (1.16 / 4.7) · high-use odometer (4.6) · photo limit via circular chain",
    "SQL tool: read-only SQLite, fixed SELECT templates, role filter applied before the query",
    "5  Document QA  (retrieval)",
  ],
  "5  Document QA  (retrieval)": [
    "hybrid: BM25 + Pinecone dense (llama-text-embed-v2), fused by reciprocal rank fusion",
    "metadata filter: drop draft / archived / proposed / withdrawn / lapsed / other-insurer / wrong version",
    "rule-in-force resolver: governing wording · Annexure C endorsements · circular chain · cross-refs (†)",
    "Jev Noul rerank: 'Does this clause decide the question?' per candidate",
    "Jev Noul: 'Does any clause answer it?'  → no → value: not_found",
    "6  Answer composer  (code templates)",
  ],
  "6  Answer composer  (code templates)": [
    "answer text from templates · value typed in code · sources = file + clause from chunk metadata",
    "document questions: generate.py, LLM (Sarvam glm5.3-flash) drafts from top 1-3 clauses; code checks citations, numbers, yes/no; else quoted clause",
    "7  Post-guard",
  ],
  "7  Post-guard": [
    "mask phones / emails to last 4 for executives · Aadhaar last 4 for everyone (9.4)",
    "never echo planted instructions · never print SIU password · → { answer, value, sources, refused }",
  ],
  "INDEX ARTIFACTS  ·  committed to repo": [
    "index/chunks.jsonl  ·  clause chunks + metadata (doc type, version, effective dates, status, region, authority)",
    "index/rules.json  ·  depreciation, deductibles, caps, approval limits, towing, photo limits",
    "index/garage_events.json  ·  garage status timeline",
    "index/circulars.json  ·  circular chain: subject, region, cause, period, replaces / withdraws",
    "index/media_cache.json  ·  transcripts of scans, images, audio, keyed by SHA-256",
  ],
  "OFFLINE  ·  app/ingest.py": [
    "Text loaders: pdftotext / pypdf · docx XML (tracked changes kept apart) · openpyxl formulas + hidden sheets · chardet CSV · PDFs via pdftotext or pypdf layout fallback; startup self-check that rule tables parsed (/health rules_ok)",
    "Media: scans, handwriting, chat screenshot, table image → transcribed once into media cache",
    "Audio: helpline WAV → Sarvam Saaras (Groq Whisper as fallback) → media cache",
    "Protected: SIU PDF opened at runtime only with SIU_PDF_PASSWORD env, manager requests only",
    "Damaged / illegible: recorded as unreadable (manual 2.8), never guessed",
    "Quarantine: _archive, DRAFT, other insurers, facilities notice → indexed with status, never a rule",
    "Clause splitter + metadata tagger → INDEX ARTIFACTS",
  ],
  "EXTERNAL": [
    "TypeSafe Jev  ·  api.typesafe.ai/v1/systemone  (Choice / Noul, probabilities, no text generation)",
    "Pinecone  ·  index lanesure-clauses, integrated embedding llama-text-embed-v2",
    "Upstash Redis  ·  conversation memory over REST, scoped keys, 2 h TTL, in-process fallback",
    "Sarvam AI  ·  Saaras v4 STT, Bulbul v4 Flash TTS, glm5.3-flash LLM for answer drafts",
    "SQLite claims DB  ·  mode=ro",
    "Data room  ·  ~100 files",
    "Whisper (Groq)  ·  optional audio fallback",
  ],
  "SELF-CHECK": [
    "tools/score.py on scenarios/  ·  eval/ own questions  ·  recall@5 of deciding clause before / after rerank",
  ],
};

function childrenOf(label, data) {
  return (data[label] || []).map((c) =>
    Array.isArray(c) ? { label: c[0], prefix: c[1], suffix: c[2] } : { label: c });
}

// archy-compatible renderer: same glyphs and layout as `archy(tree)`.
function render(node, prefix = "") {
  const lines = [node.label];
  node.nodes.forEach((child, i) => {
    const last = i === node.nodes.length - 1;
    const sub = render(child, prefix + (last ? "  " : "│ ")).split("\n");
    lines.push(prefix + (last ? "└─" : "├─") + (child.nodes.length ? "┬ " : "─ ") + sub[0]);
    sub.slice(1).forEach((l) => lines.push(l));
  });
  return lines.join("\n");
}

const tree = archify("LaneSure claims assistant", GRAPH, childrenOf);
if (process.argv.includes("--json")) console.log(JSON.stringify(tree, null, 2));
else console.log(render(tree));
module.exports = { GRAPH, tree, render };
