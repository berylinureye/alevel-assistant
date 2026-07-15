import { afterEach, describe, expect, it, vi } from 'vitest'

import { createMarkingRun, resolvePaperQuestion, submitTeacherReview } from './client'

const fetchMock = vi.fn<typeof fetch>()

describe('Economics API client', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('normalises the current resolver provenance without guessing a paper', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'requires_confirmation',
          requiresConfirmation: true,
          questionText: 'Discuss whether indirect taxes can reduce demerit good consumption.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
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
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    const source = await resolvePaperQuestion('9708/22/M/J/24', '2(b)')

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/economics/papers/resolve?paper_code=9708%2F22%2FM%2FJ%2F24&question_number=2%28b%29',
      expect.objectContaining({ headers: { Accept: 'application/json' } }),
    )
    expect(source).toMatchObject({
      paperCode: '9708/22/M/J/24',
      questionNumber: '2(b)',
      qpPages: [4],
      msPages: [10, 11],
      extractionConfidence: 0.95,
      verificationStatus: 'unverified',
      requiresConfirmation: true,
    })
  })

  it.each([
    {
      name: 'an unverified source',
      confidence: 0.95,
      verificationStatus: 'unverified',
    },
    {
      name: 'a low-confidence verified source',
      confidence: 0.25,
      verificationStatus: 'verified',
    },
  ])('fails closed when $name claims confirmation is unnecessary', async ({
    confidence,
    verificationStatus,
  }) => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'resolved',
          requiresConfirmation: false,
          questionText: 'Discuss whether indirect taxes can reduce demerit good consumption.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
          provenance: {
            paperCanonical: '9708_s24_22',
            questionNumber: '2(b)',
            qpSha256: 'qp-hash',
            msSha256: 'ms-hash',
            questionPaperPages: [4],
            markSchemePages: [10, 11],
            parserVersion: 'economics-source-v1',
            confidence,
            verificationStatus,
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    const source = await resolvePaperQuestion('9708/22/M/J/24', '2(b)')

    expect(source.requiresConfirmation).toBe(true)
  })

  it('accepts compact and parenthesised forms of the same full question identity', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'requires_confirmation',
          requiresConfirmation: true,
          questionText: 'Discuss whether indirect taxes can reduce demerit good consumption.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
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
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    const source = await resolvePaperQuestion('9708/22/M/J/24', '2b')

    expect(source.questionNumber).toBe('2(b)')
  })

  it.each([
    {
      name: 'paper canonical',
      paperCanonical: '9708_s24_23',
      questionNumber: '2(b)',
    },
    {
      name: 'full question number',
      paperCanonical: '9708_s24_22',
      questionNumber: '3(b)',
    },
  ])('rejects a resolver response with a mismatched $name', async ({
    paperCanonical,
    questionNumber,
  }) => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'requires_confirmation',
          requiresConfirmation: true,
          questionText: 'A different question.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
          provenance: {
            paperCanonical,
            questionNumber,
            qpSha256: 'qp-hash',
            msSha256: 'ms-hash',
            questionPaperPages: [4],
            markSchemePages: [10, 11],
            parserVersion: 'economics-source-v1',
            confidence: 0.95,
            verificationStatus: 'unverified',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('rejects a successful resolver response that omits its own question identity', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'requires_confirmation',
          requiresConfirmation: true,
          questionText: 'A response without a question identity.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
          provenance: {
            paperCanonical: '9708_s24_22',
            qpSha256: 'qp-hash',
            msSha256: 'ms-hash',
            questionPaperPages: [4],
            markSchemePages: [10, 11],
            parserVersion: 'economics-source-v1',
            confidence: 0.95,
            verificationStatus: 'unverified',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it.each([
    {
      name: 'paper canonical',
      provenance: { paperCanonical: '9708_s24_23', questionNumber: '2(b)' },
    },
    {
      name: 'question number',
      provenance: { paperCanonical: '9708_s24_22', questionNumber: '3(b)' },
    },
  ])('rejects conflicting top-level and provenance $name identities', async ({ provenance }) => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'requires_confirmation',
          requiresConfirmation: true,
          paperCanonical: '9708_s24_22',
          questionNumber: '2(b)',
          questionText: 'A response with contradictory identities.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
          provenance: {
            ...provenance,
            qpSha256: 'qp-hash',
            msSha256: 'ms-hash',
            questionPaperPages: [4],
            markSchemePages: [10, 11],
            parserVersion: 'economics-source-v1',
            confidence: 0.95,
            verificationStatus: 'unverified',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('uses the most conservative verification metadata from all response locations', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'resolved',
          requiresConfirmation: false,
          paperCanonical: '9708_s24_22',
          questionNumber: '2(b)',
          verificationStatus: 'verified',
          extractionConfidence: 0.99,
          questionText: 'Discuss whether indirect taxes can reduce demerit good consumption.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
          provenance: {
            paperCanonical: '9708_s24_22',
            questionNumber: '2(b)',
            qpSha256: 'qp-hash',
            msSha256: 'ms-hash',
            questionPaperPages: [4],
            markSchemePages: [10, 11],
            parserVersion: 'economics-source-v1',
            confidence: 0.25,
            verificationStatus: 'unverified',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    const source = await resolvePaperQuestion('9708/22/M/J/24', '2(b)')

    expect(source.extractionConfidence).toBe(0.25)
    expect(source.verificationStatus).toBe('unverified')
    expect(source.requiresConfirmation).toBe(true)
  })

  it('rejects a successful resolver response for a rejected source', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          status: 'requires_confirmation',
          requiresConfirmation: true,
          questionText: 'A rejected source must not be confirmable.',
          maxMark: 12,
          genericMarkSchemeText: 'Use Table A and Table B.',
          markSchemeText: 'Level 3: developed analysis and evaluation.',
          indicativeContent: 'External costs, elasticity and government failure.',
          guidance: 'Accept all valid responses.',
          provenance: {
            paperCanonical: '9708_s24_22',
            questionNumber: '2(b)',
            qpSha256: 'qp-hash',
            msSha256: 'ms-hash',
            questionPaperPages: [4],
            markSchemePages: [10, 11],
            parserVersion: 'economics-source-v1',
            confidence: 0.95,
            verificationStatus: 'rejected',
          },
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('surfaces the structured backend error envelope', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          error: {
            code: 'question_not_found',
            message: 'The full question number was not found for this paper.',
            details: { availableQuestionNumbers: ['2(a)', '2(b)'] },
          },
        }),
        { status: 404, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '9')).rejects.toEqual(
      expect.objectContaining({
        code: 'question_not_found',
        message: 'The full question number was not found for this paper.',
        details: { availableQuestionNumbers: ['2(a)', '2(b)'] },
      }),
    )
  })

  it('sends only the exact resolved identifiers and pasted essay for marking', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          runId: 'run-1',
          createdAt: '2026-07-15T08:00:00Z',
          paperCode: '9708/22/M/J/24',
          paperCanonical: '9708_s24_22',
          questionNumber: '2(b)',
          awardedMark: 9,
          maxMark: 12,
          overallLevel: 'Level 3',
          needsReview: true,
          confidence: 'medium',
          aoJudgements: [
            {
              ao: 'AO3',
              mark: 3,
              maxMark: 4,
              level: 'Level 3',
              rationale: 'Supported evaluation.',
              studentEvidenceQuotes: ['depends on elasticity'],
              rubricReferences: ['Table B'],
            },
            {
              ao: 'AO1+AO2',
              mark: 6,
              maxMark: 8,
              level: 'Level 3',
              rationale: 'Developed analysis.',
              studentEvidenceQuotes: ['raises marginal cost'],
              rubricReferences: ['Table A'],
            },
          ],
          strengths: ['Developed chain.'],
          limitingFactors: ['Context is thin.'],
          improvementActions: ['Name a market.'],
          evidence: { claims: [] },
          modelReview: { isConsistent: false, issues: ['source requires review'], confidence: 'medium' },
          consistencyIssues: ['source requires review'],
          provenance: { strategyVersion: 'economics-essay-v1' },
          teacherReviews: [],
        }),
        { status: 201, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun({
      paperCode: '9708/22/M/J/24',
      questionNumber: '2(b)',
      essayText: '  A sufficiently long teacher-provided essay response.\n',
      strategyVersion: 'economics-essay-v1',
      sourceConfirmation: true,
      ocrStatus: 'not_applicable',
    })

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/economics/marking-runs',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          paperCode: '9708/22/M/J/24',
          questionNumber: '2(b)',
          essayText: '  A sufficiently long teacher-provided essay response.\n',
          strategyVersion: 'economics-essay-v1',
          sourceConfirmation: true,
          ocrStatus: 'not_applicable',
        }),
      }),
    )
    expect(run.aoJudgements.map((judgement) => judgement.ao)).toEqual(['AO3', 'AO1+AO2'])
  })

  it('rejects a marking response that omits required public fields', async () => {
    fetchMock.mockResolvedValue(
      new Response(JSON.stringify({ runId: 'run-incomplete' }), {
        status: 201,
        headers: { 'Content-Type': 'application/json' },
      }),
    )
    vi.stubGlobal('fetch', fetchMock)

    await expect(
      createMarkingRun({
        paperCode: '9708/22/M/J/24',
        questionNumber: '2(b)',
        essayText: 'A sufficiently long teacher-provided essay response.',
        strategyVersion: 'economics-essay-v1',
        sourceConfirmation: true,
        ocrStatus: 'not_applicable',
      }),
    ).rejects.toEqual(expect.objectContaining({ code: 'invalid_response' }))
  })

  it('parses the exact append-only teacher review response', async () => {
    fetchMock.mockResolvedValue(
      new Response(
        JSON.stringify({
          reviewId: 'review-1',
          runId: 'run-1',
          sequence: 1,
          createdAt: '2026-07-15T08:30:00Z',
          teacherMark: 10,
          reason: 'Best-fit judgement after checking evaluation depth.',
        }),
        { status: 201, headers: { 'Content-Type': 'application/json' } },
      ),
    )
    vi.stubGlobal('fetch', fetchMock)

    const review = await submitTeacherReview('run-1', {
      teacherMark: 10,
      reason: 'Best-fit judgement after checking evaluation depth.',
    })

    expect(review).toMatchObject({ sequence: 1, teacherMark: 10, runId: 'run-1' })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/economics/marking-runs/run-1/teacher-review',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          teacherMark: 10,
          reason: 'Best-fit judgement after checking evaluation depth.',
        }),
      }),
    )
  })
})
