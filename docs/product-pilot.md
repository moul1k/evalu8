# A paid pilot for Evalu8

**Revised buyer qualification.** Include [the cost of independent judge audits](judge-research.md#test-the-economics-before-writing-a-dashboard) in the calculations below. A buyer saving only $300 a month would lose money under the worked monthly review scenario. Measure the existing review workload and actual audit cadence before quoting a subscription.

20 December 2026 · Proposed commercial experiment

## Choose one buyer and one decision

Start with small engineering teams shipping customer-support agents that issue refunds, change subscriptions or update orders. Qualify teams that ship frequently, can replay a workflow against a sandbox, and already spend time inspecting failures. The developer integrating tools is the daily user. The support operations lead defines acceptable outcomes. The engineering manager who owns release risk is the prospective buyer.

**The promise to test** is that a team can identify an unsafe change before deployment, see exactly which requirement was missed and turn that incident into a repeatable test. A team whose agents only answer open-ended questions is a weaker first fit because independent state is harder to verify.

## What a prospective customer can already buy

Official product pages were reviewed on 20 December 2026. Prices are listed plan amounts in USD, before usage, taxes or negotiated terms. Units and inclusions differ. These are reference points for alternatives, not evidence of demand for Evalu8.

| Alternative | Verified capability or price | Implication for Evalu8 |
| --- | --- | --- |
| [Promptfoo](https://www.promptfoo.dev/docs/integrations/github-action/) | GitHub Actions integration and pull request comparisons | A PR comment alone has little pricing power. Make a failing case reproducible with an existing CI job. |
| [Langfuse](https://langfuse.com/pricing) | Hobby free, Core $29/month, Pro $199/month. [Experiments](https://langfuse.com/docs/evaluation/experiments/compare-experiments) include baseline and case comparisons. | Preserve customers' tracing investment. Start with exported records and trace references. |
| [Braintrust](https://www.braintrust.dev/pricing) | Starter $0/month, Pro $249/month. [CI](https://docs.braintrust.dev/evaluate/run-in-ci) supports regression checks and custom thresholds. | Benchmark against a team using its existing scorers and thresholds well. Claim incremental value only for additional verified findings or lower effort. |
| [LangSmith](https://docs.langchain.com/langsmith/evaluation-types) | Offline, online and pairwise evaluation with several grader types. [Pricing](https://www.langchain.com/pricing) includes a free developer tier. | Avoid rebuilding generic dashboards and experiment storage. Make the review procedure portable. |
| Python tests and a spreadsheet | Teams can already compare outputs, write state checks and record reviewer votes. | This is the cheapest incumbent and the most important pilot control. If a short test solves the whole problem, recommend it. |

The differentiated hypothesis is the combination of three steps. Compare an independent acceptability decision with the actual rubric. Identify which errors require new questions versus better scoring. Convert confirmed defects into release checks that the candidate cannot quietly redefine. Competing platforms can implement similar workflows. Validate the time saved before treating this as a defensible advantage.

## Evidence from practitioners

- An [Ask HN discussion](https://news.ycombinator.com/item?id=47319587) describes different teams using product-manager labels, intent examples and automated grading. Some contributors report substantial manual effort or high iteration costs. **Pilot implication** — watch someone reproduce a recent incident and measure minutes spent.
- A [multi-turn evaluation discussion](https://news.ycombinator.com/item?id=45121547) describes the difficulty of keeping mocked interaction histories realistic. **Pilot implication** — prefer small invariant checks around stable business events over scripting entire conversations.
- A [Langfuse discussion](https://github.com/orgs/langfuse/discussions/9499) includes confusion about when an evaluator runs and where to find cost information. **Pilot implication** — show what ran, skipped steps and missing data in one report.
- A [GitHub proposal about freezing thresholds](https://github.com/promptfoo/promptfoo/issues/10439) asks how to establish that a test was set before seeing a score. **Pilot implication** — store the approved policy digest in the customer's trusted CI configuration and show it in the release summary.

These are discovery leads. Nobody in these threads has expressed a purchase commitment to Evalu8.

## First product surface

| Offer | Deliverable | Current status |
| --- | --- | --- |
| Local developer kit | JSONL gate, policy digest, Markdown and JSON summary, offline panel reviews, rubric and skill experiments | Implemented in this private checkout. Direct Git dependency. No public package release. |
| Assisted pilot | Map one workflow, replay recent incidents, write a small policy with the domain lead, test the customer's normal CI comparator, deliver a reviewed regression suite | Proposed service that can be delivered manually with the current CLI and customer permission. |
| Team subscription | Managed GitHub checks, policy approval history, team review queues, incident-to-test links, notifications and evidence retention | Build after recurring use and payment. Start with metadata only. |
| Enterprise deployment | Customer-controlled routing, access controls, audit exports, retention controls and private workers | Defer until a buyer names a concrete procurement requirement and price. |

Do not build another trace warehouse, an agent runtime, a marketplace or automatic writes to production instructions during the pilot. Ship a reliable, versioned installation path for the shared evaluator engine and test installation outside this checkout before wider distribution.

## A four-week validation plan

Targets below are proposed decision thresholds. There is no measured conversion, revenue or time saving yet.

| Week | Action | Evidence to collect |
| --- | --- | --- |
| 1 | Interview ten qualified teams. Ask for a walkthrough of the last release that failed after an evaluation passed. Recruit three teams with accessible sandbox evidence. | Existing workflow, defect severity, reviewer time, current tools, buyer, approval process and data restrictions. No raw customer data is needed for interviews. |
| 2 | For each partner, map one reversible workflow. Replay the same historical cases through their current process and Evalu8. Let a domain owner verify every disagreement. | Setup minutes, correctly detected incidents missed by the incumbent, false blocks, evidence gaps and causes. Separate seeded defects from real incidents. |
| 3 | Run in advisory mode on at least five actual changes per team. Use a small random review batch and a separate failure-enriched batch. | Review minutes, ignored reports, independently confirmed findings, CI overhead and whether the team reruns checks without assistance. |
| 4 | Ask the budget owner to renew or purchase a specific offer. Require an actual paid pilot, purchase order or comparable commitment to count a conversion. | Paid amount, onboarding hours, per-team operating cost, required features and reason for rejection. |

**Proposed offer.** Quote $500 for a four-week assisted pilot covering one workflow with customer-run tests. Credit that amount toward the first subscription invoices if they continue. Test $149 per team per month for recurring use, with the customer paying its own model costs. These are hypotheses. If the buyer only values setup and never comes back, treat the work as a service.

### Calculate break-even from the customer's own numbers

Monthly time value = release decisions per month × minutes saved per decision ÷ 60 × loaded hourly cost.

For example, 20 decisions per month × 10 minutes saved ÷ 60 × $90/hour equals $300 per month. A $149 subscription would leave $151 before setup, extra review and model spend. At those same assumptions it takes about five minutes saved per release to cover the subscription alone. At four releases per month, the same saving is only $60. This is a qualification rule to test with the buyer. Exclude hypothetical incidents avoided until the customer can substantiate their cost.

For Evalu8, measure subscription revenue less ongoing support labor, hosted storage, compute and model expenses. At $149, a proposed 75% gross margin allows $37.25 in monthly variable cost per team. At an assumed $75 per support hour, 30 minutes of monthly support would already consume that allowance before compute. Automate the most common integration friction before scaling subscriptions.

### Decide whether to invest

- Proceed to a managed beta if at least two of the three pilots pay for continued use, run checks without assistance on multiple changes and each demonstrates either a confirmed incremental defect or a material review-time reduction.
- Aim for a first useful result within 15 minutes from a supported export and no more than one false block per 20 independently reviewed clean changes. Report the raw denominator. Mark the target unmeasured when there are fewer than 20 clean changes.
- Keep hard gates limited to verified invariants. Count incomplete evidence separately from product defects. If the recorder loses events frequently, prioritize ingestion reliability.
- If the independent review panel is too costly, offer it as a periodic facilitated audit. Never lower the consensus requirement silently.
- If existing tools catch the same defects at comparable effort and no one pays, stop the hosted build. Retain the portable regression and rubric-audit tools.

## Next engineering decisions in order

1. **Reduce setup work.** Observe which exports users bring. Build a read-only importer for the most common one, with resource mapping, missing-event diagnostics and a local redaction preview. Acceptance test — the user's own trace reproduces one incident without editing library code.
2. **Make the comparison dependable.** Capture fixture and environment versions, tool-schema hashes, ordered events, actual costs and independently read state. Reject incomparable runs before scoring. Test denied calls, lost events and replayed writes.
3. **Make review actionable.** Connect an omission to a proposed criterion and two counterexamples. Add owner, decision and expiry. Keep references to original evidence in the customer's system. Measure the time between incident report and merged regression.
4. **Make changes attributable.** Run the [four-arm feedback study](workflow.md#first-comparative-study) with repeated trials. Only recommend skill revisions that survive an independent outcome check. Never promote because a new judge is more lenient.
5. **Build the paid workflow if validated.** Add a narrowly scoped GitHub integration, role-based approval, audit log and per-project retention controls. Start by storing opaque references and results. Obtain explicit approval before collecting any raw traces.

## Questions for the first call

1. Show the last incorrect action that passed your checks. Which signal would have caught it?
2. What did it take to reconstruct that run? Which records could you export today?
3. Who can decide whether the action was acceptable? Who owns the budget?
4. How many changes did you review last month? How many minutes did a normal review and a disputed review take?
5. Could an existing tool or a short test solve this? What prevented that fix?
6. Would you run this on the next five changes in advisory mode? What would need to change before you would pay to keep it?
