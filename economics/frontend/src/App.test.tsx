import { act, fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from './App'
import * as api from './api/client'
import type { MarkingRun, ResolvedSource, TeacherReviewRecord } from './types'

vi.mock('./api/client', async () => {
  const actual = await vi.importActual<typeof import('./api/client')>('./api/client')
  return {
    ...actual,
    resolvePaperQuestion: vi.fn(),
    createMarkingRun: vi.fn(),
    getMarkingRun: vi.fn(),
    submitTeacherReview: vi.fn(),
  }
})

const RECENT_RUN_STORAGE_KEY = 'economics.recentMarkingRun.v1'
const RESTORED_RUN_ID = '9f3e7af7-03e9-4f38-a2f6-23a684bad61a'

const source: ResolvedSource = {
  paperCode: '9708/22/M/J/24',
  paperCanonical: '9708_s24_22',
  questionNumber: '2(b)',
  questionText: 'Discuss whether indirect taxes can reduce demerit good consumption.',
  maxMark: 12,
  markSchemeText: 'Level 3 requires developed analysis and a supported judgement.',
  genericMarkSchemeText: 'Use positive marking and best fit.',
  indicativeContent: 'External costs, elasticity and government failure.',
  guidance: 'Accept all valid responses.',
  qpPages: [4],
  msPages: [10, 11],
  extractionConfidence: 0.95,
  verificationStatus: 'unverified',
  requiresConfirmation: true,
  provenance: {
    paperCanonical: '9708_s24_22',
    questionNumber: '2(b)',
    qpSha256: 'qp-hash',
    msSha256: 'ms-hash',
    questionPaperPages: [4],
    markSchemePages: [10, 11],
    parserVersion: 'economics-source-v1',
    confidence: 0.95,
    verificationStatus: 'unverified',
    sourceFingerprint: 'c'.repeat(64),
  },
}

const run: MarkingRun = {
  runId: 'run-1',
  createdAt: '2026-07-15T08:00:00Z',
  paperCode: source.paperCode,
  paperCanonical: source.paperCanonical,
  questionNumber: source.questionNumber,
  awardedMark: 9,
  maxMark: 12,
  overallLevel: 'Level 3',
  needsReview: true,
  confidence: 'medium',
  aoJudgements: [
    {
      ao: 'AO1+AO2',
      mark: 6,
      maxMark: 8,
      level: 'Level 3',
      rationale: 'Accurate knowledge supports a developed, applied causal chain.',
      studentEvidenceQuotes: ['negative external costs', 'a tax raises firms’ marginal costs'],
      rubricReferences: ['Table A: knowledge, understanding and analysis'],
    },
    {
      ao: 'AO3',
      mark: 3,
      maxMark: 4,
      level: 'Level 3',
      rationale: 'Balanced evaluation reaches a qualified judgement.',
      studentEvidenceQuotes: ['the outcome depends on price elasticity'],
      rubricReferences: ['Table B: supported judgement'],
    },
  ],
  strengths: ['Clear causal chain.'],
  limitingFactors: ['Application could be more precise.'],
  improvementActions: ['Use a named market in the final judgement.'],
  evidence: { claims: [] },
  modelReview: { isConsistent: false, issues: ['source requires review'], confidence: 'medium' },
  consistencyIssues: ['source requires review'],
  provenance: {
    paperCanonical: source.paperCanonical,
    questionNumber: source.questionNumber,
    strategyVersion: 'economics-essay-v1',
  },
  teacherReviews: [],
}

async function resolveSource() {
  const user = userEvent.setup()
  await user.clear(screen.getByLabelText('试卷代码'))
  await user.type(screen.getByLabelText('试卷代码'), source.paperCode)
  await user.clear(screen.getByLabelText('完整题号'))
  await user.type(screen.getByLabelText('完整题号'), source.questionNumber)
  await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))
  await screen.findByText(source.questionText)
  return user
}

describe('Economics teacher workspace', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    vi.mocked(api.resolvePaperQuestion).mockResolvedValue(source)
    vi.mocked(api.createMarkingRun).mockResolvedValue(run)
    render(<App />)
  })

  it('keeps pasted-essay grading locked until an unverified exact source is confirmed', async () => {
    const user = await resolveSource()

    expect(screen.getByText('来源尚未人工核验')).toBeInTheDocument()
    expect(screen.getByText('QP 第 4 页')).toBeInTheDocument()
    expect(screen.getByText('MS 第 10–11 页')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: '开始证据优先批改' })).toBeDisabled()
    expect(screen.getByRole('button', { name: /图片.*PDF OCR/ })).toBeDisabled()

    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A tax raises firms’ marginal costs, but the outcome depends on price elasticity.',
    )

    expect(screen.getByRole('button', { name: '开始证据优先批改' })).toBeEnabled()
  })

  it('keeps Essay locked when the client rejects a malformed verified resolver success', async () => {
    vi.mocked(api.resolvePaperQuestion).mockRejectedValue(
      new api.ApiError({
        code: 'invalid_response',
        message: '题源响应缺少完整、有效的题目与评分依据。',
        status: 200,
      }),
    )
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))

    expect(await screen.findByText('题源响应缺少完整、有效的题目与评分依据。')).toBeInTheDocument()
    expect(screen.getByLabelText('学生 Essay 原文')).toBeDisabled()
    expect(screen.getByRole('button', { name: '开始证据优先批改' })).toBeDisabled()
    expect(screen.queryByText(source.questionText)).not.toBeInTheDocument()
  })

  it('invalidates source confirmation, essay eligibility and results when an identifier changes', async () => {
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A tax raises firms’ marginal costs, but the outcome depends on price elasticity.',
    )
    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))
    await screen.findByRole('region', { name: '批改结果' })

    await user.type(screen.getByLabelText('完整题号'), '{backspace}a')

    expect(screen.queryByText(source.questionText)).not.toBeInTheDocument()
    expect(screen.queryByRole('region', { name: '批改结果' })).not.toBeInTheDocument()
    expect(screen.getByLabelText('学生 Essay 原文')).toBeDisabled()
    expect(screen.getByRole('button', { name: '开始证据优先批改' })).toBeDisabled()
  })

  it('ignores a late resolver response after the requested identifier is edited', async () => {
    let finishResolve: ((value: ResolvedSource) => void) | undefined
    vi.mocked(api.resolvePaperQuestion).mockReturnValue(
      new Promise((resolve) => {
        finishResolve = resolve
      }),
    )
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))
    await screen.findByText('正在匹配本地 QP / MS…')

    await user.type(screen.getByLabelText('完整题号'), '{backspace}a')
    finishResolve?.(source)
    await Promise.resolve()

    expect(screen.queryByText(source.questionText)).not.toBeInTheDocument()
    expect(screen.getByText('先输入完整试卷代码与题号')).toBeInTheDocument()
  })

  it('renders the recommended total before AO evidence and exposes review-required status', async () => {
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A tax raises firms’ marginal costs, but the outcome depends on price elasticity.',
    )
    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))

    const result = await screen.findByRole('region', { name: '批改结果' })
    expect(within(result).getByText('需要老师复核')).toBeInTheDocument()
    expect(
      within(result).getAllByRole('heading', { level: 3, name: /AO/ }),
    ).toHaveLength(2)
    expect(within(result).getByRole('heading', { level: 3, name: 'AO1+AO2' })).toBeInTheDocument()
    expect(within(result).getByRole('heading', { level: 3, name: 'AO3' })).toBeInTheDocument()
    const evidenceHeading = within(result).getByRole('heading', { name: 'AO 证据与判断' })
    const scoreHeading = within(result).getByRole('heading', { name: 'AI 建议分' })
    expect(
      scoreHeading.compareDocumentPosition(evidenceHeading) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy()
    expect(within(result).getByText('9 / 12')).toBeInTheDocument()
  })

  it('shows deduplicated model and consistency reasons when teacher review is required', async () => {
    vi.mocked(api.createMarkingRun).mockResolvedValue({
      ...run,
      modelReview: {
        ...run.modelReview,
        issues: ['source requires review', 'AO allocation could not be verified'],
      },
      consistencyIssues: ['source requires review', 'awarded mark does not match AO total'],
    })
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A developed conclusion follows.',
    )
    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))

    const result = await screen.findByRole('region', { name: '批改结果' })
    expect(within(result).getByRole('heading', { name: '老师复核原因' })).toBeInTheDocument()
    expect(within(result).getAllByText('source requires review')).toHaveLength(1)
    expect(within(result).getByText('AO allocation could not be verified')).toBeInTheDocument()
    expect(within(result).getByText('awarded mark does not match AO total')).toBeInTheDocument()
  })

  it('explains when a review-required result has no specific issue text', async () => {
    vi.mocked(api.createMarkingRun).mockResolvedValue({
      ...run,
      modelReview: { ...run.modelReview, issues: [] },
      consistencyIssues: [],
    })
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A developed conclusion follows.',
    )
    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))

    const result = await screen.findByRole('region', { name: '批改结果' })
    expect(
      within(result).getByText('后端未返回具体复核原因，请老师检查题源、证据与分数一致性。'),
    ).toBeInTheDocument()
  })

  it('labels an appended teacher review as authoritative without replacing the AI result', async () => {
    const exactEssay = 'Indirect taxes may internalise negative external costs. A tax raises firms’ marginal costs, but the outcome depends on price elasticity.'
    const review: TeacherReviewRecord = {
      reviewId: 'review-1',
      runId: 'run-1',
      sequence: 1,
      teacherMark: 10,
      reason: 'The final judgement is more developed than the model allowed for.',
      createdAt: '2026-07-15T08:00:00Z',
    }
    vi.mocked(api.submitTeacherReview).mockResolvedValue(review)
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      exactEssay,
    )
    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))
    await screen.findByRole('region', { name: '批改结果' })

    await user.clear(screen.getByLabelText('老师最终分数'))
    await user.type(screen.getByLabelText('老师最终分数'), '10')
    await user.type(
      screen.getByLabelText('复核理由'),
      'The final judgement is more developed than the model allowed for.',
    )
    await user.click(screen.getByRole('button', { name: '提交老师复核' }))

    expect(api.submitTeacherReview).toHaveBeenCalledWith(
      run.runId,
      {
        teacherMark: 10,
        reason: 'The final judgement is more developed than the model allowed for.',
      },
      exactEssay,
    )
    expect(await screen.findByText('老师最终分：10 / 12')).toBeInTheDocument()
    expect(screen.getByText('老师复核为最终依据')).toBeInTheDocument()
    expect(screen.getByText(/AI 原建议分：9 \/ 12/)).toBeInTheDocument()
  })

  it('submits the exact pasted essay text without trimming whitespace', async () => {
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    const exactEssay = '  Indirect taxes may internalise negative external costs.\n\nA conclusion follows.  '
    fireEvent.change(screen.getByLabelText('学生 Essay 原文'), {
      target: { value: exactEssay },
    })

    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))

    expect(api.createMarkingRun).toHaveBeenCalledWith(
      expect.objectContaining({
        essayText: exactEssay,
        sourceSnapshot: {
          paperCanonical: source.paperCanonical,
          questionNumber: source.questionNumber,
          qpSha256: source.provenance.qpSha256,
          msSha256: source.provenance.msSha256,
          questionPaperPages: source.qpPages,
          markSchemePages: source.msPages,
          parserVersion: source.provenance.parserVersion,
          confidence: source.provenance.confidence,
          verificationStatus: source.provenance.verificationStatus,
          sourceFingerprint: source.provenance.sourceFingerprint,
        },
      }),
    )
  })

  it('enforces the 50,000 character Essay limit before submission', async () => {
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    const textarea = screen.getByLabelText('学生 Essay 原文')
    const submit = screen.getByRole('button', { name: '开始证据优先批改' })
    vi.mocked(api.createMarkingRun).mockClear()

    expect(textarea).toHaveAttribute('maxLength', '50000')
    expect(screen.getByText('输入 20–50,000 个字符')).toBeInTheDocument()

    fireEvent.change(textarea, { target: { value: 'x'.repeat(50_000) } })
    expect(submit).toBeEnabled()

    fireEvent.change(textarea, { target: { value: 'x'.repeat(50_001) } })
    expect(submit).toBeDisabled()
    fireEvent.submit(submit.closest('form')!)

    expect(api.createMarkingRun).not.toHaveBeenCalled()
  })

  it('does not display a score when the marking response fails closed', async () => {
    vi.mocked(api.createMarkingRun).mockRejectedValue(
      new api.ApiError({
        code: 'invalid_response',
        message: '批改响应的分数与 AO 分配不一致，结果未被展示。',
        status: 200,
      }),
    )
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes can internalise an external cost, subject to elasticity.',
    )

    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))

    expect(
      await screen.findByText('批改响应的分数与 AO 分配不一致，结果未被展示。'),
    ).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: '批改结果' })).not.toBeInTheDocument()
    expect(screen.queryByText('9 / 12')).not.toBeInTheDocument()
  })

  it('does not expose arbitrary error messages from unknown exceptions', async () => {
    vi.mocked(api.resolvePaperQuestion).mockRejectedValue(
      new Error('sensitive internal path /private/service-key'),
    )
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))

    expect(await screen.findByText('题源匹配失败，请重试。')).toBeInTheDocument()
    expect(screen.queryByText(/service-key/)).not.toBeInTheDocument()
  })

  it('does not expose arbitrary error messages from unknown teacher-review exceptions', async () => {
    vi.mocked(api.submitTeacherReview).mockRejectedValue(
      new Error('sensitive internal path /private/teacher-review-key'),
    )
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A developed conclusion follows.',
    )
    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))
    await screen.findByRole('region', { name: '批改结果' })
    await user.type(
      screen.getByLabelText('复核理由'),
      'The final judgement needs a teacher decision.',
    )

    await user.click(screen.getByRole('button', { name: '提交老师复核' }))

    expect(await screen.findByText('老师复核提交失败，请重试。')).toBeInTheDocument()
    expect(screen.queryByText(/teacher-review-key/)).not.toBeInTheDocument()
  })
})

describe('recent Economics marking run restoration', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    localStorage.clear()
    vi.mocked(api.resolvePaperQuestion).mockResolvedValue(source)
    vi.mocked(api.createMarkingRun).mockResolvedValue(run)
  })

  it('restores the valid stored run ID and labels the historical result', async () => {
    const restoredRun: MarkingRun = {
      ...run,
      runId: RESTORED_RUN_ID,
      awardedMark: 17,
      maxMark: 20,
      aoJudgements: [
        { ...run.aoJudgements[0], mark: 12, maxMark: 14 },
        { ...run.aoJudgements[1], mark: 5, maxMark: 6 },
      ],
    }
    localStorage.setItem(RECENT_RUN_STORAGE_KEY, RESTORED_RUN_ID)
    vi.mocked(api.getMarkingRun).mockResolvedValue(restoredRun)

    render(<App />)

    expect(api.getMarkingRun).toHaveBeenCalledWith(RESTORED_RUN_ID)
    expect(await screen.findByText('17 / 20')).toBeInTheDocument()
    expect(screen.getByText('已恢复最近一次批改结果')).toBeInTheDocument()
  })

  it('stores only the UUID of a newly completed grading run', async () => {
    const freshRun = { ...run, runId: RESTORED_RUN_ID }
    vi.mocked(api.createMarkingRun).mockResolvedValue(freshRun)
    render(<App />)
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A developed conclusion follows.',
    )

    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))
    await screen.findByRole('region', { name: '批改结果' })

    expect(localStorage.getItem(RECENT_RUN_STORAGE_KEY)).toBe(RESTORED_RUN_ID)
    expect(Object.keys(localStorage)).toEqual([RECENT_RUN_STORAGE_KEY])
    expect(screen.queryByText('已恢复最近一次批改结果')).not.toBeInTheDocument()
  })

  it('does not persist a non-UUID returned by a newly completed grading run', async () => {
    vi.mocked(api.createMarkingRun).mockResolvedValue({ ...run, runId: 'not-a-uuid' })
    render(<App />)
    const user = await resolveSource()
    await user.click(screen.getByRole('checkbox', { name: /我已核对当前题目与评分标准/ }))
    await user.type(
      screen.getByLabelText('学生 Essay 原文'),
      'Indirect taxes may internalise negative external costs. A developed conclusion follows.',
    )

    await user.click(screen.getByRole('button', { name: '开始证据优先批改' }))
    await screen.findByRole('region', { name: '批改结果' })

    expect(localStorage.getItem(RECENT_RUN_STORAGE_KEY)).toBeNull()
  })

  it('silently removes a malformed stored ID without blocking source matching', async () => {
    localStorage.setItem(RECENT_RUN_STORAGE_KEY, '../run-secret')
    render(<App />)
    const user = userEvent.setup()

    expect(localStorage.getItem(RECENT_RUN_STORAGE_KEY)).toBeNull()
    expect(api.getMarkingRun).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))
    expect(api.resolvePaperQuestion).toHaveBeenCalled()
  })

  it('silently removes a missing stored run without blocking source matching', async () => {
    localStorage.setItem(RECENT_RUN_STORAGE_KEY, RESTORED_RUN_ID)
    vi.mocked(api.getMarkingRun).mockRejectedValue(
      new api.ApiError({ code: 'not_found', message: 'missing', status: 404 }),
    )
    render(<App />)

    await vi.waitFor(() => {
      expect(localStorage.getItem(RECENT_RUN_STORAGE_KEY)).toBeNull()
    })
    const user = userEvent.setup()
    await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))
    expect(api.resolvePaperQuestion).toHaveBeenCalled()
    expect(screen.queryByText('missing')).not.toBeInTheDocument()
  })

  it('clears a stale stored ID when user activity invalidates its pending restoration', async () => {
    let rejectRestoration: ((reason: unknown) => void) | undefined
    localStorage.setItem(RECENT_RUN_STORAGE_KEY, RESTORED_RUN_ID)
    vi.mocked(api.getMarkingRun).mockReturnValue(
      new Promise((_resolve, reject) => {
        rejectRestoration = reject
      }),
    )
    render(<App />)
    const user = userEvent.setup()
    await vi.waitFor(() => {
      expect(api.getMarkingRun).toHaveBeenCalledWith(RESTORED_RUN_ID)
    })

    await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))
    expect(await screen.findByText(source.questionText)).toBeInTheDocument()
    await act(async () => {
      rejectRestoration?.(
        new api.ApiError({ code: 'not_found', message: 'missing', status: 404 }),
      )
      await Promise.resolve()
    })

    expect(localStorage.getItem(RECENT_RUN_STORAGE_KEY)).toBeNull()
    expect(screen.getByText(source.questionText)).toBeInTheDocument()
  })

  it('preserves a newer stored run when an invalidated restoration later fails', async () => {
    const newerRunId = '2a9ec14e-8c75-4d61-a33f-c5673b6d079c'
    let rejectRestoration: ((reason: unknown) => void) | undefined
    localStorage.setItem(RECENT_RUN_STORAGE_KEY, RESTORED_RUN_ID)
    vi.mocked(api.getMarkingRun).mockReturnValue(
      new Promise((_resolve, reject) => {
        rejectRestoration = reject
      }),
    )
    render(<App />)
    const user = userEvent.setup()
    await vi.waitFor(() => {
      expect(api.getMarkingRun).toHaveBeenCalledWith(RESTORED_RUN_ID)
    })

    await user.click(screen.getByRole('button', { name: '匹配题目与评分标准' }))
    expect(await screen.findByText(source.questionText)).toBeInTheDocument()
    localStorage.setItem(RECENT_RUN_STORAGE_KEY, newerRunId)
    await act(async () => {
      rejectRestoration?.(
        new api.ApiError({ code: 'not_found', message: 'missing', status: 404 }),
      )
      await Promise.resolve()
    })

    expect(localStorage.getItem(RECENT_RUN_STORAGE_KEY)).toBe(newerRunId)
  })
})
