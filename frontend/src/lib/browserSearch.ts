import type { ClientSearchResultItem } from '../api/clientSearch'

export const EXA_MCP_URL = 'https://mcp.exa.ai/mcp'
export const PARALLEL_MCP_URL = 'https://search.parallel.ai/mcp'
const PROVIDER_TIMEOUT_MS = 6000
const MAX_SNIPPET_CHARS = 1500
const MAX_TITLE_CHARS = 300
const MAX_URL_CHARS = 2000

interface McpResult {
  content?: Array<{ type?: string; text?: string }>
  structuredContent?: unknown
  isError?: boolean
}

function cleanText(value: unknown, limit: number): string {
  return typeof value === 'string' ? value.replace(/\s+/g, ' ').trim().slice(0, limit) : ''
}

function normalizeResult(raw: Record<string, unknown>): ClientSearchResultItem | null {
  const url = typeof raw.url === 'string' ? raw.url.trim() : ''
  if (!/^https?:\/\//i.test(url)) {
    return null
  }
  let snippet = raw.snippet ?? raw.content ?? raw.text
  if (Array.isArray(raw.excerpts)) {
    snippet = raw.excerpts.filter((item): item is string => typeof item === 'string').join('\n\n')
  }
  const title = cleanText(raw.title, MAX_TITLE_CHARS) || url
  return {
    title,
    url: url.slice(0, MAX_URL_CHARS),
    snippet: typeof snippet === 'string' ? snippet.trim().slice(0, MAX_SNIPPET_CHARS) : '',
  }
}

function dedupeResults(items: ClientSearchResultItem[], limit: number): ClientSearchResultItem[] {
  const seen = new Set<string>()
  const results: ClientSearchResultItem[] = []
  for (const item of items) {
    if (seen.has(item.url)) {
      continue
    }
    seen.add(item.url)
    results.push(item)
    if (results.length >= limit) {
      break
    }
  }
  return results
}

function parseJsonOrSse(text: string): Record<string, unknown> | null {
  const tryParse = (raw: string): Record<string, unknown> | null => {
    const trimmed = raw.trim()
    if (!trimmed.startsWith('{')) {
      return null
    }
    try {
      const value: unknown = JSON.parse(trimmed)
      return typeof value === 'object' && value !== null && !Array.isArray(value)
        ? (value as Record<string, unknown>)
        : null
    } catch {
      return null
    }
  }
  const whole = tryParse(text)
  if (whole) {
    return whole
  }
  for (const line of text.split('\n')) {
    if (!line.startsWith('data:')) {
      continue
    }
    const parsed = tryParse(line.slice(5))
    if (parsed) {
      return parsed
    }
  }
  return null
}

function extractMcpResult(text: string): McpResult {
  const message = parseJsonOrSse(text)
  if (!message) {
    throw new Error('search provider returned an invalid response')
  }
  if (message.error && typeof message.error === 'object') {
    const error = message.error as { message?: unknown }
    throw new Error(typeof error.message === 'string' ? error.message : 'search provider failed')
  }
  const result = message.result
  if (!result || typeof result !== 'object' || Array.isArray(result)) {
    throw new Error('search provider returned no result')
  }
  const mcp = result as McpResult
  if (mcp.isError) {
    const textContent = (mcp.content ?? [])
      .map((item) => item.text)
      .filter((item): item is string => typeof item === 'string')
      .join('\n')
    throw new Error(textContent || 'search provider returned an error')
  }
  return mcp
}

export function parseExaResults(text: string, limit: number): ClientSearchResultItem[] {
  const blocks = text.split(/\n\s*---\s*\n/)
  const results: ClientSearchResultItem[] = []
  for (const block of blocks) {
    const url = block.match(/^URL:\s*(.+)$/m)?.[1]?.trim() ?? ''
    if (!/^https?:\/\//i.test(url)) {
      continue
    }
    const title = block.match(/^Title:\s*(.+)$/m)?.[1]?.trim() ?? ''
    const body = block.match(/^(?:Highlights|Text):\s*\n?([\s\S]*)$/m)?.[1]?.trim() ?? ''
    const item = normalizeResult({
      url,
      title: title && title !== 'N/A' ? title : url,
      snippet: body,
    })
    if (item) {
      results.push(item)
    }
  }
  return dedupeResults(results, limit)
}

function parseParallelResults(mcp: McpResult, limit: number): ClientSearchResultItem[] {
  let results: unknown[] = []
  const structured = mcp.structuredContent
  if (structured && typeof structured === 'object' && !Array.isArray(structured)) {
    const candidate = (structured as { results?: unknown }).results
    if (Array.isArray(candidate)) {
      results = candidate
    }
  }
  if (results.length === 0) {
    const text = (mcp.content ?? []).find((item) => typeof item.text === 'string')?.text ?? ''
    const parsed = parseJsonOrSse(text)
    const candidate = parsed?.['results']
    if (Array.isArray(candidate)) {
      results = candidate
    }
  }
  const normalized: ClientSearchResultItem[] = []
  for (const entry of results) {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) {
      continue
    }
    const item = normalizeResult(entry as Record<string, unknown>)
    if (item) {
      normalized.push(item)
    }
  }
  return dedupeResults(normalized, limit)
}

async function postMcp(
  url: string,
  body: unknown,
  timeoutMs: number,
  signal?: AbortSignal,
): Promise<string> {
  const controller = new AbortController()
  const timer = globalThis.setTimeout(() => controller.abort(), timeoutMs)
  const onAbort = (): void => controller.abort()
  signal?.addEventListener('abort', onAbort, { once: true })
  try {
    const response = await fetch(url, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json, text/event-stream',
      },
      body: JSON.stringify(body),
      signal: controller.signal,
    })
    if (!response.ok) {
      throw new Error(`search provider HTTP ${response.status}`)
    }
    return await response.text()
  } finally {
    globalThis.clearTimeout(timer)
    signal?.removeEventListener('abort', onAbort)
  }
}

async function searchExa(
  query: string,
  limit: number,
  signal?: AbortSignal,
): Promise<ClientSearchResultItem[]> {
  const text = await postMcp(
    EXA_MCP_URL,
    {
      jsonrpc: '2.0',
      id: 1,
      method: 'tools/call',
      params: {
        name: 'web_search_exa',
        arguments: { query, numResults: Math.max(1, Math.min(limit, 10)) },
      },
    },
    PROVIDER_TIMEOUT_MS,
    signal,
  )
  const mcp = extractMcpResult(text)
  const content = (mcp.content ?? []).find((item) => typeof item.text === 'string')?.text ?? ''
  return parseExaResults(content, limit)
}

async function searchParallel(
  query: string,
  limit: number,
  signal?: AbortSignal,
): Promise<ClientSearchResultItem[]> {
  const text = await postMcp(
    PARALLEL_MCP_URL,
    {
      jsonrpc: '2.0',
      id: 1,
      method: 'tools/call',
      params: {
        name: 'web_search',
        arguments: { objective: query, search_queries: [query] },
      },
    },
    PROVIDER_TIMEOUT_MS,
    signal,
  )
  const mcp = extractMcpResult(text)
  return parseParallelResults(mcp, limit)
}

/**
 * Search from the user's browser (residential IP): Exa first, Parallel second.
 * Both keyless MCP endpoints allow cross-origin requests (ACAO *).
 */
export async function runBrowserSearch(
  query: string,
  limit: number,
  signal?: AbortSignal,
): Promise<ClientSearchResultItem[]> {
  let lastError: unknown = null
  try {
    const results = await searchExa(query, limit, signal)
    if (results.length > 0) {
      return results
    }
  } catch (error) {
    lastError = error
    if (signal?.aborted) {
      throw error
    }
  }
  try {
    const results = await searchParallel(query, limit, signal)
    if (results.length > 0) {
      return results
    }
  } catch (error) {
    lastError = error
  }
  if (lastError) {
    throw lastError
  }
  return []
}
