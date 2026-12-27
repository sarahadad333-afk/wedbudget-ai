"""
הגדרות המודלים. החלפת מודל היא שינוי כאן (או במשתנה סביבה), לא בקוד של הסוכן.

שני הספקים חושפים API תואם OpenAI, ולכן הסוכן משתמש באותו לקוח (openai) לשניהם,
ורק base_url, שם המודל ומשתנה המפתח משתנים.

שמות המודלים נבדקו ב-13.12.2026 מול:
  https://ai.google.dev/gemini-api/docs/models
  https://console.groq.com/docs/models
Gemini: עברנו ב-20.12.2026 מ-gemini-3.8-flash ל-gemini-3.5-flash-lite, כי במפתח החינמי שלנו
ל-gemini-3.8-flash יש רק 20 בקשות ביום (בערך 10 שאלות לסוכן).
אפשר לדרוס את שם המודל עם משתנה סביבה (GEMINI_MODEL / GROQ_MODEL) בלי לגעת בקוד.
"""
import os

MODELS = {
    "Gemini (Google)": {
        "provider": "gemini",
        "model": os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
        "api_key_env": "GEMINI_API_KEY",
    },
    "Qwen (Groq)": {
        "provider": "groq",
        "model": os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b"),
        "base_url": "https://api.groq.com/openai/v1",
        "api_key_env": "GROQ_API_KEY",
        # the free key allows 1,000 output tokens per minute. Without a cap Groq guesses the length of the answer
        # and refuses the request (429) when the guess is higher, even if the answer itself is short
        "max_tokens": 700,
    },
}

DEFAULT_MODEL = "Gemini (Google)"

# הגבלות לולאת הסוכן
MAX_STEPS = 6          # כמה פעמים לכל היותר המודל יכול לבקש כלים בשאלה אחת
TEMPERATURE = 0.0      # תשובות יציבות ככל האפשר (חשוב גם להערכה)
REQUEST_TIMEOUT = 60   # שניות
