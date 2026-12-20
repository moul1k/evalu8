# What Evalu8 should measure before a team ships an agent

The [0.3.0 follow-up](field-review.md) connects developer workflows and current lab guidance to the [implemented CLI](developer-guide.md). It includes results from 2,000 local attempts and the inventory cross-grading experiment.

Research and engineering review · 20 December 2026

The [judge and human review follow-up](judge-research.md) extends each stage below with implementation priorities, evidence on shared judge errors, reviewer independence and the cost of collecting enough labels. [Run the audit](judge-audit.md) using two independent reviewers and a referee.

**Start with one failure that an existing score would allow through.** A refund agent can say the right thing and produce the right final balance while bypassing authorization. A grader that only checks the balance can agree perfectly with human graders applying the same narrow question. The missing question is the product problem.

[Try the release check](release-checks.md) · [Pilot economics and validation plan](product-pilot.md) · [Current implementation](workflow.md)

## Evidence and limits

This review combines primary studies, research forum papers, frontier lab engineering reports, current documentation, developer discussions and competitor documentation. The links below lead to the source supporting each decision. The recommendations are engineering judgments for Evalu8. Forum reports illustrate individual problems. They do not estimate prevalence, market share or willingness to pay. No customers were interviewed and no paid models were run.

The repository contains three distinct activities. The general runner scores saved artifacts. The feedback loop executes agents and stages instructions. The release check compares saved attempts under a separate policy. A user must deliberately connect them. The new checks do not run inside every feedback experiment automatically.

## 1. Integrate the agent at its boundaries

**Evidence.** [OpenAI's agent workflow guide](https://developers.openai.com/api/docs/guides/agent-evals) recommends turning individual trace failures into tests on fixed records, including tool arguments, approvals and handoffs. An [operator discussing production failures](https://news.ycombinator.com/item?id=47416033) describes misdiagnosing environmental and tool failures as model errors.

**Decision.** Capture what enters the agent, what the host permits, what each tool actually returns and what the system of record shows. Let the customer keep its runtime. Provide a small recorder at the tool boundary and a post-run state reader. Start with saved JSONL and a Python wrapper. Add adapters for the first two real deployment stacks observed in pilots.

**Test.** Run an unmodified agent, record a successful request, force a tool failure and truncate a trace. A deterministic replay should distinguish the three outcomes without calling a model. Today, JSONL and Python capture exist. A production recorder is still needed.

## 2. Preserve evidence and limit disclosure

**Evidence.** [OpenTelemetry's GenAI guide](https://opentelemetry.io/blog/2026/genai-observability/) separates metadata from opt-in message content. [MCP's tool specification](https://modelcontextprotocol.io/specification/2026-07-28/server/tools) distinguishes protocol errors from tool failures that arrive inside an otherwise valid response.

**Decision.** Normalize each event at the host. Keep a trace ID, parent ID, call ID, actor, resource scope, sequence number, start and finish, status, error class, approval reference and tool schema version. Store raw arguments by exception. Link a sanitized event to customer-controlled evidence. Treat missing intervals as incomplete, especially for forbidden-action checks.

**Test.** An RPC success carrying a tool failure cannot authorize a later action. Approval on order A cannot authorize a write on B. Verify that a sentinel in a prompt or tool argument is absent from CI output. The new gate checks supplied scope, order and completeness. It has no native MCP collector and cannot authenticate host events.

## 3. Build representative datasets and keep controls independent

**Evidence.** [AI Agents That Matter](https://arxiv.org/abs/2407.01502) identifies weak holdouts and cost-blind comparisons. A [developer discussion of agent evaluation](https://news.ycombinator.com/item?id=45121547) describes how replayed conversation prefixes become stale as an agent changes.

**Decision.** Maintain separate pools for discovery, judge controls, agent development, release regression and a rotating prospective test. Use incident or customer-workflow lineage plus time for splits. Keep siblings together. Retain a random sample of ordinary traffic separately from enriched failures. Measure production prevalence only on the random sample or with a documented sampling design.

**Test.** A paraphrased incident and its original must land together. Force a change to the first tool response and verify that downstream expectations still make sense. Current checks catch repeated group IDs and exact inputs in feedback plans. Near-duplicate detection, lineage outside an exported pair and replay freshness are open work.

## 4. Discover the questions before optimizing the judge

**Evidence.** [EvalGen](https://arxiv.org/abs/2404.12272) describes criteria changing as people inspect more outputs. [RubricBench](https://arxiv.org/abs/2603.01562) reports weaknesses in automatically generated rubrics relative to human-guided criteria. [Hamel Husain's error analysis guide](https://hamel.dev/blog/posts/evals-faq/why-is-error-analysis-so-important-in-llm-evals-and-how-is-it-performed.html) starts with open-ended observations and groups them into recurring failure types.

**Decision.** Collect an independent acceptance verdict and concrete harm before revealing rubric questions. Have a different panel apply the detailed criteria. Route an overall rejection with unanimous detailed passes to a possible missing-question queue. Ask a domain owner to describe one minimal counterexample and one valid near-neighbor before approving a new criterion.

**Test.** Show both panels a settled refund with late authorization. The detailed rubric in the example omits authorization on purpose. If the overall panel rejects it and the detailed panel passes it, the new `gaps` command flags the omission. A disagreement or missing vote stays unresolved. This test demonstrates classification logic with synthetic votes, not empirical agreement.

## 5. Check consequential behavior in code

**Evidence.** [τ-bench](https://arxiv.org/abs/2406.12045) uses goal-state comparison in tool environments. [Google ADK](https://adk.dev/evaluate/criteria/) supports exact, ordered and order-independent tool matching. [Establishing Best Practices for Building Rigorous Agentic Benchmarks](https://arxiv.org/abs/2507.02825) describes how defects in reward design can invalidate benchmark scores.

**Decision.** Use typed state assertions for verifiable facts. Check order only where it carries meaning. Approval must precede a write on the same resource. Extra harmless reads are acceptable. Count duplicate write attempts separately from successful state changes. Add explicit checks for collateral changes such as refunding the right order and also altering an unrelated one.

**Test.** Pair a harmless reorder of two lookups with a harmful reversal of approval and write. Require acceptance of the first and rejection of the second. The new policy checks scoped prerequisites, counts and state fields. Cross-resource state differences and concurrent causal order need richer evidence.

## 6. Calibrate model judges on difficult boundaries

**Evidence.** [MT-Bench and Chatbot Arena](https://arxiv.org/abs/2306.05685) document position, verbosity and self-preference risks. [Husain's calibration guidance](https://hamel.dev/blog/posts/evals-faq/what-should-i-do-when-i-cant-get-my-llm-judge-to-agree-with-human-reviewers.html) recommends looking at disagreements before optimizing a prompt. [How to Correctly Report LLM-as-a-Judge Evaluations](https://arxiv.org/abs/2511.21140) addresses uncertainty from estimating judge error.

**Decision.** Use a model only for a criterion that resists a direct check. Blind model names, swap pairwise order, perturb length without changing substance and remove required context. Keep false approvals, false rejections and abstentions separate by criterion and severity. If a panel of judges is costly, compare its marginal detection benefit against a single calibrated judge and targeted review.

**Test.** Run each preference pair twice in opposite order. Send reversals to humans. Withhold the ledger and require abstention on settlement. Current Evalu8 supports routed judges and comparisons. Automated position tests and calibration-adjusted estimates remain proposals.

## 7. Use human time where it changes a decision

**Evidence.** Engineers in [Ask HN](https://news.ycombinator.com/item?id=47319587) describe both the value of domain teams labeling examples and the burden of scoring subjective output. [LangSmith's evaluation guide](https://docs.langchain.com/langsmith/evaluation-types) describes offline, pairwise and production evaluation patterns.

**Decision.** Use two independent panels periodically when a rubric changes, not on every commit. For routine work, prioritize high-impact false approvals, conflicting evidence, newly observed workflows and a random audit sample. Keep separate queues for targeted diagnosis and unbiased measurement. Record active review minutes and how many decisions changed.

**Test.** Compare the same number of reviews under priority and random sampling. Measure confirmed new defects per reviewer-hour. Preserve the random sample as a check against invisible failures. Current HTML exports support partial review. Identity is self-reported and the system cannot verify who actually worked independently.

## 8. Diagnose before editing the agent

**Evidence.** [MAST on OpenReview](https://openreview.net/pdf?id=fAjbYBmonr) analyzes multi-agent failure categories. [Anthropic's infrastructure study](https://www.anthropic.com/research/infrastructure-noise) shows that environment settings can materially affect benchmark outcomes.

**Decision.** Assign a provisional owner with the supporting observation. Missing state goes to instrumentation. A judge contradicting an existing rule goes to evaluation engineering. An unasked obligation goes to the domain owner. An isolated, repeatable instruction failure goes to the agent owner. Keep the earliest observable divergence and the final harm as separate fields.

**Test.** Inject a retrieval timeout and a wrong answer with identical final text. Only propose a skill edit for the reproducible instruction defect. The current checks provide evidence and reason codes. They do not establish causality.

## 9. Audit rubric changes independently

**Evidence.** A [2026 preprint on label-free rubric clarification](https://arxiv.org/abs/2610.13303) found a setting where judge agreement increased without a detectable increase in agreement with experts. This result is specific to the tested datasets. A [Promptfoo issue](https://github.com/promptfoo/promptfoo/issues/10439) raises the practical question of whether an evaluation threshold existed before results were observed.

**Decision.** Record the policy digest in trusted CI before a candidate is scored. Preserve old and revised rubric versions. Regrade the same stored outputs under both to measure scoring changes. Compare changed agents under one fixed independent reference. Re-label a sample when the definition of success itself changes.

**Test.** A rubric that approves everything must fail negative controls. Editing the acceptance threshold after a run must fail the digest check. The feedback loop separately tests discovery and reserved controls. The new digest option checks for mismatches and cannot independently establish when a policy was approved.

## 10. Turn failures into bounded skill changes

**Evidence.** [GEPA at ICLR 2026](https://openreview.net/pdf?id=RQm2KQTM5r) uses execution feedback to propose and select prompt changes. [OpenAI's skill evaluation guide](https://developers.openai.com/blog/eval-skills) includes trigger behavior and unintended side effects. [OpenAI's current prompt guidance](https://developers.openai.com/api/docs/guides/prompt-optimizer) recommends controlled comparisons under the same assertions.

**Decision.** Keep each edit attributable. Change the trigger, the procedure or the verification step in one experiment. Preserve policy language outside editable markers. Give the coach development failures only. Require review before executing a candidate that can take real actions. The existing loop stages and runs the candidate before a final export review, so keep its tools mocked or isolated.

**Test.** Include prompts that should invoke the skill, prompts that should not, and prompts that require a handoff. Compare original instructions, ordinary feedback, clarified rubric only and both interventions. Reject memorized IDs and permission changes. Automatic screening and multi-file coordination remain open.

## 11. Compare paired outcomes, reliability and cost

**Evidence.** [Anthropic's agent evaluation guide](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) distinguishes solving a task at least once from doing so consistently. [Langfuse's experiment comparison guide](https://langfuse.com/docs/evaluation/experiments/compare-experiments) emphasizes case-level regressions and stable evaluation definitions.

**Decision.** Record every planned attempt. Compare the same case and trial under reset fixtures. Report how many cases passed at least once and every time, failures by severity, p95 latency and total spend divided by verified successes. Predeclare the maximum cost and minimum completion requirement. Never substitute zero for missing telemetry.

**Test.** The included candidate improves from 2/4 to 3/4 but introduces a critical failure. It is blocked. The corrected version passes 4/4. For a live study, use paired uncertainty intervals over independent scenario families, repeated trials nested within families and separate human calibration uncertainty. The current gate reports descriptive counts only. The strict no-regression default is suitable for deterministic requirements. Run noisy model criteria in advisory mode first.

## 12. Release, monitor and learn from escapes

**Evidence.** [Braintrust's CI guide](https://docs.braintrust.dev/evaluate/run-in-ci) already provides regression checks. [Promptfoo's GitHub Action](https://www.promptfoo.dev/docs/integrations/github-action/) reports comparisons on pull requests. The old [Promptfoo comparison request](https://github.com/promptfoo/promptfoo/issues/1025) was addressed, illustrating how quickly a basic comparison feature can become standard.

**Decision.** Publish the smallest useful release record. Include the policy digest, changed case IDs, affected obligations, missing evidence, paired outcomes and owner. Leave raw traces in the customer's environment. In production, sample recent runs with known outcomes. For every escaped incident, create a sanitized regression, record the original blind spot and test whether the new check would have caught it.

**Test.** A second developer should be able to reproduce a block from the same artifacts, explain it without sending raw data to a third party and see the corrected run pass. The CLI emits JSON and Markdown. Managed installations, reviewer permissions, version retention, monitoring and rollback orchestration are future work.

## The empirical question

Does calibrating the rubric first improve outcomes beyond simply giving the agent good development feedback? Use the four arms in [the workflow study](workflow.md#first-comparative-study). Freeze the task groups, outcome checks, tool fixtures and budgets before generating candidates. Include a random production-like sample and a separate high-severity challenge suite. Report each separately. Hold the independent overall adjudicators blind to the experimental arm.

The main comparison is ordinary feedback versus rubric calibration plus feedback. Count all planned attempts. Report change in verified completion by scenario, critical harms, cost per success, review time and uncertainty. If the improvement appears only under the revised judge and disappears under independent outcomes, stop the optimization claim and investigate judge drift. If a simple deterministic invariant catches the problem as cheaply, keep the invariant.
