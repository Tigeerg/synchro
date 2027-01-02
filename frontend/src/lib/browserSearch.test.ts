import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  parseExaResults,
  runBrowserSearch,
  EXA_MCP_URL,
  PARALLEL_MCP_URL,
} from './browserSearch'

afterEach(() => {
  vi.unstubAllGlobals()
})

const exaText = [
  'Title: Vendor A',
  'URL: https://a.example/product',
  'Published: N/A',
  'Highlights:',
  'Seat belt interlock for forklifts.',
  '',
  '---',
  '',
  'Title: Vendor B',
  'URL: https://b.example/catalog',
  'Highlights:',
  'Universal seatbelt switch kit.',
].join('\n')

const parallelBody = {
  jsonrpc: '2.0',
  id: 1,
  result: {
    isError: false,
    content: [{ type: 'text', text: '{}' }],
    structuredContent: {
      results: [
        {
          url: 'https://p.example/item',
          title: 'Parallel Vendor',
          excerpts: ['First excerpt', 'Second excerpt'],
        },
      ],
    },
  },
}

describe('browserSearch', () => {
  it('parses Exa text blocks', () => {
    const results = parseExaResults(exaText, 5)
    expect(results).toEqual([
      {
        title: 'Vendor A',
        url: 'https://a.example/product',
        snippet: 'Seat belt interlock for forklifts.',
      },
      {
        title: 'Vendor B',
        url: 'https://b.example/catalog',
        snippet: 'Universal seatbelt switch kit.',
      },
    ])
  })

  it('prefers Exa SSE response and normalizes results', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      expect(url).toBe(EXA_MCP_URL)
      const payload = {
        jsonrpc: '2.0',
        id: 1,
        result: { content: [{ type: 'text', text: exaText }] },
      }
      return new Response(`event: message\ndata: ${JSON.stringify(payload)}\n`, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    const results = await runBrowserSearch('forklift seatbelt', 1)
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(results).toHaveLength(1)
    expect(results[0].url).toBe('https://a.example/product')
  })

  it('falls back to Parallel when Exa fails', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url === EXA_MCP_URL) {
        return new Response('nope', { status: 500 })
      }
      expect(url).toBe(PARALLEL_MCP_URL)
      return new Response(JSON.stringify(parallelBody), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    })
    vi.stubGlobal('fetch', fetchMock)
    const results = await runBrowserSearch('forklift seatbelt', 5)
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(results).toEqual([
      {
        title: 'Parallel Vendor',
        url: 'https://p.example/item',
        snippet: 'First excerpt\n\nSecond excerpt',
      },
    ])
  })
})
