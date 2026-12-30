"""Local, searchable chat history. Only completed exchanges are committed."""
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from uuid import uuid4


_CREATE = """
    CREATE VIRTUAL TABLE IF NOT EXISTS turns USING fts5(
        question, answer, recorded UNINDEXED, session UNINDEXED, note UNINDEXED,
        tokenize='porter unicode61'
    )
"""
_STOP_WORDS = set("""
    about and are can chat conversation did discuss does for from have how jarvis
    last me our please previous recall remember said say talk tell that the this
    time was were what when where which who with would you your
""".split())
_PREVIOUS_SESSION = re.compile(
    r"\b(?:last time|(?:last|previous) (?:session|conversation|chat)|before (?:the )?restart)\b",
    re.I,
)


def _keywords(text):
    # Keep FTS operators, punctuation and user-supplied syntax out of the query.
    words = re.findall(r"[^\W_]{3,}", text.casefold())
    terms = dict.fromkeys(word for word in words if word not in _STOP_WORDS)
    return " OR ".join(f'"{term}"' for term in list(terms)[:12])


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 3] + "..."


class ConversationMemory:
    def __init__(self, path):
        self.path = Path(path)
        self.session = uuid4().hex

    @contextmanager
    def _database(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute(_CREATE)
            yield db

    def initialize(self):
        """Create the local database and schema without recording a chat."""
        with self._database():
            pass

    def save(self, question, answer, *, note=False):
        if not question.strip() or not answer.strip():
            return
        with self._database() as db:
            db.execute(
                "INSERT INTO turns(question, answer, recorded, session, note) VALUES (?,?,?,?,?)",
                (question, answer, datetime.now().astimezone().isoformat(timespec="minutes"),
                 self.session, int(note)),
            )

    def latest_matching_note(self, pattern):
        """Only explicit user notes can supply a preference, never chat replies."""
        with self._database() as db:
            rows = db.execute("SELECT question FROM turns WHERE note = 1 ORDER BY rowid DESC")
            for row in rows:
                match = pattern.fullmatch(row["question"].strip())
                if match:
                    return match
        return None

    def clear(self):
        with self._database() as db:
            # Remove the full-text index and its stored content together.
            db.execute("PRAGMA secure_delete = ON")
            db.execute("DROP TABLE turns")
            db.execute(_CREATE)

    def messages(self, question):
        """Select complete turns in priority order, then render them chronologically."""
        with self._database() as db:
            recent = db.execute("SELECT rowid, * FROM turns ORDER BY rowid DESC LIMIT 6").fetchall()
            if not recent:
                return []
            candidates = []
            if _PREVIOUS_SESSION.search(question):
                candidates.extend(db.execute(
                    """SELECT rowid, * FROM turns WHERE session = (
                         SELECT session FROM turns WHERE session != ? ORDER BY rowid DESC LIMIT 1
                       ) ORDER BY rowid DESC LIMIT 4""", (self.session,)
                ))
            candidates.extend(recent[:2])
            query = _keywords(question)
            if query:
                candidates.extend(db.execute(
                    """SELECT rowid, * FROM turns WHERE turns MATCH ?
                       ORDER BY bm25(turns, 4.0, 1.0), rowid DESC LIMIT 4""", (query,)
                ))
            candidates.extend(db.execute(
                "SELECT rowid, * FROM turns WHERE note = 1 ORDER BY rowid DESC LIMIT 3"
            ))
            candidates.extend(recent[2:])

        # Leave space in the model's context for the current request and reply.
        selected = {}
        remaining = 6000
        for row in candidates:
            if row["rowid"] in selected:
                continue
            period = "this session" if row["session"] == self.session else "earlier session"
            user = f'[{row["recorded"]}, {period}] ' + _clip(row["question"], 600)
            reply = _clip(row["answer"], 900)
            size = len(user) + len(reply)
            if size <= remaining:
                selected[row["rowid"]] = (
                    {"role": "user", "content": user},
                    {"role": "assistant", "content": reply},
                )
                remaining -= size
        return [item for key in sorted(selected) for item in selected[key]]
