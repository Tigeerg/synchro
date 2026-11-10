import type { Conversation, Preset, UserPreset } from '../api/types'
import { findUserPreset } from './userPresets'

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
 * A user preset is referenced as `user:<id>` and labels come from the user's own
 * preset list (base system prompts are never exposed).
 */
export function conversationOrigin(
  conversation: ConversationOriginSource,
  presets: Preset[],
  userPresets?: UserPreset[],
): ConversationOrigin | null {
  if (conversation.project_id) {
    return conversation.project_name
      ? { kind: 'project', label: conversation.project_name }
      : null
  }
  if (!conversation.preset_key) {
    return null
  }
  const userPreset = userPresets ? findUserPreset(userPresets, conversation.preset_key) : undefined
  const label =
    findPreset(presets, conversation.preset_key)?.name ??
    userPreset?.name ??
    conversation.preset_key
  return { kind: 'preset', label }
}
