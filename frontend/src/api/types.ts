export interface User {
  id: number;
  email: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface Conversation {
  id: number;
  title: string;
  model: string | null;
  created_at: string;
  updated_at: string;
}

export interface Message {
  id: number;
  role: "user" | "assistant" | "system";
  content: string;
  model: string | null;
  created_at: string;
}

export interface ConversationDetail extends Conversation {
  messages: Message[];
}

export interface ModelInfo {
  id: string;
  owned_by: string | null;
  context_length: number | null;
  input_cost: number | null;
  output_cost: number | null;
}

export interface ApiKey {
  id: number;
  name: string;
  key_prefix: string;
  daily_request_limit: number | null;
  daily_token_limit: number | null;
  is_revoked: boolean;
  last_used_at: string | null;
  created_at: string;
}

export interface ApiKeyCreated extends ApiKey {
  key: string;
}
