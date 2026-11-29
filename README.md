# VYRA — Voice-First Business Assistant for India's Small Retailers

VYRA is an AI-native, hands-free voice assistant built for Indian kirana stores, tea stalls, and micro-retailers. It converts natural, code-mixed Hinglish speech into structured business actions: **credit sales (*udhaar*)**, **cash sales**, **daily expenses**, **supplier restock orders**, and **approval-gated WhatsApp UPI reminders**.

## Quick Start (One Command, No Secret Keys Required)

VYRA starts and runs 100% locally out of the box—no `.env` file or external API keys are needed.

```bash
docker compose up --build
```

Then open **http://localhost:3000** in your browser.

### Local Development (Without Docker)

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 3000
```

## Key Features Implemented

1. **Multi-Intent Hinglish & Indian Retail NLP (`app/nlp_engine.py`)**
   - Understands code-mixed commands such as:
     *"Ramesh bhaiya ka ₹180 udhaar likho – 2 kilo aata aur ek chai patti. Tata Namak ke 20 packet kal ke liye order mein add kar do."*
   - Normalizes spoken Indian numbers (`dedh sau` -> ₹150, `dhai sau` -> ₹250, `paanch sau` -> ₹500) and phonetic retail variants (`atta/aata`, `namak/salt`, `chai patti`).
2. **Counter Safety & Ambiguity Resolution**
   - Detects ambiguous customer names (e.g., *"Ramesh"* matching both *Ramesh Sharma* and *Ramesh Verma*) or missing rupee amounts and asks for verbal/tap confirmation before committing financial records.
   - Includes a **5-second Undo** on every voice batch.
   - **Discreet Counter Mode**: Mutes/hides spoken customer names and rupee amounts when shoppers are nearby, using visual + haptic feedback instead.
3. **Approval-Gated External Actions**
   - Supplier restock orders and WhatsApp UPI payment reminders are staged as `Pending Approval` and never sent without explicit user confirmation.
4. **Live Mic + Zero-Mic Demo Presets**
   - Supports live browser speech recognition (Web Speech API `hi-IN` / `en-IN`) plus one-click voice command presets so judges can test every workflow even without a microphone.

## Project Structure

- `app/main.py` — FastAPI server & REST endpoints
- `app/nlp_engine.py` — Hinglish multi-intent parser, Indian number & retail normalizer
- `app/storage.py` — Persistent JSON ledger, restock queue, undo & approvals
- `static/` — Mobile-first PWA frontend (`index.html`, `styles.css`, `app.js`)
- `tests/test_vyra.py` — Automated unit & API test suite
- `docker-compose.yml` & `Dockerfile` — Single-command containerized deployment
