import { isGatewayConfigured } from "@/lib/api/gatewayUrl";

/** Speech and report helpers share the chatbot's shared address (read at run time). */
export const isSpeechConfigured = isGatewayConfigured;

/** Legacy shared key (optional); stateless hosts check the resident's login instead. */
export function speechKey(): string {
  const ragUrl = process.env.EXPO_PUBLIC_RAG_API_URL?.trim();
  return (ragUrl ? process.env.EXPO_PUBLIC_RAG_API_KEY : process.env.EXPO_PUBLIC_WHISPER_API_KEY)?.trim() || "";
}
