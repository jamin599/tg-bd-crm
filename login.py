#!/usr/bin/env python3
"""Run once to authenticate Telegram: python login.py"""
import asyncio, os
from pathlib import Path
from dotenv import load_dotenv
load_dotenv()

async def main():
    api_id   = os.getenv("TG_API_ID","")
    api_hash = os.getenv("TG_API_HASH","")
    session  = os.getenv("TG_SESSION", str(Path(__file__).parent / "crm"))
    if not api_id or not api_hash:
        print("Set TG_API_ID and TG_API_HASH in .env first")
        return
    from telethon import TelegramClient
    client = TelegramClient(session, int(api_id), api_hash)
    await client.start()
    me = await client.get_me()
    print(f"Logged in as: {me.first_name} (@{me.username})")
    await client.disconnect()

asyncio.run(main())
