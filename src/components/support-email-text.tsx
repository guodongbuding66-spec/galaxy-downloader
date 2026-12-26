import { FEEDBACK_CONFIG } from "@/lib/feedback-config"

// Keep the address itself unchanged while allowing a natural break on narrow displays.
export function SupportEmailText() {
    const email = FEEDBACK_CONFIG.supportEmail
    const at = email.lastIndexOf("@")
    if (at < 1) return <>{email}</>
    return <>{email.slice(0, at)}<wbr />{email.slice(at)}</>
}
