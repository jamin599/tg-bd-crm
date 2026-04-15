# Telegram BD CRM ⚡

A powerful, AI-enhanced CRM tailored for Telegram-based Business Development (BD) and Outreach management.

## 🚀 Features

- **Multi-Entity Management**: Support for both individual **Contacts** and **Groups/Channels**.
- **Telegram Integration**: 
    - Real-time message synchronization.
    - Automated contact/group metadata importing (Bio, description, member counts).
    - Sync your inbox to discover new leads.
- **AI-Powered (Claude Integration)**:
    - **Automated Analysis**: Analyze user/group profiles for categorization, role, and company identification.
    - **Reply Drafting**: Generate contextual, human-like replies in multiple languages (English/Chinese).
    - **Broadcast AI**: Craft effective outreach messages for bulk campaigns.
- **BD Workflow Management**:
    - Customizable Categories and Statuses.
    - Priority Starring and Follow-up tracking.
    - Conversation stage notes.
- **Broadcast System**: Targeted bulk messaging with progress tracking.
- **Interactive Web Interface**: A sleek, dark-themed dashboard for high-efficiency BD operations.

## 🛠 Setup

1. **Install Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

2. **Configuration**:
   Copy `.env.example` to `.env` and fill in your details:
   - `TG_API_ID`, `TG_API_HASH`: Get from [my.telegram.org](https://my.telegram.org/apps).
   - `ANTHROPIC_API_KEY`: For AI features.
   - `PORT`: Server port (default 8099).

3. **Run the App**:
   ```bash
   python app.py
   ```

## 📂 Project Structure

- `app.py`: Backend server and API routes.
- `db.py`: SQLite layer with full-text search (FTS).
- `telegram_client.py`: Telethon-based Telegram integration.
- `static/index.html`: Modern, single-page web dashboard.
