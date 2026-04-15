"""
app.py — BD CRM backend
"""
import json, os, asyncio
from pathlib import Path
from dotenv import load_dotenv
from aiohttp import web
import aiohttp as aiohttp_client

load_dotenv()

import db
import telegram_client as tg

PORT   = int(os.getenv("PORT", 8099))
STATIC = Path(__file__).parent / "static"
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")


def jr(data, status=200):
    return web.Response(
        text=json.dumps(data, ensure_ascii=False, default=str),
        content_type="application/json", status=status)


def qint(q, key, default, lo=1, hi=None):
    try:
        v = int(q.get(key, default))
        if v < lo: return lo
        if hi and v > hi: return hi
        return v
    except (TypeError, ValueError):
        return default


# ── Index ──────────────────────────────────────────────────────────────────────
async def r_index(req):
    return web.FileResponse(STATIC / "index.html")


# ── Contacts ───────────────────────────────────────────────────────────────────
async def r_stats(req):
    return jr(db.get_stats())

async def r_meta(req):
    return jr({
        "categories": db.CATEGORIES, 
        "statuses": db.STATUSES,
        "group_categories": db.GROUP_CATEGORIES,
        "group_statuses": db.GROUP_STATUSES
    })

async def r_groups_list(req):
    q = req.rel_url.query
    return jr(db.get_groups(
        search=q.get("q","").strip(),
        category=q.get("category",""),
        status=q.get("status",""),
        sort_by=q.get("sort_by","updated_at"),
        sort_dir=q.get("sort_dir","DESC"),
        page=qint(q,"page",1),
        per_page=qint(q,"per_page",50,10,200),
    ))

async def r_group_get(req):
    eid = int(req.match_info["eid"])
    g = db.get_group(eid)
    return jr(g) if g else jr({"error":"not found"},404)

async def r_group_update(req):
    eid = int(req.match_info["eid"])
    body = await req.json()
    ok = db.update_group(eid, body)
    return jr({"ok": ok})

async def r_group_sync(req):
    # This triggers a sync of the first 100 dialogs to find groups/channels
    groups = await tg.sync_groups(100)
    return jr({"ok": True, "count": len(groups)})

async def r_sync_group_info(req):
    eid = int(req.match_info["eid"])
    info = await tg.sync_group_info(eid)
    if info:
        db.update_group(eid, info)
    return jr({"ok": True, "info": info})

async def r_contacts_list(req):
    q = req.rel_url.query
    return jr(db.get_contacts(
        search=q.get("q","").strip(),
        category=q.get("category",""),
        status=q.get("status",""),
        is_silent=q.get("is_silent",""),
        sort_by=q.get("sort_by","updated_at"),
        sort_dir=q.get("sort_dir","DESC"),
        page=qint(q,"page",1),
        per_page=qint(q,"per_page",50,10,200),
    ))

async def r_contact_get(req):
    eid = int(req.match_info["eid"])
    c = db.get_contact(eid)
    return jr(c) if c else jr({"error":"not found"},404)

async def r_contact_update(req):
    eid = int(req.match_info["eid"])
    body = await req.json()
    ok = db.update_contact(eid, body)
    return jr({"ok": ok})

async def r_followups(req):
    days = qint(req.rel_url.query,"days",7,1,90)
    with db.get_conn() as conn:
        rows = conn.execute("""
            SELECT * FROM contacts
            WHERE next_followup IS NOT NULL
            AND next_followup <= date('now', ? || ' days')
            AND status NOT IN ('Not Interested','Closed')
            ORDER BY next_followup ASC LIMIT 100
        """, (f"+{days}",)).fetchall()
    return jr([dict(r) for r in rows])


# ── Telegram status ────────────────────────────────────────────────────────────
async def r_tg_status(req):
    return jr({"configured": tg.is_configured(), "authorized": tg.is_authorized()})


# ── SSE stream ─────────────────────────────────────────────────────────────────
async def r_sse(req):
    q = asyncio.Queue(maxsize=100)
    tg.add_sse_queue(q)
    resp = web.StreamResponse(headers={
        "Content-Type": "text/event-stream",
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })
    await resp.prepare(req)
    await resp.write(b"event: connected\ndata: {}\n\n")
    try:
        while True:
            try:
                msg = await asyncio.wait_for(q.get(), timeout=25)
                await resp.write(msg)
            except asyncio.TimeoutError:
                await resp.write(b": ping\n\n")
    except Exception:
        pass
    finally:
        tg.remove_sse_queue(q)
    return resp


# ── Inbox ──────────────────────────────────────────────────────────────────────
async def r_inbox(req):
    items = await tg.get_inbox(50)
    for item in items:
        c = db.get_contact(item["entity_id"])
        if c:
            item["status"]   = c["status"]
            item["category"] = c["category"]
            item["priority"] = c["priority"]
            item["company"]  = c["company"]
        # Upsert contact so new people land in CRM
        db.upsert_contact({
            "entity_id": item["entity_id"],
            "name": item["name"],
            "username": item["username"],
            "is_silent": False,
        })
    return jr(items)


# ── Sync contact from Telegram ─────────────────────────────────────────────────
async def r_sync_contact(req):
    eid = int(req.match_info["eid"])
    info = await tg.sync_contact_info(eid)
    if info:
        db.update_contact(eid, info)
    return jr({"ok": True, "info": info})


# ── Messages ───────────────────────────────────────────────────────────────────
async def r_messages(req):
    eid = int(req.match_info["eid"])
    msgs = await tg.fetch_messages(eid, 40)
    if not msgs:
        msgs = db.get_messages(eid, 40)
    else:
        for m in msgs:
            if m.get("msg_id"):
                db.store_message({
                    "entity_id": eid, "msg_id": m["msg_id"],
                    "text": m.get("text",""),
                    "sender_me": int(m.get("sender_me",False)),
                    "date": m.get("date",""),
                })
    return jr(msgs)


# ── Send ───────────────────────────────────────────────────────────────────────
async def r_send(req):
    eid = int(req.match_info["eid"])
    body = await req.json()
    text = (body.get("text","") or "").strip()
    if not text:
        return jr({"ok":False,"error":"empty message"},400)
    result = await tg.send_message(eid, text)
    return jr(result)


# ── AI Reply ───────────────────────────────────────────────────────────────────
async def r_ai_reply(req):
    if not ANTHROPIC_API_KEY:
        return jr({"error":"ANTHROPIC_API_KEY not configured"},400)
    body = await req.json()
    messages = body.get("messages",[])
    hint     = (body.get("hint","") or "").strip()
    name     = (body.get("name","") or "").strip()

    conv = "\n".join([
        f"{'[Me]' if m.get('sender_me') else '[Them]'}: {m.get('text','')}"
        for m in messages[-8:] if m.get("text")
    ]) or "(no prior messages)"

    system = """You are helping Benjamin, Head of BD at Bitget Wallet (NYC).
Generate a short, natural Telegram message reply.
- Match the language of the conversation (Chinese↔Chinese, English↔English)
- Incorporate the user's rough direction
- Keep it warm, genuine, under 3 sentences, NOT salesy
- Reply ONLY with the message text itself"""

    user_msg = f"Contact name: {name}\n\nConversation:\n{conv}\n\nMy rough intent: {hint}\n\nGenerate reply:"

    hdrs = {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": 200,
        "system": system,
        "messages": [{"role":"user","content":user_msg}],
    }
    async with aiohttp_client.ClientSession() as s:
        async with s.post("https://api.anthropic.com/v1/messages", headers=hdrs, json=payload) as r:
            data = await r.json()
    text = data.get("content",[{}])[0].get("text","").strip()
    return jr({"reply": text})


# ── Analyze contact with AI ────────────────────────────────────────────────────
async def r_analyze(req):
    if not ANTHROPIC_API_KEY:
        return jr({"error":"ANTHROPIC_API_KEY not configured"},400)
    eid = int(req.match_info["eid"])
    c = db.get_contact(eid)
    if not c:
        return jr({"error":"not found"},404)

    # Try to get fresh bio from Telegram first
    fresh = await tg.sync_contact_info(eid)
    if fresh:
        db.update_contact(eid, fresh)
        c.update(fresh)

    prompt = f"""Given this Telegram contact, describe who they are and suggest a CRM category.

Name: {c.get('name','')}
Username: {c.get('username','')}
Bio: {c.get('bio','') or fresh.get('bio','')}
First message: {(c.get('first_message','') or '')[:200]}

Reply ONLY with valid JSON:
{{
  "description": "1-2 sentence summary",
  "role": "job title or empty string",
  "company": "company name or empty string",
  "industry": "Web3 / Finance / Tech / VC / Media / Unknown",
  "category": "one of: DeFi, DEX, Exchange, Ventures / VC, NFT, Gaming, Infra / L1 / L2, Wallet, Media / KOL, SocialFi, RWA, CEX, Launchpad, DAO, Tech, Finance / TradFi, Unknown"
}}"""

    hdrs = {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": 300,
        "messages": [{"role":"user","content":prompt}],
    }
    async with aiohttp_client.ClientSession() as s:
        async with s.post("https://api.anthropic.com/v1/messages", headers=hdrs, json=payload) as r:
            data = await r.json()
    raw = data.get("content",[{}])[0].get("text","").strip()

    try:
        import re
        m = re.search(r'\{.*\}', raw, re.DOTALL)
        result = json.loads(m.group(0)) if m else {}
        db.update_contact(eid, {k:v for k,v in result.items() if k in ("description","role","company","industry","category")})
        return jr({"ok":True,"data":result})
    except Exception as e:
        return jr({"ok":False,"raw":raw,"error":str(e)})


# ── Broadcast ──────────────────────────────────────────────────────────────────
async def r_broadcast_status(req):
    return jr(tg.get_broadcast_status())

async def r_broadcast_start(req):
    if tg.get_broadcast_status()["running"]:
        return jr({"error":"Already running"},400)
    body = await req.json()
    message    = (body.get("message","") or "").strip()
    category   = body.get("category","")
    status_flt = body.get("status","")
    entity_ids = body.get("entity_ids",[])

    if not message:
        return jr({"error":"Empty message"},400)
    if not tg.is_authorized():
        return jr({"error":"Telegram not connected"},400)

    if entity_ids:
        contacts = [{"entity_id":eid,"name":""} for eid in entity_ids]
    else:
        result = db.get_contacts(category=category, status=status_flt, per_page=500, page=1)
        contacts = [{"entity_id":c["entity_id"],"name":c["name"]} for c in result["contacts"]]

    if not contacts:
        return jr({"error":"No contacts match filter"},400)

    asyncio.get_event_loop().create_task(tg.run_broadcast(contacts, message))
    return jr({"ok":True,"total":len(contacts)})

async def r_broadcast_cancel(req):
    tg.cancel_broadcast()
    return jr({"ok":True})

async def r_broadcast_preview(req):
    q = req.rel_url.query
    result = db.get_contacts(category=q.get("category",""), status=q.get("status",""), per_page=500, page=1)
    return jr({
        "total": result["total"],
        "sample": [{"entity_id":c["entity_id"],"name":c["name"],"username":c["username"]} for c in result["contacts"][:5]],
    })

async def r_broadcast_ai_draft(req):
    if not ANTHROPIC_API_KEY:
        return jr({"error":"ANTHROPIC_API_KEY not configured"},400)
    body = await req.json()
    category = body.get("category","")
    prompt = f"""Write a short, warm Telegram outreach message from Benjamin (Head of BD at Bitget Wallet, NYC).
Target audience: {category or 'Web3 professionals'} contacts he met at events but hasn't chatted with.
Requirements: friendly, genuine, under 3 sentences, not salesy, invite casual reconnect.
Reply ONLY with the message text."""

    hdrs = {
        "x-api-key": ANTHROPIC_API_KEY,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    payload = {
        "model": "claude-haiku-4-5-20251001",
        "max_tokens": 150,
        "messages": [{"role":"user","content":prompt}],
    }
    async with aiohttp_client.ClientSession() as s:
        async with s.post("https://api.anthropic.com/v1/messages", headers=hdrs, json=payload) as r:
            data = await r.json()
    text = data.get("content",[{}])[0].get("text","").strip()
    return jr({"draft": text})


# ── App ────────────────────────────────────────────────────────────────────────
async def on_startup(app):
    db.init_db()
    try:
        await tg.start_client()
    except Exception as e:
        print(f"[TG] Startup error: {e}")


def build_app():
    app = web.Application()
    app.on_startup.append(on_startup)

    app.router.add_get("/",  r_index)
    app.router.add_get("/api/stats",    r_stats)
    app.router.add_get("/api/meta",     r_meta)
    app.router.add_get("/api/contacts", r_contacts_list)
    app.router.add_get("/api/contacts/{eid}",   r_contact_get)
    app.router.add_patch("/api/contacts/{eid}", r_contact_update)
    app.router.add_post("/api/contacts/{eid}/sync",    r_sync_contact)
    app.router.add_post("/api/contacts/{eid}/analyze", r_analyze)
    app.router.add_get("/api/followups", r_followups)

    # Groups
    app.router.add_get("/api/groups",        r_groups_list)
    app.router.add_get("/api/groups/{eid}",   r_group_get)
    app.router.add_patch("/api/groups/{eid}", r_group_update)
    app.router.add_post("/api/groups/sync",   r_group_sync)
    app.router.add_post("/api/groups/{eid}/sync", r_sync_group_info)

    app.router.add_get("/api/tg/status", r_tg_status)
    app.router.add_get("/api/stream",    r_sse)
    app.router.add_get("/api/inbox",     r_inbox)
    app.router.add_get("/api/messages/{eid}", r_messages)
    app.router.add_post("/api/send/{eid}",    r_send)
    app.router.add_post("/api/ai-reply",      r_ai_reply)

    app.router.add_get("/api/broadcast",          r_broadcast_status)
    app.router.add_post("/api/broadcast",         r_broadcast_start)
    app.router.add_post("/api/broadcast/cancel",  r_broadcast_cancel)
    app.router.add_get("/api/broadcast/preview",  r_broadcast_preview)
    app.router.add_post("/api/broadcast/ai-draft",r_broadcast_ai_draft)

    app.router.add_static("/static", STATIC)
    return app


if __name__ == "__main__":
    app = build_app()
    print(f"CRM → http://localhost:{PORT}")
    web.run_app(app, port=PORT, access_log=None)
