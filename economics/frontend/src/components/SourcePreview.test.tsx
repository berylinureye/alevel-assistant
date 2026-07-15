import { render, screen } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'

import type { ResolvedSource } from '../types'
import { SourcePreview } from './SourcePreview'

const source: ResolvedSource = {
  paperCode: '9708/22/M/J/24',
  paperCanonical: '9708_s24_22',
  questionNumber: '2(b)',
  questionText: 'Discuss whether indirect taxes can reduce demerit good consumption.',
  maxMark: 12,
  genericMarkSchemeText: 'Use positive marking.',
  markSchemeText: 'Apply the 8/4 AO allocation.',
  indicativeContent: '',
  guidance: '',
  qpPages: [4],
  msPages: [11, 10],
  extractionConfidence: 0.95,
  verificationStatus: 'unverified',
  requiresConfirmation: true,
  provenance: {
    paperCanonical: '9708_s24_22',
    questionNumber: '2(b)',
    qpSha256: 'a'.repeat(64),
    msSha256: 'b'.repeat(64),
    questionPaperPages: [4],
    markSchemePages: [11, 10],
    parserVersion: 'economics-source-v1',
    confidence: 0.95,
    verificationStatus: 'unverified',
    sourceFingerprint: 'c'.repeat(64),
  },
}

describe('SourcePreview', () => {
  it('does not sort or collapse untrusted page order into a credible range', () => {
    render(
      <SourcePreview source={source} confirmed={false} onConfirmedChange={vi.fn()} />,
    )

    expect(screen.getByText('MS 第 11、10 页')).toBeInTheDocument()
    expect(screen.queryByText('MS 第 10–11 页')).not.toBeInTheDocument()
  })
})
