# GitHub issue triage: REST, function tools and hosted MCP

The complete redacted trace set is in `evidence.zip`; small reports, failed-pilot records and captured wire examples are also available directly under `evidence/`. Run `unzip -n evidence.zip` before the offline report commands below. `ARCHIVE.json` records its size, file count and checksum. The archive includes the full request histories/catalogue snapshots once in the distribution, preserving reproducibility without thousands of duplicate loose files.

> Public evidence copy: authorization/session headers were redacted during capture; provider thought text, opaque signatures and private proxy/account headers are redacted in this export. Private originals remain unchanged. Usage metrics, model versions, method/status, tool arguments and results are preserved. Exported model histories cannot be replayed verbatim because opaque signatures were removed.

Supporting source and evidence for [llmclient's MCP vs API comparison](https://llmclient.dev/mcp-vs-api/). This is one controlled synthetic task, not a general model, API or MCP performance ranking.

## Task and configurations

The task finds the oldest open issue labeled `bug`, copies its `Trigger`, `Observed` and `Expected` lines into exactly one comment, and adds the existing `triaged` label without dropping other labels. Four seeded issues include a closed bug, an older enhancement, the target bug and a newer bug. The deterministic path uses an explicit three-line extraction template; this does not compare open-ended summarization quality.

Five rounds rotate these four configurations:

1. A deterministic REST script with no model.
2. Gemini with four purpose-built function tools over REST.
3. The same Gemini agent with GitHub's hosted MCP `all` catalogue.
4. The same Gemini agent with GitHub's hosted MCP `issues` catalogue.

The custom wrapper prefilters and sorts open bugs and provides an additive label operation. GitHub's generic tools expose broader arguments and `issue_write` replaces the label set. This is a practical comparison of integration configurations, not an experiment isolating the cost of the MCP wire format. GitHub's MCP issue listing may use GraphQL internally; equivalent GitHub operations do not imply identical REST endpoints or response shapes.

The common task prompt, settings, runtime and source-file hashes are in `evidence/methodology.json`. Every measured model response records its returned model version. Temperature 0 and seed 7 do not guarantee identical behavior from a remote service. The agent can make at most 12 model requests. Tool calls in a returned batch execute sequentially.

## Timing, token accounting and success

Task wall time starts after catalogue discovery and adapter construction, and stops at script or agent completion. A separate total includes discovery; fixture reset and independent verification are outside both timers. Network, provider load and caching are not controlled. Five observations per configuration support descriptions of this task, not population-wide significance claims.

`evidence/initial-overhead.json` reports actual `generate_content` prompt-token differences from the same no-tools prompt, `Reply OK without calling tools.` No requested tool was executed in those calls. This is observed initial tool-declaration overhead for the recorded provider/configuration, not a bill or a universal tokenizer constant. Preflight calls occurred before measured runs and may warm provider caches.

`evidence/counts/` also records catalogue JSON bytes and native `count_tokens` counts of serialized JSON **as plain text**. The installed SDK rejected a tools-aware `count_tokens` configuration; that failure is retained. Plain-text schema tokens are not provider-rendered function-definition overhead.

Each successful model response retains its complete usage metadata. Run totals sum the numeric fields, including input, output, thought and total counts. Cached input is reported separately as a subset of input; it must not be added to total tokens again. Failed model attempts, if any, are counted separately and their unknown usage is not represented as zero. HTTP and model calls have no application retries; SDK attempts are set to one. Retries inside remote infrastructure are outside the harness's visibility.

Independent REST snapshots verify the chosen issue, exact new comment, preserved labels, unchanged titles/bodies/states on all four issues, no new comments on other issues, and unchanged existing comment bodies/IDs. The report distinguishes verified remote final-state completion, completion without execution errors, and strict completion without guard violations. Verification failures are retained as unknown rather than successes.

The execution guard limits writes to the owned repository's four seeded issues and to comments and existing fixture labels. It does **not** tell the agent which issue is correct or require the correct final label set. A wrong seeded issue or dropped label can reach GitHub and fail verification. Other exposed catalogue tools cannot perform unrelated writes. This boundary means the all-catalogue run is not unrestricted access to all GitHub operations.

## Evidence layout

- `evidence/summary.json`, `runs.csv`: measured run aggregates and individual metrics.
- `evidence/article-metrics.json`: per-completed-run medians/ranges for timing and each usage field, derived by `public/analysis_reports.py`. Component medians are independent and need not sum to the median total.
- `evidence/runs/`: model inputs/outputs, tool arguments/results, redacted HTTP exchanges, resets, before/after snapshots, verification and result records for every measured run.
- `evidence/setup/`: fixture creation captures and manifest.
- `evidence/initial-overhead/`, `initial-overhead.json`: no-execution provider overhead probes.
- `evidence/counts/`: catalogue discovery, JSON byte counts and supplementary text-token counts.
- `evidence/preflight-mcp-*`: the initial hosted protocol/catalogue and model acceptance probes.
- `evidence/pilots/accounting-list-result/`: retained failed pilot, original source and captures. The first batch stopped after a post-task reporting error assumed all tool results were objects; a REST list result was an array. Both completed remote verifications passed. The corrected complete suite is separate. No MCP measured arm had started in that pilot; the custom pilot's lost in-process wall-time value is explicitly unknown.
- `evidence/pilots/parameter-header-integration/`: retained integration pilot. Hosted calls rejected missing schema-directed `Mcp-Param-*` headers; the client was corrected. The next run was interrupted after that diagnosis, and its pending provider usage is unknown. These are client integration failures, not measured evidence of MCP or provider reliability.
- `evidence/parameter-header-preflight/`: successful read-only hosted call after correcting the parameter headers.
- `evidence/pilots/adapter-smoke/`: one complete task per configuration, checked before the final repeated suite and excluded from its aggregates.
- `evidence/integration-loc.json`: exact files, symbols and physical line boundaries for the authored integration glue, with shared REST primitives separately counted.
- `evidence/integration-loc-inclusive.json`: supplementary source scopes that include the deterministic extraction helper omitted from the original count. Task-specific regions are 16 lines for deterministic extraction/sequence, 26 for custom schemas/adapter and 6 for the MCP adapter; REST primitives add 33 lines and the handwritten MCP client adds 90. Shared HTTP/auth/validation (32 lines) and agent schema projection (9) are separately itemized. These subtotals do not include the shared model loop or benchmark instrumentation.
- `evidence/wire-examples/`: separate successful REST issue GET and MCP `issue_read` captures after the measured suite; these read-only examples made no model calls and are excluded from task metrics.
- `evidence/cleanup/`: removal of recorded benchmark comments and restoration of seeded labels after measurements and wire examples.

The LOC metric excludes the shared model loop, common HTTP machinery, authorization guard, fixtures, verification, reporting and GitHub's server implementation. MCP transport code is authored directly in this harness rather than delegated to an SDK. These counts describe this source, not universal implementation effort or vendor code size.

## Protocol and credential handling

The hosted endpoint is `https://api.githubcopilot.com/mcp/` with static `X-MCP-Toolsets: all` or `issues`. Actual discovery captures confirm `2026-07-28`; this is observed deployment behavior, not inferred from a library version. Each modern request includes its version and client-capability metadata plus mirrored HTTP routing/version headers. GitHub's schema-annotated `owner` and `repo` arguments also populate `Mcp-Param-owner` and `Mcp-Param-repo`. The fixture handles these captured top-level ASCII string annotations; it is not a general implementation of every parameter-header encoding case. No initialization handshake or session ID is needed in the successful July path. The harness includes a legacy fallback, but authentication/modern-version-negotiation failures stop instead of being silently treated as legacy support; no successful measured run used the fallback.

Both REST and MCP use the same preexisting `gh` login credential. `gh auth token` is captured only in process memory. Request authorization, cookies and MCP session IDs are redacted in recorded headers. This tests neither initial credential-setup effort nor per-user OAuth flows. A reader does not need credentials to inspect the evidence.

Direct REST requests pin `X-GitHub-Api-Version: 2022-11-28`, exactly as recorded in the captures. The benchmark does not claim to use a later REST API revision.

Official references:

- [GitHub remote MCP server](https://github.com/github/github-mcp-server/blob/main/docs/remote-server.md)
- [MCP 2026-07-28 Streamable HTTP](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http)
- [MCP 2026-07-28 versioning](https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning)
- [GitHub REST repository issues](https://docs.github.com/en/rest/issues/issues#list-repository-issues)
- [Gemini function calling](https://ai.google.dev/gemini-api/docs/function-calling)

## Reproducing a new run

The published aggregates can be recomputed without network access, AEO or provider dependencies:

```sh
python3 public/replay_report.py evidence
python3 public/analysis_reports.py evidence
```

`public/run_standalone.py` is a separate runnable port for a fresh test. It uses the official `google-genai` client directly and an environment API key, not the private metering/proxy adapter used for the published measurements. It was not used to generate these results. It reproduces fixture setup, supplementary token counts, the four initial prompt-overhead probes and task runs. It requires an explicitly selected different repository with admin permission, refuses an existing output directory, prohibits the published fixture (including case variants and canonical aliases), and lets the original setup refuse repositories with existing issues. It copies the measured source into the new directory and overrides the repository selection and provider adapter at runtime. The unchanged overhead script reads fresh catalogue copies from the count-discovery stage; its model factory is overridden to use the requested `--model`. These differences are recorded in `public-port.json`.

```sh
python3 -m venv .venv
.venv/bin/pip install -r public/requirements.txt
# Set GEMINI_API_KEY in the environment and authenticate gh first.
.venv/bin/python public/run_standalone.py \
  --repository YOUR_ACCOUNT/YOUR_EMPTY_TEST_REPO \
  --workdir /path/to/new-benchmark-output --rounds 5 --cleanup
```

This creates issues, comments and labels and incurs provider charges. `--cleanup` removes recorded comments and restores seed labels after successful execution; the four seeded issues and repository remain. A failed or interrupted new run preserves its evidence. Do not infer that a different SDK route, model deployment, catalogue or cache state will reproduce the exact published timing/token numbers.

The measured source uses Python 3.11.3, `google-genai` 2.7.0 and `httpx` 0.28.1, plus the existing metered `utils.clients` adapter from the author's AEO environment. That adapter is an external dependency, not bundled source. Every direct model call goes through `get_gemini_client()` and an explicit `llm_tag`; `provider.py` does not instantiate an unmetered provider client.

To rerun with that environment, set `AEO_REPO` to its location. Use a new working directory containing the six Python source files, keep the published evidence intact, change `REPO` in `transport.py` to an empty repository you own, and authenticate `gh` with access to it. Fixture setup creates four issues and may create four labels. Runs create comments and change labels on those seeded issues; cleanup deletes only recorded benchmark comments and restores seed labels. Setup refuses a repository with existing issues. The new source hashes will correctly differ when the repository constant changes.

```sh
export AEO_REPO=/path/to/aeo
"$AEO_REPO/.venv/bin/python" benchmark.py setup
"$AEO_REPO/.venv/bin/python" benchmark.py counts
"$AEO_REPO/.venv/bin/python" benchmark.py run --rounds 5 --model gemini-4-neon
"$AEO_REPO/.venv/bin/python" benchmark.py cleanup
```

With the original metered AEO environment, `preflight_tokens.py` reproduces the no-execution overhead comparison for its pinned `gemini-4-neon` model using the captured initial catalogues; copying its two `evidence/preflight-mcp-*/mcp-tool-catalogue.json` inputs preserves that historical comparison. The public runner reuses it with the model/catalogue overrides described above. Fresh discovery may contain different catalogue versions. The script and server are intentionally limited benchmark components, not a general MCP conformance suite or production agent framework.
