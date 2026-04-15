"""
telegram_client.py — Telethon integration for BD CRM
"""
import asyncio, json, os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

API_ID   = os.getenv("TG_API_ID", "")
API_HASH = os.getenv("TG_API_HASH", "")
SESSION  = os.getenv("TG_SESSION", str(Path(__file__).parent / "crm"))

_client     = None
_authorized = False
_sse_queues: list[asyncio.Queue] = []

_broadcast = {
    "running": False, "total": 0, "sent": 0,
    "failed": 0, "current": "", "cancelled": False, "log": [],
}


def is_configured() -> bool:
    return bool(API_ID and API_HASH)

def is_authorized() -> bool:
    return _authorized


async def start_client():
    global _client, _authorized
    if not is_configured():
        print("[TG] API credentials not set — messaging disabled.")
        return

    from telethon import TelegramClient, events
    _client = TelegramClient(SESSION, int(API_ID), API_HASH)
    await _client.connect()
    _authorized = await _client.is_user_authorized()

    if not _authorized:
        print("[TG] Not authorized. Run: python login.py")
        return

    @_client.on(events.NewMessage)
    async def _on_msg(event):
        from db import store_message, upsert_contact, upsert_group, get_group
        
        if event.is_private:
            sender = await event.get_sender()
            if not sender or getattr(sender, "bot", False):
                return
            eid = sender.id
            upsert_contact({
                "entity_id": eid,
                "name": (sender.first_name or "") + (" " + sender.last_name if getattr(sender,"last_name",None) else ""),
                "username": "@" + sender.username if getattr(sender,"username",None) else "",
                "is_silent": False,
            })
            store_message({
                "entity_id": eid, "msg_id": event.id,
                "text": event.text or "", "sender_me": int(event.out),
                "date": event.date.isoformat() if event.date else "",
            })
            await _push_sse("new_message", {
                "entity_id": eid,
                "name": sender.first_name or "",
                "text": (event.text or "")[:80],
            })
        elif event.is_group or event.is_channel:
            chat = await event.get_chat()
            eid = chat.id
            # Only store if we've already "discovered" or "joined" this group in the CRM
            # or if it's a new message in a group we might want to track.
            # To keep DB clean, we only update/store if it already exists or for specific monitored ones.
            # For now, let's upsert to keep it consistent with contact behavior.
            gtype = "channel" if event.is_channel else "group"
            upsert_group({
                "entity_id": eid,
                "name": chat.title or "",
                "username": "@" + chat.username if getattr(chat,"username",None) else "",
                "type": gtype,
            })
            store_message({
                "entity_id": eid, "msg_id": event.id,
                "text": event.text or "", "sender_me": int(event.out),
                "date": event.date.isoformat() if event.date else "",
            })
            await _push_sse("new_group_message", {
                "entity_id": eid,
                "name": chat.title or "",
                "text": (event.text or "")[:80],
            })

    print("[TG] Connected and authorized.")


# ── SSE ────────────────────────────────────────────────────────────────────────

async def _push_sse(event_type: str, data: dict):
    msg = f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode()
    for q in _sse_queues[:]:
        try:
            q.put_nowait(msg)
        except asyncio.QueueFull:
            pass

def add_sse_queue(q: asyncio.Queue):
    _sse_queues.append(q)

def remove_sse_queue(q: asyncio.Queue):
    try: _sse_queues.remove(q)
    except ValueError: pass


# ── Telegram ops ───────────────────────────────────────────────────────────────

async def fetch_messages(entity_id: int, limit: int = 40) -> list:
    if not _authorized or not _client:
        return []
    try:
        entity = await _client.get_entity(entity_id)
        msgs = []
        async for msg in _client.iter_messages(entity, limit=limit):
            msgs.append({
                "msg_id": msg.id,
                "text": msg.text or "",
                "sender_me": msg.out,
                "date": msg.date.isoformat() if msg.date else "",
                "has_media": bool(msg.media),
            })
        msgs.reverse()
        return msgs
    except Exception:
        return []


async def send_message(entity_id: int, text: str) -> dict:
    if not _authorized or not _client:
        return {"ok": False, "error": "Telegram not connected"}
    try:
        entity = await _client.get_entity(entity_id)
        sent = await _client.send_message(entity, text)
        from db import store_message
        store_message({
            "entity_id": entity_id, "msg_id": sent.id,
            "text": text, "sender_me": 1,
            "date": sent.date.isoformat() if sent.date else "",
        })
        return {"ok": True, "msg_id": sent.id}
    except Exception as e:
        return {"ok": False, "error": str(e)}


async def get_inbox(limit: int = 50) -> list:
    if not _authorized or not _client:
        return []
    items = []
    try:
        async for dialog in _client.iter_dialogs(limit=limit):
            if not dialog.is_user:
                continue
            if getattr(dialog.entity, "bot", False):
                continue
            items.append({
                "entity_id": dialog.entity.id,
                "name": dialog.name or "",
                "username": "@" + dialog.entity.username if getattr(dialog.entity,"username",None) else "",
                "last_text": (dialog.message.text or "")[:80] if dialog.message else "",
                "last_out": bool(dialog.message.out) if dialog.message else False,
                "unread": dialog.unread_count,
                "date": dialog.date.isoformat() if dialog.date else "",
            })
    except Exception:
        pass
    return items


async def sync_contact_info(entity_id: int) -> dict:
    if not _authorized or not _client:
        return {}
    try:
        from telethon.tl.functions.users import GetFullUserRequest
        entity = await _client.get_entity(entity_id)
        full   = await _client(GetFullUserRequest(entity))
        name   = (entity.first_name or "") + (" " + entity.last_name if getattr(entity,"last_name",None) else "")
        return {
            "name":     name.strip(),
            "username": "@" + entity.username if getattr(entity,"username",None) else "",
            "bio":      full.full_user.about or "",
        }
    except Exception:
        return {}


async def sync_groups(limit: int = 100):
    if not _authorized or not _client:
        return []
    from db import upsert_group
    items = []
    try:
        async for dialog in _client.iter_dialogs(limit=limit):
            if dialog.is_group or dialog.is_channel:
                gtype = "channel" if dialog.is_channel else "group"
                record = {
                    "entity_id": dialog.entity.id,
                    "name": dialog.name or "",
                    "username": "@" + dialog.entity.username if getattr(dialog.entity,"username",None) else "",
                    "member_count": getattr(dialog.entity, "participants_count", 0),
                    "type": gtype,
                }
                upsert_group(record)
                items.append(record)
    except Exception as e:
        print(f"[TG] sync_groups error: {e}")
    return items


async def sync_group_info(entity_id: int) -> dict:
    if not _authorized or not _client:
        return {}
    try:
        from telethon.tl.functions.channels import GetFullChannelRequest
        from telethon.tl.functions.messages import GetFullChatRequest
        entity = await _client.get_entity(entity_id)
        
        description = ""
        member_count = 0
        
        if hasattr(entity, "broadcast") or hasattr(entity, "megagroup"):
            full = await _client(GetFullChannelRequest(entity))
            description = full.full_chat.about or ""
            member_count = full.full_chat.participants_count or 0
        else:
            full = await _client(GetFullChatRequest(entity_id))
            description = full.full_chat.about or ""
            member_count = len(full.full_chat.participants.participants) if hasattr(full.full_chat.participants, "participants") else 0

        return {
            "name": entity.title or "",
            "username": "@" + entity.username if getattr(entity,"username",None) else "",
            "description": description,
            "member_count": member_count,
        }
    except Exception as e:
        print(f"[TG] sync_group_info error: {e}")
        return {}


# ── Broadcast ──────────────────────────────────────────────────────────────────

async def run_broadcast(contacts: list, message: str, interval: float = 5.0):
    global _broadcast
    _broadcast = {
        "running": True, "total": len(contacts),
        "sent": 0, "failed": 0, "current": "",
        "cancelled": False, "log": [],
    }
    await _push_sse("broadcast_start", {"total": len(contacts)})

    for i, c in enumerate(contacts):
        if _broadcast["cancelled"]:
            break
        _broadcast["current"] = c.get("name") or str(c["entity_id"])
        result = await send_message(c["entity_id"], message)
        if result["ok"]:
            _broadcast["sent"] += 1
            _broadcast["log"].append({"name": c.get("name"), "ok": True})
        else:
            _broadcast["failed"] += 1
            _broadcast["log"].append({"name": c.get("name"), "ok": False, "err": result.get("error","")})

        await _push_sse("broadcast_progress", {
            "sent": _broadcast["sent"], "failed": _broadcast["failed"],
            "total": _broadcast["total"], "current": _broadcast["current"],
        })
        if i < len(contacts) - 1 and not _broadcast["cancelled"]:
            await asyncio.sleep(interval)

    _broadcast["running"] = False
    await _push_sse("broadcast_done", {
        "sent": _broadcast["sent"], "failed": _broadcast["failed"],
        "cancelled": _broadcast["cancelled"],
    })


def get_broadcast_status() -> dict:
    return dict(_broadcast)

def cancel_broadcast():
    _broadcast["cancelled"] = True
