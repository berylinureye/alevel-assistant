import { afterEach, describe, expect, it, vi } from 'vitest'

import {
  createMarkingRun,
  getMarkingRun,
  resolvePaperQuestion,
  submitTeacherReview,
} from './client'

const fetchMock = vi.fn<typeof fetch>()
const QP_SHA256 = 'a'.repeat(64)
const MS_SHA256 = 'b'.repeat(64)
const SOURCE_FINGERPRINT = 'c'.repeat(64)
const ESSAY_SHA256 = 'd1ecd464bed7cab06e492ea37d0e8c1236577f9891d915c00ca0ee39e16a6a73'
const WHITESPACE_ESSAY_SHA256 = 'fbf1723593a0f3a3624c28e613ff0f2db84314a04bfa4db58e2d9d793b0c0f76'
const OTHER_ESSAY_SHA256 = '0c474eacb109083f3c6379e582e86121734d7d3ad609c4946ca90d3424775bbb'
const PAPER4_ESSAY_SHA256 = '69f4cf922f47c412950176aac89eb984b8840fbdb206c3f0557cdc5882851047'
const RUN_ID = '9f3e7af7-03e9-4f38-a2f6-23a684bad61a'

const markingRequest = {
  paperCode: '9708/22/M/J/24',
  questionNumber: '2(b)',
  essayText: 'A sufficiently long teacher-provided essay response.',
  strategyVersion: 'economics-essay-v1',
  sourceConfirmation: true,
  sourceSnapshot: {
    paperCanonical: '9708_s24_22',
    questionNumber: '2(b)',
    qpSha256: QP_SHA256,
    msSha256: MS_SHA256,
    questionPaperPages: [4],
    markSchemePages: [10, 11],
    parserVersion: 'economics-source-v1',
    confidence: 0.95,
    verificationStatus: 'unverified' as const,
    sourceFingerprint: SOURCE_FINGERPRINT,
  },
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
      sourceFingerprint: SOURCE_FINGERPRINT,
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
    confidence: 'low',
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
    evidence: {
      claims: [],
      analysisChains: [],
      contextualApplication: [],
      evaluation: [],
      judgement: [],
      diagramReferences: [],
      studentQuotes: ['raises marginal cost'],
    },
    modelReview: {
      isConsistent: false,
      issues: ['source requires review'],
      confidence: 'medium',
    },
    consistencyIssues: ['source requires review'],
    provenance: {
      paperCanonical: '9708_s24_22',
      questionNumber: '2(b)',
      qpSha256: QP_SHA256,
      msSha256: MS_SHA256,
      parserVersion: 'economics-source-v1',
      sourceVerificationStatus: 'unverified',
      sourceConfidence: 0.95,
      sourceConfirmation: true,
      ocrStatus: 'not_applicable',
      strategyVersion: 'economics-essay-v1',
      promptVersion: 'economics-evidence-first-v1',
      modelVersion: 'fake-structured-model-v1',
      essaySha256: ESSAY_SHA256,
    },
    teacherReviews: [],
  }
}

const trustedMarkingRequest = {
  ...markingRequest,
  sourceConfirmation: false,
  sourceSnapshot: {
    ...markingRequest.sourceSnapshot,
    verificationStatus: 'verified' as const,
  },
}

const paper4Request = {
  ...markingRequest,
  paperCode: '9708/42/F/M/23',
  questionNumber: '3',
  essayText: 'Collusion involves a formal or an informal agreement; this will depend on the market condition.',
  sourceSnapshot: {
    ...markingRequest.sourceSnapshot,
    paperCanonical: '9708_m23_42',
    questionNumber: '3',
  },
}

function validPaper4MarkingPayload(): Record<string, unknown> {
  const payload = validMarkingPayload()
  payload.paperCode = paper4Request.paperCode
  payload.paperCanonical = paper4Request.sourceSnapshot.paperCanonical
  payload.questionNumber = paper4Request.questionNumber
  payload.awardedMark = 17
  payload.maxMark = 20
  payload.overallLevel = 'Level 4'
  payload.needsReview = true
  payload.confidence = 'low'
  payload.aoJudgements = [
    {
      ao: 'AO1+AO2', mark: 12, maxMark: 14, level: 'Level 4',
      rationale: '分析链条完整，但图表证据仍需老师核对。',
      studentEvidenceQuotes: ['Collusion involves a formal or an informal agreement'],
      rubricReferences: ['genericMarkSchemeText: AO1 and AO2 out of 14 marks.'],
    },
    {
      ao: 'AO3', mark: 5, maxMark: 6, level: 'Level 2',
      rationale: '有平衡评价，但最终判断仍可更明确。',
      studentEvidenceQuotes: ['this will depend on the market condition'],
      rubricReferences: ['genericMarkSchemeText: AO3 out of 6 marks.'],
    },
  ]
  payload.consistencyIssues = [
    'The source extraction was unverified and requires teacher review.',
  ]
  payload.modelReview = { isConsistent: false, issues: [], confidence: 'medium' }
  const provenance = payload.provenance as Record<string, unknown>
  provenance.paperCanonical = paper4Request.sourceSnapshot.paperCanonical
  provenance.questionNumber = paper4Request.questionNumber
  provenance.essaySha256 = PAPER4_ESSAY_SHA256
  return payload
}

function cleanTrustedMarkingPayload(): Record<string, unknown> {
  const payload = validMarkingPayload()
  payload.needsReview = false
  payload.confidence = 'high'
  payload.modelReview = { isConsistent: true, issues: [], confidence: 'high' }
  payload.consistencyIssues = []
  const provenance = payload.provenance as Record<string, unknown>
  provenance.sourceVerificationStatus = 'verified'
  provenance.sourceConfirmation = false
  for (const judgement of payload.aoJudgements as Record<string, unknown>[]) {
    judgement.studentEvidenceQuotes = ['teacher-provided essay']
  }
  ;(payload.evidence as Record<string, unknown>).studentQuotes = ['teacher-provided essay']
  return payload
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
            sourceFingerprint: SOURCE_FINGERPRINT,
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
      name: 'missing source fingerprint',
      mutate: (payload: Record<string, unknown>) => {
        delete (payload.provenance as Record<string, unknown>).sourceFingerprint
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
    ['duplicate QP pages', 'questionPaperPages', [4, 4]],
    ['reversed QP pages', 'questionPaperPages', [5, 4]],
    ['duplicate MS pages', 'markSchemePages', [10, 10]],
    ['reversed MS pages', 'markSchemePages', [11, 10]],
  ])('rejects provenance with %s even when no top-level page alias exists', async (
    _name,
    field,
    pages,
  ) => {
    const payload = validResolverPayload()
    ;(payload.provenance as Record<string, unknown>)[field] = pages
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

  it('sends the exact previewed source snapshot and pasted essay for marking', async () => {
    const response = validMarkingPayload()
    response.runId = 'run-1'
    ;(response.provenance as Record<string, unknown>).essaySha256 = WHITESPACE_ESSAY_SHA256
    response.aoJudgements = [
      (response.aoJudgements as unknown[])[1],
      (response.aoJudgements as unknown[])[0],
    ]
    fetchMock.mockResolvedValue(jsonResponse(response, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun({
      ...markingRequest,
      essayText: '  A sufficiently long teacher-provided essay response.\n',
    })

    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/economics/marking-runs',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          ...markingRequest,
          essayText: '  A sufficiently long teacher-provided essay response.\n',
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
        ...markingRequest,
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

  it.each([
    {
      name: 'a fractional awarded mark',
      mutate: (payload: Record<string, unknown>) => { payload.awardedMark = 8.5 },
    },
    {
      name: 'a negative awarded mark',
      mutate: (payload: Record<string, unknown>) => { payload.awardedMark = -1 },
    },
    {
      name: 'an awarded mark above the run maximum',
      mutate: (payload: Record<string, unknown>) => { payload.awardedMark = 13 },
    },
    {
      name: 'a fractional run maximum',
      mutate: (payload: Record<string, unknown>) => { payload.maxMark = 12.5 },
    },
    {
      name: 'no AO judgements',
      mutate: (payload: Record<string, unknown>) => { payload.aoJudgements = [] },
    },
    {
      name: 'only one AO judgement',
      mutate: (payload: Record<string, unknown>) => {
        payload.aoJudgements = [(payload.aoJudgements as unknown[])[0]]
      },
    },
    {
      name: 'more than three AO judgements',
      mutate: (payload: Record<string, unknown>) => {
        const judgements = payload.aoJudgements as unknown[]
        payload.aoJudgements = [...judgements, judgements[0], judgements[1]]
      },
    },
    {
      name: 'a fractional AO mark',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].mark = 5.5
      },
    },
    {
      name: 'a negative AO mark',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].mark = -1
      },
    },
    {
      name: 'a fractional AO maximum',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].maxMark = 7.5
      },
    },
    {
      name: 'a zero AO maximum',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].maxMark = 0
      },
    },
    {
      name: 'a blank AO level',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].level = '   '
      },
    },
    {
      name: 'a blank AO rationale',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].rationale = ''
      },
    },
    {
      name: 'no student evidence quotes for an AO',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].studentEvidenceQuotes = []
      },
    },
    {
      name: 'a blank student evidence quote',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].studentEvidenceQuotes = ['   ']
      },
    },
    {
      name: 'no rubric references for an AO',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].rubricReferences = []
      },
    },
    {
      name: 'a blank rubric reference',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].rubricReferences = ['  ']
      },
    },
  ])('rejects a marking response with $name', async ({ mutate }) => {
    const payload = validMarkingPayload()
    mutate(payload)
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(markingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('accepts a flagged 12-mark response with a reviewable AO allocation mismatch', async () => {
    const payload = validMarkingPayload()
    payload.aoJudgements = [
      {
        ao: 'AO1', mark: 2, maxMark: 3, level: 'Level 3', rationale: 'Knowledge.',
        studentEvidenceQuotes: ['raises marginal cost'], rubricReferences: ['Table A'],
      },
      {
        ao: 'AO2', mark: 4, maxMark: 5, level: 'Level 3', rationale: 'Analysis.',
        studentEvidenceQuotes: ['raises marginal cost'], rubricReferences: ['Table A'],
      },
      {
        ao: 'AO3', mark: 3, maxMark: 4, level: 'Level 3', rationale: 'Evaluation.',
        studentEvidenceQuotes: ['depends on elasticity'], rubricReferences: ['Table B'],
      },
    ]
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun(markingRequest)

    expect(run.needsReview).toBe(true)
    expect(run.confidence).toBe('low')
  })

  it.each([
    {
      name: 'an AO mark above its component maximum',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].mark = 9
      },
    },
    {
      name: 'overlapping and incomplete AO coverage',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[1].ao = 'AO1'
      },
    },
    {
      name: 'AO marks that do not sum to the awarded mark',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].mark = 5
      },
    },
    {
      name: 'AO maxima that do not sum to the run maximum',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].maxMark = 7
      },
    },
    {
      name: 'a non-standard 12-mark AO allocation',
      mutate: (payload: Record<string, unknown>) => {
        payload.aoJudgements = [
          {
            ao: 'AO1', mark: 2, maxMark: 3, level: 'Level 3', rationale: 'Knowledge.',
            studentEvidenceQuotes: ['raises marginal cost'], rubricReferences: ['Table A'],
          },
          {
            ao: 'AO2', mark: 4, maxMark: 5, level: 'Level 3', rationale: 'Analysis.',
            studentEvidenceQuotes: ['raises marginal cost'], rubricReferences: ['Table A'],
          },
          {
            ao: 'AO3', mark: 3, maxMark: 4, level: 'Level 3', rationale: 'Evaluation.',
            studentEvidenceQuotes: ['depends on elasticity'], rubricReferences: ['Table B'],
          },
        ]
      },
    },
  ])('rejects unflagged $name', async ({ mutate }) => {
    const payload = cleanTrustedMarkingPayload()
    mutate(payload)
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(trustedMarkingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('accepts a flagged arithmetic mismatch for teacher review', async () => {
    const payload = validMarkingPayload()
    ;(payload.aoJudgements as Record<string, unknown>[])[0].mark = 5
    payload.consistencyIssues = [
      'source requires review',
      'AO marks do not sum to the overall awarded mark.',
    ]
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun(markingRequest)

    expect(run.needsReview).toBe(true)
    expect(run.awardedMark).toBe(9)
  })

  it.each([
    {
      name: 'AO mark above its component maximum',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].mark = 9
      },
    },
    {
      name: 'overlapping and incomplete AO coverage',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[1].ao = 'AO1'
      },
    },
    {
      name: 'student quote outside the submitted Essay',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].studentEvidenceQuotes = [
          'not present in the submitted Essay',
        ]
        ;(payload.evidence as Record<string, unknown>).studentQuotes = [
          'also absent from the submitted Essay',
        ]
      },
    },
  ])('accepts flagged raw inconsistency: $name', async ({ name, mutate }) => {
    const payload = validMarkingPayload()
    mutate(payload)
    payload.consistencyIssues = [
      'source requires review',
      `Flagged raw inconsistency: ${name}`,
    ]
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun(markingRequest)

    expect(run.needsReview).toBe(true)
    expect(run.confidence).toBe('low')
  })

  it.each([
    ['AO student evidence', 'ao'],
    ['evidence-pass student quote', 'evidence'],
  ])('rejects clean result with ungrounded %s', async (_name, location) => {
    const payload = cleanTrustedMarkingPayload()
    if (location === 'ao') {
      ;(payload.aoJudgements as Record<string, unknown>[])[0].studentEvidenceQuotes = [
        'not present in the submitted Essay',
      ]
    } else {
      ;(payload.evidence as Record<string, unknown>).studentQuotes = [
        'not present in the submitted Essay',
      ]
    }
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(trustedMarkingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('accepts the exact 3/3/2 AO allocation for an 8-mark question', async () => {
    const payload = validMarkingPayload()
    payload.questionNumber = '2(a)'
    ;(payload.provenance as Record<string, unknown>).questionNumber = '2(a)'
    payload.awardedMark = 6
    payload.maxMark = 8
    payload.aoJudgements = [
      {
        ao: 'AO1', mark: 2, maxMark: 3, level: 'Point based', rationale: 'Knowledge.',
        studentEvidenceQuotes: ['raises marginal cost'], rubricReferences: ['Question-specific guidance'],
      },
      {
        ao: 'AO2', mark: 2, maxMark: 3, level: 'Point based', rationale: 'Analysis.',
        studentEvidenceQuotes: ['raises marginal cost'], rubricReferences: ['Question-specific guidance'],
      },
      {
        ao: 'AO3', mark: 2, maxMark: 2, level: 'Point based', rationale: 'Evaluation.',
        studentEvidenceQuotes: ['depends on elasticity'], rubricReferences: ['Question-specific guidance'],
      },
    ]
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun({
      ...markingRequest,
      questionNumber: '2(a)',
      sourceSnapshot: { ...markingRequest.sourceSnapshot, questionNumber: '2(a)' },
    })

    expect(run.awardedMark).toBe(6)
    expect(run.aoJudgements.map(({ ao, maxMark }) => [ao, maxMark])).toEqual([
      ['AO1', 3], ['AO2', 3], ['AO3', 2],
    ])
  })

  it('accepts a clean trusted 8-mark result with exact 3/3/2 allocation', async () => {
    const payload = cleanTrustedMarkingPayload()
    payload.questionNumber = '2(a)'
    ;(payload.provenance as Record<string, unknown>).questionNumber = '2(a)'
    payload.awardedMark = 6
    payload.maxMark = 8
    payload.aoJudgements = [
      {
        ao: 'AO1', mark: 2, maxMark: 3, level: 'Point based', rationale: 'Knowledge.',
        studentEvidenceQuotes: ['teacher-provided essay'],
        rubricReferences: ['Question-specific guidance'],
      },
      {
        ao: 'AO2', mark: 2, maxMark: 3, level: 'Point based', rationale: 'Analysis.',
        studentEvidenceQuotes: ['teacher-provided essay'],
        rubricReferences: ['Question-specific guidance'],
      },
      {
        ao: 'AO3', mark: 2, maxMark: 2, level: 'Point based', rationale: 'Evaluation.',
        studentEvidenceQuotes: ['teacher-provided essay'],
        rubricReferences: ['Question-specific guidance'],
      },
    ]
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun({
      ...trustedMarkingRequest,
      questionNumber: '2(a)',
      sourceSnapshot: {
        ...trustedMarkingRequest.sourceSnapshot,
        questionNumber: '2(a)',
      },
    })

    expect(run.needsReview).toBe(false)
    expect(run.awardedMark).toBe(6)
  })

  it('accepts a flagged 20-mark Paper 4 result with the exact 14/6 AO allocation', async () => {
    const payload = validPaper4MarkingPayload()
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(paper4Request)).resolves.toMatchObject({
      awardedMark: 17,
      maxMark: 20,
      needsReview: true,
      confidence: 'low',
    })
  })

  it('retrieves and strictly normalises a 20-mark marking run', async () => {
    const payload = validPaper4MarkingPayload()
    payload.runId = RUN_ID
    fetchMock.mockResolvedValue(jsonResponse(payload))
    vi.stubGlobal('fetch', fetchMock)

    const restored = await getMarkingRun(RUN_ID)

    expect(fetchMock).toHaveBeenCalledWith(
      `/api/v1/economics/marking-runs/${RUN_ID}`,
      { headers: { Accept: 'application/json' } },
    )
    expect(restored).toMatchObject({
      runId: RUN_ID,
      awardedMark: 17,
      maxMark: 20,
      needsReview: true,
    })
  })

  it('rejects a retrieved marking run whose returned ID does not match the request', async () => {
    const payload = validPaper4MarkingPayload()
    payload.runId = '2a9ec14e-8c75-4d61-a33f-c5673b6d079c'
    fetchMock.mockResolvedValue(jsonResponse(payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getMarkingRun(RUN_ID)).rejects.toMatchObject({
      code: 'invalid_response',
    })
  })

  it('rejects malformed AO allocation in a retrieved marking run even when review is required', async () => {
    const payload = validPaper4MarkingPayload()
    payload.runId = RUN_ID
    ;(payload.aoJudgements as Record<string, unknown>[])[0].maxMark = 13
    fetchMock.mockResolvedValue(jsonResponse(payload))
    vi.stubGlobal('fetch', fetchMock)

    await expect(getMarkingRun(RUN_ID)).rejects.toMatchObject({
      code: 'invalid_response',
    })
  })

  it('rejects a malformed retrieval UUID before making a request', async () => {
    vi.stubGlobal('fetch', fetchMock)

    await expect(getMarkingRun('../run-secret')).rejects.toMatchObject({
      code: 'invalid_response',
    })
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it.each([
    {
      name: 'AO maxima of 12 and 8',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].maxMark = 12
        ;(payload.aoJudgements as Record<string, unknown>[])[1].maxMark = 8
      },
    },
    {
      name: 'AO marks that do not total the awarded mark',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[1].mark = 4
      },
    },
    {
      name: 'incomplete AO1/AO2/AO3 coverage',
      mutate: (payload: Record<string, unknown>) => {
        ;(payload.aoJudgements as Record<string, unknown>[])[0].ao = 'AO1'
      },
    },
  ])('rejects a clean 20-mark Paper 4 response with $name', async ({ mutate }) => {
    const payload = validPaper4MarkingPayload()
    payload.needsReview = false
    payload.confidence = 'high'
    payload.modelReview = { isConsistent: true, issues: [], confidence: 'high' }
    payload.consistencyIssues = []
    const provenance = payload.provenance as Record<string, unknown>
    provenance.sourceVerificationStatus = 'verified'
    provenance.sourceConfirmation = false
    for (const judgement of payload.aoJudgements as Record<string, unknown>[]) {
      judgement.studentEvidenceQuotes = ['Collusion involves a formal or an informal agreement']
    }
    ;(payload.evidence as Record<string, unknown>).studentQuotes = [
      'Collusion involves a formal or an informal agreement',
    ]
    mutate(payload)
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun({
      ...paper4Request,
      sourceConfirmation: false,
      sourceSnapshot: { ...paper4Request.sourceSnapshot, verificationStatus: 'verified' },
    })).rejects.toMatchObject({ code: 'invalid_response' })
  })

  it.each([
    {
      name: 'a clean result whose final confidence differs from model review confidence',
      mutate: (payload: Record<string, unknown>) => {
        payload.needsReview = false
        payload.confidence = 'medium'
        payload.consistencyIssues = []
        payload.modelReview = { isConsistent: true, issues: [], confidence: 'high' }
      },
    },
    {
      name: 'an inconsistent model review claimed as review-free',
      mutate: (payload: Record<string, unknown>) => {
        payload.needsReview = false
        payload.confidence = 'medium'
        payload.consistencyIssues = []
      },
    },
    {
      name: 'review required without low final confidence',
      mutate: (payload: Record<string, unknown>) => { payload.confidence = 'medium' },
    },
    {
      name: 'review required without a consistency issue',
      mutate: (payload: Record<string, unknown>) => { payload.consistencyIssues = [] },
    },
    {
      name: 'a model review issue omitted from consistency issues',
      mutate: (payload: Record<string, unknown>) => {
        payload.consistencyIssues = ['a different issue']
      },
    },
  ])('rejects a marking response with $name', async ({ mutate }) => {
    const payload = validMarkingPayload()
    mutate(payload)
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(markingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('accepts a fully consistent review-free result', async () => {
    const payload = cleanTrustedMarkingPayload()
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun(trustedMarkingRequest)

    expect(run.needsReview).toBe(false)
    expect(run.confidence).toBe('high')
  })

  it.each([
    {
      name: 'an unverified source',
      request: markingRequest,
      prepare: (payload: Record<string, unknown>) => {
        const provenance = payload.provenance as Record<string, unknown>
        provenance.sourceVerificationStatus = 'unverified'
        provenance.sourceConfirmation = true
      },
    },
    {
      name: 'a low-confidence source',
      request: {
        ...trustedMarkingRequest,
        sourceSnapshot: { ...trustedMarkingRequest.sourceSnapshot, confidence: 0.5 },
      },
      prepare: (payload: Record<string, unknown>) => {
        ;(payload.provenance as Record<string, unknown>).sourceConfidence = 0.5
      },
    },
  ])('rejects a clean response for $name', async ({ request, prepare }) => {
    const payload = cleanTrustedMarkingPayload()
    prepare(payload)
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(request)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('rejects a response bound to a different Essay SHA-256', async () => {
    const payload = validMarkingPayload()
    ;(payload.provenance as Record<string, unknown>).essaySha256 = OTHER_ESSAY_SHA256
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    await expect(createMarkingRun(markingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
  })

  it('fails closed before requesting a result when Web Crypto is unavailable', async () => {
    vi.stubGlobal('crypto', {})

    await expect(createMarkingRun(markingRequest)).rejects.toEqual(
      expect.objectContaining({ code: 'invalid_response' }),
    )
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('accepts a model contradiction only when the final result flags it for review', async () => {
    const payload = validMarkingPayload()
    payload.modelReview = {
      isConsistent: true,
      issues: ['The raw review contains a contradictory issue.'],
      confidence: 'medium',
    }
    payload.consistencyIssues = ['The raw review contains a contradictory issue.']
    fetchMock.mockResolvedValue(jsonResponse(payload, 201))
    vi.stubGlobal('fetch', fetchMock)

    const run = await createMarkingRun(markingRequest)

    expect(run.needsReview).toBe(true)
    expect(run.confidence).toBe('low')
  })

  it.each([
    ['QP digest', 'qpSha256', 'e'.repeat(64)],
    ['MS digest', 'msSha256', 'f'.repeat(64)],
    ['parser version', 'parserVersion', 'economics-source-v2'],
    ['verification status', 'sourceVerificationStatus', 'verified'],
    ['source confidence', 'sourceConfidence', 0.5],
    ['source confirmation', 'sourceConfirmation', false],
    ['strategy version', 'strategyVersion', 'economics-essay-v2'],
    ['OCR status', 'ocrStatus', 'confirmed'],
  ])('rejects response provenance whose %s differs from the marking request', async (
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

    const exactEssay = '  The exact essay remains bound to this immutable run.\n'
    const review = await submitTeacherReview(
      'run-1',
      {
        teacherMark: 10,
        reason: 'Best-fit judgement after checking evaluation depth.',
      },
      exactEssay,
    )

    expect(review).toMatchObject({ sequence: 1, teacherMark: 10, runId: 'run-1' })
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/v1/economics/marking-runs/run-1/teacher-review',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          teacherMark: 10,
          reason: 'Best-fit judgement after checking evaluation depth.',
          essayText: exactEssay,
        }),
      }),
    )
  })
})
