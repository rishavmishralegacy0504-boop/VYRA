"""Persistent JSON Store & Business Logic for VYRA.

Manages customers, udhaar ledgers, cash sales, expenses, supplier restock
queues, approval-gated WhatsApp UPI reminders, and 5-second undo batches.
"""

from __future__ import annotations

import json
import threading
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
STORE_PATH = DATA_DIR / "vyra_store.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def _default_state() -> Dict[str, Any]:
    return {
        "shop_name": "Sharma Kirana & General Store",
        "customers": [
            {
                "id": "cust_ramesh_sharma",
                "name": "Ramesh Sharma",
                "alias": "Ramesh Bhaiya",
                "phone": "+91 98765 43210",
                "balance_inr": 640,
            },
            {
                "id": "cust_ramesh_verma",
                "name": "Ramesh Verma",
                "alias": "Ramesh (Gali 4)",
                "phone": "+91 98111 22334",
                "balance_inr": 320,
            },
            {
                "id": "cust_sunita",
                "name": "Sunita Devi",
                "alias": "Sunita Ji",
                "phone": "+91 99220 11445",
                "balance_inr": 480,
            },
            {
                "id": "cust_mohan",
                "name": "Mohan Lal",
                "alias": "Mohan Bhaiya",
                "phone": "+91 97654 88990",
                "balance_inr": 210,
            },
        ],
        "transactions": [
            {
                "id": "tx_seed_1",
                "batch_id": "seed",
                "type": "cash_sale",
                "customer_id": None,
                "customer_name": "Walk-in Customer",
                "items": ["2 kg Basmati Chawal (Rice)", "1 Mustard/Cooking Oil"],
                "amount_inr": 420,
                "timestamp": "09:15",
                "confidence": 0.96,
                "via": "voice",
            },
            {
                "id": "tx_seed_2",
                "batch_id": "seed",
                "type": "udhaar",
                "customer_id": "cust_sunita",
                "customer_name": "Sunita Devi",
                "items": ["5 kg Aata (Wheat Flour)", "1 Cheeni (Sugar)"],
                "amount_inr": 280,
                "timestamp": "10:40",
                "confidence": 0.94,
                "via": "voice",
            },
            {
                "id": "tx_seed_3",
                "batch_id": "seed",
                "type": "expense",
                "customer_id": None,
                "customer_name": "Tea & Snacks",
                "items": ["Counter Staff Chai"],
                "amount_inr": 60,
                "timestamp": "11:30",
                "confidence": 0.95,
                "via": "voice",
            },
        ],
        "restock_queue": [
            {
                "id": "rst_seed_1",
                "batch_id": "seed",
                "item_name": "Amul Doodh (Milk)",
                "qty": 24,
                "unit": "packets",
                "status": "Pending Approval",
                "timestamp": "08:50",
            }
        ],
        "reminders_sent": [],
        "undo_snapshots": {},
    }


class VyraStore:
    """Thread-safe JSON-backed repository for VYRA."""

    def __init__(self, path: Path = STORE_PATH) -> None:
        self.path = path
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            self._write(_default_state())

    def _read(self) -> Dict[str, Any]:
        with self.path.open("r", encoding="utf-8") as f:
            return json.load(f)

    def _write(self, data: Dict[str, Any]) -> None:
        with self.path.open("w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)

    def get_state(self) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            return self._compute_view(data)

    def _compute_view(self, data: Dict[str, Any]) -> Dict[str, Any]:
        txs = data["transactions"]
        today_sales = sum(t["amount_inr"] for t in txs if t["type"] in ("cash_sale", "udhaar"))
        today_cash = sum(t["amount_inr"] for t in txs if t["type"] == "cash_sale")
        today_expenses = sum(t["amount_inr"] for t in txs if t["type"] == "expense")
        total_udhaar = sum(c["balance_inr"] for c in data["customers"])

        pending_reminders = [
            {
                "customer_id": c["id"],
                "customer_name": c["name"],
                "phone": c["phone"],
                "amount_inr": c["balance_inr"],
                "upi_draft": (
                    f"Namaste {c['name']}, aapka {data['shop_name']} par ₹{c['balance_inr']} "
                    f"udhaar baaki hai. Kripya UPI se payment kar dein. Dhanyavaad!"
                ),
            }
            for c in data["customers"]
            if c["balance_inr"] >= 300
        ]

        return {
            "shop_name": data["shop_name"],
            "summary": {
                "today_sales_inr": today_sales,
                "today_cash_inr": today_cash,
                "today_expenses_inr": today_expenses,
                "total_udhaar_inr": total_udhaar,
                "pending_restocks": sum(
                    1 for r in data["restock_queue"] if r["status"] == "Pending Approval"
                ),
            },
            "customers": data["customers"],
            "transactions": list(reversed(txs)),
            "restock_queue": list(reversed(data["restock_queue"])),
            "pending_reminders": pending_reminders,
            "reminders_sent": list(reversed(data.get("reminders_sent", []))),
        }

    def match_customers(self, query: str) -> List[Dict[str, Any]]:
        """Find matching customers by full name or alias (case-insensitive)."""
        q = query.strip().lower()
        with self._lock:
            data = self._read()
            exact_matches = [
                c
                for c in data["customers"]
                if c["name"].lower() == q or c.get("alias", "").lower() == q
            ]
            if exact_matches:
                return exact_matches
            return [
                c
                for c in data["customers"]
                if q in c["name"].lower() or q in c.get("alias", "").lower()
            ]

    def save_snapshot(self, batch_id: str) -> None:
        with self._lock:
            data = self._read()
            snaps = data.setdefault("undo_snapshots", {})
            # Keep only last 5 snapshots to keep JSON compact
            if len(snaps) >= 5:
                oldest = next(iter(snaps))
                del snaps[oldest]
            snaps[batch_id] = deepcopy(
                {
                    "customers": data["customers"],
                    "transactions": data["transactions"],
                    "restock_queue": data["restock_queue"],
                }
            )
            self._write(data)

    def undo_batch(self, batch_id: str) -> bool:
        with self._lock:
            data = self._read()
            snaps = data.get("undo_snapshots", {})
            if batch_id not in snaps:
                return False
            snap = snaps.pop(batch_id)
            data["customers"] = snap["customers"]
            data["transactions"] = snap["transactions"]
            data["restock_queue"] = snap["restock_queue"]
            self._write(data)
            return True

    def add_udhaar(
        self,
        customer_id: str,
        amount_inr: int,
        items: List[str],
        batch_id: str,
        confidence: float = 0.94,
    ) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            customer = next((c for c in data["customers"] if c["id"] == customer_id), None)
            if not customer:
                raise ValueError(f"Unknown customer_id: {customer_id}")
            customer["balance_inr"] += amount_inr
            tx = {
                "id": f"tx_{uuid.uuid4().hex[:8]}",
                "batch_id": batch_id,
                "type": "udhaar",
                "customer_id": customer["id"],
                "customer_name": customer["name"],
                "items": items or ["Kirana Items"],
                "amount_inr": amount_inr,
                "timestamp": datetime.now().strftime("%H:%M"),
                "confidence": confidence,
                "via": "voice",
            }
            data["transactions"].append(tx)
            self._write(data)
            return tx

    def create_customer_and_udhaar(
        self,
        name: str,
        amount_inr: int,
        items: List[str],
        batch_id: str,
        confidence: float = 0.9,
    ) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            cust = {
                "id": f"cust_{uuid.uuid4().hex[:6]}",
                "name": name,
                "alias": name,
                "phone": "+91 90000 00000",
                "balance_inr": amount_inr,
            }
            data["customers"].append(cust)
            tx = {
                "id": f"tx_{uuid.uuid4().hex[:8]}",
                "batch_id": batch_id,
                "type": "udhaar",
                "customer_id": cust["id"],
                "customer_name": cust["name"],
                "items": items or ["Kirana Items"],
                "amount_inr": amount_inr,
                "timestamp": datetime.now().strftime("%H:%M"),
                "confidence": confidence,
                "via": "voice",
            }
            data["transactions"].append(tx)
            self._write(data)
            return tx

    def add_cash_sale(
        self, amount_inr: int, items: List[str], batch_id: str, confidence: float = 0.92
    ) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            tx = {
                "id": f"tx_{uuid.uuid4().hex[:8]}",
                "batch_id": batch_id,
                "type": "cash_sale",
                "customer_id": None,
                "customer_name": "Cash Counter",
                "items": items or ["Counter Sale"],
                "amount_inr": amount_inr,
                "timestamp": datetime.now().strftime("%H:%M"),
                "confidence": confidence,
                "via": "voice",
            }
            data["transactions"].append(tx)
            self._write(data)
            return tx

    def add_expense(
        self, amount_inr: int, label: str, batch_id: str, confidence: float = 0.91
    ) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            tx = {
                "id": f"tx_{uuid.uuid4().hex[:8]}",
                "batch_id": batch_id,
                "type": "expense",
                "customer_id": None,
                "customer_name": label,
                "items": [label],
                "amount_inr": amount_inr,
                "timestamp": datetime.now().strftime("%H:%M"),
                "confidence": confidence,
                "via": "voice",
            }
            data["transactions"].append(tx)
            self._write(data)
            return tx

    def add_restock(
        self, item_name: str, qty: int, unit: str, batch_id: str
    ) -> Dict[str, Any]:
        with self._lock:
            data = self._read()
            entry = {
                "id": f"rst_{uuid.uuid4().hex[:8]}",
                "batch_id": batch_id,
                "item_name": item_name,
                "qty": qty,
                "unit": unit,
                "status": "Pending Approval",
                "timestamp": datetime.now().strftime("%H:%M"),
            }
            data["restock_queue"].append(entry)
            self._write(data)
            return entry

    def approve_restock(self, item_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read()
            for item in data["restock_queue"]:
                if item["id"] == item_id:
                    item["status"] = "Approved"
                    self._write(data)
                    return item
            return None

    def approve_all_pending(self) -> Dict[str, int]:
        with self._lock:
            data = self._read()
            approved_restocks = 0
            for item in data["restock_queue"]:
                if item["status"] == "Pending Approval":
                    item["status"] = "Approved"
                    approved_restocks += 1
            self._write(data)
            return {"approved_restocks": approved_restocks}

    def send_upi_reminder(self, customer_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            data = self._read()
            customer = next((c for c in data["customers"] if c["id"] == customer_id), None)
            if not customer:
                return None
            record = {
                "id": f"rem_{uuid.uuid4().hex[:6]}",
                "customer_id": customer["id"],
                "customer_name": customer["name"],
                "amount_inr": customer["balance_inr"],
                "timestamp": _now_iso(),
                "channel": "WhatsApp UPI",
            }
            data.setdefault("reminders_sent", []).append(record)
            self._write(data)
            return record

    def reset_demo(self) -> Dict[str, Any]:
        with self._lock:
            fresh = _default_state()
            self._write(fresh)
            return self._compute_view(fresh)
