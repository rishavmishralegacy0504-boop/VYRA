"""FastAPI Application Server for VYRA Voice-First Business Assistant."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.nlp_engine import ParsedAction, analyze_transcript
from app.storage import VyraStore

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

app = FastAPI(
    title="VYRA - Voice-First Business Assistant",
    description="AI-native hands-free assistant for Indian kirana stores and micro-retailers.",
    version="1.0.0",
)

store = VyraStore()


class VoiceRequest(BaseModel):
    transcript: str
    discreet_mode: bool = False
    lang: str = "hi-IN"


class ClarifyRequest(BaseModel):
    intent: str = Field(..., min_length=1)
    customer_id: Optional[str] = None
    customer_name: Optional[str] = None
    amount_inr: int = Field(..., gt=0)
    items: List[str] = []
    expense_label: Optional[str] = None
    discreet_mode: bool = False


def _engine_status() -> Dict[str, Any]:
    has_openai = bool(
        os.getenv("OPENAI_API_KEY")
        and not os.getenv("OPENAI_API_KEY", "").startswith("your_optional")
    )
    has_gemini = bool(
        os.getenv("GEMINI_API_KEY")
        and not os.getenv("GEMINI_API_KEY", "").startswith("your_optional")
    )
    return {
        "local_nlp_ready": True,
        "external_llm_key_set": has_openai or has_gemini,
        "mode_label": (
            "Hybrid AI (External Key Active)"
            if (has_openai or has_gemini)
            else "Local Hinglish AI Engine Active (No API Key Needed)"
        ),
    }


@app.get("/health")
def health() -> Dict[str, str]:
    return {"status": "ok", "service": "vyra-voice-assistant"}


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/state")
def get_state() -> Dict[str, Any]:
    state = store.get_state()
    state["engine"] = _engine_status()
    return state


@app.post("/api/voice")
def process_voice(req: VoiceRequest) -> Dict[str, Any]:
    transcript = req.transcript.strip()
    if not transcript:
        return {
            "status": "unclear",
            "spoken_reply": "Awaaz saaf nahi aayi, ek baar phir boliye.",
            "actions_taken": [],
            "clarification": None,
            "state": get_state(),
        }

    parsed_actions: List[ParsedAction] = analyze_transcript(transcript)
    if all(a.intent == "unclear" for a in parsed_actions):
        return {
            "status": "unclear",
            "spoken_reply": "Awaaz saaf nahi aayi, ek baar phir boliye.",
            "actions_taken": [],
            "clarification": None,
            "state": get_state(),
        }

    batch_id = f"batch_{uuid.uuid4().hex[:8]}"
    store.save_snapshot(batch_id)

    actions_taken: List[Dict[str, Any]] = []
    reply_parts: List[str] = []
    clarification: Optional[Dict[str, Any]] = None

    for act in parsed_actions:
        if act.intent == "udhaar":
            matches = store.match_customers(act.customer_query or "") if act.customer_query else []

            if len(matches) > 1 or not act.amount_inr or act.amount_inr <= 0 or not act.customer_query:
                valid_amount = act.amount_inr if (act.amount_inr and act.amount_inr > 0) else None
                clarification = {
                    "intent": "udhaar",
                    "reason": (
                        "multiple_customers"
                        if len(matches) > 1
                        else ("missing_amount" if not valid_amount else "missing_customer")
                    ),
                    "prompt": (
                        f"Kaunse {act.customer_query} - {' ya '.join(m['name'] for m in matches[:2])}?"
                        if len(matches) > 1
                        else ("Kitne rupay likhun?" if not valid_amount else "Kis grahak ka udhaar likhna hai?")
                    ),
                    "candidates": [
                        {"id": m["id"], "name": m["name"], "balance_inr": m["balance_inr"]}
                        for m in matches
                    ],
                    "amount_inr": valid_amount,
                    "items": act.items,
                    "customer_query": act.customer_query,
                }
                spoken = clarification["prompt"]
                if req.discreet_mode and len(matches) > 1:
                    spoken = "Ek se zyada naam mile hain. Screen par customer chunein."
                return {
                    "status": "needs_clarification",
                    "batch_id": batch_id,
                    "spoken_reply": spoken,
                    "actions_taken": actions_taken,
                    "clarification": clarification,
                    "state": get_state(),
                }

            if len(matches) == 1:
                tx = store.add_udhaar(
                    customer_id=matches[0]["id"],
                    amount_inr=act.amount_inr,
                    items=act.items,
                    batch_id=batch_id,
                    confidence=act.confidence,
                )
                actions_taken.append({"kind": "udhaar", "record": tx})
                if req.discreet_mode:
                    reply_parts.append("Udhaar entry save ho gayi.")
                else:
                    first_name = matches[0]["name"].split()[0]
                    reply_parts.append(f"{first_name} ka ₹{act.amount_inr} udhaar save ho gaya.")
            else:
                tx = store.create_customer_and_udhaar(
                    name=act.customer_query or "New Customer",
                    amount_inr=act.amount_inr,
                    items=act.items,
                    batch_id=batch_id,
                    confidence=act.confidence,
                )
                actions_taken.append({"kind": "udhaar", "record": tx})
                if req.discreet_mode:
                    reply_parts.append("Naye grahak ki udhaar entry save ho gayi.")
                else:
                    reply_parts.append(f"{act.customer_query} ka ₹{act.amount_inr} udhaar save ho gaya.")

        elif act.intent == "restock":
            entry = store.add_restock(
                item_name=act.restock_item or "Kirana Stock",
                qty=act.restock_qty or 10,
                unit=act.restock_unit,
                batch_id=batch_id,
            )
            actions_taken.append({"kind": "restock", "record": entry})
            short_item = (act.restock_item or "Item").split("(")[0].strip()
            reply_parts.append(f"{short_item} ke {act.restock_qty} {act.restock_unit} order list mein add hain.")

        elif act.intent == "cash_sale":
            if not act.amount_inr or act.amount_inr <= 0:
                clarification = {
                    "intent": "cash_sale",
                    "reason": "missing_amount",
                    "prompt": "Cash sale ke kitne rupay likhun?",
                    "candidates": [],
                    "amount_inr": None,
                    "items": act.items,
                }
                return {
                    "status": "needs_clarification",
                    "batch_id": batch_id,
                    "spoken_reply": clarification["prompt"],
                    "actions_taken": actions_taken,
                    "clarification": clarification,
                    "state": get_state(),
                }
            tx = store.add_cash_sale(
                amount_inr=act.amount_inr,
                items=act.items,
                batch_id=batch_id,
                confidence=act.confidence,
            )
            actions_taken.append({"kind": "cash_sale", "record": tx})
            reply_parts.append(
                "Cash sale save ho gayi." if req.discreet_mode else f"₹{act.amount_inr} cash sale save ho gayi."
            )

        elif act.intent == "expense":
            if not act.amount_inr or act.amount_inr <= 0:
                clarification = {
                    "intent": "expense",
                    "reason": "missing_amount",
                    "prompt": "Kharcha kitne rupay ka hua?",
                    "candidates": [],
                    "amount_inr": None,
                    "items": [],
                    "expense_label": act.expense_label or "Shop Expense",
                }
                return {
                    "status": "needs_clarification",
                    "batch_id": batch_id,
                    "spoken_reply": clarification["prompt"],
                    "actions_taken": actions_taken,
                    "clarification": clarification,
                    "state": get_state(),
                }
            tx = store.add_expense(
                amount_inr=act.amount_inr,
                label=act.expense_label or "Shop Expense",
                batch_id=batch_id,
                confidence=act.confidence,
            )
            actions_taken.append({"kind": "expense", "record": tx})
            reply_parts.append(
                "Kharcha entry save ho gayi."
                if req.discreet_mode
                else f"₹{act.amount_inr} {act.expense_label} kharcha save ho gaya."
            )

        elif act.intent == "daily_summary":
            cur = store.get_state()["summary"]
            actions_taken.append({"kind": "daily_summary", "record": cur})
            if req.discreet_mode:
                reply_parts.append("Aaj ka hisaab aur pending reminders screen par taiyaar hain.")
            else:
                reply_parts.append(
                    f"Aaj ki kul bikri ₹{cur['today_sales_inr']}, kharcha ₹{cur['today_expenses_inr']}, "
                    f"aur kul baaki udhaar ₹{cur['total_udhaar_inr']} hai."
                )

        elif act.intent == "approve_pending":
            res = store.approve_all_pending()
            actions_taken.append({"kind": "approve_pending", "record": res})
            reply_parts.append(f"{res['approved_restocks']} pending restock orders approve ho gaye.")

    return {
        "status": "ok",
        "batch_id": batch_id,
        "spoken_reply": " ".join(reply_parts) or "Entry save ho gayi.",
        "actions_taken": actions_taken,
        "clarification": None,
        "state": get_state(),
    }


@app.post("/api/clarify")
def resolve_clarification(req: ClarifyRequest) -> Dict[str, Any]:
    if req.intent not in ("udhaar", "cash_sale", "expense"):
        raise HTTPException(status_code=400, detail="Unsupported intent for clarification")

    batch_id = f"batch_{uuid.uuid4().hex[:8]}"
    store.save_snapshot(batch_id)

    if req.intent == "udhaar":
        if req.customer_id:
            try:
                tx = store.add_udhaar(req.customer_id, req.amount_inr, req.items, batch_id)
            except ValueError as exc:
                store.undo_batch(batch_id)
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        else:
            clean_name = (req.customer_name or "").strip() or "Customer"
            tx = store.create_customer_and_udhaar(clean_name, req.amount_inr, req.items, batch_id)
        reply = (
            "Udhaar entry confirm aur save ho gayi."
            if req.discreet_mode
            else f"{tx['customer_name']} ka ₹{req.amount_inr} udhaar save ho gaya."
        )
    elif req.intent == "cash_sale":
        tx = store.add_cash_sale(req.amount_inr, req.items, batch_id)
        reply = "Cash sale save ho gayi." if req.discreet_mode else f"₹{req.amount_inr} cash sale save ho gayi."
    else:
        tx = store.add_expense(req.amount_inr, req.expense_label or "Shop Expense", batch_id)
        reply = "Kharcha save ho gaya." if req.discreet_mode else f"₹{req.amount_inr} kharcha save ho gaya."

    return {
        "status": "ok",
        "batch_id": batch_id,
        "spoken_reply": reply,
        "actions_taken": [{"kind": req.intent, "record": tx}],
        "state": get_state(),
    }


@app.post("/api/undo/{batch_id}")
def undo_batch(batch_id: str) -> Dict[str, Any]:
    ok = store.undo_batch(batch_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Undo snapshot expired or not found")
    return {"status": "undone", "state": get_state()}


@app.post("/api/restock/{item_id}/approve")
def approve_restock_item(item_id: str) -> Dict[str, Any]:
    item = store.approve_restock(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="Restock item not found")
    return {"status": "approved", "item": item, "state": get_state()}


@app.post("/api/reminders/{customer_id}/send")
def send_reminder(customer_id: str) -> Dict[str, Any]:
    rec = store.send_upi_reminder(customer_id)
    if not rec:
        raise HTTPException(status_code=404, detail="Customer not found")
    return {"status": "sent", "reminder": rec, "state": get_state()}


@app.post("/api/reset")
def reset_demo() -> Dict[str, Any]:
    state = store.reset_demo()
    state["engine"] = _engine_status()
    return {"status": "reset", "state": state}


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
