# Agent evaluation in practice · engineering decisions for 0.3.0

20 December 2026 · [Try the CLI](developer-guide.md) · [Architecture](architecture.md) · [Judge research](judge-research.md)

**Decision.** Make one incident reproducible from a local checkout and follow it to a release decision. The first target is a developer maintaining a tool-using agent with observable outcomes. For a pure writing assistant, the judgment and review features are a better starting point than the state recorder.

## What evidence should guide the build?

This review separates peer and practitioner research, public implementations, vendor features and community reports. An observed repository pattern is evidence of use in that project. Vendor capabilities are evidence of available alternatives. Neither establishes market share or willingness to pay. No customer interviews or hosted product trials were conducted.

| Source | Finding and limits | Engineering decision |
| --- | --- | --- |
| [Measuring Agents in Production](https://arxiv.org/abs/2512.04123) | The study surveyed 306 practitioners and conducted 20 case studies across 26 domains. In that sample 74% relied primarily on human evaluation. This describes a sample of practitioners, not a global adoption estimate. | Give a reviewer a small set of actionable cases. Keep raw examples local and measure review time. |
| [LangChain Deep Agents contribution guide](https://github.com/langchain-ai/deepagents/blob/main/libs/evals/CONTRIBUTING.md) | The public implementation describes pytest fixtures, curated benchmarks, state comparisons, efficiency reporting and model selection. | Make a deterministic gate callable from Python. Keep repeatable CLI runs and JUnit results usable from a normal build. |
| [Stripe's integration benchmark](https://stripe.com/blog/can-ai-agents-build-real-stripe-integrations) | Stripe checked finished work with API calls, UI tests and the objects created in Stripe. Its benchmark tests a specific domain. | Require an application-owned observation for business outcomes. Verify the result and relevant steps separately. |
| [OpenAI agent workflows](https://developers.openai.com/api/docs/guides/agent-evals), [skills testing](https://developers.openai.com/blog/eval-skills) and [evaluation guidance](https://developers.openai.com/api/docs/guides/evaluation-best-practices) | Trace individual failures, save examples, compare changes under common conditions and mix deterministic checks with calibrated rubrics. The [older dashboard grading workflow](https://developers.openai.com/api/docs/guides/trace-grading) has shut down. | Own the portable record format and keep historical cases usable when a provider UI changes. Use saved outputs to isolate changes to grading. |
| [Anthropic agent evaluation guide](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) | Distinguishes an individual attempt, transcript, and resulting state. Describes different roles for capability and regression evaluations. | Preserve all trials. Mark reused incidents. Require a fresh population for new claims about generalization. |
| [Google agent evaluation](https://docs.cloud.google.com/gemini/platform/optimize/evaluation/agent-evaluation) and [ADK evaluation](https://adk.dev/evaluate/) | Google describes synthetic scenarios, trajectory evaluation and environment-based deterministic verification. Some platform features are in preview. | Accept external traces and deterministic observations. Keep environment reset and simulation with the application until a common fixture type emerges. |
| [τ-bench](https://arxiv.org/abs/2406.12045) and [procedure-aware evaluation](https://arxiv.org/abs/2603.03116) | The first evaluates final database state and repeated reliability. The second preprint examines how procedures can be violated despite successful end states. | Use a separate rule for attempts, scope and authorization. Count families that pass all observed trials. This descriptive count is not an estimator of benchmark pass^k. |
| [Rephrased benchmark contamination](https://arxiv.org/abs/2311.04850), [Anthropic on BrowseComp](https://www.anthropic.com/research/eval-awareness-browsecomp) and [group-based splitting](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GroupShuffleSplit.html) | Paraphrases can evade literal matching. Agents may encounter published answers via external search. Group-level splitting offers a useful unit of separation. | Preserve source links across versions. Normalize superficial text changes and group by source. Keep labels out of the runtime. Similarity matching and isolation of network-visible answers remain separate problems. |
| [Inspect logs](https://inspect.aisi.org.uk/eval-logs.html), [retry interface](https://inspect.aisi.org.uk/reference/inspect_eval-retry.html) and [SQLite transactions](https://www.sqlite.org/atomiccommit.html) | Existing evaluation tooling tracks task state and supports retries. A local database can commit an intent before code runs. It cannot make a remote call atomic with that local commit. | Keep a local journal. Pause if a previous process may have issued a write. Pass the stable attempt ID to the system of record. Require reconciliation before resume. |
| [Langfuse developer discussion](https://github.com/orgs/langfuse/discussions/11324) and [Hacker News discussion](https://news.ycombinator.com/item?id=43116633) | Developers discuss repeated evaluation and how to connect experiment results to regression reporting. Comments are anecdotal and some come from product builders. | Define the unit of work. Do not silently score a trace and its child span as independent cases. Make the CLI produce a decision and an inspectable report in one run. |

## Which parts already exist elsewhere?

| Product | What its public documentation provides | Where Evalu8 fits |
| --- | --- | --- |
| [LangSmith](https://docs.langchain.com/langsmith/manage-datasets) | Dataset splits, version history and filtering | Keep the existing workspace. Map its stable origin identifiers to an offline lineage file. |
| [Langfuse](https://langfuse.com/docs/evaluation/experiments/datasets) | Point-in-time dataset retrieval and versioned experiments | Retain the vendor version and trace ID in customer systems. Freeze the specific exported test inputs and policy in CI. |
| [MLflow](https://mlflow.org/docs/latest/genai/concepts/evaluation-datasets) | Evaluation datasets built from traces, manual curation and programmatic generation | Preserve incident relationships across these sources. A reviewer must own the expected outcome. |
| [Braintrust](https://www.braintrust.dev/articles/turn-llm-production-failures-into-regression-tests) | A workflow from production failures through human review to a regression set | Include source, severity tag and independent verification. Avoid treating ten user retries as ten independent incidents. |
| [Promptfoo](https://www.promptfoo.dev/docs/integrations/github-action/) and [OpenAI's getting-started guide](https://developers.openai.com/api/docs/guides/promptfoo-codex) | Test definitions, comparisons and pull request automation | A generic PR comment offers little differentiation. Benchmark Evalu8 against the customer's existing prompt tests plus a small state assertion. |
| [GitHub Actions](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands) | A native job summary via `GITHUB_STEP_SUMMARY` | Send aggregate information to the job, keep raw traces and holdouts private. |

These are comparisons of workflows. Evalu8 does not ship a live connector to every platform in the table. Today's portable boundaries are Python callables, policy JSON, normalized JSONL and the existing field-mapping adapter.

## A complete release decision, component by component

| Boundary | Deliverable now | Falsification test | Remaining risk |
| --- | --- | --- | --- |
| Incident → task | Explicit case, group and source IDs | Two differently worded requests from one incident must stay in the same partition. | Missing origin metadata hides relationships. |
| Task → split | Deterministic family-level assignment with persistent alias history | Delete an example, reintroduce it under a different case name, and demand fresh test data. The build must fail if linked. | Semantic paraphrases with no shared identity can evade detection. |
| Split → frozen input | Versioned policy or case files, manifest and local checksum | Change a policy value or one file byte after freezing. Verification must fail. | Keep the approved hash externally. A writable folder does not authenticate its author. |
| Start → action | Pending attempt committed before the factory is called | Stop the process after a write and before recording the response. Resume must not issue a second write. | External state and journal writes do not share a transaction. |
| Action → outcome | Host-observed before and after state, tool count and prerequisite checks | Confirm a charge was processed but reverse the approval order. The case must still block. | The host can misreport evidence, scope or completeness. |
| Outcome → decision | Paired changes, expenses, tail latency, critical checks, incident-family and tag summaries | Fix many ordinary cases while introducing a single critical regression. A higher average must not hide it. | Threshold ownership, traffic mix and business costs need customer input. |
| Runs → human audit | Deterministic family sampling before judging and separate random and diagnostic samples in the judge audit | Two judges make the same mistake. A random check can reveal it. | Small samples and shared human mistakes remain possible. |
| Human feedback → experiment | Freeze the original and revised grading rules, stage one instruction change and replay identical outputs | Hold the output fixed. If the score changes, the grader contributed. Compare independently authored answers. | With a nondeterministic judge a single flip can reflect noise. Repeat and investigate. |
| Decision → CI | JSON, Markdown, JUnit and a searchable local report. Nonzero exit code on a block. | Run the installed wheel outside the repository. Confirm the demo detects the broken version and clears the repaired one. | The release owner still decides which jobs are enforced. |

## Local measurements

### Larger synthetic workload

Run the following from this checkout after installation. Choose a new output directory.

```bash
python scripts/benchmark_local.py artifacts/bench --cases 500 --trials 2
```

The deterministic fixture has 250 distinct incident IDs, two request variants per incident and two trials per variant. One implementation duplicates dispatches on two classes of orders. The next version fixes those and introduces a new retry bug on the first trial of a different class. The script checks the known counts and fails if the gate misses the problem.

| Metric | Baseline | Candidate |
| --- | ---: | ---: |
| Recorded attempts | 1,000 | 1,000 |
| Passed attempts | 800 | 950 |
| Incident families passing every variant and trial | 200/250 | 200/250 |
| Paired fixes | — | 200 |
| Paired regressions | — | 50 |
| Unknown attempts | 0 | 0 |

The gate blocked the candidate. The candidate failed 50 of the 800 attempts that had passed before despite a 15 percentage point net gain. The set of affected families changed while its size stayed constant. This is a constructed counterexample. It tests the software and demonstrates why a release owner should inspect paired changes.

One local run on Windows, Python 3.13.7, took 0.117 seconds to build the snapshot, 0.066 seconds to verify, 10.070 and 11.514 seconds to execute and journal the two versions, and 0.358 seconds to compare and render. No model or external service was called. These are single-machine observations, not capacity promises. Journal cost dominated this trivial workload. Benchmark real fixture and network costs before adding parallel workers.

### Did the agent improve or did the grader change?

Run `evalu8 feedback demo artifacts/stock` and read `artifacts/stock/run/cross-grade.md`. The synthetic agent initially treats reserved inventory as available. The original rubric rewards that behavior. Both agents' outputs are retained, and the same scoring implementation applies both rubric versions.

| Test outputs | Original rubric passes | Revised rubric passes | Exact authored passes |
| --- | ---: | ---: | ---: |
| Baseline | 4/4 | 1/4 | 1/4 |
| Candidate | 1/4 | 4/4 | 4/4 |

The original rubric rejected three valid candidate answers. The new rule reverses the preference. The experiment requires agreement with authored targets for the revised grader before replay, so that agreement cannot serve as independent validation of the grader. For open-ended questions, use blinded, separately collected labels. The proposed [four-way comparison of instruction-writing strategies](workflow.md#first-comparative-study) remains a different experiment.

## How to decide what deserves more engineering

1. **Trace ingestion.** Watch three teams replay a recent incident. Measure minutes from their actual export to a first matched attempt. If they spend most of that time mapping fields, build a read-only importer for the most frequent format and test missing events and privacy preview.
2. **Holdout quality.** Ask domain owners to adjudicate suspected duplicates that have no shared ID. Measure false merges and missed collisions before using embeddings to influence splits. Keep human resolution available for short, template-like requests.
3. **Reliability.** Test process termination with real idempotency keys in a sandbox. Measure unresolved attempts and time to reconcile. Add multi-worker scheduling only when simultaneous claims, delayed results and host restarts pass these tests.
4. **Commercial proof.** Measure extra verified failures found beyond the customer's existing CI and total review labor. Include setup, disputes and maintenance. Revisit the [pilot economics](judge-research.md#test-the-economics-before-writing-a-dashboard) before building shared hosting. Offer managed assignments, review history and incident-to-release links only if teams repeatedly pay to coordinate them.

No live vendor model comparisons, customer workload measurements or willingness-to-pay claims are implied.
