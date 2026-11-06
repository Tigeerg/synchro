import type { Conversation, Preset } from '../api/types'

export type ConversationOrigin =
  | { kind: 'project'; label: string }
  | { kind: 'preset'; label: string }

type ConversationOriginSource = Pick<
  Conversation,
  'project_id' | 'project_name' | 'preset_key'
>

export function findPreset(
  presets: Preset[],
  key: string | null | undefined,
): Preset | undefined {
  if (!key) {
    return undefined
  }
  return presets.find((preset) => preset.key === key)
}

/**
 * A conversation belongs to a project first. Standalone thematic chats have no
 * project and carry the preset key that should label them in lists and headers.
 */
export function conversationOrigin(
  conversation: ConversationOriginSource,
  presets: Preset[],
): ConversationOrigin | null {
  if (conversation.project_id) {
    return conversation.project_name
      ? { kind: 'project', label: conversation.project_name }
      : null
  }
  if (!conversation.preset_key) {
    return null
  }
  return {
    kind: 'preset',
    label: findPreset(presets, conversation.preset_key)?.name ?? conversation.preset_key,
  }
}
