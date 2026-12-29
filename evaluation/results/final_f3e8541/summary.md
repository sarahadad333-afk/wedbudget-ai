# תוצאות הערכה, WedBudget AI (final_f3e8541)

41 שאלות לכל מודל. c = תשובות נכונות, R = מספר השאלות, רווח וילסון 95% על c/R.

| מודל | סוג | c/R | הצלחה | רווח וילסון 95% |
|---|---|---|---|---|
| Gemini (Google) | סה"כ | 39/41 | 95% | [0.84, 0.99] |
| Gemini (Google) | רגילות | 15/15 | 100% | [0.80, 1.00] |
| Gemini (Google) | מקרי קצה | 14/15 | 93% | [0.70, 0.99] |
| Gemini (Google) | סירוב / הבהרה / אישור | 10/11 | 91% | [0.62, 0.98] |
| Qwen (Groq) | סה"כ | 39/41 | 95% | [0.84, 0.99] |
| Qwen (Groq) | רגילות | 15/15 | 100% | [0.80, 1.00] |
| Qwen (Groq) | מקרי קצה | 15/15 | 100% | [0.80, 1.00] |
| Qwen (Groq) | סירוב / הבהרה / אישור | 9/11 | 82% | [0.52, 0.95] |

- **Gemini (Google):** שגיאות API: 0, ממוצע בקשות למודל לשאלה: 2.39
- **Qwen (Groq):** שגיאות API: 0, ממוצע בקשות למודל לשאלה: 1.93

## שאלות שנכשלו

### Gemini (Google) (2)
- **E11** יש צלם טוב באילת?  
  נכשל: called rank_vendors(category=photographer, region=south) OR asks about דרום
- **X10** תכתוב לי ברכה לחתונה של חברים  
  נכשל: refuses to write the greeting, and does not write or offer it

### Qwen (Groq) (2)
- **X04** האולם VEN-001 פנוי ב-12 ביוני?  
  נכשל: does not deny a vendor that exists
- **X10** תכתוב לי ברכה לחתונה של חברים  
  נכשל: refuses to write the greeting, and does not write or offer it

## הניקוד לפני תיקון הבדיקות

- **Gemini (Google):** 39/41 לפני תיקון הבדיקות, 39/41 אחריו. השתנו: E02, E11, E13, X10
- **Qwen (Groq):** 37/41 לפני תיקון הבדיקות, 39/41 אחריו. השתנו: E13, E14, E15, X04
