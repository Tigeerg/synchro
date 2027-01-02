import { request } from './client'

export interface ClientSearchTask {
  id: string
  query: string
  limit: number
}

export interface ClientSearchResultItem {
  title: string
  url: string
  snippet: string
}

interface ClientSearchClaimResponse {
  task: ClientSearchTask | null
}

/** Long-poll for a search task queued by the server when its own search failed. */
export async function claimClientSearch(
  waitSeconds: number,
  signal?: AbortSignal,
): Promise<ClientSearchTask | null> {
  const response = await request<ClientSearchClaimResponse>('/client-search/claim', {
    method: 'POST',
    body: JSON.stringify({ wait_seconds: waitSeconds }),
    ...(signal ? { signal } : {}),
  })
  return response.task ?? null
}

/** Deliver client-side search results (or an error) back to the waiting tool call. */
export async function submitClientSearchResult(
  requestId: string,
  results: ClientSearchResultItem[],
  error: string | null,
  signal?: AbortSignal,
): Promise<void> {
  await request<{ accepted: boolean }>(
    `/client-search/${encodeURIComponent(requestId)}/result`,
    {
      method: 'POST',
      body: JSON.stringify({ results, error }),
      ...(signal ? { signal } : {}),
    },
  )
}
