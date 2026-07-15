import { afterEach, describe, expect, it, vi } from 'vitest'

import { createMarkingRun, resolvePaperQuestion, submitTeacherReview } from './client'

const fetchMock = vi.fn<typeof fetch>()
const QP_SHA256 = 'a'.repeat(64)
const MS_SHA256 = 'b'.repeat(64)

const markingRequest = {
  paperCode: '9708/22/M/J/24',
  questionNumber: '2(b)',
  essayText: 'A sufficiently long teacher-provided essay response.',
  strategyVersion: 'economics-essay-v1',
  sourceConfirmation: true,
  ocrStatus: 'not_applicable' as const,
}

function validResolverPayload(): Record<string, unknown> {
  return {
    status: 'resolved',
    requiresConfirmation: false,
    paperCode: '9708/22/M/J/24',
    paperCanonical: '9708_s24_22',
    questionNumber: '2(b)',
    extractionConfidence: 0.95,
    verificationStatus: 'verified',
    questionText: 'Discuss whether indirect taxes can reduce demerit good consumption.',
    maxMark: 12,
    genericMarkSchemeText: '',
    markSchemeText: 'Level 3: developed analysis and evaluation.',
    indicativeContent: '',
    guidance: '',
    provenance: {
      paperCanonical: '9708_s24_22',
      questionNumber: '2(b)',
      qpSha256: QP_SHA256,
      msSha256: MS_SHA256,
      questionPaperPages: [4],
      markSchemePages: [10, 11],
      parserVersion: 'economics-source-v1',
      confidence: 0.95,
      verificationStatus: 'verified',
    },
  }
}

function validMarkingPayload(): Record<string, unknown> {
  return {
    runId: 'run-identity',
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
        ao: 'AO1+AO2',
        mark: 6,
        maxMark: 8,
        level: 'Level 3',
        rationale: 'Developed analysis.',
        studentEvidenceQuotes: ['raises marginal cost'],
        rubricReferences: ['Table A'],
      },
      {
        ao: 'AO3',
        mark: 3,
        maxMark: 4,
        level: 'Level 3',
        rationale: 'Supported evaluation.',
        studentEvidenceQuotes: ['depends on elasticity'],
        rubricReferences: ['Table B'],
      },
    ],
    strengths: ['Developed chain.'],
    limitingFactors: ['Context is thin.'],
    improvementActions: ['Name a market.'],
    evidence: { claims: [] },
    modelReview: {
      isConsistent: false,
      issues: ['source requires review'],
      confidence: 'medium',
    },
    consistencyIssues: ['source requires review'],
    provenance: {
      paperCanonical: '9708_s24_22',
      questionNumber: '2(b)',
      strategyVersion: 'economics-essay-v1',
    },
    teacherReviews: [],
  }
}

function jsonResponse(payload: Record<string, unknown>, status = 200): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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
            qpSha256: QP_SHA256,
            msSha256: MS_SHA256,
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

  it.each([
    {
      name: 'blank question text',
      mutate: (payload: Record<string, unknown>) => { payload.questionText = '   ' },
    },
    {
      name: 'non-positive max mark',
      mutate: (payload: Record<string, unknown>) => { payload.maxMark = 0 },
    },
    {
      name: 'non-integer max mark',
      mutate: (payload: Record<string, unknown>) => { payload.maxMark = 12.5 },
    },
    {
      name: 'blank question-specific mark scheme',
      mutate: (payload: Record<string, unknown>) => { payload.markSchemeText = '  ' },
    },
    {
      name: 'empty QP pages',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).questionPaperPages = []
      },
    },
    {
      name: 'partly invalid QP pages',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).questionPaperPages = [4, 0]
      },
    },
    {
      name: 'empty MS pages',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).markSchemePages = []
      },
    },
    {
      name: 'missing provenance object',
      mutate: (payload: Record<string, unknown>) => { delete payload.provenance },
    },
    {
      name: 'blank QP digest',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).qpSha256 = '  '
      },
    },
    {
      name: 'malformed QP digest',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).qpSha256 = 'not-a-sha256'
      },
    },
    {
      name: 'missing MS digest',
      mutate: (payload: Record<string, unknown>) => {
        delete (payload.provenance as Record<string, unknown>).msSha256
      },
    },
    {
      name: 'blank parser version',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).parserVersion = ''
      },
    },
    {
      name: 'missing provenance confidence',
      mutate: (payload: Record<string, unknown>) => {
        delete (payload.provenance as Record<string, unknown>).confidence
      },
    },
    {
      name: 'out-of-range provenance confidence',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).confidence = 2
      },
    },
    {
      name: 'missing provenance verification status',
      mutate: (payload: Record<string, unknown>) => {
        delete (payload.provenance as Record<string, unknown>).verificationStatus
      },
    },
    {
      name: 'invalid provenance verification status',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).verificationStatus = 'trusted'
      },
    },
    {
      name: 'invalid top-level confidence',
      mutate: (payload: Record<string, unknown>) => { payload.extractionConfidence = '0.95' },
    },
    {
      name: 'invalid top-level verification status',
      mutate: (payload: Record<string, unknown>) => { payload.verificationStatus = 'trusted' },
    },
  ])('rejects a resolver success with $name', async ({ mutate }) => {
    const payload = validResolverPayload()
    mutate(payload)
    fetchMock.mockResolvedValue(jsonResponse(payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('rejects conflicting top-level and provenance QP pages', async () => {
    const payload = validResolverPayload()
    payload.qpPages = [5]
    fetchMock.mockResolvedValue(jsonResponse(payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('rejects conflicting top-level and provenance MS page order', async () => {
    const payload = validResolverPayload()
    payload.msPages = [11, 10]
    fetchMock.mockResolvedValue(jsonResponse(payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it.each([
    ['QP', 'qpPages', 'questionPaperPages', [4]],
    ['MS', 'msPages', 'markSchemePages', [10, 11]],
  ])('requires provenance %s pages even when a top-level alias exists', async (
    _name,
    alias,
    provenanceField,
    pages,
  ) => {
    const payload = validResolverPayload()
    payload[alias] = pages
    delete (payload.provenance as Record<string, unknown>)[provenanceField]
    fetchMock.mockResolvedValue(jsonResponse(payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(resolvePaperQuestion('9708/22/M/J/24', '2(b)')).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it.each([
    {
      name: 'top-level paper code',
      mutate: (payload: Record<string, unknown>) => {
        payload.paperCode = '9708/23/M/J/24'
      },
    },
    {
      name: 'provenance paper code',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).paperCode = '9708/23/M/J/24'
      },
    },
  ])('rejects a resolver response with a conflicting $name when provided', async ({ mutate }) => {
    const payload = validResolverPayload()
    mutate(payload)
    fetchMock.mockResolvedValue(jsonResponse(payload))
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
          provenance: {
            paperCanonical: '9708_s24_22',
            questionNumber: '2(b)',
            strategyVersion: 'economics-essay-v1',
          },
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

  it.each([
    ['paper code', 'paperCode', '9708/23/M/J/24'],
    ['paper canonical', 'paperCanonical', '9708_s24_23'],
    ['question number', 'questionNumber', '2(a)'],
  ])('rejects a marking response with a mismatched top-level %s', async (
    _name,
    field,
    value,
  ) => {
    const payload = validMarkingPayload()
    payload[field] = value
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(markingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it.each([
    ['top-level paper code', 'top', 'paperCode'],
    ['top-level paper canonical', 'top', 'paperCanonical'],
    ['top-level question number', 'top', 'questionNumber'],
    ['provenance paper canonical', 'provenance', 'paperCanonical'],
    ['provenance question number', 'provenance', 'questionNumber'],
  ])('rejects a marking response missing its %s', async (_name, location, field) => {
    const payload = validMarkingPayload()
    const target = location === 'top'
      ? payload
      : payload.provenance as Record<string, unknown>
    delete target[field]
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(markingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it.each([
    ['paper canonical', 'paperCanonical', '9708_s24_23'],
    ['question number', 'questionNumber', '3(b)'],
  ])('rejects contradictory marking top-level and provenance %s', async (
    _name,
    field,
    value,
  ) => {
    const payload = validMarkingPayload()
    ;(payload.provenance as Record<string, unknown>)[field] = value
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(markingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('accepts compact and parenthesised marking question identities as equivalent', async () => {
    const payload = validMarkingPayload()
    payload.questionNumber = '2b'
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun(markingRequest)

    expect(run.questionNumber).toBe('2(b)')
  })

  it.each(['2-b', '2(b)(i)', '2bb', 'question two b']) (
    'rejects an illegal marking question identity %s without inference',
    async (questionNumber) => {
      const payload = validMarkingPayload()
      payload.questionNumber = questionNumber
      ;(payload.provenance as Record<string, unknown>).questionNumber = questionNumber
      fetchMock.mockResolvedValue(jsonResponse(payload, 201))
      vi.stubGlobal('fetch', fetchMock)

      await expect(createMarkingRun(markingRequest)).rejects.toEqual(
        expect.objectContaining({ code: 'invalid_response' }),
      )
    },
  )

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
