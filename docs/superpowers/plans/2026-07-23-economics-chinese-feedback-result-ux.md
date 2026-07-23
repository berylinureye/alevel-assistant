# Economics Chinese Feedback and Result UX Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Display valid 20-mark Paper 4 results immediately, generate Chinese feedback with auditable English quotations, collapse long review details, and restore the latest safe result after refresh.

**Architecture:** Fix the existing strict frontend validator at the response boundary, then change only trusted prompt instructions and result presentation. Recent-result restoration stores one UUID run ID and retrieves the complete result from the existing local GET endpoint; the essay and response payload never enter browser storage.

**Tech Stack:** Python 3.12, Pydantic, pytest, React 19, TypeScript 6, Vitest, Testing Library, browser localStorage

## Global Constraints

- Accept Paper 4 only with AO1+AO2 out of 14 and AO3 out of 6, totalling 20.
- Keep all identity, provenance, quote-grounding, arithmetic, and review-state checks for newly created results.
- Model-authored rationales and feedback use Simplified Chinese.
- Student quotations and verbatim mark-scheme excerpts remain in their original language.
- A low-confidence result always displays its recommended score and remains labelled as requiring teacher review.
- Store only a valid UUID run ID under `economics.recentMarkingRun.v1`.
- Never store the essay, API key, source text, hashes, or complete grading payload in localStorage.
- Restored results cannot submit a teacher review without the original essay.
- No extra model call is added for the short score explanation.

---

### Task 1: Accept and display valid 20-mark Paper 4 results

**Files:**
- Modify: `economics/frontend/src/api/client.ts`
- Test: `economics/frontend/src/api/client.test.ts`

**Interfaces:**
- Consumes: `normaliseMarkingRun(payload, request, expectedEssaySha256)` and `MarkingRunResponse`.
- Produces: existing `createMarkingRun(request): Promise<MarkingRun>` with 8-, 12-, and 20-mark allocation support.

- [ ] **Step 1: Add a failing successful-Paper-4 test**

Add a `20`-mark request fixture for `9708/42/F/M/23`, question `3`, and mutate the existing valid response fixture to contain:

```ts
payload.awardedMark = 17
payload.maxMark = 20
payload.overallLevel = 'Level 4'
payload.needsReview = true
payload.confidence = 'low'
payload.aoJudgements = [
  {
    ao: 'AO1+AO2',
    mark: 12,
    maxMark: 14,
    level: 'Level 4',
    rationale: '分析链条完整，但图表证据仍需老师核对。',
    studentEvidenceQuotes: ['Collusion involves a formal or an informal agreement'],
    rubricReferences: ['genericMarkSchemeText: AO1 and AO2 out of 14 marks.'],
  },
  {
    ao: 'AO3',
    mark: 5,
    maxMark: 6,
    level: 'Level 2',
    rationale: '有平衡评价，但最终判断仍可更明确。',
    studentEvidenceQuotes: ['this will depend on the market condition'],
    rubricReferences: ['genericMarkSchemeText: AO3 out of 6 marks.'],
  },
]
payload.consistencyIssues = [
  'The source extraction was unverified and requires teacher review.',
]
payload.modelReview = {
  isConsistent: false,
  issues: [],
  confidence: 'medium',
}
```

Assert:

```ts
await expect(createMarkingRun(paper4Request)).resolves.toMatchObject({
  awardedMark: 17,
  maxMark: 20,
  needsReview: true,
  confidence: 'low',
})
```

- [ ] **Step 2: Add malformed-Paper-4 rejection tests**

Use the same fixture to verify rejection when AO maxima are `12 + 8`, when the AO marks do not total `awardedMark`, or when AO1/AO2/AO3 coverage is incomplete:

```ts
await expect(createMarkingRun(paper4Request)).rejects.toMatchObject({
  code: 'invalid_response',
})
```

- [ ] **Step 3: Run the focused tests and confirm RED**

Run:

```powershell
& 'C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' `
  'node_modules\vitest\vitest.mjs' run src/api/client.test.ts
```

from `economics/frontend`.

Expected: the valid 20-mark response fails because the validator permits only `8` and `12`.

- [ ] **Step 4: Implement the Paper 4 allocation**

Extend `hasExpectedAoAllocation`:

```ts
function hasExpectedAoAllocation(judgements: AoJudgement[], maxMark: number): boolean {
  const expected = maxMark === 8
    ? new Map<AoJudgement['ao'], number>([['AO1', 3], ['AO2', 3], ['AO3', 2]])
    : maxMark === 12
      ? new Map<AoJudgement['ao'], number>([['AO1+AO2', 8], ['AO3', 4]])
      : maxMark === 20
        ? new Map<AoJudgement['ao'], number>([['AO1+AO2', 14], ['AO3', 6]])
        : undefined
  if (!expected || judgements.length !== expected.size) return false
  const actual = new Map(judgements.map(({ ao, maxMark: maximum }) => [ao, maximum]))
  return actual.size === judgements.length &&
    [...expected].every(([ao, maximum]) => actual.get(ao) === maximum)
}
```

Replace the hard-coded maximum check with:

```ts
const supportedMaximum = maxMark === 8 || maxMark === 12 || maxMark === 20
```

and require `supportedMaximum` in the final invariant check.

- [ ] **Step 5: Run focused and complete frontend tests**

Run:

```powershell
& 'C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' `
  'node_modules\vitest\vitest.mjs' run src/api/client.test.ts
& 'C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' `
  'node_modules\vitest\vitest.mjs' run
```

Expected: all tests pass.

- [ ] **Step 6: Commit**

```powershell
git add economics/frontend/src/api/client.ts economics/frontend/src/api/client.test.ts
git commit -m "fix: display Economics Paper 4 grades"
```

### Task 2: Require Chinese model feedback without translating evidence

**Files:**
- Modify: `economics/grading/prompts.py`
- Test: `economics/tests/test_grading_prompts.py`

**Interfaces:**
- Consumes: `build_evidence_prompt`, `build_rubric_prompt`, and `build_review_prompt`.
- Produces: the same strict response schemas with Chinese explanatory fields and verbatim original-language evidence fields.

- [ ] **Step 1: Add failing language-contract tests**

For every prompt builder, assert the trusted prompt contains:

```python
assert "Write all explanations and feedback in Simplified Chinese." in prompt
assert "Keep student quotes verbatim in their original language." in prompt
assert "Keep rubric-reference excerpts verbatim in their original language." in prompt
```

Also assert these instructions occur before `<UNTRUSTED_SOURCE_JSON>`.

- [ ] **Step 2: Run the focused tests and confirm RED**

Run:

```powershell
$env:PYTHONPATH='.'
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests/test_grading_prompts.py
```

Expected: assertions fail because no explicit Simplified Chinese contract exists.

- [ ] **Step 3: Add one trusted language policy**

In `economics/grading/prompts.py`, add:

```python
CHINESE_FEEDBACK_POLICY = """\
Write all explanations and feedback in Simplified Chinese. This includes AO
rationales, strengths, limiting factors, improvement actions, review issues,
and judgement explanations. Keep student quotes verbatim in their original
language. Keep rubric-reference excerpts verbatim in their original language.
Chinese explanations may include an English economics term in parentheses when
that improves precision. Never translate or paraphrase a value presented as a
verbatim quote.
"""
```

Insert `CHINESE_FEEDBACK_POLICY` after `_UNTRUSTED_DATA_RULE` and before each strategy in all three prompt builders. Increment:

```python
PROMPT_VERSION = "economics-evidence-first-v3"
```

- [ ] **Step 4: Run prompt, grading, and complete Economics tests**

Run:

```powershell
$env:PYTHONPATH='.'
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests/test_grading_prompts.py
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests/test_grading_service.py
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```powershell
git add economics/grading/prompts.py economics/tests/test_grading_prompts.py
git commit -m "feat: request Chinese Economics feedback"
```

### Task 3: Put the score first and collapse long review reasons

**Files:**
- Modify: `economics/frontend/src/components/MarkingResult.tsx`
- Test: `economics/frontend/src/components/MarkingResult.test.tsx`

**Interfaces:**
- Consumes: existing `MarkingRun`.
- Produces: a score-first result region with a short existing-data summary and a collapsed consistency disclosure.

- [ ] **Step 1: Add failing component tests**

Render a `needsReview: true`, `confidence: 'low'`, `awardedMark: 17`, `maxMark: 20` run with multiple issues. Assert:

```ts
const result = screen.getByRole('region', { name: '批改结果' })
const score = within(result).getByText('17 / 20')
const reviewSummary = within(result).getByText('查看老师复核原因（2）')
expect(score.compareDocumentPosition(reviewSummary) & Node.DOCUMENT_POSITION_FOLLOWING)
  .toBeTruthy()
expect(reviewSummary.closest('details')).not.toHaveAttribute('open')
expect(within(result).getByText(/需要老师复核/)).toBeInTheDocument()
```

Also assert the score summary uses an existing strength or limiting factor and
does not invent a new model field.

- [ ] **Step 2: Run the component test and confirm RED**

Run:

```powershell
& 'C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' `
  'node_modules\vitest\vitest.mjs' run src/components/MarkingResult.test.tsx
```

Expected: the score appears after review reasons and the reasons are not collapsed.

- [ ] **Step 3: Move and simplify the result blocks**

In `MarkingResult.tsx`, render the existing score panel immediately after the
panel heading. Add this explanation below the mark:

```tsx
<p className="mt-2 max-w-2xl text-sm leading-6 text-slate-700">
  {run.strengths[0] ?? run.limitingFactors[0] ?? '请结合下方 AO 证据进行老师复核。'}
</p>
```

Replace the expanded review section with:

```tsx
{run.needsReview ? (
  <details className="source-details">
    <summary>查看老师复核原因（{reasons.length}）</summary>
    <div className="mt-3 border-t border-amber-200 pt-3">
      <ul className="space-y-2 text-sm leading-6 text-amber-950">
        {reasons.map((reason) => <li key={reason}>{reason}</li>)}
      </ul>
    </div>
  </details>
) : null}
```

Keep AO evidence and full feedback below the score. Do not conditionally hide
the score when `needsReview` is true.

- [ ] **Step 4: Run component and complete frontend tests**

Run the focused test and then `vitest run`. Expected: all tests pass.

- [ ] **Step 5: Commit**

```powershell
git add economics/frontend/src/components/MarkingResult.tsx economics/frontend/src/components/MarkingResult.test.tsx
git commit -m "feat: show Economics score before review details"
```

### Task 4: Restore the latest safe result after refresh

**Files:**
- Modify: `economics/frontend/src/api/client.ts`
- Modify: `economics/frontend/src/App.tsx`
- Modify: `economics/frontend/src/components/TeacherReview.tsx`
- Test: `economics/frontend/src/api/client.test.ts`
- Test: `economics/frontend/src/App.test.tsx`
- Test: `economics/frontend/src/components/TeacherReview.test.tsx`

**Interfaces:**
- Produces: `getMarkingRun(runId: string): Promise<MarkingRun>`.
- Produces: `RECENT_RUN_STORAGE_KEY = "economics.recentMarkingRun.v1"`.
- `TeacherReview` gains `restored: boolean`.

- [ ] **Step 1: Add failing API retrieval tests**

Assert `getMarkingRun(validUuid)` sends:

```text
GET /api/v1/economics/marking-runs/{uuid}
Accept: application/json
```

and returns a strictly normalised 20-mark run. Assert a mismatched returned
`runId`, malformed AO allocation, or malformed UUID is rejected with
`invalid_response` before any request for the malformed UUID.

- [ ] **Step 2: Add failing App persistence and restoration tests**

Mock and export `getMarkingRun`. Before rendering, set:

```ts
localStorage.setItem(
  'economics.recentMarkingRun.v1',
  '9f3e7af7-03e9-4f38-a2f6-23a684bad61a',
)
```

Assert App calls `getMarkingRun`, displays `17 / 20`, and labels the result as
restored. Assert successful new grading stores only `run.runId`. Assert invalid
or missing runs remove the key and leave source matching usable.

- [ ] **Step 3: Add a failing restored-review test**

Render `TeacherReview` with `restored={true}` and assert the form controls are
absent or disabled and this explanation is visible:

```text
这是恢复的历史结果。若要提交老师最终复核，请重新粘贴原 Essay 并重新批改，以完成原文身份校验。
```

Render with `restored={false}` and assert the existing form remains enabled.

- [ ] **Step 4: Run focused tests and confirm RED**

Run `client.test.ts`, `App.test.tsx`, and `TeacherReview.test.tsx`. Expected:
missing export, restoration, and `restored` behavior failures.

- [ ] **Step 5: Implement strict retrieval**

Add:

```ts
const RUN_ID_PATTERN =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i

export async function getMarkingRun(runId: string): Promise<MarkingRun> {
  if (!RUN_ID_PATTERN.test(runId)) {
    throw new ApiError({
      code: 'invalid_response',
      message: '最近一次批改记录编号无效。',
      status: 0,
    })
  }
  const payload = await requestJson(
    `/api/v1/economics/marking-runs/${encodeURIComponent(runId)}`,
    { headers: { Accept: 'application/json' } },
  )
  return normaliseRetrievedMarkingRun(payload, runId)
}
```

Refactor the structural, AO arithmetic/allocation, review-state, teacher-review,
and provenance-shape checks from `normaliseMarkingRun` into a shared internal
normaliser. Keep request identity, essay SHA, source snapshot, and verbatim
essay-substring checks in the create-only branch. The retrieval branch requires
the returned run ID to equal `runId`, valid SHA-256 provenance fields, supported
AO allocation, complete AO coverage, exact awarded/max sums, and a consistent
review state.

- [ ] **Step 6: Implement App restoration**

Add:

```ts
export const RECENT_RUN_STORAGE_KEY = 'economics.recentMarkingRun.v1'
```

Track `restoredRun` separately. On mount, read the key, validate it using the
same UUID pattern, call `getMarkingRun`, and clear the key on any failure. After
`createMarkingRun` succeeds:

```ts
localStorage.setItem(RECENT_RUN_STORAGE_KEY, nextRun.runId)
setRestoredRun(false)
```

Pass `restored={restoredRun}` to `TeacherReview`. Do not persist any other
value.

- [ ] **Step 7: Implement restored teacher-review safety**

Add `restored: boolean` to `TeacherReviewProps`. When true, render the historical
result explanation instead of the form. Preserve submitted historical teacher
reviews as read-only records.

- [ ] **Step 8: Run focused and complete suites**

Run:

```powershell
$env:PYTHONPATH='.'
& '.\.venv\Scripts\python.exe' -m pytest -q economics/tests
Set-Location economics/frontend
& 'C:\Users\13179\.cache\codex-runtimes\codex-primary-runtime\dependencies\node\bin\node.exe' `
  'node_modules\vitest\vitest.mjs' run
```

Expected: backend and frontend suites pass.

- [ ] **Step 9: Commit**

```powershell
git add economics/frontend/src/api/client.ts economics/frontend/src/api/client.test.ts `
  economics/frontend/src/App.tsx economics/frontend/src/App.test.tsx `
  economics/frontend/src/components/TeacherReview.tsx `
  economics/frontend/src/components/TeacherReview.test.tsx
git commit -m "feat: restore recent Economics grading result"
```

### Task 5: Verify the observed Paper 4 result in the local app

**Files:**
- No tracked file changes.

**Interfaces:**
- Consumes: stored run `9f3e7af7-03e9-4f38-a2f6-23a684bad61a`.
- Produces: verified local UI at `http://127.0.0.1:3010/`.

- [ ] **Step 1: Restart the backend and frontend from the merged project**

Start FastAPI at `127.0.0.1:8000` and Vite at `127.0.0.1:3010`, using hidden
persistent processes. Verify both return HTTP 200 in a separate command.

- [ ] **Step 2: Seed only the known run ID for restoration**

In the local browser, set only:

```text
economics.recentMarkingRun.v1 =
9f3e7af7-03e9-4f38-a2f6-23a684bad61a
```

Reload the page.

- [ ] **Step 3: Verify visible behavior**

Confirm:

- `17 / 20` appears near the top of the result;
- the status says teacher review is required and confidence is low;
- the score is visible before the review disclosure;
- the review disclosure is closed by default;
- opening it shows the recorded reasons;
- AO and feedback sections are present;
- the restored-result notice prevents teacher-review submission without the
  original essay.

- [ ] **Step 4: Run final verification**

Re-run `pytest -q economics/tests` and `vitest run`, then check `git diff
--check` and `git status --short`. Report exact pass counts and any pre-existing
untracked files separately.
