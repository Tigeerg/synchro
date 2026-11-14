// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { diagramApi } from './endpoints'
import type { DiagramModel } from './types'

const API_BASE = '/api/v1'
const conv = 'c1'
const att = 'a1'
const base = `/conversations/${conv}/attachments/${att}/diagram`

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

describe('diagramApi', () => {
  beforeEach(() => {
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.unstubAllGlobals()
    fetchMock.mockReset()
  })

  const model: DiagramModel = {
    title: 'Flow',
    direction: 'vertical',
    nodes: [{ id: 'n0', label: 'Старт' }],
    edges: [],
  }

  it('model() GETs the canonical model endpoint', async () => {
    fetchMock.mockResolvedValue(okJson(model))

    const result = await diagramApi.model(conv, att)

    expect(result).toEqual(model)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}${base}`)
    expect(init.method ?? 'GET').toBe('GET')
  })

  it('model() surfaces 404 as a 404 ApiError (no canonical model)', async () => {
    fetchMock.mockResolvedValue(errorJson(404, { detail: 'not found' }))
    await expect(diagramApi.model(conv, att)).rejects.toMatchObject({ status: 404 })
  })

  it('svg() returns the freshly regenerated SVG text', async () => {
    fetchMock.mockResolvedValue(
      new Response('<svg xmlns="http://www.w3.org/2000/svg"/>', {
        status: 200,
        headers: { 'Content-Type': 'image/svg+xml' },
      }),
    )

    const svg = await diagramApi.svg(conv, att)

    expect(svg).toContain('<svg')
    const [url] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}${base}/svg`)
  })

  it('replace() posts {drawio} and maps the canonical model back', async () => {
    fetchMock.mockResolvedValue(okJson(model))

    const result = await diagramApi.replace(conv, att, { drawio: '<mxfile/>' })

    expect(result).toEqual(model)
    const [url, init] = fetchMock.mock.calls[0] ?? []
    expect(url).toBe(`${API_BASE}${base}/replace`)
    expect(init.method).toBe('POST')
    const body = JSON.parse(String(init.body))
    expect(body).toEqual({ drawio: '<mxfile/>' })
  })

  it('replace() throws an ApiError mapped from a 422 response', async () => {
    fetchMock.mockResolvedValue(errorJson(422, { detail: 'invalid diagram' }))

    await expect(diagramApi.replace(conv, att, { model })).rejects.toMatchObject({ status: 422 })
  })
})