# From a short request to a useful assignment

Use these examples to choose the work, then fill in the actual evidence, paths, language and constraints. The same subject can call for different work. Keep the user's wording if it is already precise.

## When the user's phrasing is unfamiliar

Ask what would change the decision. The planner's short-phrase search can miss a good method or retrieve one mentioned only in passing. Read the questions and choose from the actual observations below. Omit an unsupported check even if it is a listed complement.

| User's wording | Decisive observation | Method to consider |
| --- | --- | --- |
| 手机显示早两秒，能认定先发出吗？ | The clock offset could reverse the apparent order. Look for shared requests that establish causal order. | `clock-order` |
| 页面写着成功，奖励到底发了没？ | One acknowledgement could fit both a committed reward and a later failure. Check the furthest point the records directly establish. | `observation-gap` |
| 文件写的是关，服务里怎么变成开了？ | Find the first mismatch among the declaration, generated artifact, loaded value and final evaluation. | `translation-trace` |
| 每个渠道看着都涨了，合起来怎么降了？ | Recompute the aggregate with fixed weights and the original denominators. | `partition-check` |
| 上线的时候全站都在涨，这次改动有用吗？ | Check whether the same change occurred among comparable users who did not receive the feature. | `cohort-contrast` |
| How many servers will we need at peak traffic? | A change to the most uncertain input can move demand above the assumed capacity. | `capacity-envelope` |
| Can more workers make this batch meet its deadline? | The nonparallel work alone may exceed the entire deadline. | `serial-bound` |
| Can you shorten these steps and keep the same bug? | A shorter input can fail for a different reason. Preserve the original failure signature. | `failure-reduction` |

Put a required observation in `verify` or the investigation's tailored `focus`. For instance, “show whether a plausible offset can reverse the two timestamps” is checkable. “Analyze time” leaves both the evidence and the threshold for a conclusion unspecified.

## “完成三条，入账三笔，能确认每条都到账了吗？”

Ask which fact would distinguish two explanations of the same totals. Three distinct entries could belong to three different events. They could also be distributed as one, two and zero. The decisive input is the link from each committed entry to its event. Look for that link in the permitted records before requesting more data.

If the only evidence is a dashboard total, keep both distributions hypothetical. Two distinct committed entries already linked to one event can refute an exactly-once requirement even if another link is missing. Two entries linked to different events leave the third entry unresolved. Apply the actual contract for split postings, reversals and coverage.

For a read-only exercise, compare the [fictional batch](example-events.csv) with a hypothetical copy where only the event ID at `seq=6` changes to `evt-c`. The aggregate counts stay fixed. Ask one reader to group distinct entries by event and another to follow the changes in posting count. Use a separate evidence version for each input and leave the original file untouched.

## “这个项目还有哪些地方值得优化？”

Look for an observable cost or failure before assigning generic roles. Read the local instructions, recent changes, public entry point and available tests. Pick a concrete user journey and establish a baseline. A review request calls for findings. An explicit implementation request can proceed to edits within the stated scope.

For example, in a dispatch planner with a queue and file ownership, two useful questions can run on the same revision.

| Question | Evidence to return | Countercheck |
| --- | --- | --- |
| Can an available specialist be consumed by an earlier, interchangeable task? | A small queue, actual assignments and the best achievable coverage for the same seats. | Keep today's coverage fixed and try every valid replacement. |
| Can a file be read while its previous writer is unresolved? | The sequence of snapshots, affected paths and first premature release, if any. | Compare a disappeared worker with an explicitly unsent proposal. |

If both reviewers would inspect the same condition and return the same evidence, merge the work or specify what an independent repeat must establish. Rank the results by user impact, confidence and cost of correction. Reproduce a finding before recommending changes.

## “重试会不会多扣一次？”

Read the purchase contract and locate permitted evidence first. Establish the retry identity, which operation counts as a debit, and whether the input covers the entire period. A retry attempt, a completion response and an actual debit are different observations.

If both a ledger and a trace exist, use a read-only investigation. A candidate claim is “For each purchase in this snapshot, retries produce at most one committed debit.” Preserve **at most one**. Changing it to **exactly one** also tests missing debits and changes the question.

| Check | Assignment to adapt | What might change the conclusion |
| --- | --- | --- |
| `paired-records` | Group distinct committed debit IDs by purchase ID. Cite both rows for any duplicate. | A second log line might describe the same debit, or the contract might allow split payments. |
| `state-trace` | Follow one request through commit, lost acknowledgement and replay. Mark the first point where another effect is possible. | Two equal final statuses can hide different effect counts. A possible path alone cannot establish a real charge. |
| `observation-gap` | Map each available signal to what it directly establishes. Name the first unobserved step. | A request log alone may fit both a successful debit and a failed commit. |

Use only applicable checks. A log-only sample may support an investigation of what can be proved, or just a single primary review. Never invent missing ledger rows. For a runnable illustration with a different, exactly-once contract, see [the event fixture](example-investigation.json).

## “把重试修好，补一下测试和调用说明。”

Resolve “修好” against a failing case or contract. If the expected behavior is clear, [the task graph](example-plan.json) separates the implementation, contract-based cases and caller guide. Each worker has a different output, a verification step and an exclusive file. Hold integrated acceptance until the results have been checked. If the contract is silent about duplicate effects, establish that decision before changing code.

For the test author, “test retries” becomes “Hold the operation ID fixed and change only the number of completion deliveries. Assert the effect count as well as the response. Would an implementation that repeats the effect but returns the same status pass?” This changes what the test catches. It grants no access to the changing implementation.

## “给新人讲清楚为什么重试不会多扣。”

Check the premise before explaining it. If supported, walk through one concrete input, show what a caller sees and contrast a new purchase. If the evidence stops at the API response, say so. A single explanation may fit the primary agent alone. A mention of retries does not imply a request for a patch.

## “这版真的变快了吗？”

Identify the compared revisions, workload, metric and measurement conditions. A speedup in the median and a regression at the tail can coexist. Use `noise-floor` for repeated matched runs and `tail-cases` for outliers if raw samples exist. Use `scaling-curve` only when the question or evidence spans input sizes. A single screenshot of an average can justify a request for paired readings, never an invented benchmark result.

## “这版更快，错误率也没有升吗？”

This asks whether two conditions both hold. Reuse the same versions, population and observation window. Make one criterion about latency and one about errors. Resolve the metric definitions from the user's context. Do not invent a tolerance. Compare the error counts with the denominator as well as the rates. A faster version with more errors fails the combined requirement without producing a disagreement about speed.

For an actual disagreement, give the worker reporting the exception a chance to disprove it under the strongest applicable exception rule. Ask the other worker to replay that same case and identify the first divergent observation. If they relied on the same observation, test which alternative outcomes remain possible. The primary agent records the resolution and its evidence separately.
