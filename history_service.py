"""Server-side chat history persisted to SQLite across five normalized tables."""
import asyncio
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix='/api')


class HistoryBody(BaseModel):
    chats: list[dict] = Field(default_factory=list)


_SCHEMA = '''
CREATE TABLE IF NOT EXISTS chats (
    scope TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    created_at REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL DEFAULT 0,
    imported_legacy_id TEXT,
    PRIMARY KEY (scope, chat_id)
);
CREATE TABLE IF NOT EXISTS messages (
    scope TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    reasoning TEXT,
    state TEXT,
    status TEXT,
    notice TEXT,
    error TEXT,
    selected_version INTEGER,
    modes TEXT,
    usage TEXT,
    context TEXT,
    PRIMARY KEY (scope, chat_id, seq)
);
CREATE TABLE IF NOT EXISTS attachments (
    scope TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    position INTEGER NOT NULL,
    id TEXT NOT NULL,
    name TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT '',
    size INTEGER,
    truncated INTEGER NOT NULL DEFAULT 0,
    text_limit INTEGER,
    PRIMARY KEY (scope, chat_id, seq, position)
);
CREATE TABLE IF NOT EXISTS sources (
    scope TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    version INTEGER NOT NULL DEFAULT -1,
    number INTEGER NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    date TEXT,
    PRIMARY KEY (scope, chat_id, seq, version, number)
);
CREATE TABLE IF NOT EXISTS versions (
    scope TEXT NOT NULL,
    chat_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    version INTEGER NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    reasoning TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'done',
    notice TEXT,
    error TEXT,
    PRIMARY KEY (scope, chat_id, seq, version)
);
'''


def _json(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


class HistoryStore:
    def __init__(self):
        folder = Path(os.getenv('ANYI_DATA_DIR', 'E:/Codex/work/anyi-ai-data')) / 'history'
        folder.mkdir(parents=True, exist_ok=True)
        self.path = folder / 'history.sqlite3'
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            legacy = self._legacy_rows(connection)
            if legacy is not None:
                connection.execute('DROP TABLE chats')
            connection.executescript(_SCHEMA)
            for scope, chat in legacy or []:
                self._insert_chat(connection, scope, chat)
            connection.commit()
        finally:
            connection.close()

    def _legacy_rows(self, connection):
        """Return None when no migration is needed (fresh or already new schema), else the old rows to migrate."""
        exists = connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='chats'").fetchone()
        if not exists:
            return None
        columns = [row[1] for row in connection.execute('PRAGMA table_info(chats)')]
        if 'payload' not in columns:
            return None
        result = []
        for scope, payload in connection.execute('SELECT scope, payload FROM chats'):
            try:
                chat = json.loads(payload)
            except (ValueError, TypeError):
                continue
            if isinstance(chat, dict) and chat.get('id'):
                result.append((scope, chat))
        return result

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def load(self, scope):
        with self.connect() as connection:
            rows = connection.execute(
                'SELECT chat_id, title, created_at, updated_at, imported_legacy_id '
                'FROM chats WHERE scope = ? ORDER BY updated_at DESC', (scope,)
            ).fetchall()
        return [self._build_chat(scope, *row) for row in rows]

    def _build_chat(self, scope, chat_id, title, created_at, updated_at, imported_legacy_id):
        with self.connect() as connection:
            messages = connection.execute(
                'SELECT seq, role, content, reasoning, state, status, notice, error, '
                'selected_version, modes, usage, context '
                'FROM messages WHERE scope = ? AND chat_id = ? ORDER BY seq', (scope, chat_id)
            ).fetchall()
            attachments = connection.execute(
                'SELECT seq, position, id, name, kind, size, truncated, text_limit '
                'FROM attachments WHERE scope = ? AND chat_id = ? ORDER BY seq, position', (scope, chat_id)
            ).fetchall()
            sources = connection.execute(
                'SELECT seq, version, number, title, url, date '
                'FROM sources WHERE scope = ? AND chat_id = ? ORDER BY seq, version, number', (scope, chat_id)
            ).fetchall()
            versions = connection.execute(
                'SELECT seq, version, content, reasoning, state, notice, error '
                'FROM versions WHERE scope = ? AND chat_id = ? ORDER BY seq, version', (scope, chat_id)
            ).fetchall()

        attachments_by_seq = {}
        for seq, position, aid, name, kind, size, truncated, text_limit in attachments:
            item = {'id': aid, 'name': name, 'kind': kind, 'size': size, 'truncated': bool(truncated)}
            if text_limit is not None:
                item['text_limit'] = text_limit
            attachments_by_seq.setdefault(seq, []).append(item)

        sources_by_key = {}
        for seq, version, number, stitle, url, date in sources:
            item = {'number': number, 'title': stitle, 'url': url}
            if date is not None:
                item['date'] = date
            sources_by_key.setdefault((seq, version), []).append(item)

        versions_by_seq = {}
        for seq, version, vcontent, vreasoning, vstate, vnotice, verror in versions:
            item = {'content': vcontent, 'reasoning': vreasoning, 'state': vstate,
                    'sources': sources_by_key.get((seq, version), [])}
            if vnotice is not None:
                item['notice'] = vnotice
            if verror is not None:
                item['error'] = verror
            versions_by_seq.setdefault(seq, []).append(item)

        chat_messages = []
        for seq, role, content, reasoning, state, status, notice, error, selected_version, modes, usage, context in messages:
            message = {'role': role, 'content': content}
            for key, value in (('reasoning', reasoning), ('state', state), ('status', status),
                               ('notice', notice), ('error', error)):
                if value is not None:
                    message[key] = value
            if selected_version is not None:
                message['selectedVersion'] = selected_version
            for key, raw in (('modes', modes), ('usage', usage), ('context', context)):
                parsed = _json(raw)
                if parsed is not None:
                    message[key] = parsed
            if seq in attachments_by_seq:
                message['attachments'] = attachments_by_seq[seq]
            if (seq, -1) in sources_by_key:
                message['sources'] = sources_by_key[(seq, -1)]
            if seq in versions_by_seq:
                message['versions'] = versions_by_seq[seq]
            chat_messages.append(message)

        chat = {'id': chat_id, 'title': title, 'createdAt': created_at, 'updatedAt': updated_at,
                'messages': chat_messages}
        if imported_legacy_id:
            chat['importedLegacyId'] = imported_legacy_id
        return chat

    def replace(self, scope, chats):
        with self.connect() as connection:
            for table in ('sources', 'versions', 'attachments', 'messages', 'chats'):
                connection.execute(f'DELETE FROM {table} WHERE scope = ?', (scope,))
            for chat in chats:
                if isinstance(chat, dict) and chat.get('id'):
                    self._insert_chat(connection, scope, chat)

    def _insert_chat(self, connection, scope, chat):
        chat_id = str(chat['id'])
        created = float(chat.get('createdAt') or chat.get('updatedAt') or time.time() * 1000)
        updated = float(chat.get('updatedAt') or chat.get('createdAt') or time.time() * 1000)
        connection.execute(
            'INSERT INTO chats (scope, chat_id, title, created_at, updated_at, imported_legacy_id) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (scope, chat_id, str(chat.get('title') or ''), created, updated, chat.get('importedLegacyId'))
        )
        for seq, message in enumerate(chat.get('messages') or []):
            if isinstance(message, dict):
                self._insert_message(connection, scope, chat_id, seq, message)

    def _insert_message(self, connection, scope, chat_id, seq, message):
        connection.execute(
            'INSERT INTO messages (scope, chat_id, seq, role, content, reasoning, state, status, notice, '
            'error, selected_version, modes, usage, context) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
            (scope, chat_id, seq, str(message.get('role') or 'user'), str(message.get('content') or ''),
             message.get('reasoning'), message.get('state'), message.get('status'), message.get('notice'),
             message.get('error'), message.get('selectedVersion'),
             json.dumps(message['modes'], ensure_ascii=False) if message.get('modes') is not None else None,
             json.dumps(message['usage'], ensure_ascii=False) if message.get('usage') is not None else None,
             json.dumps(message['context'], ensure_ascii=False) if message.get('context') is not None else None)
        )
        for position, attachment in enumerate(message.get('attachments') or []):
            if not isinstance(attachment, dict):
                continue
            connection.execute(
                'INSERT INTO attachments (scope, chat_id, seq, position, id, name, kind, size, truncated, text_limit) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (scope, chat_id, seq, position, str(attachment.get('id') or ''),
                 str(attachment.get('name') or ''), str(attachment.get('kind') or ''),
                 attachment.get('size'), 1 if attachment.get('truncated') else 0, attachment.get('text_limit'))
            )
        self._insert_sources(connection, scope, chat_id, seq, -1, message.get('sources'))
        for version, item in enumerate(message.get('versions') or []):
            if not isinstance(item, dict):
                continue
            connection.execute(
                'INSERT INTO versions (scope, chat_id, seq, version, content, reasoning, state, notice, error) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                (scope, chat_id, seq, version, str(item.get('content') or ''),
                 str(item.get('reasoning') or ''), str(item.get('state') or 'done'),
                 item.get('notice'), item.get('error'))
            )
            self._insert_sources(connection, scope, chat_id, seq, version, item.get('sources'))

    def _insert_sources(self, connection, scope, chat_id, seq, version, sources):
        for index, source in enumerate(sources or []):
            if not isinstance(source, dict):
                continue
            connection.execute(
                'INSERT INTO sources (scope, chat_id, seq, version, number, title, url, date) '
                'VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (scope, chat_id, seq, version, int(source.get('number') or index + 1),
                 str(source.get('title') or ''), str(source.get('url') or ''), source.get('date'))
            )


@router.get('/history')
async def get_history(request: Request):
    return {'chats': await asyncio.to_thread(HistoryStore().load, request.state.account['scope'])}


@router.put('/history')
async def put_history(request: Request, body: HistoryBody):
    scope = request.state.account['scope']
    await asyncio.to_thread(HistoryStore().replace, scope, body.chats)
    return {'saved': len(body.chats)}
