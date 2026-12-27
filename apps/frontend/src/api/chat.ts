import { apiRequest } from './client'

export type ChatRole = 'USER' | 'ASSISTANT'
export type ChatGenerationStatus =
  | 'NOT_APPLICABLE'
  | 'PENDING'
  | 'GENERATING'
  | 'COMPLETED'
  | 'FAILED'

export type ChatCitationVerdict = 'SUPPORTED' | 'NEEDS_VERIFICATION'

export type ChatCitationItem = {
  claim_key: string
  claim_text: string
  verdict: ChatCitationVerdict
  source_code: string
  source_version: string
  locator: string
  display_order: number
}

export type ChatSessionResponse = {
  data: {
    session_id: string
    prescription_id: string | null
    prescription_version_id: string | null
    session_status: string
    created_at: string
  }
}

export type ChatMessageData = {
  message_id: string
  role: ChatRole
  content: string | null
  generation_status: ChatGenerationStatus
  created_at: string
  citations?: ChatCitationItem[] | null
}

export type ChatMessageListResponse = {
  data: {
    session_id: string
    messages: ChatMessageData[]
  }
}

export type SendChatMessageResponse = {
  data: {
    user_message_id: string
    assistant_message_id: string
    session_id: string
    generation_status: ChatGenerationStatus
    content: string | null
    model_name: string | null
    prompt_version: string | null
    created_at: string
    completed_at: string | null
    citations?: ChatCitationItem[] | null
  }
}

export async function createGeneralChatSession(): Promise<ChatSessionResponse> {
  return apiRequest<ChatSessionResponse>(
    '/api/v1/chat-sessions',
    { method: 'POST' },
  )
}

export async function getLatestGeneralChatSession(): Promise<ChatSessionResponse> {
  return apiRequest<ChatSessionResponse>(
    '/api/v1/chat-sessions/latest',
  )
}

export async function createChatSession(
  prescriptionId: string,
): Promise<ChatSessionResponse> {
  return apiRequest<ChatSessionResponse>(
    `/api/v1/prescriptions/${prescriptionId}/chat-sessions`,
    { method: 'POST' },
  )
}

export async function getChatSessionForPrescription(
  prescriptionId: string,
): Promise<ChatSessionResponse> {
  return apiRequest<ChatSessionResponse>(
    `/api/v1/prescriptions/${prescriptionId}/chat-session`,
  )
}

export async function getChatMessages(
  sessionId: string,
): Promise<ChatMessageListResponse> {
  return apiRequest<ChatMessageListResponse>(
    `/api/v1/chat-sessions/${sessionId}/messages`,
  )
}

export async function sendChatMessage(
  sessionId: string,
  content: string,
): Promise<SendChatMessageResponse> {
  return apiRequest<SendChatMessageResponse>(
    `/api/v1/chat-sessions/${sessionId}/messages`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ content }),
    },
  )
}
