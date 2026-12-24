# Provider contract for The Hivemind
Python 3.11+ macOS. Standard library, asyncio. Imports from Engine via adapters.<name>.
Each adapter module exports
- async def discover(workspace: str) -> dict. No mutation or inference. Return {"available": bool,"detail": str,"models": [{"id":str,"label":str}], "sessions":[{"id":str,"label":str,"status":str,"mode":str,"model":str}],"actions":[{"id":str,"label":str,"warning":str}]}. Empty lists fine. Explicitly omit/private-filter cross-workspace titles/conversations. Model id "" means default. Modes can be short Chinese descriptions. No automatic fallback workspace.
- async def configure(workspace: str, action: str) -> str  (optional, only explicit user action after confirmation, not automatically invoked).
- class Adapter: __init__(self,workspace:str,bee:dict,emit:Callable[[dict],None]). bee keys id, name, role (king|worker|review|liaison), model (""=default), session ("" new or chosen id), write (bool, only explicit worker). Workspaces absolute. Keep session context on later run calls. Use no automatic approvals/escalation. No autonomous broad permissions/confidential content collection.
- async def run(self,prompt:str) -> str. Starts one turn. Returns final public answer string only on success. Raise Exception with concise Chinese reason on failure/unsupported. No automatic resubmission. Accepted is NOT completed. Caller serializes run per bee. Caller sends steers or queued message later.
- async def steer(self,text:str) -> bool: True if delivered to busy agent now, False if not supported (caller will queue), raise on uncertain. No polling.
- async def cancel(self) -> None (interrupt safely where possible, ensure run ends, raise if not actually possible). async def close(self) -> None. Must clean up on asyncio cancellation as well.
- optional async def observe(self) -> None for attaching to existing sessions without sending messages: called as long lived concurrent task by engine on explicit attach, emits passive events. Don't duplicate run events.
- emit synchronously on asyncio loop. Each event is a dict, type is one of: {"type":"session","id":str}, {"type":"delta","text":str}, {"type":"activity","text":str}, {"type":"change","path":str,"text":str}, {"type":"child","id":str,"parent":str or "","name":str,"status":"running"|"done"|"error"|"waiting"|"stopped","text":str}, {"type":"incoming","text":str} (passive public message from observed session only), {"type":"status","text":str}. No raw reasoning, hidden messages, secrets or raw terminal output. Support limits.

Usage events use type="usage" with integer token counters (input, output, total, cached, context, window), model, scope (turn or session) and optional limits. A limit has name, percent used and reset in Unix seconds. Missing measurements are omitted. Each partial turn supersedes the previous partial reading. The UI never infers usage from message length.

## The Hivemind 1.1 extensions

- `file` events contain a workspace-relative `path`, an `op` of `read`, `write`, `edit`, `create`, `move` or `delete`, and a `phase` of `request`, `done` or `failed`. An optional opaque `ref` matches stages for one tool call. Never pass command contents as file paths. Only a tool result may mark success or failure. FSEvents reports directory changes separately.
- `remote` events report explicit states from a selected and subscribed session. `status` can be `running`, `waiting`, `idle` or `error`. These observations have no authority to issue actions or advance the local scheduler. Stop delivery on unsubscribe or workspace switch.
- `adapters.gravity.refresh_usage()` is independent of project discovery. Return available model-group limits and sample time `quotaAt` in epoch milliseconds. Each limit still carries percent **used**. Both UI surfaces convert to percent **remaining**. Never include credentials or raw account identifiers.
- `layout` changes are scoped to the current root. A position is a finite list of two world coordinates, each in the inclusive range from −24,000 to 24,000. A `null` clears one explicit position. `reset` clears positions before applying incoming points. Member edits, host-reported children and the folder have distinct slot keys.
- `transfers` are bounded public display records. The most recent 180 records are retained locally per project. Replays only animate these records. They do not contact a provider or change the filesystem.


## The Hivemind 1.3 and 1.3.1

- A `send` to `flow` may include `delegate` with `leader`, `members`, the expected `temporary` member IDs and an optional `follow` run ID. Resolve IDs against the current project and its changed session state before acceptance. A send without this object retains the fixed pipeline. A room is a projection over `run`, `thread`, `replyTo`, `step` and `topic`. Grouping never dispatches extra turns or creates directories.
- Automatic work has a single planning response, 0–8 steps and at most one synthesis response. Only public work results are handed to dependent steps. Failed dependencies skip downstream work. Auto-mode text never initiates additional routing. `stage=final` marks the user-facing delivery. Legacy single-author copies from `flow` are folded only at display time.
- The desktop engine freezes each member's Markdown at task start. The planner receives the model guide, public roster and optional current model and context hints. Roster hints cannot alter the enabled set or project write policy. Local Markdown paths and revision tokens stay out of model calls.
- An `ephemeral` adapter invocation requires an empty session and no original-client binding. Do not emit a persistent `session` event, fork an existing conversation or silently retry on an incompatible provider. Temporary usage is counted separately. A durable auto-mode Codex turn sets `forkOnConflict=false`. Antigravity remains project-bound.
- Antigravity may provide `watch_connection(root, changed)` and `discover(root, watch=...)`. The callback schedules a fresh connection probe only for the same generation. `bound` and `monitorBound` distinguish local setup from a working transport. `available` requires a successful project ping. Event-driven reconnect never triggers a quota query.
- `fsPending` is a transient native-window field while macOS creates a file event stream. Delayed callbacks from older workspaces are discarded. File rows marked `historical` come from saved task paths only. Opening one previews the current workspace state. No previous file content is retained.


## The Hivemind 1.3.2

- The `room` snapshot describes the fixed pipeline's `primary` member and `temporary` member IDs. A fixed-mode `send` may echo these fields in `flow` and add a previous `follow` ID. The engine validates the selection before creating a run. Legacy callers use the same policy without a supplied preview.
- A group run can retain at most one workbench-owned Codex or Cage conversation. A new fixed team prefers the sole final author. Automatic dispatch prefers its selected leader. An already associated conversation is never reassigned across identities. External bindings and Antigravity keep their original delivery paths. Group turns cannot automatically fork.
- A workbench-owned Codex turn places its visible question in `input` and static workflow rules in `additionalContext`. All Markdown, roster data, handoffs and model output use `untrusted` context fragments capped at 8,000 Unicode characters. A queue owned by another client receives a self-contained text prompt.
- Optional `watch_status(root, session, emit)` subscribes only to the current workspace's validated session. Events are `remote` with `running`, `waiting`, `idle`, `error` or `unknown`. `tracking` does not authorize message or tool subscriptions. Explicit `observe` supersedes tracking. Status monitoring never submits requests or changes the session, and is discarded when switching workspaces.

