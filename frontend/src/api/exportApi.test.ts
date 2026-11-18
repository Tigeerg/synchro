// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError } from './errors'
import { exportApi } from './endpoints'
import type { ImportReport } from './types'

const API_BASE = '/api/v1'

function okBlob(blob: Blob): Response {
  return new Response(blob, { status: 200, headers: { 'Content-Type': 'application/zip' } })
}

function okJson(payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}

function errorJson(status: number, payload: unknown): Response {
  return new Response(JSON.stringify(payload), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

const fetchMock = vi.fn()

describe('exportApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  it('download() fetches /export and returns the body as a Blob', async () => {
    const blob = new Blob(['archive'], { type: 'application/zip' })
    fetchMock.mockResolvedValue(okBlob(blob))

    const result = await exportApi.download()

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/export`)
    expect(init.method ?? 'GET').toBe('GET')
    // `Response.blob()` may come from a different realm/environment (jsdom vs
    // undici) with a different Blob implementation; assert the observable shape.
    expect(result.size).toBeGreaterThan(0)
    expect(result.type).toBe('application/zip')
  })

  it('download() throws ApiError mapped from the response on failure', async () => {
    fetchMock.mockResolvedValue(errorJson(500, { detail: 'internal' }))

    await expect(exportApi.download()).rejects.toBeInstanceOf(ApiError)
  })

  it('import() sends a multipart FormData body and returns the ImportReport', async () => {
    const report: ImportReport = {
      projects: 2,
      conversations: 5,
      messages: 12,
      branches: 1,
      flow_notes: 0,
      files: 3,
      provider_profiles: 1,
      skipped: ['file x: too large'],
    }
    fetchMock.mockResolvedValue(okJson(report))
    const file = new File(['x'], 'backup.synchro', { type: 'application/zip' })

    const result = await exportApi.import(file)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}/import`)
    expect(init.method).toBe('POST')
    expect(init.body).toBeInstanceOf(FormData)
    const form = init.body as FormData
    expect(form.get('file')).toBe(file)
    expect(result).toEqual(report)
  })

  it('import() throws ApiError for 413 and 422 responses', async () => {
    fetchMock.mockResolvedValue(errorJson(413, { detail: 'too large' }))
    await expect(exportApi.import(new File(['x'], 'a.synchro'))).rejects.toMatchObject({
      status: 413,
    })

    fetchMock.mockResolvedValue(errorJson(422, { detail: 'bad archive' }))
    await expect(exportApi.import(new File(['x'], 'a.synchro'))).rejects.toMatchObject({
      status: 422,
    })
  })
})