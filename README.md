# PayPilot AI: Payment Failure Investigation Copilot

An AI system that investigates failed payment transactions using transaction
records, processing logs and payment documentation, and explains what happened
with evidence.

**Current status: Phase 6 (React dashboard).** Phase 1 gave us a PostgreSQL
database of synthetic payments, with an API to read each transaction and its
step-by-step processing logs. Phase 2 added a searchable knowledge base of
payment documentation in ChromaDB. Phase 3 handed those three functions to an
LLM (Claude) as tools: give it a transaction id and it looks things up on its
own, then returns a structured, cited investigation report. Phase 4 turns the
investigation into an explicit LangGraph workflow: code fetches the data,
classifies the failure and retrieves the right runbook, the LLM only writes
the analysis, and an automatic check sends bad reports back for one revision.
Phase 5 measures how well it works: 40 labelled scenarios, four systems
compared side by side (no docs, docs only, agent, workflow), scored on
probable-cause accuracy, citation validity, grounding, latency and cost.
Phase 6 adds a React dashboard: an overview of where payments fail, a
transaction search, the cited report next to the logs, the documents it cites
and the workflow path it took, follow-up questions answered from the same
evidence, and the evaluation results. The whole stack (PostgreSQL, ChromaDB,
API, dashboard) starts with one `docker compose up`.

All data is synthetic. No real merchants, cards or customers.

![PayPilot demo: overview, an investigation with clickable citations, a follow-up question](docs/demo.gif)

*Recorded in offline demo mode (`LLM_PROVIDER=offline`), so the report text is
rule-based. See [Recording the demo GIF](#recording-the-demo-gif) to record it
with Claude.*

## Quick start (Docker)

```powershell
copy .env.example .env        # then add ANTHROPIC_API_KEY, or set LLM_PROVIDER=offline
docker compose up --build
```

Open http://localhost:8080. The first start builds the images (the API image
includes the ~80 MB embedding model), loads the synthetic data into
PostgreSQL and indexes the docs into ChromaDB. Later starts skip all of that.

## Architecture

```mermaid
flowchart LR
    user([Support agent]) --> web

    subgraph browser [Browser]
        web["React dashboard<br/>Vite + TypeScript"]
    end

    subgraph api [FastAPI backend]
        routes["REST API<br/>/transactions /stats /knowledge<br/>/investigations /evaluations"]
        services["Services<br/>transactions, logs, stats"]
        rag["RAG retriever<br/>search_docs, get_chunk"]
        subgraph engines [Investigation engines]
            workflow["LangGraph workflow<br/>fetch, classify, retrieve,<br/>analyze, check, revise"]
            agent["Tool-calling agent"]
            followup["Follow-up Q&A"]
        end
        checks["Citation checks"]
    end

    web -- "/api (nginx or Vite proxy)" --> routes
    routes --> services
    routes --> rag
    routes --> engines
    engines -- tools --> services
    engines -- tools --> rag
    engines --> checks
    engines <--> claude[("Claude API<br/>or offline fake")]
    services --> pg[("PostgreSQL<br/>transactions + logs")]
    rag --> chroma[("ChromaDB<br/>doc chunks + MiniLM embeddings")]

    evalcli["scripts/evaluate.py<br/>40 labelled scenarios"] --> engines
    evalcli --> runs[("data/evaluation/runs")]
    routes -. reads .-> runs
```

How a request flows: the dashboard calls the API through `/api`. An
investigation pulls the transaction and its log from PostgreSQL, retrieves the
matching runbooks and code meanings from ChromaDB, and asks Claude for a
structured report in which every claim cites a log line, a transaction field
or a doc chunk. Code then checks every citation against what the model was
actually shown. Follow-up questions go through the same evidence and the same
checks. The evaluation script runs all four systems over 40 labelled
scenarios and writes results the dashboard reads.

## Evaluation results

The harness (Phase 5) compares four systems on 40 labelled scenarios:
**No RAG** (transaction + log only), **RAG only** (plus one doc search),
**Agent** (the model calls tools itself) and **Workflow** (the LangGraph
graph). Latest real run: **2026-12-18**, model `claude-haiku-5-5` (Anthropic's
small budget model, effort `medium`), all 40 scenarios, 160 runs, no errors,
total cost **$0.31**. Full report: [docs/evaluation-results.md](docs/evaluation-results.md).

| Metric | No RAG | RAG only | Agent | Workflow |
| --- | --- | --- | --- | --- |
| Probable-cause accuracy | 100% | 100% | 100% | 100% |
| Citation validity | 99% | 100% | 99% | 100% |
| Reports with a bad citation | 10% | 0% | 15% | 0% |
| Evidence recall | 100% | 100% | 96% | 99% |
| Doc grounding | 0% | 100% | 100% | 100% |
| Median latency | 8.0s | 11.3s | 13.1s | 11.6s |
| Model calls per run | 1.0 | 1.0 | 3.5 | 1.5 |
| Cost per run | $0.001 | $0.002 | $0.003 | $0.002 |

How to read it:

- **Accuracy is at the ceiling.** Even the budget model gets every probable
  cause right on these 40 synthetic scenarios, so accuracy does not separate
  the systems. Harder, messier scenarios would be needed for that.
- **Grounding is where they differ.** No RAG never cites documentation, and
  10% of its reports cite something it was never shown. The Agent cites docs
  but had the most bad citations (15% of reports). RAG only and the Workflow
  had none.
- **The Workflow is the best trade-off:** fully grounded with no hallucinated
  sources, using about half the input tokens of the Agent and 1.5 model calls
  per run instead of 3.5.

To run it yourself:

```powershell
.venv\Scripts\python.exe scripts\evaluate.py --estimate                  # cost estimate, calls nothing
.venv\Scripts\python.exe scripts\evaluate.py --model claude-haiku-5-5   # full run on Haiku, about $0.33
.venv\Scripts\python.exe scripts\evaluate.py                            # full run on the default model (about $13 with Opus)
```

The dashboard's **Evaluation** page shows the same numbers for every run,
with per-scenario results and the failures to read. The free offline run
(`--offline`) only checks the pipeline: its fake model reads the answer
straight from the response code, so it scores about 98% everywhere and says
nothing about Claude.

## What's in Phase 1

| Piece | File |
| --- | --- |
| PostgreSQL in Docker | `docker-compose.yml` |
| DB engine and session | `backend/app/database/connection.py` |
| Tables (ORM models) | `backend/app/database/models.py` |
| Merchants, terminals, response codes | `data/transactions/reference_data.json` |
| 40 hand-written payment scenarios (14 in Phase 1, 26 added in Phase 5) | `data/transactions/scenarios.json` |
| Data generator | `scripts/generate_data.py` |
| Seed script | `scripts/seed_db.py` |
| Services | `backend/app/services/transaction_service.py`, `log_service.py` |
| API | `backend/app/api/transactions.py`, `backend/app/main.py` |
| Tests | `tests/` |

### Tables

- `merchants`: who accepted the payment
- `terminals`: the POS device, SoftPOS app or e-commerce checkout used
- `response_codes`: what each code means (ISO 8583 codes like `05`, plus gateway codes like `GW-TIMEOUT`)
- `transactions`: one row per payment attempt (amount, card brand, status, response code, STAN, RRN...)
- `transaction_logs`: ordered log lines from each system the payment passed through

### The scenarios

| Transaction | Story | Code |
| --- | --- | --- |
| TXN-2026-001 | RM250 Visa chip, issuer declined | 05 |
| TXN-2026-002 | Mastercard online, insufficient funds | 51 |
| TXN-2026-003 | Visa contactless, expired card | 54 |
| TXN-2026-004 | Issuer didn't answer, no stand-in | 91 |
| TXN-2026-005 | Gateway timed out waiting for acquirer, reversal sent | GW-TIMEOUT |
| TXN-2026-006 | Cardholder failed 3DS OTP challenge | GW-3DS-FAIL |
| TXN-2026-007 | Approved online order | 00 |
| TXN-2026-008 | Duplicate of TXN-2026-007, rejected | GW-DUPLICATE |
| TXN-2026-009, 010 | Approved | 00 |
| TXN-2026-011 | Wrong PIN | 55 |
| TXN-2026-012 | Exceeds amount limit | 61 |
| TXN-2026-013 | Acquirer HSM failure | 96 |
| TXN-2026-014 | Invalid card number | 14 |
| TXN-2026-015 to 040 | Added for the Phase 5 evaluation: more declines, timeouts, 3DS failures and duplicates, plus harder stories (see "What's in Phase 5") | all of the above |

`TXN-2026-1001` onwards are random background traffic (mostly approvals),
generated with a fixed seed so the data is the same on every run.

Each scenario also has an `expected` block: the "answer key" for evaluating
the AI in Phase 5. It is deliberately **not** loaded into the database.

## What's in Phase 2 (RAG)

| Piece | File |
| --- | --- |
| 14 synthetic payment docs (codes, concepts, runbooks, policies) | `data/documentation/` |
| Load docs + front matter | `backend/app/rag/documents.py` |
| Split docs into chunks | `backend/app/rag/chunking.py` |
| Embedding models | `backend/app/rag/embeddings.py` |
| ChromaDB connection | `backend/app/rag/vector_store.py` |
| Build the index | `backend/app/rag/indexer.py`, `scripts/build_index.py` |
| `search_docs` (the future LLM tool) | `backend/app/rag/retriever.py` |
| Search API | `backend/app/api/knowledge.py` |
| Try a search from the terminal | `scripts/search_docs.py` |
| Tests | `tests/test_rag.py` |

### RAG in five minutes

**RAG (Retrieval-Augmented Generation)** means: before asking an LLM a
question, *retrieve* the most relevant pieces of your own documents and put
them in the prompt. The LLM then answers from that evidence instead of from
memory, which cuts down made-up answers and lets it cite sources. An LLM has
never seen PayPilot's runbooks, so without RAG it would guess.

RAG has two halves:

```
INDEXING (offline, scripts/build_index.py)
  Markdown docs -> split into chunks -> embed each chunk -> store in ChromaDB

RETRIEVAL (every question, search_docs)
  question -> embed it -> ChromaDB finds the nearest chunk vectors -> top-k chunks
```

- **Chunk**: a small, single-topic piece of a document. We split on `##`
  headings, so one chunk is usually one response code or one runbook step.
  Long sections are split further on paragraphs, with a little overlap. Each
  chunk starts with `Document title > Section` so it still makes sense alone.
- **Embedding**: a list of numbers (here 384) that represents the *meaning*
  of a text. Texts that mean similar things get vectors that point in similar
  directions, even with different words ("SMS code never arrived" lands near
  "OTP not received" in the 3DS doc).
- **Embedding model**: `all-MiniLM-L6-v2`, a small open model that ChromaDB
  runs locally on your CPU. No API key, no cost. The first run downloads it
  (~80 MB) into your user folder's `.cache\chroma`.
- **Vector database**: ChromaDB stores text + metadata + vector for each chunk
  and finds the nearest vectors fast. Think of a table with a special index
  for "rows most similar to this vector".
- **Cosine similarity / score**: how close two vectors' directions are. The
  API returns it as `score`; higher is more relevant. Scores around 0.5+ are
  a strong match with this model; below 0.3 is usually unrelated.
- **Metadata filters**: every chunk keeps `doc_id`, `title`, `section`,
  `category`, `source` and the response `codes` its doc covers. You can
  filter on them (e.g. only runbooks about `GW-TIMEOUT`), and `chunk_id`
  gives the LLM something exact to cite.
- **Keyword boost (simple hybrid search)**: small embedding models treat
  "05" and "55" as almost the same. So `search_docs` fetches a few extra
  candidates and adds a small bonus to a chunk whose heading starts with a
  code mentioned in the question. Try `"what does response code 05 mean"`.

Same rule as a database schema: **index and search must use the same
embedding model.** If you change `EMBEDDING_MODEL`, rebuild the index.

## What's in Phase 3 (LLM tool calling)

| Piece | File |
| --- | --- |
| Provider-neutral LLM interface | `backend/app/ai/llm.py` |
| Claude adapter (Anthropic SDK) | `backend/app/ai/anthropic_client.py` |
| The tools the model can call | `backend/app/ai/tools.py` |
| Report shape (facts, cause, evidence, actions, uncertainties) | `backend/app/ai/report.py` |
| System prompt | `backend/app/ai/prompts.py` |
| The investigation loop + citation check | `backend/app/ai/investigator.py` |
| API: `POST /investigations` | `backend/app/api/investigations.py` |
| Investigate from the terminal | `scripts/investigate.py` |
| Tests (scripted fake LLM, no API key) | `tests/test_investigation.py` |

### Tool calling in five minutes

An LLM on its own can only produce text. **Tool calling** (also called
function calling) lets it ask *your code* to do something:

1. We send the model the question plus a list of **tools**: a name, a
   description, and a JSON Schema for the arguments. Ours are
   `get_transaction`, `get_transaction_logs`, `search_docs` and
   `submit_report`.
2. Instead of answering, the model can reply with a **tool call**:
   `get_transaction({"transaction_id": "TXN-2026-001"})`.
3. Our code runs the real function (the same Phase 1/2 service functions the
   API uses) and sends the **tool result** back as text.
4. Repeat until the model has enough, then it calls `submit_report`.

```
you:    Investigate TXN-2026-001
model:  -> get_transaction(TXN-2026-001), get_transaction_logs(TXN-2026-001)   (two calls at once)
code:   <- transaction JSON, 12 log lines
model:  -> search_docs("response code 05 do not honour", response_code="05")
code:   <- 4 doc chunks, each labelled [chunk_id]
model:  -> submit_report({...facts, probable_cause, evidence, actions, uncertainties...})
code:   validate it, check every citation, return it
```

The model never touches the database. It only *asks*, and our code decides
what runs. That is also why it can't invent data it didn't fetch, as long as
we check what it cites.

Key ideas, in the order you meet them in the code:

- **Agent loop** (`investigator.py`): call the model, run any tools it asked
  for, send results back, repeat. It stops when a report arrives, and has
  safety stops: a turn limit (`INVESTIGATION_MAX_TURNS`), one nudge if the
  model answers in prose, and clear errors for a refusal or a cut-off answer.
- **Stateless API, so we keep the history**: each request to Claude carries
  the whole conversation so far. The adapter appends every model response
  unchanged and sends it back next time, like replaying a transaction log.
- **Structured output via a "submit" tool**: rather than parsing free text,
  the model must call `submit_report`, whose JSON Schema is generated from the
  Pydantic model `InvestigationReport`. With **strict tool use**
  (`"strict": true`) the API guarantees the arguments match the schema; we
  still validate with Pydantic, and send any error back so the model can fix
  and resubmit. Same idea as validating a request DTO with Bean Validation.
- **Citations you can check**: every fact and piece of evidence must cite
  `transaction:<field>`, `log:<sequence>` or `doc:<chunk_id>`. The toolbox
  remembers which log lines and chunks it actually returned, and
  `check_citations` flags anything else in `citation_warnings`. That catches
  made-up sources ("hallucinated citations"). It doesn't prove a claim is
  right; that is Phase 5's job.
- **Tool errors are data, not crashes**: a typo'd id or a bad argument goes
  back to the model as an error result (`is_error: true`) so it can correct
  itself, the way a human would retry a query.
- **Fail fast before spending tokens**: an unknown transaction returns 404
  and an empty docs index returns 503 *before* the model is called.
- **Effort** (`LLM_EFFORT`): how much the model reasons before answering:
  `low`, `medium` (default), `high`, `xhigh`, `max`. Higher is slower and uses
  more tokens. Thinking itself is always on for this model; effort is the dial.
- **Refusal fallback** (`LLM_REFUSAL_FALLBACK`, on by default): if Claude's
  safety filter ever declined a request, the API retries it on another model
  within the same call. Payment investigations shouldn't trigger it.

### Why this shape

- **Swappable provider.** The loop only knows `LLMClient`, `Conversation`,
  `ToolSpec`, `ToolCall`, `ToolResult` and `LLMTurn` (`llm.py`). Claude is
  one adapter. To add another provider, write a class with
  `start_conversation()` / `send_user_message()` / `send_tool_results()` that
  translates to that vendor's API, and add a branch in `create_llm_client`.
  Nothing else changes, and the tests show the loop works with any client.
- **Default model: Claude Opus 5.5** (`claude-opus-5-5`). Change
  `LLM_MODEL` to try others, e.g. `claude-sonnet-5-5` (cheaper, faster) or
  `claude-haiku-5-5` (cheapest). Phase 5's evaluation is the place to compare them.
- **A plain loop, not LangGraph.** In Phase 3 the flow was one loop with no
  branches, so LangGraph would only have added framework concepts. Phase 4
  added the workflow with branches per failure type (see below); this loop
  is still available as the `agent` engine.
- **Tests never call the real model.** `ScriptedLLM` in the tests plays the
  model's part from a script, so they check *our* code (tool execution, the
  loop, validation, citation checks, the API, the Claude adapter's request
  format) offline and for free.

## What's in Phase 4 (LangGraph workflow)

| Piece | File |
| --- | --- |
| The graph: nodes, edges, branches, retry loop; `run_workflow()` | `backend/app/ai/workflow/graph.py` |
| What each node does | `backend/app/ai/workflow/nodes.py` |
| Shared state and injected dependencies | `backend/app/ai/workflow/state.py` |
| Rule-based failure classification | `backend/app/ai/workflow/classifier.py` |
| One document search plan per failure type | `backend/app/ai/workflow/retrieval.py` |
| Analysis and revision prompts | `backend/app/ai/prompts.py` (bottom half) |
| Engine switch for the API and CLI | `backend/app/api/investigations.py` |
| Tests (scripted fake LLM, all 14 scenarios) | `tests/test_workflow.py` |

### The workflow

```
fetch_transaction -> fetch_logs -> classify_failure
                                         |
                 conditional edge: one branch per failure type
   issuer_decline_docs | network_system_docs | gateway_docs | authentication_docs | approved_docs | general_docs
                                         |
                                      analyze   <----------------+
                                         |                       |  problems found,
                                    check_report ----------------+  attempts left
                                         |
                                        END
```

| Node | Who | What it does |
| --- | --- | --- |
| `fetch_transaction` | code | Loads the transaction. Unknown id: 404. Empty docs index: 503. No tokens spent yet. |
| `fetch_logs` | code | Loads the processing log. |
| `classify_failure` | code | Looks up the response code's category (05 -> `ISSUER_DECLINE`, GW-TIMEOUT -> `GATEWAY_ERROR`, 00 -> `NO_FAILURE`...), finds where the payment stopped (the component of the first WARN/ERROR line) and any other transaction the log mentions. |
| `*_docs` (one of six) | code | Runs that failure type's search plan: the code's meaning, its runbook, the retry/escalation policy, a concept doc. Filters by category and response code, so the right runbook always comes back. |
| `analyze` | **LLM** | Gets everything above as one "evidence pack" and writes the report via `submit_report`. It can still call `search_docs`, or `get_transaction` for a related transaction (the original of a duplicate). |
| `check_report` | code | Citations point at things the model was really shown? Report category agrees with the response code's category? If not, and attempts are left, back to `analyze` with the draft and the list of problems. |

Print the live diagram with `python scripts\investigate.py --graph` and paste
it into <https://mermaid.live> to see it drawn.

### LangGraph in five minutes

LangGraph is a library for writing a process as a **graph**: **nodes** are
plain Python functions, **edges** say which node runs next. If you have used
Spring Batch or Spring State Machine, it is the same family of idea.

- **State** (`state.py`): one dict that flows through the graph. Each node
  receives it and returns *only the keys it changed*, e.g.
  `{"classification": ..., "branch": "gateway_docs"}`. LangGraph merges that in.
  We declare its shape with a `TypedDict`, so it reads like a DTO.
- **Reducers**: normally a returned key *replaces* the old value. Keys declared
  as `Annotated[list, operator.add]` are *appended to* instead, which is how the
  `path`, the tool-call trail and the token counts add up across nodes and retries.
- **Edges**: `add_edge("fetch_logs", "classify_failure")` is a fixed next step.
  `add_conditional_edges("classify_failure", route_to_retrieval, [...])` calls a
  small function that returns the name of the next node: that is the branch.
  The same mechanism makes the **loop**: after `check_report`, the router
  returns `"analyze"` (try again) or `END`.
- **Context / dependency injection**: the DB session, the vector store and the
  LLM client are not state (they never change and can't be saved). They go in
  `WorkflowDeps`, passed once as `graph.stream(..., context=deps)`, and every
  node reads them from `runtime.context`. Constructor injection, in effect.
- **Compile, then run**: `graph.compile()` checks the wiring (no node without a
  way in or out) and returns a runnable object. We build it once and reuse it.
  `stream()` runs it step by step and yields each node's changes; the CLI uses
  that to print progress live.

### Agent vs workflow: why both

Phase 3's **agent** lets the model decide every step. Phase 4's **workflow**
decides the steps in code and uses the model only for the part that needs
judgment. Compared with the agent:

- **Fewer model turns**: the data and docs arrive in the first message, so the
  model can often write the report in one turn instead of the agent's three or
  four (each turn re-sends the whole history, so fewer turns means fewer tokens).
- **More predictable**: the right runbook is always retrieved; the model can't
  forget to read the log or search for "55" when the code was "05".
- **Self-checking**: `check_report` catches made-up citations or a category
  that contradicts the response code, and gets one revision. If the second
  draft still fails, you get the report anyway, with the problems listed in
  `workflow.unresolved_issues` instead of a silent pass.
- **Easier to test**: five of the six steps are plain code with exact tests.

The agent is still useful: it can follow an unusual trail the workflow didn't
plan for. Both engines return the same result shape, so Phase 5 can compare
them on the same scenarios. The workflow is the default; pick with
`INVESTIGATION_ENGINE` in `.env`, `--engine` on the CLI, or `"engine"` in the API request.

Design notes:

- **Rules before the LLM.** The response code's category is already in the
  reference data, so classifying with code is instant, free and repeatable.
  The LLM can still disagree when the log tells a different story, but then it
  has to explain why, and the disagreement is flagged.
- **A fresh conversation per attempt.** A revision gets the full evidence pack,
  the previous draft, the problems found, and any extra searches from the first
  attempt. So the state holds only plain data and nothing depends on one chat session.
- **No checkpointer (yet).** LangGraph can save the state after each step to
  resume or pause for a human. Our runs take under a minute, so it isn't needed;
  it would be the next step for a human-approval stage.
- **The shared tool loop.** `analyze` reuses Phase 3's `run_until_report` and
  `check_citations` from `investigator.py`, so the safety stops (turn limit,
  one nudge, refusal and truncation errors) behave the same in both engines.

## What's in Phase 5 (evaluation)

| Piece | File |
| --- | --- |
| 40 labelled scenarios (26 new, 9 new kinds of log story) | `data/transactions/scenarios.json` (`expected` blocks), `scripts/generate_data.py` |
| Load and pick scenarios | `backend/app/evaluation/dataset.py` |
| The four systems compared | `backend/app/evaluation/systems.py` |
| Code-based scoring | `backend/app/evaluation/metrics.py` |
| Optional LLM judge | `backend/app/evaluation/judge.py` |
| The run loop, spending limit | `backend/app/evaluation/runner.py` |
| Cost estimate, prices | `backend/app/evaluation/estimate.py`, `pricing.py` |
| Results files (CSV, Markdown) | `backend/app/evaluation/report.py` |
| Offline fake LLM (free dry runs) | `backend/app/evaluation/fake_llm.py` |
| CLI | `scripts/evaluate.py` |
| Tests | `tests/test_evaluation.py` |

### Evaluation in five minutes

Unit tests check that *our code* behaves. An **evaluation** checks how well
the *AI* does, on a fixed set of cases with known right answers. LLMs are not
deterministic and a prompt change can quietly make things worse, so "it worked
on TXN-2026-001" is not evidence; a score over 40 labelled cases is.

- **Labelled dataset (the "gold set").** Each scenario in `scenarios.json` has
  an `expected` block written by hand: the right category, where the payment
  stopped, the root cause in words, the **key points** a correct report must
  make, the **log events** and **documents** a well-grounded report cites, and
  a difficulty. The answer key never goes into the database.
- **Harder cases on purpose.** 26 scenarios were added, including stories where
  the response code alone misleads: an issuer that approved too late after the
  gateway gave up (TXN-2026-029), a timeout reversal that was never acknowledged
  so the cardholder may be charged (030), a 91 generated by the acquirer because
  its network link was down (025), an approval by network **stand-in** with
  errors in the log (038), and a "duplicate" whose original had failed, so the
  customer never paid (037).
- **Ablation: compare systems that differ in one thing.** All four use the same
  model, report schema and citation check:

  | System | What the model gets | Question it answers |
  | --- | --- | --- |
  | `no_rag` | Transaction + log pasted in, no docs, no tools | What does the model know on its own? |
  | `rag_only` | The same + top 4 chunks of one plain search | What do the docs add? |
  | `agent` | Tools: it looks things up itself (Phase 3) | What does letting the model drive add? |
  | `workflow` | Code gathers and checks, model analyses (Phase 4) | What does a designed process add? |

- **Metrics, cheapest first.** Computed by code, free and repeatable:
  - *Probable-cause accuracy*: category right **and** every key point made.
    Key points are matched by phrases (e.g. `[["issuer","bank"],["declin","refus"]]`).
  - *Category accuracy*.
  - *Citation validity*: share of citations that point at something the system
    was really shown. An invalid one is a hallucinated source.
  - *Evidence recall*: share of the key log lines the report cites.
  - *Doc grounding*: does it cite a chunk from a relevant document?
  - *Latency, model calls, tokens, cost* per investigation.
- **LLM as judge (optional, `--judge`).** Phrase matching misses correct answers
  worded differently and can't spot invented details. A second model call gets
  the evidence, the answer key and the report, and returns a 0/1/2 root-cause
  grade plus any **unsupported claims**. Judges are lenient with their own
  family and can be wrong, so read a few of their reasons, and consider a
  different `--judge-model`.
- **Read the failures, not just the averages.** With 40 scenarios one case is
  2.5 points, so a 5-point difference between systems can be noise. `report.md`
  lists every run that went wrong and why.

Design notes:

- **Errors count as wrong.** A run that never produced a report scores zero
  instead of being dropped, so a flaky system can't look better by failing.
- **Same scorer for everyone.** The baselines go through the same
  `check_citations` as the agent and workflow, so citation validity is comparable.
- **The rule-based classifier is checked too.** `tests/test_evaluation.py`
  asserts that the Phase 4 classifier agrees with the labels on all 40
  scenarios, which also catches a mislabelled scenario.
- **Money safety.** A real run prints an estimate first, asks before spending,
  and stops at a spending limit (default: the high end of the estimate x 1.25,
  or `--max-cost`). `--offline` runs the whole pipeline with a rule-based fake
  model for free; its scores only show the pipeline works.

## What's in Phase 6 (React dashboard)

| Piece | File |
| --- | --- |
| Vite + React + TypeScript app | `frontend/` (`npm run dev`, port 5173) |
| Investigate page: report, citations, workflow path, logs, answer key | `frontend/src/pages/InvestigatePage.tsx`, `frontend/src/components/` |
| Transactions list and detail | `frontend/src/pages/Transactions*.tsx` |
| Evaluation results | `frontend/src/pages/EvaluationPage.tsx` |
| Overview: failures by category, code, merchant, entry mode, day | `frontend/src/pages/OverviewPage.tsx`, `backend/app/services/stats_service.py` |
| Follow-up chat on a report | `frontend/src/components/FollowUpChat.tsx`, `backend/app/ai/followup.py` |
| Docker: API and dashboard images, full stack | `backend/Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `docker-compose.yml`, `docker/api-entrypoint.sh` |
| Typed API client (mirrors the Pydantic models) | `frontend/src/api/` |
| New endpoints for the dashboard | `backend/app/api/{transactions,knowledge,investigations,evaluations,system}.py` |
| Offline demo mode (`LLM_PROVIDER=offline`) | `backend/app/ai/llm.py` |
| Tests | `tests/test_dashboard_api.py`, `frontend/src/test/` |

New API endpoints:

| Endpoint | What it gives the dashboard |
| --- | --- |
| `GET /transactions?status=&category=&q=&limit=&offset=` | One page of transactions, with total; `q` searches id, response code, merchant and order reference |
| `GET /stats/overview` | Totals, approval rate, failures by category, response code, merchant, entry mode and day |
| `POST /investigations/followup` | Answer a question about a report from the same evidence, with checked citations |
| `GET /knowledge/chunks/{chunk_id}` | The doc chunk a `doc:<chunk_id>` citation points at |
| `GET /investigations/graph` | The LangGraph workflow's nodes and edges, read from the compiled graph |
| `GET /evaluations/runs`, `GET /evaluations/runs/{run_id}` | Runs written by `scripts/evaluate.py` (read-only: the dashboard never starts a paid run) |
| `GET /evaluations/scenarios/{transaction_id}` | The answer key, to compare a live report with it |
| `GET /system/status` | Which model, whether the database and docs index are ready |

CORS is on for `http://localhost:5173` (setting `CORS_ORIGINS`), although in
development the Vite dev server proxies `/api/*` to `http://127.0.0.1:8000`,
so the browser only ever talks to one origin.

### The dashboard in five minutes

- **Every claim is clickable.** Each fact, evidence point and action carries a
  citation chip (`log 8`, `doc rc-issuer-declines::001`, `txn response_code`).
  Clicking one opens a side panel with the exact log line (and its
  neighbours), the transaction field, or the documentation chunk. Citations
  that failed the backend's check are shown in red with the reason, so a
  hallucinated source is visible, not hidden.
- **The workflow path is drawn from the real graph.** `GET /investigations/graph`
  returns LangGraph's own nodes and edges; the page highlights the ones this
  run visited, which retrieval branch the classifier chose, and whether the
  report needed a revision. With the agent engine it shows the model's tool
  calls instead.
- **Answer key.** For the 40 labelled transactions the page shows the expected
  category and key points, scored with the same rule as `metrics.py`, so you
  can see in the UI what the evaluation measures.
- **No accidental spending.** Opening a transaction page never calls the LLM;
  only the Investigate button does. Results are kept for the browser tab
  (`sessionStorage`), so going back and forth doesn't re-run anything.
- **Follow-up questions stay grounded.** "Can the merchant retry?" goes to
  `POST /investigations/followup` with the report and the chat so far. The
  server fetches the transaction, the log and the docs the report cited again,
  lets the model search for more, and makes it answer through a
  `submit_answer` tool with inline citations like `[log:8]`. The same check as
  the report flags any citation that doesn't point at evidence the model was
  shown. The server stores nothing: the browser sends the history each time.
- **Offline demo mode.** `LLM_PROVIDER=offline` swaps Claude for the Phase 5
  rule-based fake: free, instant, no key. Good for demos and screenshots; the
  top bar says "Offline demo" so it's never mistaken for the real model.

## Setup on Windows

You need:

1. **Python 3.12 or newer** from <https://www.python.org/downloads/>.
   Tick "Add python.exe to PATH" in the installer.
2. **Docker Desktop** from <https://www.docker.com/products/docker-desktop/>
   (only needed for PostgreSQL; the tests don't need it).

Then, in PowerShell, from the `paypilot-ai` folder:

```powershell
# 1. Create a virtual environment (an isolated set of packages for this project)
python -m venv .venv
.venv\Scripts\Activate.ps1
# If PowerShell blocks the activate script, run this once, then activate again:
#   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned

# 2. Install the dependencies
pip install -r backend\requirements.txt

# 3. Create your local config
copy .env.example .env
```

## Run it

```powershell
# Start PostgreSQL only (first time downloads the image).
# (`docker compose up` without "db" starts the whole stack: see Quick start.)
docker compose up -d db

# Create the tables and load the synthetic data (drops and recreates the tables)
python scripts\seed_db.py

# Start the API
cd backend
uvicorn app.main:app --reload
```

Then open:

- <http://127.0.0.1:8000/docs> for the interactive API page (Swagger UI)
- <http://127.0.0.1:8000/transactions/TXN-2026-001>
- <http://127.0.0.1:8000/transactions/TXN-2026-001/logs>

Example log output for TXN-2026-001:

```
1  POS_TERMINAL     CARD_READ              Card read via CHIP. Brand VISA, PAN ****4821.
...
6  ACQUIRER_HOST    AUTH_REQUEST_SENT      Authorization request (MTI 0100) sent to VISA network.
7  CARD_NETWORK     ROUTED_TO_ISSUER       Request routed to issuer for card ****4821.
8  ISSUER           ISSUER_RESPONSE        Issuer response received: 05.
9  ACQUIRER_HOST    AUTH_RESULT            Authorization result: DECLINED (response code 05).
...
```

Unknown ids return `404 {"detail": "Transaction TXN-... not found"}`.

To look at the data in SQL:

```powershell
docker exec -it paypilot-db psql -U paypilot -d paypilot -c "select transaction_id, amount, status, response_code from transactions order by transaction_id limit 15;"
```

To see the generated data as JSON without a database:

```powershell
python scripts\generate_data.py
# writes data\transactions\transactions.json and data\logs\transaction_logs.json
```

## Run Phase 2

ChromaDB runs inside Python by default and saves to `data\chroma\`, so you
don't need Docker for this part.

```powershell
# From the paypilot-ai folder, with the virtual environment active
pip install -r backend\requirements.txt      # adds chromadb
# (if you made the venv with uv: uv pip install -r backend\requirements.txt)

# 1. Build the index (first run downloads the embedding model)
python scripts\build_index.py
#   Done in 2.2s: 14 documents -> 59 chunks.

# 2. Try some searches
python scripts\search_docs.py "what does response code 05 mean"
python scripts\search_docs.py "customer says they were charged but the payment failed"
python scripts\search_docs.py "what should I check" --code GW-TIMEOUT --category runbook
python scripts\search_docs.py "why did 3DS fail" --llm    # the text an LLM would receive
```

Example output:

```
1. score 0.646  [rc-issuer-declines::001]  Issuer decline response codes (ISO 8583) > 05 Do not honour
   response_codes/issuer_declines.md
2. score 0.528  [runbook-issuer-decline::000]  Runbook - investigating an issuer decline > Overview
   runbooks/issuer_decline_investigation.md
```

Or through the API (start it as in "Run it" above):

- <http://127.0.0.1:8000/knowledge/search?q=what%20does%20code%2005%20mean>
- <http://127.0.0.1:8000/knowledge/search?q=what%20to%20check&response_code=GW-TIMEOUT&category=runbook&top_k=3>

Query parameters: `q` (required), `top_k` (1 to 10, default 4), `category`
(`response_code`, `concept`, `runbook`, `policy`) and `response_code`.
If the index hasn't been built yet the API answers `503` and tells you to run
`build_index.py`.

### Adding or editing documents

Edit or add a `.md` file under `data\documentation\` (see the README there
for the header format), then run `python scripts\build_index.py` again. It
deletes and rebuilds the collection, so the index always matches the files.

### Optional: ChromaDB as a server in Docker

Local mode is all you need for development. If you want to see the
client/server setup used in deployment, once Docker works:

```powershell
docker compose --profile chroma up -d     # ChromaDB server on localhost:8001
```

Then add `CHROMA_HOST=localhost` and `CHROMA_PORT=8001` to `.env` and run
`python scripts\build_index.py` again. Remove those lines to go back to
local mode. The embedding still happens in Python; the server only stores and
searches vectors.

## Run Phase 3

You need PostgreSQL seeded and the docs index built (see the earlier
sections), plus Claude API credentials.

**1. Get credentials.** Create an API key in the Claude Console
(<https://platform.claude.com>, Settings > API keys) and put it in `.env`:

```
ANTHROPIC_API_KEY=sk-ant-...
```

(Alternative: if you have Anthropic's `ant` CLI, `ant auth login` signs you in
through the browser and the SDK picks it up with no key in `.env`. If you also
use Claude Code and it warns that its own `/login` is expiring, run `/login`
there first.) `.env` is in `.gitignore`; never commit a key.

**2. Install the new dependency and investigate:**

```powershell
# From the paypilot-ai folder, with the virtual environment active
pip install -r backend\requirements.txt     # adds anthropic (or: uv pip install -r backend\requirements.txt)

python scripts\investigate.py TXN-2026-001
python scripts\investigate.py TXN-2026-005 --trace   # also list each tool call the model made
python scripts\investigate.py TXN-2026-006 --json    # the full JSON, as the API returns it
```

The output looks like this (the wording changes from run to run, since an LLM
writes it):

```
=== Investigation: TXN-2026-001 ===

The cardholder's bank declined the RM250 Visa payment with code 05 (Do not honour).

Probable cause [ISSUER_DECLINE, confidence high]
  The issuer declined the authorization.
  ...
Facts
  - Amount was MYR 250.00.  [transaction:amount]
  - The issuer answered with response code 05.  [log:8]
Evidence
  - 05 is a generic issuer decline.  [doc:rc-issuer-declines::001]
Recommended actions
  - (cardholder) Ask the cardholder to contact their bank.  [doc:rc-issuer-declines::001]
Uncertainties
  - The issuer's internal reason for the decline is not visible to us.

claude-opus-5-5: 3 model turns, ... input + ... output tokens
```

**Or through the API** (start it as in "Run it" above), from
<http://127.0.0.1:8000/docs>, or:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/investigations `
  -ContentType "application/json" -Body '{"transaction_id": "TXN-2026-001"}' | ConvertTo-Json -Depth 6
```

The response has `report`, `citation_warnings` (should be empty), the
`tool_calls` trail, and token counts. Errors: `404` unknown transaction,
`503` no credentials or empty docs index, `502` the model or the API failed.

**Cost and time.** Each investigation is a few model calls and usually takes
tens of seconds. With Opus 5.5 ($4 / $20 per million input / output tokens)
a typical run should cost on the order of US$0.05 to 0.15; the token counts
printed at the end tell you exactly. `LLM_EFFORT=low` or a smaller
`LLM_MODEL` makes it cheaper and faster.

Try the different scenarios and compare the reports with the stories in the
scenario table above: a timeout with a reversal (`TXN-2026-005`), a 3DS failure
(`TXN-2026-006`), a duplicate (`TXN-2026-008`), and an approved payment
(`TXN-2026-007`, which should come back as `NO_FAILURE`).

## Run Phase 4

Same prerequisites as Phase 3 (database seeded, docs index built, API key in `.env`).

```powershell
# From the paypilot-ai folder, with the virtual environment active
uv pip install -r backend\requirements.txt        # adds langgraph (or: pip install -r ...)

python scripts\investigate.py TXN-2026-001                  # the workflow is now the default
python scripts\investigate.py TXN-2026-005 --trace          # also show the node path and tool calls
python scripts\investigate.py TXN-2026-001 --engine agent   # the Phase 3 loop, to compare
python scripts\investigate.py --graph                       # Mermaid diagram of the graph
```

While it runs you see each node finish (times will vary):

```
Investigating TXN-2026-005 with claude-opus-5-5 (workflow)...
  [  0.0s] fetch_transaction
  [  0.0s] fetch_logs
  [  0.0s] classify_failure -> GATEWAY_ERROR
  [  0.3s] gateway_docs
  [ 21.4s] analyze (attempt 1)
  [ 21.4s] check_report -> ok
```

and the report ends with a line like
`Workflow: GATEWAY_ERROR -> gateway_docs, 1 analysis attempt(s)`.

Through the API the request takes an optional engine:

```powershell
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/investigations `
  -ContentType "application/json" -Body '{"transaction_id": "TXN-2026-005", "engine": "workflow"}' | ConvertTo-Json -Depth 6
```

The response is the Phase 3 shape plus `engine` and a `workflow` object:
`failure_type`, `failure_point`, `branch`, `path` (nodes visited), `attempts`,
and `unresolved_issues` (empty when the final report passed every check).
With `"engine": "agent"`, `workflow` is `null`.

Settings (in `.env`, all optional): `INVESTIGATION_ENGINE` (`workflow` or
`agent`), `WORKFLOW_MAX_ATTEMPTS` (default 2: one revision), `WORKFLOW_MAX_TURNS`
(model turns per attempt, default 6).

## Run Phase 5

No new dependencies. The scenarios grew from 14 to 40, so **re-seed the
database** if you use the API with PostgreSQL (`python scripts\seed_db.py`).
The evaluation itself defaults to a fresh in-memory copy of the data
(`--db memory`), so it doesn't need Docker; it does need the docs index
(`python scripts\build_index.py`, as in Phase 2) and, for a real run, your API key in `.env`.

```powershell
# 1. Free dry run: fake LLM, no API key, no Docker. Checks the pipeline end to end.
python scripts\evaluate.py --offline

# 2. See what a real run would cost (calls nothing)
python scripts\evaluate.py --estimate

# 3. Small real run first: 4 scenarios spread across failure types, one system
python scripts\evaluate.py --sample 4 --systems workflow

# 4. The full comparison: 40 scenarios x 4 systems (asks before spending)
python scripts\evaluate.py

# Options
python scripts\evaluate.py --sample 8 --judge                       # add the LLM judge
python scripts\evaluate.py --scenarios TXN-2026-029,TXN-2026-038    # specific cases
python scripts\evaluate.py --model claude-sonnet-5-5 --effort low   # compare models/effort
python scripts\evaluate.py --max-cost 3                             # stop after $3
```

Cost estimate with the default `claude-opus-5-5` at effort `medium` (from
`--estimate`, rough, actual cost depends on how much the model thinks):

| Run | Estimate |
| --- | --- |
| `--sample 4 --systems workflow` | about $0.40 |
| All 40 scenarios x 4 systems | about $13 (likely $8 to $22) |
| ... plus `--judge` | about $17 (likely $10 to $27) |
| All 40 x 4 with `--model claude-sonnet-5-5` | about $7 |

While it runs you see one line per investigation:

```
  [ 12/160] TXN-2026-003 workflow  ok      18.2s $0.071
  [ 13/160] TXN-2026-004 no_rag    WRONG    9.4s $0.052
```

Results go to `data\evaluation\runs\<date-time>-<model>\`:

- `report.md`: headline table per system, accuracy by difficulty and by
  category, and every run that went wrong (with the missed key points)
- `results.csv`: one row per scenario and system, every metric (open in Excel)
- `summary.csv`: one row per system
- `reports.jsonl`: every report in full, to read what the model actually said
- `config.json`: model, effort, scenarios, spend

The `runs` folder is git-ignored. To show results in the portfolio, copy the
`report.md` of a real run to e.g. `docs\evaluation-results.md` and commit that.

## Run Phase 6

**Option A: everything in Docker.** See [Quick start](#quick-start-docker):
`docker compose up --build`, then http://localhost:8080. Nothing else to
install. Useful settings in `.env`:

- `LLM_PROVIDER=offline` for the free demo, or `ANTHROPIC_API_KEY=...` for Claude.
- `EMBEDDING_MODEL=hashing` and `PRELOAD_EMBEDDING_MODEL=false` if the model
  download in the image build is a problem on your network.
- To start again from scratch: `docker compose down -v` (deletes the data volumes).

**Option B: no Docker at all (SQLite).** Put this in `.env`:

```
DATABASE_URL=sqlite:///data/paypilot.db
```

then run `seed_db.py` and `build_index.py` as below. The database becomes one
file, `data\paypilot.db` (git-ignored). PostgreSQL stays the real target; SQLite
is for working on the code when Docker isn't running.

**Option C: database in Docker, the rest on your machine** (best for working
on the code): `docker compose up -d db`, then the steps below.

You need Node.js 22 LTS or newer for the dashboard. Check with `node -v`; if
it's missing, install it with `winget install OpenJS.NodeJS.LTS` (then open a
new terminal).

Terminal 1, the API (from the `paypilot-ai` folder):

```powershell
# Database seeded and docs index built, as in the earlier phases
.venv\Scripts\python.exe scripts\seed_db.py
.venv\Scripts\python.exe scripts\build_index.py

cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

Terminal 2, the dashboard:

```powershell
cd frontend
npm install        # first time only
npm run dev
```

Open http://localhost:5173.

- **Free demo, no API key:** put `LLM_PROVIDER=offline` in `.env` and restart
  the API. Reports then come from the rule-based fake (instant, $0).
- **Real investigations:** leave `LLM_PROVIDER` unset (Claude) with
  `ANTHROPIC_API_KEY` in `.env`. Each run takes 20 to 90 seconds and costs a
  few cents.
- **Evaluation page:** it shows whatever is in `data\evaluation\runs\`. For a
  free first run: `.venv\Scripts\python.exe scripts\evaluate.py --offline`.

Frontend checks:

```powershell
cd frontend
npm test           # Vitest + Testing Library (fetch is mocked, no backend needed)
npm run lint       # oxlint
npm run build      # type-check and production build into frontend\dist
```

### Recording the demo GIF

`docs/demo.gif` was recorded in offline mode. To record it with Claude:

1. Start the stack with your API key in `.env` (no `LLM_PROVIDER=offline`).
2. Record the browser window with [ScreenToGif](https://www.screentogif.com/)
   (free, Windows) at about 1100 px wide: Overview, then Investigate
   `TXN-2026-005`, click an evidence citation, ask "Can the merchant retry this
   payment?", then the Evaluation page. Keep it under 30 seconds.
3. Save it as `docs\demo.gif` (under 5 MB so GitHub shows it inline).

## Run the tests

```powershell
pytest
```

The tests use an in-memory SQLite database, a temporary ChromaDB folder with
a tiny offline "hashing" embedder, and a scripted fake in place of the LLM, so
they run without Docker, network, model download or API key. The workflow
tests (`tests\test_workflow.py`) also run the classifier and the retrieval
plans against the original 14 scenarios, and the evaluation tests
(`tests\test_evaluation.py`) check all 40 labels against the generated data
and run the whole evaluation pipeline with the offline fake LLM.

To also check search quality with the real embedding model:

```powershell
$env:PAYPILOT_TEST_REAL_EMBEDDINGS = "1"
pytest tests\test_rag.py
```

To run them against PostgreSQL instead (this drops and recreates the tables there):

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://paypilot:paypilot@localhost:5432/paypilot"
pytest
```

## How the code is layered

If you know Spring, the shape will feel familiar:

```
HTTP request
  -> api/transactions.py        (@RestController: routes, request/response)
  -> services/*_service.py      (@Service: business logic, no HTTP)
  -> database/models.py         (@Entity classes, via SQLAlchemy)
  -> PostgreSQL
```

- `get_db()` in `connection.py` gives each request its own DB session, like a
  request-scoped `EntityManager`. FastAPI injects it with `Depends(get_db)`.
- `api/schemas.py` holds the response DTOs (Pydantic models).
- Services raise `TransactionNotFoundError`; `main.py` maps it to HTTP 404,
  like a `@ControllerAdvice`.
- Money is `Decimal` / `NUMERIC(12,2)`, never float, and is sent as a string in JSON.

The services are plain functions on purpose: Phase 3 hands
`get_transaction`, `get_transaction_logs` and `search_docs` to the LLM as tools
(`ai/tools.py`), unchanged.

The RAG code follows the same shape: `api/knowledge.py` (controller) calls
`rag/retriever.py` (service), which talks to ChromaDB through
`rag/vector_store.py` (like a repository). The collection is injected with
`Depends(get_docs_collection)`, so tests swap in a temporary one.

## Troubleshooting

- **Port 5432 already in use:** you have another PostgreSQL running. Change the
  port in `docker-compose.yml` to `"5433:5432"` and use `localhost:5433` in `.env`.
- **`connection refused` when seeding:** Docker isn't running, or the database is
  still starting. Check with `docker compose ps`.
- **Reset the database completely:** `docker compose down -v` deletes the data volume.
- **`503 Knowledge base is empty`:** run `python scripts\build_index.py`.
- **Embedding model download fails:** the first `build_index.py` needs internet
  access to download the model. Behind a proxy, set `HTTPS_PROXY` first.
- **Search results look wrong after changing docs or `EMBEDDING_MODEL`:** rebuild
  the index. Delete `data\chroma\` to start completely fresh.
- **`No Anthropic credentials` / `503` on `/investigations`:** set `ANTHROPIC_API_KEY`
  in `.env` (no quotes, no spaces) and restart the API.
- **`Anthropic API error 400` mentioning a parameter:** your network or account may
  not support a newer option. Try `LLM_REFUSAL_FALLBACK=false` in `.env`.
- **`citation_warnings` is not empty:** the model cited something it never fetched.
  Treat those claims with suspicion; Phase 5 measures how often this happens.
- **`Transaction TXN-2026-0xx not found` from the API or `evaluate.py --db postgres`:**
  the database still has the 14 Phase 1 scenarios. Run `python scripts\seed_db.py`.
- **Evaluation stopped with "Spending limit reached":** everything finished so far
  is saved. Raise the limit with `--max-cost`, or run the rest with `--scenarios`.
- **Every evaluation run errors with `Anthropic API error 429` / rate limit:** your
  account's rate limit is low. Run fewer at a time (`--sample`, `--systems`).
- **`ModuleNotFoundError: No module named 'langgraph'`:** install the Phase 4
  dependency: `uv pip install -r backend\requirements.txt`.
- **`Can't reach the database: OperationalError`:** PostgreSQL isn't running. Start it
  with `docker compose up -d db`, or switch to SQLite: `DATABASE_URL=sqlite:///data/paypilot.db`
  in `.env`, then `seed_db.py` and restart the API.
- **`'tokenizers.Tokenizer' object has no attribute 'enable_truncation'`:** tokenizers 1.0
  broke ChromaDB's default embedder. `requirements.txt` pins `tokenizers==0.23.3`;
  run `uv pip install -r backend\requirements.txt` again.
- **The embedding model download is slow or fails:** run
  `.venv\Scripts\python.exe scripts\preload_embedding_model.py` once (it retries),
  or use `EMBEDDING_MODEL=hashing` and rebuild the index.
- **`docker compose up` is stuck at "api ... Waiting":** read `docker compose logs api`.
  The first start seeds the data and builds the index; it retries while the database
  and ChromaDB start.
- **Dashboard shows "The API is not reachable":** start uvicorn (Terminal 1) on
  port 8000. If the API runs elsewhere, start Vite with
  `$env:PAYPILOT_API_URL = "http://127.0.0.1:8001"; npm run dev`.
- **Dashboard says "No ANTHROPIC_API_KEY":** add the key to `.env`, or set
  `LLM_PROVIDER=offline` for the free demo, then restart the API.
- **`npm` is not recognized:** install Node.js (see Run Phase 6) and open a new terminal.
- **`workflow.unresolved_issues` is not empty:** the report still failed a check
  after the revision. Often it is the model disagreeing with the response code's
  category; read its explanation in `probable_cause`.

## Roadmap

1. **Payment simulation** (done): synthetic data, PostgreSQL, transaction and log APIs
2. **RAG system** (done): payment documentation in ChromaDB, `search_docs`
3. **LLM tool calling** (done): Claude uses the Phase 1/2 functions as tools and returns a cited report
4. **Investigation workflow** (done): LangGraph graph with rule-based classification, per-failure-type retrieval branches, and a report check with one revision
5. **Evaluation** (done): 40 labelled scenarios, four systems compared on accuracy, citation validity, grounding, latency and cost, optional LLM judge
6. **Dashboard and Docker** (done): React + TypeScript UI (overview, search, cited reports, follow-up chat, evaluation results); Docker images and a one-command stack
7. Cloud deployment (e.g. a container host), auth, and a real-model evaluation run in this README
