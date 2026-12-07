# PizzaDesk

Pizza shop owners register their own account, enter shop details and edit their private shop profile. An unfinished profile resumes after sign-in. Account and profile data are stored locally in SQLite under data/. Set PIZZA_DATABASE to an absolute path to choose another location.

## Local launch

From E:\Watsap\shopchat run:

```powershell
python -m pip install -r requirements.txt
.\start.ps1
```

Open http://127.0.0.1:8010. Each account owns one pizza shop profile. Shop contact numbers accept Pakistani mobile format or a full international number. The session cookie expires after 24 hours. For deployment behind HTTPS set COOKIE_SECURE=1.

Pizza photograph supplied via Unsplash (image identifier photo-1513104890138-7c749659a591).


## Menu photos, FAQs and website chat

After signing in, open Menu photos to upload menu pages in display order. Customers asking for the menu receive every current photo. Review the transcription against the image, correct any mistakes and save the approved text. The answer service reads only approved text. To replace a page, remove the old image and upload the replacement.

Add your own FAQs under Shop FAQs before asking for suggestions. Choose a suggested question, write the answer and save it. Open customer chat opens that shop's customer-facing website link. Each browser conversation uses its own private cookie. Unanswered questions create a persistent Inbox entry with an acknowledgment in the chat. The owner can reply once and optionally save that reply as an FAQ. Both pages check for updates every four seconds while visible. An open profile displays the notification badge; offline owners see pending questions at the next sign-in.

For Gemini vision, bilingual semantic matching and generated FAQ suggestions, set GEMINI_API_KEY in a file named .env in the project directory and restart the server. GEMINI_MODEL defaults to gemini-2.5-flash and can be overridden. With no key, the system uses installed Tesseract OCR, exact FAQs, a small set of bilingual question equivalents, explicit single-price menu lines, and starter suggestions. Unsupported questions go to the owner. Images and text sent to Gemini use the configured server-side account. Menu photos are customer-visible; email addresses and private inbox entries are not published.

## DeepSeek demo

Open the local .env file next to app.py and fill DEEPSEEK_API_KEY. The default DEEPSEEK_MODEL is deepseek-flash. Save the file and reopen Agent activity. The backend reads the key for each request. The owner dashboard shows the configured mode; the record for an individual question shows the tools actually called, the result, and any provider error. A configured key still needs valid API access and credit.

With DeepSeek configured, every new customer question goes through a model-driven tool loop. Available tools read the current shop's FAQs, approved menu and profile, send menu photos, answer from a retrieved record, or escalate to the manager. The application validates tool arguments and limits the loop to five steps. A manager-approved reusable reply updates the shop's FAQ memory in SQLite. The owner can also use DeepSeek for FAQ suggestions and image transcription. Owner review controls what the agent can use.

Demo: start with an unanswered policy such as Friday pickup after midnight. Ask it in customer chat, open Agent activity, reply from Inbox with the reusable FAQ checkbox selected, then ask the same policy in different words. Reopen Agent activity to inspect the new lookup and response. Verify the recorded provider and actions for each turn.

## Roman Urdu FAQ retrieval

Before calling the chat agent, the backend checks the current shop for an exact approved question, then compares locally generated sparse vectors with cosine similarity. Vectors use Roman Urdu spelling variants, pizza-shop vocabulary and character trigrams. Content terms must agree, with an ambiguity guard. This is a domain-specific encoder, not a pretrained language model. SQLite stores the question vectors alongside the approved FAQs. Existing FAQs are indexed at startup and edits are indexed in the same transaction. Agent activity identifies local matches. Store approved replies in Roman Urdu; they are delivered verbatim.
