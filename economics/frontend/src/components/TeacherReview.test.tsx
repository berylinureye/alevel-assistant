import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import { TeacherReview } from './TeacherReview'
import type { TeacherReviewRecord } from '../types'

const defaultProps = {
  maxMark: 20,
  recommendedMark: 17,
  submittedReview: null,
  onSubmit: vi.fn(),
}

describe('TeacherReview', () => {
  it('blocks teacher review when the result was restored without its original Essay', () => {
    render(<TeacherReview {...defaultProps} restored={true} />)

    expect(
      screen.getByText(
        '这是恢复的历史结果。若要提交老师最终复核，请重新粘贴原 Essay 并重新批改，以完成原文身份校验。',
      ),
    ).toBeInTheDocument()
    expect(screen.queryByLabelText('老师最终分数')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('复核理由')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: '提交老师复核' })).not.toBeInTheDocument()
  })

  it('keeps the teacher review form available for a newly graded result', () => {
    render(<TeacherReview {...defaultProps} restored={false} />)

    expect(screen.getByLabelText('老师最终分数')).toBeEnabled()
    expect(screen.getByLabelText('复核理由')).toBeEnabled()
    expect(screen.getByRole('button', { name: '提交老师复核' })).toBeInTheDocument()
  })

  it('preserves an existing historical teacher review as a read-only record', () => {
    const submittedReview: TeacherReviewRecord = {
      reviewId: 'review-1',
      runId: '9f3e7af7-03e9-4f38-a2f6-23a684bad61a',
      sequence: 1,
      teacherMark: 18,
      reason: 'The final judgement is sufficiently developed.',
      createdAt: '2026-07-15T09:00:00Z',
    }

    render(
      <TeacherReview
        {...defaultProps}
        restored={true}
        submittedReview={submittedReview}
      />,
    )

    expect(screen.getByText('老师最终分：18 / 20')).toBeInTheDocument()
    expect(screen.queryByLabelText('老师最终分数')).not.toBeInTheDocument()
  })
})
