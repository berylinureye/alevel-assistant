import { render, screen, within } from '@testing-library/react'
import { describe, expect, it } from 'vitest'

import type { MarkingRun } from '../types'
import { MarkingResult } from './MarkingResult'

const reviewRequiredRun: MarkingRun = {
  runId: 'run-score-first',
  createdAt: '2026-07-23T08:00:00Z',
  paperCode: '9708/22/M/J/24',
  paperCanonical: '9708_s24_22',
  questionNumber: '2(b)',
  awardedMark: 17,
  maxMark: 20,
  overallLevel: 'Level 4',
  needsReview: true,
  confidence: 'low',
  aoJudgements: [],
  strengths: ['因果链条清晰，并能联系题干。'],
  limitingFactors: ['评价仍可更具体。'],
  improvementActions: ['在结论中比较不同条件。'],
  evidence: {},
  modelReview: {
    isConsistent: false,
    issues: ['AO 分配需要复核', '题源页码需要确认'],
    confidence: 'low',
  },
  consistencyIssues: ['总分与 AO 小计不一致'],
  provenance: {
    paperCanonical: '9708_s24_22',
    questionNumber: '2(b)',
  },
  teacherReviews: [],
}

describe('MarkingResult', () => {
  it('shows a low-confidence review-required score before collapsed review reasons', () => {
    render(<MarkingResult run={reviewRequiredRun} />)

    const result = screen.getByRole('region', { name: '批改结果' })
    const score = within(result).getByText('17 / 20')
    const reviewSummary = within(result).getByText('查看老师复核原因（3）')

    expect(score.compareDocumentPosition(reviewSummary) & Node.DOCUMENT_POSITION_FOLLOWING)
      .toBeTruthy()
    expect(reviewSummary.closest('details')).not.toHaveAttribute('open')
    expect(within(result).getByText(/需要老师复核/)).toBeInTheDocument()
    expect(within(score.closest('section')!).getByText(reviewRequiredRun.strengths[0])).toBeInTheDocument()
    expect(within(result).getByText('先看建议分，再核对学生原文与评分标准。')).toBeInTheDocument()
  })
})
