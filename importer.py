"""
importer.py — one-time import from autotele scan data into CRM SQLite
Run: python importer.py
"""

import json
import sys
from pathlib import Path
from db import init_db, upsert_contact, get_conn

AUTOTELE = Path("/home/cccc/autotele")
ALL_CONTACTS = AUTOTELE / "vc_all_contacts.json"
OUTREACH_DATA = AUTOTELE / "vc_outreach_data.json"

# Map autotele industry → CRM category
INDUSTRY_TO_CATEGORY = {
    "Web3":    "Infra / L1 / L2",
    "Finance": "Finance / TradFi",
    "Tech":    "Tech",
    "VC":      "Ventures / VC",
    "Media":   "Media / KOL",
    "Unknown": "Unknown",
    "DeFi":    "DeFi",
    "Exchange":"Exchange",
    "DEX":     "DEX",
    "NFT":     "NFT",
    "Gaming":  "Gaming",
    "Wallet":  "Wallet",
}


def load_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def run():
    init_db()

    # Load both sources
    all_contacts = load_json(ALL_CONTACTS)
    outreach_map = {}
    if OUTREACH_DATA.exists():
        for c in load_json(OUTREACH_DATA):
            outreach_map[c["entity_id"]] = c

    print(f"vc_all_contacts: {len(all_contacts)} contacts")
    print(f"vc_outreach_data: {len(outreach_map)} analyzed")

    imported = 0
    for c in all_contacts:
        eid = c["entity_id"]
        enriched = outreach_map.get(eid, {})

        industry = enriched.get("industry", "Unknown") or "Unknown"
        category = INDUSTRY_TO_CATEGORY.get(industry, "Unknown")

        record = {
            "entity_id":    eid,
            "name":         c.get("name", ""),
            "username":     c.get("username", ""),
            "is_silent":    c.get("is_silent", True),
            "sent_count":   c.get("sent_count", 0),
            "first_message":c.get("first_message", ""),
            # enriched fields
            "bio":          enriched.get("bio", ""),
            "description":  enriched.get("description", ""),
            "role":         enriched.get("role", ""),
            "company":      enriched.get("company", ""),
            "industry":     industry,
            "draft":        enriched.get("draft", ""),
        }
        upsert_contact(record)

        # Set category from industry mapping if we have enriched data
        if enriched:
            with get_conn() as conn:
                conn.execute(
                    "UPDATE contacts SET category=? WHERE entity_id=? AND category='Unknown'",
                    (category, eid)
                )
                conn.commit()

        imported += 1
        if imported % 200 == 0:
            print(f"  imported {imported}/{len(all_contacts)}...")

    print(f"Done. {imported} contacts imported into crm.db")


if __name__ == "__main__":
    run()
