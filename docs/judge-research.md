# When can a team rely on the grader?

20 December 2026 · Extension to the [architecture review](research.md), [release checks](release-checks.md) and [paid pilot](product-pilot.md)

**Start with the person responsible for a decision.** A support lead wants to know whether the judge can recognize an unsupported claim that a refund was completed. An engineer can check the ledger in code. A second question is whether the response communicated the pending status clearly. Those are different evaluations. An engineering manager buying Evalu8 should be able to see which can be automated, which needs review, and exactly what evidence would change that assessment.

[Run the audit](judge-audit.md) · [Audit implementation](../src/evalu8/judge.py) · [Executable tests](../tests/test_judge.py)

## Two failures a dashboard can hide

**Rare failures.** Imagine 990 acceptable runs and ten failures. A judge that always passes has 99% agreement and misses all ten failures. Among its approvals the error rate is 1%. Among the failures the miss rate is 100%. Even a tight bound on the first quantity can coexist with very poor detection. An acceptable review workload and an adequate failure detector need separate evidence.

**Missing requirements.** Suppose both the human panel and the judge verify the final balance. Both can approve a refund applied before authorization. The business rule is missing from the question. Improve the policy or evidence first. Prompt optimization on those labels would reward the same omission.

Use three independent sources of evidence together.

| Question | Evidence and Evalu8 command | What the result can establish |
| --- | --- | --- |
| Did the system do what was allowed? | Independent final state, event ordering, adverse controls, `gate` | Whether the recorded attempt met named constraints. Incomplete capture weakens this. |
| Did we ask the right questions? | A separate holistic panel and rubric panel, `gaps` | Candidates for omissions and overconstraints. Reconcile them with a policy owner. |
| Does the judge apply each question reliably? | Human reference, `judge`, `compare`, `audit`, `repeats` and `challenge` | Evidence for one judge version, question and population. Stability alone cannot establish correctness. |

## Research that changes the design

These sources inform the decisions below. Findings on preference pairs, classification or subjective labeling do not establish accuracy on customer workflows. Treat preprints as leads for local tests.

| Evidence | Design consequence | Test on a customer's workflow |
| --- | --- | --- |
| [OpenAI evaluation guidance](https://developers.openai.com/api/docs/guides/evaluation-best-practices) calls out position and length effects and human calibration. [Anthropic's agent engineering article](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) separates outcomes from transcripts and discusses periodic human calibration. | Test end state first. Use a model for a specific semantic question. Include the relevant tool evidence. | Swap pair order, add harmless verbosity and paraphrase the result. Require stable decisions on equivalent evidence. Change only the ledger state and require a flip on the settlement check. |
| [JudgeBench, ICLR 2025](https://openreview.net/pdf/6051edb8023d899866ccad1a82b7da7859388b25.pdf) studies difficult response pairs with objective correctness. [Google's judge evaluation guide](https://docs.cloud.google.com/gemini/platform/models/evaluation/judge-models) compares ratings to human references and describes balanced accuracy. | Add hard counterexamples with independently known outcomes. Record results by class. | Compare each judge with always-pass, always-fail and a small code baseline. Include polished wrong answers and terse correct ones. Record missed failures, false alarms and coverage. |
| [Nine Judges, Two Effective Votes](https://arxiv.org/abs/2605.29800), a preprint, found substantial shared errors across nine judges on three natural language inference datasets. The measured effective count is task-specific. | Disagreements make a useful debugging queue. Randomly inspect agreements as well. | Count failures passed by every judge in the random sample. Compare a proposed extra judge with buying the same dollar amount of independent human review. |
| [Schroeder, Roy and Kabbara](https://arxiv.org/abs/2507.15821) found model suggestions changed subjective labels in a preregistered study with 410 annotators. Self-reported confidence rose without a speed improvement. | Preserve independent judgments before showing any machine recommendation. Keep assisted labels out of the blind reference set. | Randomly assign separate reviewers to assisted and blind labeling on a development sample. Measure time and errors against an independent expert. Avoid showing the same person both conditions for an item. |
| [Diverging Preferences](https://openreview.net/pdf?id=qWgAAVhoXb) describes disagreements related to underspecification and response style. [Hamel Husain's practitioner guidance](https://hamel.dev/blog/posts/evals-faq/what-should-i-do-when-i-cant-get-my-llm-judge-to-agree-with-human-reviewers.html) recommends investigating examples before tuning and using focused judges. | Track initial disagreement even after a third opinion. Keep genuine preference differences separate from policy failures. | Ask the owner to classify repeated disputes as evidence, policy, applicability, preference or label error. Split a criterion if valid customer segments need different answers. |
| [From Judge Scores to Assurance Evidence](https://arxiv.org/abs/2612.25066), a recent preprint, illustrates how calibration uncertainty can change an aggregate decision. [Zero-event bounds](https://jhanley.biostat.mcgill.ca/c607/ch08/zero_numerator.pdf) quantify how little a small clean sample rules out. | Publish denominators and an explicit ceiling for the zero-error case. Keep the targeted queue out of the denominator. | One check with ten clean random approvals still has a one-sided 95% upper endpoint of about 25.9%. The current audit does not estimate a corrected population-wide agent success rate. |
| [JEV-as-a-Judge](https://arxiv.org/abs/2609.26550), a preprint, describes a fast first pass but finds larger gaps on some harder judgments. [A developer discussion on SRE triage](https://news.ycombinator.com/item?id=49986765) questions how well a fast decision handles high-context incidents. | A cheap judge can be a routing candidate. Require evidence of benefit by workflow and severity. | Shadow-test code only, one model and a cascade at the same review budget. Plot bad approvals per 1,000, review minutes, latency and total dollars. Keep consequences such as money movement behind independent controls. |

## What a developer can already use

| Available today | Overlap with Evalu8 | Integration decision |
| --- | --- | --- |
| [Langfuse annotation queues](https://langfuse.com/docs/evaluation/evaluation-methods/annotation-queues) and [judge calibration skill](https://langfuse.com/guides/llm-as-a-judge-calibration-skill) | People can label traces, compare machine scores and iterate on a prompt with a coding agent. [Pro lists $199/month](https://langfuse.com/pricing) with unlimited annotation queues. | Reuse exports and stable trace IDs. Preserve who labeled which item and whether they saw predictions. The [GitHub discussion about multiple annotations](https://github.com/orgs/langfuse/discussions/11822) is a workflow signal, not a claim about current limitations. |
| [LangSmith human queues](https://docs.langchain.com/langsmith/annotation-queues) and [online judges](https://docs.langchain.com/langsmith/online-evaluations-llm-as-judge) | Single-run, thread and pairwise review plus online scoring. | Preserve conversation boundaries and the inclusion rule. Ask whether the incumbent can produce the same decision with fewer hours before building an integration. |
| [MLflow judge alignment](https://mlflow.org/docs/latest/genai/eval-monitor/scorers/llm-judge/alignment) | MemAlign uses memory and GEPA iterates on instructions from feedback. | Allow a tuned scorer to enter as another versioned submission. Compare on fresh, common cases. Record the retrieval memory snapshot as part of the judge configuration. |
| [Arize Phoenix project evaluators and decisions](https://arize.com/docs/phoenix/release-notes/12-2026/phoenix-23-project-evaluators-and-decisions) | Typed decisions and versioned configurations for scoring. | Import a narrow decision with evidence and a version. Keep the existing trace viewer. |
| [Braintrust scorer design](https://docs.braintrust.dev/best-practices/scorers) and [CI](https://docs.braintrust.dev/evaluate/run-in-ci) | Scorer workflows and regression thresholds already fit developer CI. | Test Evalu8 alongside existing checks. Charge only if the team can identify a useful incremental decision or measurable time savings. |
| A spreadsheet, two reviewers and Python | Can implement sampling, a contingency table and the same math. | This is the baseline for small teams. Offer the CLI for free. Look for recurring coordination costs before selling a subscription. |

These are documented capabilities, not head-to-head benchmarks. A calibration skill already exists. Defensibility would have to come from reliably following one incident through independent evidence, human resolution, a reproducible regression and subsequent releases in the customer's own tooling.

## How the architecture should evolve

The [audit guide](judge-audit.md) describes the implemented behavior. The last column below is a backlog with acceptance tests.

| Stage | In this repository | Next implementation and success test |
| --- | --- | --- |
| Intake | JSONL, mappings, trace and state fields, test-only group validation | Import the most common pilot trace export. Show a local redaction preview and missing event checks. Reproduce one real incident with no library edits. |
| Dataset | Group-aware cases, separate splits, fixed audit plan with digest | Add customer, time window, severity and task-family sampling strata. Save inclusion probabilities and lineage. Verify no near-duplicate incident crosses tuning and final review. |
| Rubric | Holistic and criterion panels, versioned criteria, staged revision | Add criterion owner, applicability, counterexample pair and evidence source. A rule must reject its known failure and accept a valid alternate path. |
| Execution | Judge submissions, command adapters, coverage, repeats | Store immutable model, prompt, retrieval snapshot, tool schema, prices and token totals. Detect mixed configuration before aggregation. A provider timeout must appear in cost and coverage. |
| Judge evaluation | Per-check errors, shared mistaken approvals, uncertainty when no errors, separate challenge tests | Compare current and candidate on identical resolved cells. Count newly missed and newly recovered failures by group. Bootstrap paired group differences and report intervals. Never infer improvement from separate averages. |
| Human review | Independent offline pages, critique before criteria, masked IDs, dispute-only referee, unresolved reasons | Authenticated assignments, no self-review, signed decisions, reason codes and expiry. Replay an appeal without overwriting the two original labels. Measure median and tail minutes by action. |
| CI and release | Policy gate, digest, JSON decisions, judge audit exit status | Keep separate statuses for policy violations, unreliable graders and insufficient data. Route a grader failure to human review and demonstrate the hard policy gate still blocks an unauthorized action. |
| Learning | Reviewed rubric and Markdown skill experiments with frozen comparisons | Produce separate proposed changes for agent, grader, rubric or recorder. Run the four-arm study below. Verify held-out answers never enter a candidate prompt or skill. |
| Monitoring | Rerun local audits on new files | Follow one stable version across fixed windows. Report risk and coverage by slice and reviewer cohort. On drift, restore manual review and pin a new audit. Predefine sequential testing or limit claims to one fixed window. |

### What to change after a human correction

| Observed evidence | Owner and action | Required control |
| --- | --- | --- |
| The receipt shows no credit and the judge passed the claim | Evaluator owner revises the check or replaces it with code | A correct credit must continue to pass. A pending credit cannot be described as settled. |
| The rubric passes while an independent reviewer rejects an unauthorized action | Policy owner adds an authorization rule and names the event source | Both valid event order and reversed order, with identical final balance |
| The trace lacks the settlement event | Platform owner repairs capture | Incomplete records stay unknown. Re-run against verified state. |
| The rule and judge are correct, but the agent overstates completion | Agent owner stages a `SKILL.md` edit to distinguish pending and completed actions | Keep the judge frozen. Verify a pending response, a settled response and an unrelated workflow. |
| Reviewers differ about tone or brevity | Product owner identifies the target audience or keeps multiple acceptable outcomes | Store disagreement. Avoid training one global preference from the tie-breaker. |

For a concrete proposed skill change, write “Before saying a refund is complete, check the recorded settlement status. If the request is accepted but still pending, state that it is pending.” Keep example order IDs, human votes and hidden answers out of the file. Add a separate grading requirement that claims of completion match independent settlement evidence. Use development cases to author both proposals. Retire any inspected audit case into the regression set and create fresh holdouts.

Evaluate the old and revised agent under the old and revised grader on the same inputs. Save both agent outputs before grading. Holding outputs fixed isolates scoring changes. Holding the grader fixed isolates behavior changes. Compare both against independent state and blinded people. If the apparent win vanishes under independent review, withhold promotion. The [existing experiment](feedback.md) handles staging and a frozen comparison. The full factorial comparison and automatic issue routing remain future work.

## Will someone pay?

**First buyer to test** — a team already paying people to review high volumes of similar support decisions, with a measurable business outcome, recurring changes and an accountable release owner. An individual developer running a few dozen tests is a strong free user. A team with no exportable outcomes or no spare reviewers is a poor pilot fit.

Offer the existing [four-week $500 assisted pilot](product-pilot.md). Pick one frequent workflow. Import historical runs locally, establish the customer's baseline, return a per-question report, and convert one confirmed blind spot into a regression test. Keep the customer in control of model costs and production decisions. Test $149 per team per month for managed reviewer assignment, rechecks after model changes, policy history and GitHub status. These are price experiments. The hosted features do not exist today.

### Test the economics before writing a dashboard

The earlier pilot example valued 20 monthly decisions at ten minutes saved each. At $90/hour this saves $300. The new [budget example](judge-audit.md#plan-the-review-before-looking-at-scores) costs five reviewer-hours, or $450 at the same rate. A full monthly audit makes that small customer unprofitable for the buyer even before paying for software. Selling that customer a monthly subscription on time savings alone is a poor bet.

The following scenarios assume a fresh audit each month, five hours for both reviewers combined, 30 additional minutes for disputes, $20 in incremental model fees, $149 subscription and $90/hour of labor. Assume the minutes saved below are measured against the existing process, excluding the new audit. Avoid double-counting work. Neither avoided incidents nor goodwill are credited.

| Routine hours saved each month | Gross labor value | Extra labor, models and subscription | Net monthly value |
| --- | ---: | ---: | ---: |
| 3 hours 20 minutes | $300 | $664 | −$364 |
| 8 hours | $720 | $664 | $56 |
| 15 hours | $1,350 | $664 | $686 |

Break-even is about 7.38 hours, or 443 minutes of routine work saved monthly. If a tightly scoped audit can safely be reused for a stable version, measure its actual useful life. A change in traffic, policy or model may erase that saving. If the pilot needs an analyst every week, price a service separately. The [earlier margin model](product-pilot.md) allows little ongoing support at $149.

### Falsifiable pilot

1. **Baseline.** Ask three teams to demonstrate their last escaped failure and the last clean change they blocked. Capture the incumbent tool, work minutes, review volume, cost and final decisions. Select an independent expert for disputed labels.
2. **Shadow run.** Freeze the population and decision criteria. Compare incumbent, plain code and Evalu8 on the same cases without changing production behavior. Keep random and targeted results separate. Time all reviewers and include onboarding, disputes, false alarms, model spend and remediation.
3. **Decision.** Present newly found verified failures, any additional misses, review minutes per confirmed issue and net monthly value. Do not count a hypothetical prevented incident as revenue. Keep critical action checks deterministic. An unresolved critical failure stops reduced review.
4. **Purchase test.** Ask for a paid renewal only after independent use on multiple releases. Advance the managed product if at least two of three pay and demonstrate sustained net savings or a documented, material incremental defect. Otherwise keep the local kit, refine the service or stop the hosted build.

No pilot, actual buyer interview, production accuracy measurement or willingness-to-pay test is claimed here.
