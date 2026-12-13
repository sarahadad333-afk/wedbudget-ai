---
title: WedBudget AI
emoji: 💍
colorFrom: pink
colorTo: blue
sdk: gradio
sdk_version: 6.33.0
app_file: app.py
pinned: false
---

# 💍 WedBudget AI

סוכן מבוסס מודל שפה שעוזר לזוג שמתחתן להחליט על הצעת מחיר מספק:
**"קיבלנו הצעה מספק. לסגור איתו, או שיש אפשרות טובה יותר?"**

הסוכן בודק את יתרת התקציב בקטגוריה, מדרג את הספקים החלופיים לפי כלל קבוע, מחשב את ההשפעה של ההצעה על התקציב,
וממליץ על 3 הספקים הטובים ביותר. רישום הוצאה מתבצע רק אחרי לחיצה על "אשר".

**חברות הקבוצה:** Sarah Hadad, Talia Plotnitzky
**הרעיון הקרוב בנספח א':** פרויקט 8, הערכת ספקים ("רעיון משלנו" באותו שלד, עם שכבת תקציב).

> בשכבה החינמית של Hugging Face Spaces האפליקציה "נרדמת" אחרי זמן בלי שימוש, והטעינה הראשונה יכולה לקחת עשרות שניות.

## הכלים

| כלי | מקבל | מחזיר |
|---|---|---|
| `get_budget_status` | `category?` | מתוכנן, הוצא, יתרה, דגל חריגה וספק חתום, לכל קטגוריה וסה"כ |
| `rank_vendors` | `category, region?, max_price?, guests?, top_k=3, quote_vendor_name?` (המשקלים מגיעים מהמחוון) | 3 המובילים עם ציון מחיר, ציון איכות (וילסון) וציון כולל, דגל `low_confidence`, ספקים שנפסלו עם סיבה |
| `calculate_budget_impact` | `category, price` | יתרה אחרי, חריגה בש"ח ובאחוזים, יתרה כוללת |
| `record_expense_decision` | `category, vendor_id, final_price` | אישור שהשורה נכתבה ל-`expenses.csv` (רק אחרי "אשר") |

**כלל הדירוג:** סינון (קטגוריה, אזור, מחיר כולל ≤ `max_price`), ואז
`ציון = w_price × (המחיר הזול ביותר / מחיר הספק) + w_quality × (החסם התחתון של רווח וילסון 95% על positive_reviews/review_count)`.
ברירת מחדל 0.5/0.5. שוויון: יותר ביקורות, ואז `vendor_id`. פחות מ-10 ביקורות = `low_confidence`.

## הנתונים

סינתטיים, נוצרים ב-`data/generate.py` עם `seed=42`: 12 קטגוריות (תקציב כולל 165,500 ₪), 113 ספקים, 6 הוצאות קיימות.
מקרים שהוכנסו בכוונה: ספק עם 3 ביקורות בלבד, ספק זול עם מעט ביקורות חיוביות, אולם שכבר בחריגה וצלם שכבר חתום,
אין מגנטים בדרום, קייטרינג לפי מנה, שני ספקים עם שם כמעט זהה, וספק שהמחיר שלו בדיוק על גבול `max_price`.
הפירוט בראש `data/generate.py`.

## התקנה והרצה מקומית

```bash
python -m venv .venv
source .venv/bin/activate          # ב-Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # ומלאו את המפתחות בקובץ .env
python data/generate.py            # יוצר את הנתונים (וגם מאפס הוצאות שנרשמו מהאפליקציה)
python app.py                      # http://127.0.0.1:7860
```

בדיקות (בלי מפתח API, עם מודל מזויף):

```bash
python -m pytest -q
```

## משתני סביבה

| משתנה | חובה | תיאור |
|---|---|---|
| `GEMINI_API_KEY` | לבחירת Gemini | מפתח מ-Google AI Studio |
| `GROQ_API_KEY` | לבחירת Qwen | מפתח מ-Groq Console |
| `GEMINI_MODEL` | לא | דריסה של שם המודל (ברירת מחדל `gemini-3.8-flash`) |
| `GROQ_MODEL` | לא | דריסה של שם המודל (ברירת מחדל `qwen/qwen3.8-27b`) |

המפתחות נקראים רק ממשתני סביבה. מקומית מקובץ `.env` (שנמצא ב-`.gitignore`), וב-Hugging Face Spaces מ-**Settings → Variables and secrets**.

## המודלים

שני הספקים חושפים API תואם OpenAI, ולכן הסוכן משתמש באותו לקוח לשניהם. החלפת מודל היא שינוי ב-`config.py`
(או במשתנה סביבה), לא בקוד. שמות המודלים נבדקו ב-13.12.2026.

| מודל | ספק | הערה |
|---|---|---|
| `gemini-3.8-flash` | Google AI Studio | יציב, תומך ב-function calling |
| `qwen/qwen3.8-27b` | Groq | Preview; Llama כבר לא זמין במפתח חינמי של Groq |

## הערכה (Evaluation)

סט של 33 שאלות ב-`evaluation/cases.py`: 12 רגילות, 11 מקרי קצה, ו-10 שבהן הסוכן צריך לסרב, לבקש הבהרה או לעצור לאישור.
לכל שאלה יש תשובה צפויה שנבדקת בקוד בפונקציה `is_correct` (אילו כלים הופעלו ועם אילו ארגומנטים, האם 3 הספקים המובילים
מופיעים, האם המספר הנכון מופיע, ושלא הומצא ספק). הערכים הצפויים מחושבים מהכלים עצמם, לא נכתבו ביד.

```bash
python evaluation/run_eval.py                  # שני המודלים
python evaluation/run_eval.py --models gemini  # מודל אחד
```

הסקריפט מחשב הצלחה c/R ורווח וילסון 95%, בסך הכל ולפי סוג שאלה, ושומר את התוצאות ב-`evaluation/results/`.
יש המתנה בין שאלות וניסיון חוזר אחרי שגיאת 429, כדי לעמוד במגבלות השכבה החינמית.

## פריסה ל-Hugging Face Spaces

1. יוצרים Space חדש מסוג Gradio.
2. מעלים את הקבצים (או מחברים את הריפו). ה-YAML בראש הקובץ הזה מגדיר ל-Spaces את `app.py`.
3. ב-Settings → Variables and secrets מוסיפים `GEMINI_API_KEY` ו-`GROQ_API_KEY` כ-Secrets.

שימו לב: ב-Spaces הדיסק לא נשמר בין הפעלות, אז הוצאות שנרשמו מהאפליקציה מתאפסות כשה-Space מתחיל מחדש.

## מבנה הריפו

```
app.py            ממשק Gradio (RTL, כפתורי דוגמה, טבלאות, גרף, אישור, בחירת מודל)
agent.py          לולאת הסוכן, טיפול בשגיאות, אישור פעולת כתיבה
tools.py          4 הכלים + סכמות JSON
config.py         הגדרות המודלים
prompts.py        system prompt
data/generate.py  יצירת הנתונים (seed קבוע)
tests/            בדיקות לכלים, ללולאה ולסט ההערכה
evaluation/       סט ההערכה, סקריפט ההרצה ותוצאות
CLAUDE.md         הנחיות לכלי ה-AI
```
