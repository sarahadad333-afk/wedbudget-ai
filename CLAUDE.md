# CLAUDE.md - הנחיות לכלי ה-AI בפרויקט WedBudget AI

## מה הפרויקט
סוכן LLM אחד שעוזר לזוג שמתחתן לבדוק הצעת מחיר מספק מול התקציב, ולהמליץ על 3 הספקים הטובים ביותר.
ממשק Gradio בעברית (RTL). פרויקט גמר בקורס Vibe Coding.

## מבנה
- `app.py` - ממשק Gradio בלבד (תצוגה, כפתורים, טבלאות, גרף). בלי לוגיקה עסקית.
- `agent.py` - לולאת הסוכן, טיפול בשגיאות API, ואישור פעולת כתיבה.
- `tools.py` - 4 הכלים + סכמות JSON. כל חישוב נעשה כאן.
- `db.py` - בסיס הנתונים (SQLite): הסכמה עם האילוצים, `connect_readonly`, `connect_write`.
- `config.py` - הגדרות המודלים (ספק, שם מודל, base_url, שם משתנה המפתח).
- `prompts.py` - ה-system prompt. אותו prompt לכל המודלים.
- `data/generate.py` - יוצר את קבצי ה-CSV (נתוני הזרע) עם seed קבוע ומקרים מכוונים, ובונה מחדש את `data/wedbudget.db`.
- `docs/index.html` - דף הנחיתה ל-GitHub Pages (סטטי).
- `tests/` - בדיקות pytest שרצות בלי מפתח API (מודל מזויף).

## כללים (חובה)
1. **מפתחות API רק ממשתני סביבה** (`os.getenv`). אף פעם לא לכתוב מפתח בקוד, בטסט או ב-commit.
2. **כל כלי הוא פונקציה דטרמיניסטית שמחזירה dict/JSON.** בשגיאה מחזירים `{"error": "..."}`, לא זורקים חריגה.
3. **כל חישוב בכלי, לא במודל.** אם צריך מספר חדש בתשובה, מוסיפים אותו לפלט של כלי.
4. **לא יותר מ-4 כלים.** לא מוסיפים כלי חמישי.
5. **`record_expense_decision` לא רץ מתוך לולאת הסוכן.** הלולאה מחזירה `pending_action`, והממשק מריץ את הכלי רק אחרי לחיצה על "אשר".
6. **החלפת מודל = שינוי ב-`config.py` או במשתנה סביבה.** לא כותבים קוד שתלוי בספק מסוים מחוץ ל-`config.py` ו-`make_client`.
7. **המשתמש לא רואה traceback.** כל שגיאה מתורגמת להודעה בעברית ב-`friendly_api_error`; הפרטים רק בלוג.
8. **הממשק כולו בעברית ומימין לשמאל.** ערכי הכלים (קטגוריות, אזורים) באנגלית, והממשק מתרגם עם `CATEGORY_HE` / `REGION_HE`.
9. **שינוי בנתונים רק דרך `data/generate.py`**, לא עריכה ידנית של ה-CSV. אם משנים, מעדכנים את רשימת המקרים המכוונים בראש הקובץ ואת הטסטים.
10. **שינוי ב-system prompt משפיע על ההערכה.** כל שינוי בו נכנס ב-PR נפרד עם הסבר.
11. **כלים שקוראים משתמשים רק ב-`tools._select` (חיבור קריאה בלבד).** רק `record_expense_decision` פותח `db.connect_write`.
12. **כל פעולה בממשק שנוגעת בהוצאות רצה בתוך `tools.visitor_data(...)`**, כדי שכל מבקר יקרא ויכתוב רק בבסיס הנתונים שלו. בלי זה הכלים עובדים מול `DATA_DIR` המשותף (טסטים, הערכה).
13. **בדיקה בסט ההערכה = כל הערכים הנכונים מופיעים ואף ערך שגוי לא מופיע.** הערך הצפוי מחושב מבסיס הנתונים בזמן הבדיקה, לא נכתב ביד.
14. **טסטים לכלים עם ערכים שחושבו ביד** ומקרי קצה (0, שלילי, טקסט, NaN). לא טסט שבודק רק "גדול מ-0".

## הנתונים (חשוב: אל תנחש שמות עמודות)
25 קטגוריות (החתונה והאירועים סביבה: אירוסין, חינה, מסיבת רווקות ועוד), 19 ספקים בכל קטגוריה.
הקטגוריות מוגדרות ב-`tools.CATEGORIES` וב-`data/generate.py`. קטגוריה חדשה מוסיפים בשניהם, וגם ב-`CATEGORY_HE`.
```
budget_plan(category PK, planned_amount INTEGER >0)
vendors(vendor_id PK, name, category FK, region IN (north,haifa,center,jerusalem,south), price REAL >0,
        price_type IN (fixed,per_guest), review_count INTEGER >=0, positive_reviews INTEGER 0..review_count, package_desc,
        avg_rating REAL 1..5, years_experience INTEGER >=0,
        style IN (classic,modern,boho,rustic,luxury,minimalist,mediterranean,not_relevant),   -- not_relevant: rabbi, transport
        kosher IN (none,regular,mehadrin,not_relevant), max_guests INTEGER >0 or NULL, deposit_pct INTEGER 0..100,
        cancellation IN (flexible,moderate,strict), includes, highlight)
expenses(expense_id PK, category FK, vendor_id FK or NULL, external_vendor TEXT or NULL (exactly one of the two),
         amount INTEGER >0, date TEXT, status IN (signed,deposit,paid,approved_by_user))
```
מקור האמת הוא `SCHEMA` ב-`db.py`. שינוי בסכמה מעדכנים גם כאן, ומעלים את `SCHEMA_VERSION`.

## לפני כל PR
- `python -m pytest -q` עובר.
- `python data/generate.py` לא משנה קבצים (אם שיניתם נתונים, ה-CSV החדשים נכנסים לאותו PR).
- אין `.env` או מפתח בשינויים (`git diff --cached`).
- הודעת commit שמסבירה מה ולמה, לא "update" או "fix".

## עבודה ב-git
- אף אחד לא עושה commit ישירות ל-main. branch לכל שינוי (`feature/...`, `fix/...`), PR עם תיאור, והשנייה עושה review.
