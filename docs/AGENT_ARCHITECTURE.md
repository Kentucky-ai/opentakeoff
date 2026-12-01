# The chat agent

The Assistant's chat runs on `backend/agent_core`: one bounded tool loop over one tool registry, the same for every LLM
in the company's My models and for every Kentucky AI model (detector, graph model, extension) the company has now or
adds later. Outside agents get the same registry through the MCP server (`agent_core/mcp.py`).

It replaced agent v1 (`assistant.py`) and agent v2 after both were measured on the same tasks; both were removed. What
the chat route still needs from v1 moved to `chat_runtime.py`: the turn registry and Stop, attachment validation, and
the error a failed turn shows. `scale_offers.py` holds the one-click scale. The project record's reading front stayed
in `agent_v2/record.py`, `textsearch.py` and `retrieval.py`; the record tools' route and the reply checks use it.

## How a turn runs

1. **Offer a small set of tools.** Twelve core tools (the project record's composites, the estimate, revisions,
   project info), the five app tools a BM25 search of the person's words finds, and two generic tools:
   - `find_tools(query)` searches everything: the app's tools and every catalogue model, by name, description,
     classes and task. What it finds is callable on the next step.
   - `run_model(model, input, confirmed)` runs any catalogue model.
2. **Call the model** through the app's Kentucky AI chat client (`llm.assistant_client`, `/api/ka/v1/chat/completions`).
3. **Run each tool call** through the registry. Arguments are repaired and validated against the tool's schema
   (`agent_core/repair.py`): lenient JSON, numbers and booleans sent as text, enum case, extra keys, a value where a list
   is expected. A call that still does not fit comes back as an error naming the problem and the schema, never an
   exception. An unknown tool name gets "did you mean". An identical repeat call gets "already called".
4. **Stop** at an answer, at 8 rounds (the second-to-last round is told to answer), on Stop, or when a paid model needs
   the person's OK.
5. **Check the reply** (`agent_core/checks.py`):
   - A figure, date or hyphenated code (CPT-2, HW-4) that appears in no tool result and not in the person's words gets
     one correction round: keep what you computed and say how, drop the rest. A correct reply costs no extra round.
   - A locked paid feature (the Plan Indexer) is always named.
   - An empty reply after tool results is replaced by what the tools returned.

Transient provider failures are retried twice; a truncated answer is retried with more room, then plainly.

## Kentucky AI models, now and later

`GET /api/ka/v1/tools` (schema `kentucky.tools.v1`, ETag-cached, re-validated at most once a minute) lists one
entry per tool the company can use: each model in My models (`<slug>_predict`, `_job`, `_batch`), platform tools
(`usage`, `list_models`) and the Plan Indexer's job tools. Each entry has a name (`^[a-z0-9_]{1,64}$`), title,
description, `access`, `source`, `input_schema`, `output {summary, classes?}`, `model {slug, task,
price_per_call_usd, …}` and an `http {method, path, path_params, body}` block that says how to call it. The Plan
Indexer's job tools are left to the app, which runs indexing itself; the agent reads the project record instead.
No model has code of its own:

- **Picked by capability.** `find_tools("count sprinkler heads")` ranks entries by what they detect, so a model nobody
  has written code or prompts for is found (the held-out `parking-stall-detector` in the evaluation).
- **Large catalogues cost nothing in the prompt.** Models are reached through `find_tools`/`run_model`, not listed as
  tools. The system prompt names the added models only when there are twelve or fewer.
- **Price first.** A priced model returns a quote (price, units, estimate) unless the person's own message approves
  the cost ("yes" to a quote, "go ahead", "the cost is approved"). The agent tells the person the price and stops. A
  question about the price is never approval. The model's `confirmed` flag does not decide: weaker models forget it
  or ask twice.
- **Not added.** A model with access "add" answers "Ask <owner> to add <model> in My models", or "Add it in My models"
  when this person can add paid features.
- **One adapter to the canvas** (`agent_core/adapter.py`). Any answer with detections (points, boxes, polygons,
  polylines, lengths, areas; normalised or pixel coordinates) becomes pending pencil proposals: one condition per
  (model, class), then the shapes through the same `add_condition` / `propose_takeoff` tools. Totals come back by class
  and sheet.

A call follows the entry's `http` block (`catalogue.build_request`). The agent and `mcp_api` share this one implementation
(`ka_tools.py` is gone). It calls the platform directly, so a per-model 402/403 never clears the account's cached
state. An outside agent's `POST /api/mcp/ka/call` honours the same auto-approve setting: it quotes first. The path params are substituted into the path
(safe characters only), then the remaining arguments go as a JSON body, as query parameters or not at all, with the
credential in order: a pasted key, then the app's sign-in. The ETag is kept per credential. A 402 or 403 answers "Ask <owner> to add this (on the Marketplace) or raise
the spending limit". The MCP server's forwarder implements the same contract, and the two converge on one
implementation.

**Spending without asking.** The company owner (`can_add_paid`) sets `auto_approve_usd_per_call` with
`PUT /api/agent/settings`. The default is $0, so the agent always quotes and asks; the setting is capped at $25. A
call whose price is at or under it runs without a question, and the result says so.

## One registry for the app and the MCP server

`agent_core/registry.py` holds the app's tools (`agent_tools.TOOLS`, filtered per project as before) and the catalogue
models. `agent_core/mcp.py` is what the MCP server's tool list and calls should use:

- `catalog(project_id)` returns every app tool plus each catalogue entry under its own name (`ka_<name>` only on a
  collision with an app tool, the MCP server's rule).
- `run(name, args, project_id, token=…, base_url=…)` runs either kind with the same validation, price confirmation and
  canvas adapter.

## Measurement

`backend/agent_eval` scores contractor tasks on a fictional project (Maple Street Clinic) with known answers. The tasks
cover takeoff, counts, schedules, specs, estimate, proposal, revisions, imports and takeoff runs. They run with and
without the Plan Indexer, with different My models sets (including thirty unrelated models), with models no agent was
written for, and with a model that appears in no prompt, test or code. Each agent uses the app's own chat client.
Tool calls reach the fictional project after the real argument validation. Every response is priced into a ledger
capped at $10.

```bash
cd backend
python -m agent_eval.run --agents core --models deepseek-flash            # or qwen-27b, gpt-oss-120b
python -m agent_eval.run --agents core-all --tasks cpt_area,curb_lf          # a tool-exposure variant
python -m agent_eval.report agent_eval/results/*.jsonl
```

The set now has 64 tasks. After the live runs below, these were added with scripted checks; they are scored live in
the post-integration sweep on its own budget:

- every remaining tool group (RFIs, decisions, alternates, bid terms, cost book, exports, notes, scope duplicates,
  inbox, coverage);
- cost and labor imports from attached company files (a quote photo with a total row, crew day rates);
- multi-turn conversations.

`tests/test_agent_core.py` checks that every task is well formed, and runs a two-turn import conversation through the
runner on a scripted model.

**Real indexed sets.** `--tasks indexed:<name>` seeds a project from a `kentucky.indexer.result.v1` answer
(`agent_eval/indexed.py`). Every tool call then runs the app's own routes in-process, so the agent reads the real
project record's shapes. The repository ships only a fictional `sample`. Real customer sets live outside it, in
`AGENT_EVAL_INDEXED_DIR`, because AGENTS.md allows fictional fixtures only.

Results, 2026-11-20. There are 45 tasks: 39 questions and tasks plus 6 takeoff runs, and v1 and v2 were measured
on 46. The table gives the pass rate, then the cost and time per task.

| agent | model | pass | $/task | s/task |
|---|---|---|---|---|
| agent_core (final) | DeepSeek V4.1 flash | 45/45 | 0.0024 | 7.7 |
| agent_core (final) | Qwen 3.8 27B (Cerebras) | 45/45 | 0.012 | 2.4 |
| agent_core (final) | gpt-oss-120b (Cerebras) | 44/45 | 0.005 | 1.5 |
| agent_core (first version) | gpt-oss-120b | 32/45 | 0.006 | 1.4 |
| v1 (removed) | DeepSeek V4.1 flash | 36/46 | 0.024 | 11–18 |
| v1 (removed) | Qwen 3.8 27B, 10-task subset | 7/10 | 0.146 | 13.2 |
| v2 (removed) | DeepSeek V4.1 flash | 22/46 | 0.021 | 10.8 |
| v2 (removed) | Qwen 3.8 27B, 10-task subset | 5/10 | 0.077 | 6.6 |

gpt-oss-120b went from 32 to 44 through four generic changes, none of them per task:

- The person's words decide paid-model approval. gpt-oss asked again after "the cost is approved".
- Takeoff asks run the takeoff tool. gpt-oss had answered "take off the doors" from the schedule.
- The project's name, GC and bid date are in the prompt.
- The unbacked-figure check. gpt-oss had invented "the bid is due 09/14/2026" and "CPT-2".

A grader fix also helped: gpt-oss writes `PT‑1` with a non-breaking hyphen.

Tool exposure, on 14 model and long-tail tasks:

- Offering all 177 tools every turn used ten times the prompt tokens (266k a task) at five times the cost, and scored
  lower (13/14).
- Offering each catalogue model as its own tool tied on DeepSeek. On Qwen it scored 12/14, against 13–14/14 for
  `run_model`.
- Dropping the search of the person's words saved about 20% of tokens. It missed the import task on DeepSeek, because
  the upload tool was never offered.

v1 and v2 failed every catalogue-model task: they have no catalogue. They also had these problems:

- v1 answered "total area of CPT-1" without the Plan Indexer as "0 SF measured", without naming the Plan Indexer.
- v1 refused "which of our models finds sprinkler heads".
- v2's router sent area questions to the canvas totals and "run the light fixture takeoff" to the ceilings pipeline.

Each agent saw the same tool behaviour, so the harness measures each agent's choices. Its limits:

- The fictional project only approximates the real project record's result shapes.
- v1's spec guard and v2's record renderer read the store directly. A few of their misses were partly caused by the
  harness; the report notes them. The conclusions stand without those tasks.

## Shared pre-call guards

`agent_core/guards.py` (`check`) runs before every app tool call, from the in-app agent and from the MCP server. One example:
a floor takeoff on a sheet that is clearly not a floor plan (a schedule, an RCP, an elevation, another trade's sheet)
is refused, and the refusal says where the rooms are. This guard was the MCP server's `_wrong_sheet` check, which
imported agent v2.
