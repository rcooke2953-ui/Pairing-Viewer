"""
RC Race Manager – Flask + SQLite backend
"""

import json
import os
import re
import random
import socket
import sqlite3
from urllib.parse import quote

from flask import Flask, g, redirect, render_template, request, jsonify, abort, session

# ---------------------------------------------------------------------------
# App setup
# ---------------------------------------------------------------------------

import os as _os
app = Flask(
    __name__,
    template_folder=_os.environ.get("RACE_TEMPLATE_FOLDER", "templates"),
)
app.config["DATABASE"]      = _os.environ.get("RACE_DATABASE", "rc.sqlite")
app.config["JSON_SORT_KEYS"] = False
app.secret_key               = _os.environ.get("SECRET_KEY", "dev-secret-change-in-production")

# ---------------------------------------------------------------------------
# Auth – optional password gate
# ---------------------------------------------------------------------------
# Set the ADMIN_PASSWORD environment variable to enable password protection.
# If it is not set (or empty) the app runs open — useful for local LAN use.
# TV / read-only routes are always public regardless of this setting.

_ADMIN_PASSWORD = _os.environ.get("ADMIN_PASSWORD", "")

# Paths that never require a login even when ADMIN_PASSWORD is set
_PUBLIC_RE = re.compile(
    r'^('
    r'/login'
    r'|/logout'
    r'|/event/\d+/tv(/data)?'
    r'|/event/\d+/signups/tv(/data)?'
    r'|/event/\d+/class/[^/]+/round/\d+/tv'
    r'|/event/\d+/results'
    r'|/event/\d+/mobile'
    r'|/event/\d+/timer/state'
    r')$'
)

@app.before_request
def _require_admin():
    if not _ADMIN_PASSWORD:
        return  # auth disabled — open access (local / dev mode)
    if _PUBLIC_RE.match(request.path):
        return  # always-public route
    if session.get("admin_ok"):
        return  # authenticated
    next_url = request.path
    return redirect(f"/login?next={quote(next_url, safe='')}")


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        if request.form.get("password") == _ADMIN_PASSWORD:
            session["admin_ok"] = True
            return redirect(request.args.get("next") or "/")
        error = "Incorrect password — try again."
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect("/login")

CLASSES: list[str] = ["Bracket", "Prostock", "OG Outlaw", "DryTire Outlaw"]

# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc: Exception | None) -> None:
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db() -> None:
    get_db().executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            name         TEXT    NOT NULL,
            class_order  TEXT    NOT NULL,
            lane_rule    TEXT    NOT NULL DEFAULT 'alternate',
            bye_fairness INTEGER NOT NULL DEFAULT 1,
            status       TEXT    NOT NULL DEFAULT 'setup'
        );

        CREATE TABLE IF NOT EXISTS racers (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id      INTEGER NOT NULL,
            class_name    TEXT    NOT NULL,
            name          TEXT    NOT NULL,
            checked_in    INTEGER NOT NULL DEFAULT 1,
            losses        INTEGER NOT NULL DEFAULT 0,
            byes_received INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(event_id) REFERENCES events(id)
        );

        CREATE TABLE IF NOT EXISTS matches (
            id                  INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id            INTEGER NOT NULL,
            class_name          TEXT    NOT NULL,
            round_number        INTEGER NOT NULL,
            sort_index          INTEGER NOT NULL,
            lane_left_racer_id  INTEGER,
            lane_right_racer_id INTEGER,
            winner_racer_id     INTEGER,
            status              TEXT    NOT NULL DEFAULT 'pending',
            is_bye              INTEGER NOT NULL DEFAULT 0,
            is_third_place      INTEGER NOT NULL DEFAULT 0,
            completed_at        TEXT,
            FOREIGN KEY(event_id) REFERENCES events(id)
        );

        CREATE TABLE IF NOT EXISTS pair_history (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            event_id     INTEGER NOT NULL,
            class_name   TEXT    NOT NULL,
            racer_a      INTEGER NOT NULL,
            racer_b      INTEGER NOT NULL,
            times_paired INTEGER NOT NULL DEFAULT 0,
            UNIQUE(event_id, class_name, racer_a, racer_b)
        );
    """)
    db = get_db()
    db.commit()

    # Migration: add is_third_place column for databases created before this feature
    try:
        db.execute("ALTER TABLE matches ADD COLUMN is_third_place INTEGER NOT NULL DEFAULT 0")
        db.commit()
    except Exception:
        pass  # Column already exists


@app.before_request
def _ensure_db() -> None:
    init_db()


# ---------------------------------------------------------------------------
# Event / class helpers
# ---------------------------------------------------------------------------

def get_event(event_id: int) -> sqlite3.Row | None:
    return get_db().execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()


def get_event_or_404(event_id: int) -> sqlite3.Row:
    ev = get_event(event_id)
    if ev is None:
        abort(404, "Event not found")
    return ev


def event_class_order(ev: sqlite3.Row) -> list[str]:
    """Return the active (non-blank) classes for this event in run order."""
    try:
        order = json.loads(ev["class_order"])
        if isinstance(order, list):
            active = [c for c in order if c and c in CLASSES]
            if active:
                return active
    except Exception:
        pass
    return CLASSES[:]


# ---------------------------------------------------------------------------
# Pairing / bye helpers
# ---------------------------------------------------------------------------

def _canonical_pair(a: int, b: int) -> tuple[int, int]:
    """Return (smaller, larger) so pair lookups are always consistent."""
    return (a, b) if a < b else (b, a)


def times_paired(event_id: int, class_name: str, a: int, b: int) -> int:
    if a == b:
        return 999_999
    ra, rb = _canonical_pair(a, b)
    row = get_db().execute(
        "SELECT times_paired FROM pair_history "
        "WHERE event_id=? AND class_name=? AND racer_a=? AND racer_b=?",
        (event_id, class_name, ra, rb),
    ).fetchone()
    return int(row["times_paired"]) if row else 0


def inc_pair_history(event_id: int, class_name: str, a: int, b: int) -> None:
    ra, rb = _canonical_pair(a, b)
    get_db().execute(
        """
        INSERT INTO pair_history(event_id, class_name, racer_a, racer_b, times_paired)
        VALUES(?,?,?,?,1)
        ON CONFLICT(event_id, class_name, racer_a, racer_b)
        DO UPDATE SET times_paired = times_paired + 1
        """,
        (event_id, class_name, ra, rb),
    )


def pick_fair_bye(event_id: int, class_name: str, eligible_ids: list[int]) -> int | None:
    """Return the eligible racer who has received the fewest byes (random tiebreak)."""
    if not eligible_ids:
        return None
    qmarks = ",".join("?" * len(eligible_ids))
    rows = get_db().execute(
        f"SELECT id, byes_received FROM racers "
        f"WHERE event_id=? AND class_name=? AND id IN ({qmarks})",
        (event_id, class_name, *eligible_ids),
    ).fetchall()
    if not rows:
        return None
    min_byes = min(int(r["byes_received"]) for r in rows)
    candidates = [int(r["id"]) for r in rows if int(r["byes_received"]) == min_byes]
    return random.choice(candidates)


def make_pairs_min_repeats(
    event_id: int, class_name: str, ids: list[int]
) -> list[tuple[int, int]]:
    """
    Shuffle IDs then do a single swap-pass to reduce repeat matchups.
    Returns a list of (left, right) pairs.
    """
    ids = ids[:]
    random.shuffle(ids)
    pairs: list[tuple[int, int]] = [
        (ids[i], ids[i + 1]) for i in range(0, len(ids), 2)
    ]

    def has_raced(p: tuple[int, int]) -> bool:
        return times_paired(event_id, class_name, *p) > 0

    for i, (a1, b1) in enumerate(pairs):
        if not has_raced((a1, b1)):
            continue
        for j in range(i + 1, len(pairs)):
            a2, b2 = pairs[j]
            if not times_paired(event_id, class_name, a1, b2) and \
               not times_paired(event_id, class_name, a2, b1):
                pairs[i], pairs[j] = (a1, b2), (a2, b1)
                break
            if not times_paired(event_id, class_name, a1, a2) and \
               not times_paired(event_id, class_name, b1, b2):
                pairs[i], pairs[j] = (a1, a2), (b1, b2)
                break

    return pairs


# ---------------------------------------------------------------------------
# Round helpers
# ---------------------------------------------------------------------------

def last_round_number(event_id: int, class_name: str) -> int:
    row = get_db().execute(
        "SELECT MAX(round_number) AS mx FROM matches WHERE event_id=? AND class_name=?",
        (event_id, class_name),
    ).fetchone()
    return int(row["mx"]) if row and row["mx"] is not None else 0


def round_has_pending(event_id: int, class_name: str, round_number: int) -> bool:
    row = get_db().execute(
        "SELECT COUNT(*) AS c FROM matches "
        "WHERE event_id=? AND class_name=? AND round_number=? AND status='pending'",
        (event_id, class_name, round_number),
    ).fetchone()
    return int(row["c"]) > 0


def get_current_round_url(event_id: int, class_name: str) -> str | None:
    rn = last_round_number(event_id, class_name)
    if rn <= 0:
        return None
    return f"/event/{event_id}/class/{quote(class_name)}/round/{rn}"


def fetch_round_matches(
    event_id: int, class_name: str, round_number: int
) -> list[sqlite3.Row]:
    """Fetch all matches for a round, joined with racer names."""
    return get_db().execute(
        """
        SELECT m.*,
               rl.name AS left_name,
               rr.name AS right_name
        FROM   matches m
        LEFT JOIN racers rl ON rl.id = m.lane_left_racer_id
        LEFT JOIN racers rr ON rr.id = m.lane_right_racer_id
        WHERE  m.event_id=? AND m.class_name=? AND m.round_number=?
        ORDER  BY m.sort_index ASC
        """,
        (event_id, class_name, round_number),
    ).fetchall()


# ---------------------------------------------------------------------------
# Routes – event management
# ---------------------------------------------------------------------------

@app.route("/")
def home():
    return redirect("/event/new")


@app.route("/event/new", methods=["GET", "POST"])
def event_new():
    db = get_db()
    error = None
    name = "740 Misfits"
    order = CLASSES[:]

    if request.method == "POST":
        name = (request.form.get("name") or "").strip() or "740 Misfits"
        order = [request.form.get(f"order{i}") for i in range(1, 5)]

        active = [o for o in order if o]
        if any(o not in CLASSES for o in active):
            error = "One or more selected classes are invalid."
        elif len(active) != len(set(active)):
            error = "Each class can only appear once."
        elif not active:
            error = "At least one class must be selected."
        else:
            db.execute("INSERT INTO events(name, class_order) VALUES(?,?)",
                       (name, json.dumps(order)))
            db.commit()
            event_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            return redirect(f"/event/{event_id}/signups")

    return render_template(
        "event_edit.html",
        classes=CLASSES, order=order, error=error, is_new=True, name=name,
    )


@app.route("/event/<int:event_id>", methods=["GET", "POST"])
def event_edit(event_id: int):
    ev = get_event_or_404(event_id)
    db = get_db()
    order = event_class_order(ev)
    error = None

    if request.method == "POST":
        new_order = [request.form.get(f"order{i}") or "" for i in range(1, 5)]
        new_active = [o for o in new_order if o]
        if any(o not in CLASSES for o in new_active):
            error = "One or more selected classes are invalid."
        elif len(new_active) != len(set(new_active)):
            error = "Each class can only appear once."
        elif not new_active:
            error = "At least one class must be selected."
        else:
            db.execute("UPDATE events SET class_order=? WHERE id=?",
                       (json.dumps(new_order), event_id))
            db.commit()
            order = new_order

    return render_template(
        "event_edit.html",
        classes=CLASSES, order=order, error=error, is_new=False,
        name=ev["name"], status=ev["status"], event_id=event_id,
    )


# ---------------------------------------------------------------------------
# Routes – signups
# ---------------------------------------------------------------------------

@app.route("/event/<int:event_id>/signups", methods=["GET", "POST"])
def signups(event_id: int):
    ev = get_event_or_404(event_id)
    db = get_db()
    error = None

    if request.method == "POST":

        class_name = request.form.get("class_name")
        name = (request.form.get("name") or "").strip()

        if class_name not in CLASSES:
            error = "Invalid class."
        elif not name:
            error = "Name is required."
        else:
            duplicate = db.execute(
                "SELECT 1 FROM racers "
                "WHERE event_id=? AND class_name=? AND LOWER(name)=LOWER(?) LIMIT 1",
                (event_id, class_name, name),
            ).fetchone()
            if duplicate:
                error = f"{name} is already registered in {class_name}."
            else:
                db.execute(
                    "INSERT INTO racers(event_id, class_name, name, checked_in, losses, byes_received) "
                    "VALUES(?,?,?,1,0,0)",
                    (event_id, class_name, name),
                )
                db.commit()
                return redirect(f"/event/{event_id}/signups")

    active_classes = event_class_order(ev)
    rosters = {
        c: db.execute(
            "SELECT id, name, losses, byes_received FROM racers "
            "WHERE event_id=? AND class_name=? ORDER BY name COLLATE NOCASE ASC",
            (event_id, c),
        ).fetchall()
        for c in active_classes
    }

    return render_template(
        "signups.html",
        event_id=event_id,
        event_name=ev["name"],
        classes=active_classes,
        rosters=rosters,
        error=error,
        event_status=ev["status"],
    )


@app.route("/event/<int:event_id>/signups/tv")
def signups_tv(event_id: int):
    """TV/display view for signups — scrolling roster board."""
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)
    db = get_db()
    rosters = {
        c: [dict(r) for r in db.execute(
            "SELECT id, name FROM racers WHERE event_id=? AND class_name=? ORDER BY name COLLATE NOCASE ASC",
            (event_id, c),
        ).fetchall()]
        for c in order
    }
    return render_template(
        "signups_tv.html",
        event_id=event_id,
        event_name=ev["name"],
        classes=order,
        rosters=rosters,
    )


@app.route("/event/<int:event_id>/signups/tv/data")
def signups_tv_data(event_id: int):
    """JSON data endpoint polled by the signups TV page."""
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)
    db = get_db()
    sections = []
    for c in order:
        racers = [dict(r) for r in db.execute(
            "SELECT id, name FROM racers WHERE event_id=? AND class_name=? ORDER BY name COLLATE NOCASE ASC",
            (event_id, c),
        ).fetchall()]
        sections.append({"class_name": c, "racers": racers})
    return jsonify({"event_name": ev["name"], "sections": sections, "event_status": ev["status"]})


@app.post("/event/<int:event_id>/racers/add")
def add_racer_json(event_id: int):
    """JSON endpoint so the signups page can add racers without a full reload."""
    ev = get_event_or_404(event_id)
    data = request.get_json(silent=True) or {}
    class_name = (data.get("class_name") or "").strip()
    name = (data.get("name") or "").strip()
    active_classes = event_class_order(ev)

    if class_name not in active_classes:
        return jsonify({"ok": False, "error": "Invalid class."}), 400
    if not name:
        return jsonify({"ok": False, "error": "Name is required."}), 400

    db = get_db()
    duplicate = db.execute(
        "SELECT 1 FROM racers "
        "WHERE event_id=? AND class_name=? AND LOWER(name)=LOWER(?) LIMIT 1",
        (event_id, class_name, name),
    ).fetchone()
    if duplicate:
        return jsonify({"ok": False, "error": f"{name} is already registered in {class_name}."}), 409

    db.execute(
        "INSERT INTO racers(event_id, class_name, name, checked_in, losses, byes_received) "
        "VALUES(?,?,?,1,0,0)",
        (event_id, class_name, name),
    )
    db.commit()

    racer_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    return jsonify({"ok": True, "id": racer_id, "name": name, "class_name": class_name})


@app.post("/event/<int:event_id>/racers/<int:racer_id>/delete")
def delete_racer(event_id: int, racer_id: int):
    ev = get_event_or_404(event_id)
    db = get_db()
    if not db.execute(
        "SELECT id FROM racers WHERE id=? AND event_id=?", (racer_id, event_id)
    ).fetchone():
        abort(404, "Racer not found")

    db.execute(
        "DELETE FROM matches WHERE event_id=? AND (lane_left_racer_id=? OR lane_right_racer_id=?)",
        (event_id, racer_id, racer_id),
    )
    db.execute("DELETE FROM racers WHERE id=? AND event_id=?", (racer_id, event_id))
    db.commit()
    return redirect(f"/event/{event_id}/signups")


# ---------------------------------------------------------------------------
# Routes – pairing / round generation
# ---------------------------------------------------------------------------

@app.route("/event/<int:event_id>/pairing")
def pairing(event_id: int):
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)
    db = get_db()

    info = []
    for c in order:
        alive = db.execute(
            "SELECT COUNT(*) AS n FROM racers WHERE event_id=? AND class_name=? AND losses<2",
            (event_id, c),
        ).fetchone()["n"]
        rn = last_round_number(event_id, c)
        pending = round_has_pending(event_id, c, rn) if rn > 0 else False
        info.append({"class": c, "alive": alive, "round": rn, "pending": pending})

    return render_template(
        "pairing.html",
        event_id=event_id, event_name=ev["name"],
        order=order, info=info, status=ev["status"],
    )


def find_third_place_tiebreaker(
    event_id: int, class_name: str, round_number: int
) -> tuple[int, int] | None:
    """
    Returns (racer_a_id, racer_b_id) if ALL of the following are true:
      1. Exactly 4 racers were alive going into round_number (the semifinal).
      2. Exactly 2 of those racers were eliminated (2nd loss) in that round.
      3. No 3rd-place match between them already exists.
    Returns None in all other cases.
    """
    if round_number <= 0:
        return None

    db = get_db()

    # Count how many racers were alive at the START of this round by counting
    # every distinct racer who had a lane (or bye slot) in the round.
    alive_at_start = db.execute(
        """
        SELECT COUNT(DISTINCT racer_id) AS n FROM (
            SELECT lane_left_racer_id  AS racer_id
            FROM   matches
            WHERE  event_id=? AND class_name=? AND round_number=?
              AND  lane_left_racer_id IS NOT NULL
            UNION
            SELECT lane_right_racer_id
            FROM   matches
            WHERE  event_id=? AND class_name=? AND round_number=?
              AND  lane_right_racer_id IS NOT NULL
        )
        """,
        (event_id, class_name, round_number,
         event_id, class_name, round_number),
    ).fetchone()["n"]

    # Only applies when exactly 4 racers entered the round (the semifinal)
    if alive_at_start != 4:
        return None

    # Find racers who lost their eliminating match in this specific round
    rows = db.execute(
        """
        SELECT DISTINCT r.id
        FROM   racers r
        JOIN   matches m
               ON (m.lane_left_racer_id = r.id OR m.lane_right_racer_id = r.id)
        WHERE  r.event_id = ? AND r.class_name = ?
          AND  r.losses = 2
          AND  m.event_id = ? AND m.class_name = ?
          AND  m.round_number = ? AND m.status = 'complete'
          AND  m.is_bye = 0 AND m.is_third_place = 0
          AND  m.winner_racer_id != r.id
        """,
        (event_id, class_name, event_id, class_name, round_number),
    ).fetchall()

    if len(rows) != 2:
        return None  # need exactly 2 tied racers

    a, b = int(rows[0]["id"]), int(rows[1]["id"])

    # Don't generate a second tiebreaker if one already exists between these two
    already = db.execute(
        """
        SELECT id FROM matches
        WHERE  event_id = ? AND class_name = ? AND is_third_place = 1
          AND  ((lane_left_racer_id = ? AND lane_right_racer_id = ?)
             OR (lane_left_racer_id = ? AND lane_right_racer_id = ?))
        """,
        (event_id, class_name, a, b, b, a),
    ).fetchone()

    return None if already else (a, b)


@app.post("/event/<int:event_id>/pairing/generate_all")
def generate_all(event_id: int):
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)
    db = get_db()

    for class_name in order:
        current_rn = last_round_number(event_id, class_name)

        # Skip if the current round is still in progress
        if current_rn > 0 and round_has_pending(event_id, class_name, current_rn):
            continue

        next_rn = current_rn + 1
        round_generated = False

        # ── Normal bracket: pair all still-alive racers ───────────────────
        eligible = [
            int(r["id"])
            for r in db.execute(
                "SELECT id FROM racers WHERE event_id=? AND class_name=? AND losses<2",
                (event_id, class_name),
            ).fetchall()
        ]

        if len(eligible) >= 2:
            # Handle odd racer count with a bye
            if len(eligible) % 2 == 1:
                bye_id = pick_fair_bye(event_id, class_name, eligible)
                if bye_id is not None:
                    db.execute(
                        """
                        INSERT INTO matches(
                            event_id, class_name, round_number, sort_index,
                            lane_left_racer_id, lane_right_racer_id,
                            winner_racer_id, status, is_bye, completed_at
                        ) VALUES(?,?,?,?,?,?,?, 'complete', 1, datetime('now'))
                        """,
                        (event_id, class_name, next_rn, 9999, bye_id, None, bye_id),
                    )
                    db.execute(
                        "UPDATE racers SET byes_received = byes_received + 1 WHERE id=?",
                        (bye_id,),
                    )
                    eligible.remove(bye_id)

            # Create paired matches
            for idx, (a, b) in enumerate(make_pairs_min_repeats(event_id, class_name, eligible)):
                left, right = (a, b) if idx % 2 == 0 else (b, a)
                db.execute(
                    """
                    INSERT INTO matches(
                        event_id, class_name, round_number, sort_index,
                        lane_left_racer_id, lane_right_racer_id,
                        winner_racer_id, status, is_bye
                    ) VALUES(?,?,?,?,?,?, NULL, 'pending', 0)
                    """,
                    (event_id, class_name, next_rn, 10 + idx * 10, left, right),
                )
            round_generated = True

        # ── 3rd-place tiebreaker: two racers eliminated in the same round ─
        tiebreaker = find_third_place_tiebreaker(event_id, class_name, current_rn)
        if tiebreaker:
            a, b = tiebreaker
            db.execute(
                """
                INSERT INTO matches(
                    event_id, class_name, round_number, sort_index,
                    lane_left_racer_id, lane_right_racer_id,
                    winner_racer_id, status, is_bye, is_third_place
                ) VALUES(?,?,?,?,?,?, NULL, 'pending', 0, 1)
                """,
                (event_id, class_name, next_rn, 5000, a, b),
            )
            round_generated = True

        # Nothing to do for this class this round
        if not round_generated:
            pass

    db.execute("UPDATE events SET status='running' WHERE id=?", (event_id,))
    db.commit()
    return redirect(f"/event/{event_id}/rounds/current")


# ---------------------------------------------------------------------------
# Routes – round views
# ---------------------------------------------------------------------------

@app.route("/event/<int:event_id>/rounds/current")
def rounds_current(event_id: int):
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)

    db = get_db()
    items = []
    any_pending = False
    any_can_continue = False

    for c in order:
        url = get_current_round_url(event_id, c)
        rn = last_round_number(event_id, c)
        pending = round_has_pending(event_id, c, rn) if rn > 0 else False
        alive = db.execute(
            "SELECT COUNT(*) AS n FROM racers WHERE event_id=? AND class_name=? AND losses<2",
            (event_id, c),
        ).fetchone()["n"]
        if pending:
            any_pending = True
        if alive >= 2 and not pending:
            any_can_continue = True
        items.append({
            "class": c,
            "round": rn,
            "url": url,
            "tv": (url + "/tv") if url else None,
            "pending": pending,
            "alive": alive,
        })

    # Show the generate button when every active class is done for this round
    # and at least one class still has racers left to pair
    all_complete = not any_pending and any_can_continue

    return render_template(
        "rounds_current.html",
        event_id=event_id, event_name=ev["name"],
        items=items, status=ev["status"],
        results_url=f"/event/{event_id}/results",
        all_complete=all_complete,
    )


@app.route("/event/<int:event_id>/class/<path:class_name>/round/<int:round_number>")
def round_view(event_id: int, class_name: str, round_number: int):
    ev = get_event_or_404(event_id)
    if class_name not in CLASSES:
        abort(400, "Invalid class")

    order = event_class_order(ev)
    matches = fetch_round_matches(event_id, class_name, round_number)

    next_class = order[(order.index(class_name) + 1) % len(order)]
    next_round = last_round_number(event_id, next_class)
    next_url = (
        f"/event/{event_id}/class/{quote(next_class)}/round/{next_round}"
        if next_round > 0
        else f"/event/{event_id}/rounds/current"
    )
    timer_next = f"/event/{event_id}/timer?default=5&next={quote(next_url, safe='')}"
    tv_url = f"/event/{event_id}/tv"

    return render_template(
        "round.html",
        event_id=event_id, event_name=ev["name"],
        class_name=class_name, round_number=round_number,
        matches=matches, timer_next=timer_next, tv_url=tv_url,
    )


@app.route("/event/<int:event_id>/class/<path:class_name>/round/<int:round_number>/tv")
def round_tv(event_id: int, class_name: str, round_number: int):
    ev = get_event_or_404(event_id)
    if class_name not in CLASSES:
        abort(400, "Invalid class")

    matches = fetch_round_matches(event_id, class_name, round_number)
    next_up_id = next(
        (int(m["id"]) for m in matches if m["status"] == "pending" and not m["is_bye"]),
        None,
    )

    return render_template(
        "tv.html",
        event_id=event_id, event_name=ev["name"],
        class_name=class_name, round_number=round_number,
        matches=matches, next_up_id=next_up_id,
    )


@app.route("/event/<int:event_id>/tv")
def event_tv(event_id: int):
    """Aggregate TV view — all classes, current round, rolling display."""
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)
    db = get_db()

    sections = []
    for class_name in order:
        rn = last_round_number(event_id, class_name)
        if rn == 0:
            continue
        matches = fetch_round_matches(event_id, class_name, rn)
        if not matches:
            continue
        next_up_id = next(
            (int(m["id"]) for m in matches if m["status"] == "pending" and not m["is_bye"]),
            None,
        )
        sections.append({
            "class_name": class_name,
            "round_number": rn,
            "matches": matches,
            "next_up_id": next_up_id,
        })

    return render_template(
        "tv.html",
        event_id=event_id,
        event_name=ev["name"],
        class_name=None,      # signals "all classes" mode
        round_number=None,
        matches=None,
        next_up_id=None,
        sections=sections,
    )



@app.route("/event/<int:event_id>/tv/data")
def event_tv_data(event_id: int):
    """JSON data endpoint polled by the TV page for live auto-refresh."""
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)

    sections = []
    for class_name in order:
        rn = last_round_number(event_id, class_name)
        if rn == 0:
            continue
        matches = fetch_round_matches(event_id, class_name, rn)
        if not matches:
            continue
        next_up_id = next(
            (int(m["id"]) for m in matches if m["status"] == "pending" and not m["is_bye"]),
            None,
        )
        sections.append({
            "class_name": class_name,
            "round_number": rn,
            "next_up_id": next_up_id,
            "matches": [
                {
                    "id":                m["id"],
                    "status":            m["status"],
                    "is_bye":            bool(m["is_bye"]),
                    "is_third_place":    bool(m["is_third_place"]),
                    "left_name":         m["left_name"],
                    "right_name":        m["right_name"],
                    "winner_racer_id":   m["winner_racer_id"],
                    "lane_left_racer_id":  m["lane_left_racer_id"],
                    "lane_right_racer_id": m["lane_right_racer_id"],
                }
                for m in matches
            ],
        })

    return jsonify({
        "event_name": ev["name"],
        "sections":   sections,
    })


# ---------------------------------------------------------------------------
# Timer relay — round page pushes state; TV page reads it
# ---------------------------------------------------------------------------

import time as _time

_timer_state = {}   # event_id -> {"seconds": int, "running": bool, "type": str, "pushed_at": float}

@app.post("/event/<int:event_id>/timer/push")
def timer_push(event_id: int):
    data = request.get_json(silent=True) or {}
    running = bool(data.get("running", False))
    _timer_state[event_id] = {
        "seconds":   int(data.get("seconds", 0)),
        "running":   running,
        "type":      str(data.get("type", "between")),
        "pushed_at": _time.time() if running else 0,
    }
    return jsonify({"ok": True})

@app.route("/event/<int:event_id>/timer/state")
def timer_state(event_id: int):
    state = _timer_state.get(event_id)
    if not state:
        return jsonify({"seconds": 0, "running": False, "type": "between"})
    remaining = state["seconds"]
    running   = state["running"]
    if running and state.get("pushed_at"):
        elapsed   = _time.time() - state["pushed_at"]
        remaining = max(0, int(state["seconds"] - elapsed))
        if remaining == 0:
            running = False
    return jsonify({"seconds": remaining, "running": running, "type": state["type"]})


# ---------------------------------------------------------------------------
# Routes – round history & rollback
# ---------------------------------------------------------------------------

@app.route("/event/<int:event_id>/rounds/history")
def rounds_history(event_id: int):
    """Show every round for every class with links to view or rollback."""
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)
    db = get_db()

    history = []
    for class_name in order:
        max_rn = last_round_number(event_id, class_name)
        rounds = []
        for rn in range(1, max_rn + 1):
            matches = fetch_round_matches(event_id, class_name, rn)
            total    = len([m for m in matches if not m["is_bye"]])
            complete = len([m for m in matches if m["status"] == "complete" and not m["is_bye"]])
            is_current = (rn == max_rn)
            rounds.append({
                "round_number": rn,
                "total": total,
                "complete": complete,
                "is_current": is_current,
                "url": f"/event/{event_id}/class/{quote(class_name)}/round/{rn}",
                "rollback_url": f"/event/{event_id}/class/{quote(class_name)}/round/{rn}/rollback",
                "can_rollback": not is_current,
            })
        if rounds:
            history.append({"class_name": class_name, "rounds": rounds})

    return render_template(
        "round_history.html",
        event_id=event_id,
        event_name=ev["name"],
        history=history,
    )


@app.post("/event/<int:event_id>/class/<path:class_name>/round/<int:round_number>/rollback")
def rollback_to_round(event_id: int, class_name: str, round_number: int):
    """
    Delete all rounds AFTER round_number for this class, restoring loss/bye counts.
    This lets the user re-enter results for round_number and re-pair from there.
    """
    ev = get_event_or_404(event_id)
    if class_name not in CLASSES:
        abort(400, "Invalid class")

    db = get_db()
    max_rn = last_round_number(event_id, class_name)

    if round_number >= max_rn:
        # Nothing to roll back — already at or beyond this round
        return redirect(f"/event/{event_id}/class/{quote(class_name)}/round/{round_number}")

    # Find all completed (non-bye, non-third-place) matches after round_number
    # and restore the loser's loss count for each one
    later_matches = db.execute(
        """
        SELECT * FROM matches
        WHERE event_id=? AND class_name=? AND round_number>?
          AND status='complete' AND is_bye=0
        """,
        (event_id, class_name, round_number),
    ).fetchall()

    for m in later_matches:
        if m["winner_racer_id"] and not m["is_third_place"]:
            loser_id = (
                m["lane_right_racer_id"]
                if m["winner_racer_id"] == m["lane_left_racer_id"]
                else m["lane_left_racer_id"]
            )
            db.execute(
                "UPDATE racers SET losses = MAX(0, losses - 1) WHERE id=?",
                (loser_id,),
            )
        # Restore pair history count
        if m["lane_left_racer_id"] and m["lane_right_racer_id"]:
            ra, rb = _canonical_pair(m["lane_left_racer_id"], m["lane_right_racer_id"])
            db.execute(
                """
                UPDATE pair_history
                SET times_paired = CASE WHEN times_paired > 0 THEN times_paired - 1 ELSE 0 END
                WHERE event_id=? AND class_name=? AND racer_a=? AND racer_b=?
                """,
                (event_id, class_name, ra, rb),
            )

    # Restore bye counts for bye matches after round_number
    bye_matches = db.execute(
        """
        SELECT lane_left_racer_id AS bye_racer_id FROM matches
        WHERE event_id=? AND class_name=? AND round_number>? AND is_bye=1
        """,
        (event_id, class_name, round_number),
    ).fetchall()
    for bm in bye_matches:
        if bm["bye_racer_id"]:
            db.execute(
                "UPDATE racers SET byes_received = MAX(0, byes_received - 1) WHERE id=?",
                (bm["bye_racer_id"],),
            )

    # Delete all matches after round_number
    db.execute(
        "DELETE FROM matches WHERE event_id=? AND class_name=? AND round_number>?",
        (event_id, class_name, round_number),
    )

    # Also reset the current round's results so they can be re-entered
    # (mark pending matches in round_number as-is, undo completed ones)
    completed_in_round = db.execute(
        """
        SELECT * FROM matches
        WHERE event_id=? AND class_name=? AND round_number=?
          AND status='complete' AND is_bye=0
        """,
        (event_id, class_name, round_number),
    ).fetchall()

    for m in completed_in_round:
        if m["winner_racer_id"] and not m["is_third_place"]:
            loser_id = (
                m["lane_right_racer_id"]
                if m["winner_racer_id"] == m["lane_left_racer_id"]
                else m["lane_left_racer_id"]
            )
            db.execute(
                "UPDATE racers SET losses = MAX(0, losses - 1) WHERE id=?",
                (loser_id,),
            )
        if m["lane_left_racer_id"] and m["lane_right_racer_id"] and not m["is_third_place"]:
            ra, rb = _canonical_pair(m["lane_left_racer_id"], m["lane_right_racer_id"])
            db.execute(
                """
                UPDATE pair_history
                SET times_paired = CASE WHEN times_paired > 0 THEN times_paired - 1 ELSE 0 END
                WHERE event_id=? AND class_name=? AND racer_a=? AND racer_b=?
                """,
                (event_id, class_name, ra, rb),
            )
        db.execute(
            "UPDATE matches SET winner_racer_id=NULL, status='pending', completed_at=NULL WHERE id=?",
            (m["id"],),
        )

    db.commit()
    return redirect(f"/event/{event_id}/class/{quote(class_name)}/round/{round_number}")


# ---------------------------------------------------------------------------
# Routes – match results
# ---------------------------------------------------------------------------

@app.post("/match/<int:match_id>/winner")
def set_winner(match_id: int):
    db = get_db()
    m = db.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        return jsonify({"ok": False, "error": "Match not found"}), 404
    if m["status"] == "complete":
        return jsonify({"ok": True, "already_complete": True})

    winner_side = (request.json or {}).get("winner")  # "left" or "right"
    left_id, right_id = m["lane_left_racer_id"], m["lane_right_racer_id"]

    if winner_side not in ("left", "right") or not left_id or not right_id:
        return jsonify({"ok": False, "error": "Invalid winner"}), 400

    winner_id = left_id if winner_side == "left" else right_id
    loser_id = right_id if winner_id == left_id else left_id

    db.execute(
        "UPDATE matches SET winner_racer_id=?, status='complete', completed_at=datetime('now') WHERE id=?",
        (winner_id, match_id),
    )
    # 3rd-place matches don't add a loss — both racers are already eliminated
    if not m["is_third_place"]:
        db.execute("UPDATE racers SET losses = losses + 1 WHERE id=?", (loser_id,))
    inc_pair_history(m["event_id"], m["class_name"], left_id, right_id)
    db.commit()

    pending_count = db.execute(
        "SELECT COUNT(*) AS c FROM matches "
        "WHERE event_id=? AND class_name=? AND round_number=? AND status='pending'",
        (m["event_id"], m["class_name"], m["round_number"]),
    ).fetchone()["c"]

    return jsonify({"ok": True, "all_done": int(pending_count) == 0})


@app.post("/match/<int:match_id>/undo")
def undo_match(match_id: int):
    db = get_db()
    m = db.execute("SELECT * FROM matches WHERE id=?", (match_id,)).fetchone()
    if not m:
        return jsonify({"ok": False, "error": "Match not found"}), 404
    if m["is_bye"]:
        return jsonify({"ok": False, "error": "Cannot undo a BYE match."}), 400
    if m["status"] != "complete" or not m["winner_racer_id"]:
        return jsonify({"ok": False, "error": "Match is not complete."}), 400

    left_id, right_id = m["lane_left_racer_id"], m["lane_right_racer_id"]
    winner_id = m["winner_racer_id"]
    loser_id = right_id if winner_id == left_id else left_id

    # Block undo if either racer has already raced again after this match
    if m["completed_at"]:
        later = db.execute(
            """
            SELECT COUNT(*) AS c FROM matches
            WHERE event_id=? AND class_name=? AND status='complete'
              AND completed_at IS NOT NULL AND completed_at > ?
              AND (lane_left_racer_id IN (?,?) OR lane_right_racer_id IN (?,?))
            """,
            (m["event_id"], m["class_name"], m["completed_at"],
             left_id, right_id, left_id, right_id),
        ).fetchone()["c"]
        if int(later) > 0:
            return jsonify({
                "ok": False,
                "error": "Cannot undo: one of these racers already raced again after this result.",
            }), 400

    db.execute(
        "UPDATE matches SET winner_racer_id=NULL, status='pending', completed_at=NULL WHERE id=?",
        (match_id,),
    )
    # 3rd-place matches don't affect loss counts
    if not m["is_third_place"]:
        db.execute(
            "UPDATE racers SET losses = CASE WHEN losses > 0 THEN losses - 1 ELSE 0 END WHERE id=?",
            (loser_id,),
        )

    ra, rb = _canonical_pair(left_id, right_id)
    db.execute(
        """
        UPDATE pair_history
        SET times_paired = CASE WHEN times_paired > 0 THEN times_paired - 1 ELSE 0 END
        WHERE event_id=? AND class_name=? AND racer_a=? AND racer_b=?
        """,
        (m["event_id"], m["class_name"], ra, rb),
    )
    db.commit()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Routes – timer
# ---------------------------------------------------------------------------

@app.route("/event/<int:event_id>/timer")
def timer_page(event_id: int):
    default = int(request.args.get("default", "5"))
    next_url = request.args.get("next", f"/event/{event_id}/rounds/current")
    return render_template("timer.html", event_id=event_id,
                           default_minutes=default, next_url=next_url)


# ---------------------------------------------------------------------------
# Routes – final results
# ---------------------------------------------------------------------------

def get_class_standings(event_id: int, class_name: str) -> list[dict]:
    """
    Return all racers in a class ranked by placement.

    Ranking rules (double-elimination):
      1. Fewer losses = higher rank.
      2. Among racers with equal losses, whoever lasted longer
         (most recent completed match) ranks higher.
      3. If a 3rd-place tiebreaker was played, its winner is placed 3rd
         and the loser 4th — but only those two positions are swapped;
         no other racers are affected.
    """
    db = get_db()

    rows = db.execute(
        """
        SELECT r.id,
               r.name,
               r.losses,
               r.byes_received,
               MAX(CASE WHEN m.is_bye = 0 AND m.is_third_place = 0
                        THEN m.completed_at END) AS last_match_at,
               COUNT(CASE WHEN m.winner_racer_id = r.id
                           AND m.is_third_place = 0
                          THEN 1 END) AS wins
        FROM   racers r
        LEFT JOIN matches m
               ON (m.lane_left_racer_id = r.id OR m.lane_right_racer_id = r.id)
              AND m.status = 'complete'
        WHERE  r.event_id = ? AND r.class_name = ?
        GROUP  BY r.id
        ORDER  BY r.losses ASC, last_match_at DESC
        """,
        (event_id, class_name),
    ).fetchall()

    standings = [
        {
            "place": i + 1,
            "id": int(row["id"]),
            "name": row["name"],
            "losses": int(row["losses"]),
            "wins": int(row["wins"] or 0),
            "last_match_at": row["last_match_at"],
            "won_third_place": False,
        }
        for i, row in enumerate(rows)
    ]

    # Post-process: if a completed 3rd-place match exists, ensure its winner
    # sits at index 2 (3rd) and loser at index 3 (4th), touching nothing else.
    third_match = db.execute(
        """
        SELECT winner_racer_id, lane_left_racer_id, lane_right_racer_id
        FROM   matches
        WHERE  event_id = ? AND class_name = ? AND is_third_place = 1
          AND  status = 'complete'
        ORDER  BY id DESC LIMIT 1
        """,
        (event_id, class_name),
    ).fetchone()

    if third_match and third_match["winner_racer_id"]:
        winner_id = int(third_match["winner_racer_id"])
        loser_id = int(
            third_match["lane_right_racer_id"]
            if winner_id == int(third_match["lane_left_racer_id"])
            else third_match["lane_left_racer_id"]
        )

        # Find where each sits in the current standings
        idx = {s["id"]: i for i, s in enumerate(standings)}
        wi, li = idx.get(winner_id), idx.get(loser_id)

        if wi is not None and li is not None and wi != 2:
            # Swap winner into position 2 (3rd place) and loser into position 3
            standings[wi], standings[li] = standings[li], standings[wi]

        # Mark tiebreaker winner for the badge in results.html
        for s in standings:
            if s["id"] == winner_id:
                s["won_third_place"] = True

        # Re-number places after any swap
        for i, s in enumerate(standings):
            s["place"] = i + 1

    return standings


def event_is_complete(event_id: int, order: list[str]) -> bool:
    """
    An event is complete if it was explicitly finalized (status='complete'),
    OR every class is down to at most one racer still alive (losses < 2).
    """
    ev = get_event(event_id)
    if ev and ev["status"] == "complete":
        return True
    db = get_db()
    for class_name in order:
        alive = db.execute(
            "SELECT COUNT(*) AS n FROM racers WHERE event_id=? AND class_name=? AND losses<2",
            (event_id, class_name),
        ).fetchone()["n"]
        if alive > 1:
            return False
    return True


@app.route("/event/<int:event_id>/results")
def results(event_id: int):
    ev = get_event_or_404(event_id)
    order = event_class_order(ev)
    complete = event_is_complete(event_id, order)

    standings = {c: get_class_standings(event_id, c) for c in order}

    return render_template(
        "results.html",
        event_id=event_id,
        event_name=ev["name"],
        order=order,
        standings=standings,
        complete=complete,
        can_finalize=ev["status"] != "complete",
    )


@app.post("/event/<int:event_id>/finalize")
def finalize_event(event_id: int):
    ev = get_event_or_404(event_id)
    if ev["status"] != "complete":
        get_db().execute("UPDATE events SET status='complete' WHERE id=?", (event_id,))
        get_db().commit()
    return redirect(f"/event/{event_id}/results")


# ---------------------------------------------------------------------------
# Route – mobile access page (QR codes for TV views)
# ---------------------------------------------------------------------------

def _get_lan_ip() -> str:
    """Best-guess LAN IP of this machine (falls back to request host)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


@app.route("/event/<int:event_id>/mobile")
def mobile_access(event_id: int):
    ev = get_event_or_404(event_id)

    # In cloud mode the PUBLIC_URL env var gives us the real hostname.
    # In LAN mode we detect the machine's local IP.
    public_url = _os.environ.get("PUBLIC_URL", "").rstrip("/")
    if public_url:
        base = public_url
    else:
        port = request.host.split(":")[-1] if ":" in request.host else "80"
        base = f"http://{_get_lan_ip()}:{port}"

    return render_template(
        "mobile.html",
        event_id=event_id,
        event_name=ev["name"],
        base_url=base,
        signups_tv_url=f"{base}/event/{event_id}/signups/tv",
        pairs_tv_url=f"{base}/event/{event_id}/tv",
    )


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
