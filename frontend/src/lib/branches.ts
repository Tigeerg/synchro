import type { BranchRead, Message } from '../api/types'

/** One parent message and the child branches created from it. */
export interface BranchGroup {
  parentMessageId: string
  branches: BranchRead[]
}

/**
 * Groups branches by their parent message, keeping the catalogue order for the
 * branches under each parent. Used to decide where to render the spoiler card
 * in the main feed.
 */
export function groupBranchesByParent(branches: BranchRead[]): BranchGroup[] {
  const map = new Map<string, BranchRead[]>()
  for (const branch of branches) {
    const list = map.get(branch.parent_message_id)
    if (list) {
      list.push(branch)
    } else {
      map.set(branch.parent_message_id, [branch])
    }
  }
  return Array.from(map, ([parentMessageId, list]) => ({ parentMessageId, branches: list }))
}

/** A map from parent message id to its branches, for index lookups in render. */
export function branchesByParentMap(branches: BranchRead[]): Map<string, BranchRead[]> {
  const map = new Map<string, BranchRead[]>()
  for (const branch of branches) {
    const list = map.get(branch.parent_message_id)
    if (list) {
      list.push(branch)
    } else {
      map.set(branch.parent_message_id, [branch])
    }
  }
  return map
}

/**
 * Short spoiler label like «Ветка: … · N» shown on the collapsed card.
 * `title` is already translated by the catalog key passed by the caller.
 */
export function branchSpoilerLabel(title: string, messageCount: number): string {
  return `${title} · ${messageCount}`
}

/**
 * Content to move to the main feed when merging a branch outcome: the last
 * assistant reply when one exists, otherwise the last message of the branch.
 * Falls back to an empty string so the caller can let the user fill it in.
 */
export function branchMergeContent(messages: Message[]): string {
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index]
    if (message?.role === 'assistant' && message.content) {
      return message.content
    }
  }
  for (let index = messages.length - 1; index >= 0; index -= 1) {
    const message = messages[index]
    if (message?.content) {
      return message.content
    }
  }
  return ''
}
