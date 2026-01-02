from flask import render_template, redirect, session, request, Flask, jsonify, url_for
from flask_session import Session
from werkzeug.security import check_password_hash, generate_password_hash
from helpers import login_required
from datetime import datetime, timezone
from cs50 import SQL
import traceback

app = Flask(__name__)

app.config["SESSION_PERMANENT"]= False
app.config["SESSION_TYPE"] = "filesystem"
Session(app)

# Database Configuration
db = SQL("sqlite:///notes.db")

db.execute("PRAGMA foreign_keys = ON;")

# Helper Function
# Time Format
def time_ago(val):
    if not val:
        return "Unknown"

    # Store current time
    timestamp = datetime.strptime(val, "%Y-%m-%d %H:%M:%S")
    timestamp = timestamp.replace(tzinfo=timezone.utc)

    time_now = datetime.now(timezone.utc)

    # Calculate Difference
    diff = time_now - timestamp

    seconds = diff.total_seconds()

    minutes = seconds // 60
    hours = seconds // 3600
    days = seconds // 86400


    if seconds < 60:
        return "just now"
    elif minutes < 60:
        return f"{int(minutes)} minute(s) ago"
    elif hours < 24:
        return f"{int(hours)} hour(s) ago"
    elif days == 1:
        return "yesterday"
    elif days < 7:
        return f"{int(days)} day(s) ago"
    elif days < 30:
        return f"{int(days // 7)} week(s) ago"
    elif days < 365:
        return f"{int(days // 30)} month(s) ago"
    else:
        return f"{int(days // 365)} year(s) ago"


app.jinja_env.filters["timeago"] = time_ago


# Quick Search Route
@app.route("/workspace/<int:project_id>/search-notes")
@login_required
def search_note(project_id):
    q = request.args.get("q", "")
    notes = db.execute(
        "SELECT * FROM notes WHERE project_id = ? AND owner_id = ? AND title LIKE ? ORDER BY id DESC"
        , project_id, session["user_id"], f"%{q}%" )
    return {"notes": notes}


@app.route("/")
@login_required
def index():
    projects = db.execute("""
    SELECT
        p.*,
        u.username AS owner_username
    FROM projects p
    JOIN users u ON u.id = p.owner_id
    WHERE
        p.owner_id = ?
        OR p.id IN (
            SELECT project_id
            FROM project_collaborators
            WHERE user_id = ?
        )
    ORDER BY p.last_updated DESC LIMIT 25
    """, session["user_id"], session["user_id"])

    return render_template("index.html", projects=projects)


@app.route("/collaboration")
@login_required
def collab_projects():
    # Get all projects that are collaborative
     projects = db.execute(
        "SELECT p.* FROM projects p JOIN project_collaborators pc ON p.id = pc.project_id WHERE pc.user_id = ? ORDER BY p.last_updated DESC", session["user_id"])

     return render_template("collaboration.html", active_page="collaboration", projects=projects)


@app.route("/workspace")
@login_required
def personal_projects():

    # Get all the personal projects
    projects = db.execute("SELECT * FROM projects WHERE is_collaborative = 0 AND owner_id = ? ORDER BY last_updated DESC", session["user_id"])

    return render_template("workspace.html", active_page="workspace", projects=projects)


@app.route("/add-project")
@login_required
def add_project():
    return render_template("add-project.html")


@app.route("/add-collab-project", methods=["GET", "POST"])
@login_required
def add_collab_project():
    if request.method == "POST":
        title = request.form.get("title")
        description = request.form.get("description")

        try:
            db.execute("INSERT INTO projects (title, description, is_collaborative, owner_id) VALUES (?, ?, ? , ?)", title, description, 1, session["user_id"])

            # Fetch the project_id of the newly created project
            new_project = db.execute("SELECT id FROM projects WHERE title = ? AND owner_id = ? ORDER BY id DESC LIMIT 1",
                                     title, session["user_id"])
            project_id = new_project[0]["id"]


            # Add the owner as the first collaborator
            db.execute(
                "INSERT INTO project_collaborators (project_id, role, user_id) VALUES (?, ?, ?)",
                project_id, "owner", session["user_id"]
            )
        except Exception as e:
            traceback.print_exc()
            return render_template("error.html", message="Adding collaboration failed")
        return redirect("/collaboration")

    return render_template("add-collab-project.html")


@app.route("/add-personal-project", methods=["GET", "POST"])
@login_required
def add_personal_project():
    if request.method == "POST":
        title = request.form.get("title")
        description = request.form.get("description")

        # TO-DO: Validate title before inseting
        try:
            db.execute("INSERT INTO projects (title, description, is_collaborative, owner_id) VALUES (?, ?, ?, ?)", title, description, 0, (session["user_id"],))

        except Exception as e:
            traceback.print_exc()  # helpful in dev mode
            return render_template("error.html", message="Adding project failed.")
        return redirect("/")

    return render_template("add-personal-project.html")



@app.route("/workspace/<int:project_id>")
@login_required
def personal_project(project_id):
    project = db.execute(
        "SELECT * FROM projects WHERE owner_id = ? AND id = ?",
        session["user_id"], project_id
    )
    entries = db.execute("""
    SELECT
        n.id,
        n.title,
        n.contents AS body,
        NULL AS code,
        NULL AS language,
        NULL AS cause,
        NULL AS is_resolved,
        'note' AS type,
        n.project_id,
        n.created_at,
        n.last_updated
    FROM notes n
    WHERE n.created_by = ?
    AND n.project_id = ?

    UNION ALL

    SELECT
        c.id,
        c.title,
        NULL AS body,
        c.code,
        c.language,
        NULL AS cause,
        NULL AS is_resolved,
        'code' AS type,
        c.project_id,
        c.created_at,
        c.last_updated
    FROM code_snippets c
    WHERE c.created_by = ?
    AND c.project_id = ?

    UNION ALL

    SELECT
        e.id,
        e.title,
        NULL AS body,
        NULL AS code,
        NULL AS language,
        e.cause,
        e.is_resolved,
        'error' AS type,
        e.project_id,
        e.created_at,
        e.last_updated
    FROM error_logs e
    WHERE e.created_by = ?
    AND e.project_id = ?

    ORDER BY created_at DESC;
    """, session["user_id"], project_id, session["user_id"], project_id, session["user_id"], project_id)

    # since db.execute returns a list, grab the first row
    if not project:
        return "Project not found", 404

    # Return project's owner name
    owner = db.execute("SELECT * FROM users WHERE id = ?", session["user_id"])
    owner = owner[0]
    project = project[0]

    return render_template("project.html", project=project, entries=entries, owner=owner)



@app.route("/collaboration/<int:project_id>")
@login_required
def collab_project(project_id):
    user_id = session["user_id"]

    # Get the project
    project_rows = db.execute("SELECT * FROM projects WHERE id = ?", project_id)
    if not project_rows:
        return "Project not found", 404
    project = project_rows[0]

    # Get project owner
    owner = db.execute("SELECT id, username FROM users WHERE id = ?", project["owner_id"])[0]

    # Get collaborators
    collaborators = db.execute("""
        SELECT u.id, u.username, pc.role
        FROM project_collaborators pc
        JOIN users u ON u.id = pc.user_id
        WHERE pc.project_id = ?
    """, project_id)

    # Check if current user has access
    is_owner = project["owner_id"] == user_id
    is_collab = is_owner or any(c["id"] == user_id for c in collaborators)
    if not is_collab:
        return "Unauthorized", 403

    # Get notes with proper username aliases
    entries = db.execute("""
        SELECT
            n.id,
            n.title,
            n.contents AS body,
            NULL AS code,
            NULL AS language,
            NULL AS cause,
            NULL AS is_resolved,
            'note' AS type,
            n.project_id,
            n.created_at,
            n.last_updated,
            creator.username AS created_by_username,
            editor.username AS last_edited_by_username
        FROM notes n
        LEFT JOIN users creator ON creator.id = n.created_by
        LEFT JOIN users editor ON editor.id = n.last_edited_by
        WHERE n.project_id = ?

        UNION ALL

        SELECT
            c.id,
            c.title,
            NULL AS body,
            c.code,
            c.language,
            NULL AS cause,
            NULL AS is_resolved,
            'code' AS type,
            c.project_id,
            c.created_at,
            c.last_updated,
            creator.username AS created_by_username,
            editor.username AS last_edited_by_username
        FROM code_snippets c
        LEFT JOIN users creator ON creator.id = c.created_by
        LEFT JOIN users editor ON editor.id = c.last_edited_by
        WHERE c.project_id = ?

        UNION ALL

        SELECT
            e.id,
            e.title,
            NULL AS body,
            NULL AS code,
            NULL AS language,
            e.cause,
            e.is_resolved,
            'error' AS type,
            e.project_id,
            e.created_at,
            e.last_updated,
            creator.username AS created_by_username,
            editor.username AS last_edited_by_username
        FROM error_logs e
        LEFT JOIN users creator ON creator.id = e.created_by
        LEFT JOIN users editor ON editor.id = e.last_edited_by
        WHERE e.project_id = ?

        ORDER BY created_at DESC;
    """, project_id, project_id, project_id)

    return render_template(
        "project.html",
        project=project,
        entries=entries,
        owner=owner,
        is_owner=is_owner,
        is_collab=is_collab,
        collaborators=collaborators
    )


@app.route("/workspace/<int:project_id>/delete-project", methods=["GET", "POST"])
@login_required
def delete_project(project_id):
    user_id = session["user_id"]

    project = db.execute(
        "SELECT * FROM projects WHERE id = ? AND owner_id = ?",
        project_id,
        user_id
    )

    if not project:
        abort(403)  # not owner or project doesn't exist

    db.execute("DELETE FROM projects WHERE id = ?", project_id)

    return redirect(f"/workspace")

@app.route("/pin-project/<int:project_id>", methods=["POST"])
@login_required
def pin_project(project_id):
    user_id = session["user_id"]

    project = db.execute("""
        SELECT p.*
        FROM projects p
        LEFT JOIN project_collaborators c ON p.id = c.project_id
        WHERE p.id = ?
          AND (p.owner_id = ? OR c.user_id = ?)
    """, project_id, user_id, user_id)

    if not project:
        flash("You are not allowed to pin this project.", "error")
        return redirect(url_for("projects"))

    current_state = project[0]["pinned"]
    new_state = 0 if current_state else 1

    db.execute(
        "UPDATE projects SET pinned = ? WHERE id = ?",
        new_state,
        project_id
    )

    return redirect(url_for("index", project_id=project_id))


@app.route("/projects/<int:project_id>/add", methods=["GET", "POST"])
def add_entry(project_id):
    project = db.execute("SELECT * FROM projects WHERE id = ?", project_id)
    if not project:
        abort(404)

    project = project[0]
    entry_type = request.form.get("entry_type")
    title = request.form.get("title")
    user_id = session["user_id"]

    if request.method == "POST":
        if project["is_collaborative"]:
            redirect_url = f"/collaboration/{project_id}"
        else:
            redirect_url = f"/workspace/{project_id}"

        if entry_type == "note":
            db.execute("""
                INSERT INTO notes (title, contents, created_by, project_id)
                VALUES (?, ?, ?, ?)
            """,
            title,
            request.form.get("contents"),
            user_id,
            project_id)

        elif entry_type == "code":
            db.execute("""
                INSERT INTO code_snippets (title, code, language, created_by, project_id)
                VALUES (?, ?, ?, ?, ?)
            """,
            title,
            request.form.get("code"),
            request.form.get("language"),
            user_id,
            project_id)

        elif entry_type == "error":
            db.execute("""
                INSERT INTO error_logs (title, cause, is_resolved, created_by, project_id)
                VALUES (?, ?, ?, ?, ?)
            """,
            title,
            request.form.get("error_message"),
            0,
            user_id,
            project_id)
        time_now = datetime.now(timezone.utc)

        db.execute("UPDATE projects SET last_updated = ? WHERE id = ?", time_now, project_id)

        return redirect(redirect_url)

    return render_template("add-entry.html", project=project)


@app.route("/<int:project_id>/add-note", methods=["GET", "POST"])
@login_required
def add_note(project_id):
    project = db.execute("SELECT * FROM projects WHERE id = ?", project_id)
    project = project[0] if project else None  # get first row or None

    is_allowed = (
        project["owner_id"] == session["user_id"]
        or db.execute(
            """
            SELECT 1 FROM project_collaborators
            WHERE project_id = ? AND user_id = ?
            """,
            project_id, session["user_id"]
        )
    )

    if not is_allowed:
        return "Unauthorized", 403


    if request.method == "POST":
        title = request.form.get("title")
        contents = request.form.get("content")



        if not title:
            return render_template(
                "add_note.html",
                project=project,
                error="Title is required"
            )


        # Store the current time for tracking last updated
        time_now = datetime.now(timezone.utc)
        try:
            note_id = db.execute("INSERT INTO notes (title, contents, created_by, last_edited_by, project_id) VALUES (?, ?, ?, ?, ?)", title, contents, session["user_id"], session["user_id"], project_id)
            db.execute("UPDATE projects SET last_updated = ? WHERE id = ?", time_now, project_id)

            if project["is_collaborative"]:
                redirect_url = f"/collaboration/{project_id}/{note_id}"
            else:
                redirect_url = f"/workspace/{project_id}/{note_id}"
        except Exception as e:
            traceback.print_exc()  # helpful in dev mode

            return render_template("error.html", message="Adding notes failed.")
        return redirect(redirect_url)

    return render_template("add_note.html", project=project)


@app.route(
    "/project/<int:project_id>/entry/<string:entry_type>/<int:entry_id>/edit",
    methods=["GET", "POST"]
)
@login_required
def edit_entry(project_id, entry_type, entry_id):

    project = db.execute(
        "SELECT * FROM projects WHERE id = ?",
        project_id
    )

    if not project:
        return "Project not found", 404

    project = project[0]


    is_owner = project["owner_id"] == session["user_id"]

    is_collaborator = db.execute("""
        SELECT 1 FROM project_collaborators
        WHERE project_id = ? AND user_id = ?
    """, project_id, session["user_id"])

    if not (is_owner or is_collaborator):
        return "Unauthorized", 403


    if entry_type not in ("note", "code", "error"):
        return "Invalid entry type", 404

    table_map = {
        "note": "notes",
        "code": "code_snippets",
        "error": "error_logs"
    }

    entry = db.execute(
        f"SELECT * FROM {table_map[entry_type]} WHERE id = ? AND project_id = ?",
        entry_id, project_id
    )

    if not entry:
        return "Entry not found", 404

    entry = entry[0]

    if request.method == "POST":
        time_now = datetime.now(timezone.utc)

        try:
            if entry_type == "note":
                contents = request.form.get("content")
                db.execute("""
                    UPDATE notes
                    SET contents = ?, last_updated = ?, last_edited_by = ?
                    WHERE id = ? AND project_id = ?
                """, contents, time_now, session["user_id"], entry_id, project_id)

            elif entry_type == "code":
                code = request.form.get("code")
                language = request.form.get("language")
                db.execute("""
                    UPDATE code_snippets
                    SET code = ?, language = ?, last_updated = ?, last_edited_by = ?
                    WHERE id = ? AND project_id = ?
                """, code, language, time_now, session["user_id"], entry_id, project_id)

            elif entry_type == "error":
                cause = request.form.get("cause")
                is_resolved = 1 if request.form.get("is_resolved") else 0
                db.execute("""
                    UPDATE error_logs
                    SET cause = ?, is_resolved = ?, last_updated = ?, last_edited_by = ?
                    WHERE id = ? AND project_id = ?
                """, cause, is_resolved, time_now, session["user_id"], entry_id, project_id)

        except Exception:
            traceback.print_exc()
            return render_template("error.html", message="Editing entry failed.")

        redirect_url = (
            f"/collaboration/{project_id}"
            if project["is_collaborative"]
            else f"/workspace/{project_id}"
        )

        return redirect(redirect_url)

    # 🖼 Render correct editor
    template_map = {
        "note": "edit_note.html",
        "code": "edit_code.html",
        "error": "edit_error.html"
    }

    return render_template(
        template_map[entry_type],
        project=project,
        entry=entry
    )


@app.route("/notes/<int:project_id>/<int:code_id>/view-code")
def view_code(project_id, code_id):
    rows = db.execute(
        "SELECT * FROM code_snippets WHERE id = ? AND project_id = ?",
        code_id, project_id
    )

    # Error handling
    if not rows:
        return "Note not found" ,404

    note = rows[0]
    project_rows = db.execute(
        "SELECT * FROM projects WHERE id = ?",
        project_id
    )

    # Error handling
    if not project_rows:
        return "Project not found" ,404

    # Destructuring
    project = project_rows[0]

    # Return note type
    note_type = "collaborative" if project["is_collaborative"] else "personal"


    # Pass the note dictionary to the template.
    return render_template("view_note.html", note=note, note_type=note_type)


@app.route("/notes/<int:project_id>/<int:note_id>/view-note")
def view_note(project_id, note_id):
    # Query the database for the requested note.
    # db.execute() always returns a list of dictionaries, even if only 1 row is found.
    rows = db.execute(
        "SELECT * FROM notes WHERE id = ? AND project_id = ?",
        note_id, project_id
    )

    # Error handling
    if not rows:
        return "Note not found" ,404

    note = rows[0]
    project_rows = db.execute(
        "SELECT * FROM projects WHERE id = ?",
        project_id
    )

    # Error handling
    if not project_rows:
        return "Project not found" ,404

    # Destructuring
    project = project_rows[0]

    # Return note type
    note_type = "collaborative" if project["is_collaborative"] else "personal"


    # Pass the note dictionary to the template.
    return render_template("view_note.html", note=note, note_type=note_type)


@app.route("/notes/<int:project_id>/<int:error_id>/view-error")
def view_error(project_id, error_id):
    # Query the database for the requested note.
    # db.execute() always returns a list of dictionaries, even if only 1 row is found.
    rows = db.execute(
        "SELECT * FROM error_logs WHERE id = ? AND project_id = ?",
        error_id, project_id
    )

    # Error handling
    if not rows:
        return "Note not found" ,404

    note = rows[0]
    project_rows = db.execute(
        "SELECT * FROM projects WHERE id = ?",
        project_id
    )

    # Error handling
    if not project_rows:
        return "Project not found" ,404

    # Destructuring
    project = project_rows[0]

    # Return note type
    note_type = "collaborative" if project["is_collaborative"] else "personal"


    # Pass the note dictionary to the template.
    return render_template("view_note.html", note=note, note_type=note_type)


@app.route("/workspace/<int:project_id>/<string:entry_type>/<int:entry_id>/delete", methods=["GET", "POST"])
@login_required
def delete_entry(project_id, entry_type, entry_id):
    user_id = session["user_id"]

    # Get project
    project_rows = db.execute("SELECT * FROM projects WHERE id = ?", project_id)
    if not project_rows:
        return "Project not found", 404
    project = project_rows[0]

    # Permission: owner OR collaborator
    collaborators = db.execute("""
        SELECT user_id FROM project_collaborators WHERE project_id = ?
    """, project_id)

    allowed_users = [project["owner_id"]] + [c["user_id"] for c in collaborators]
    if user_id not in allowed_users:
        return "Unauthorized", 403

    # Map entry types
    entry_map = {
        "note": ("notes", "contents"),
        "code": ("code_snippets", "code"),
        "error": ("error_logs", "cause")
    }

    if entry_type not in entry_map:
        return "Invalid entry type", 400

    table, content_field = entry_map[entry_type]

    # Fetch entry
    entry_rows = db.execute(
        f"SELECT * FROM {table} WHERE id = ? AND project_id = ?",
        entry_id, project_id
    )
    if not entry_rows:
        return "Entry not found", 404

    entry = entry_rows[0]

    # OPTIONAL: Restrict delete to creator OR owner
    if entry["created_by"] != user_id and project["owner_id"] != user_id:
        return "You cannot delete this entry", 403

    if request.method == "POST":
        try:
            db.execute(
                f"DELETE FROM {table} WHERE id = ? AND project_id = ?",
                entry_id, project_id
            )
        except Exception:
            traceback.print_exc()
            return render_template("error.html", message="Failed to delete entry.")

        # Redirect based on project type
        if project["is_collaborative"]:
            return redirect(f"/collaboration/{project_id}")
        return redirect(f"/workspace/{project_id}")

    return render_template(
        "delete_entry.html",
        project=project,
        entry=entry,
        entry_type=entry_type
    )

@app.route("/users/search")
def search_users():
    q = request.args.get("q", "").strip()

    if len(q) < 2:
        return jsonify([])

    users = db.execute(
        """
        SELECT id, username FROM users WHERE username LIKE ? AND id != ? LIMIT 5
        """,
        f"%{q}%",
        session["user_id"]
    )

    return jsonify(users)


@app.route("/projects/<int:project_id>/add-collaborator", methods=["POST", "GET"])
def add_collaborator(project_id):
    user_id = request.form.get("user_id")

    if not user_id:
        return "Invalid user", 400

    project = db.execute(
        "SELECT * FROM projects WHERE id = ?",
        project_id
    )

    if not project:
        return "Project not found", 404

    project = project[0]

    if project["owner_id"] != session["user_id"]:
        return "Unauthorized", 403

    try:
        db.execute(
            "INSERT INTO project_collaborators (project_id, user_id) VALUES (?, ?)",
            project_id, user_id
        )
    except:
        return "User already a collaborator", 400

    return redirect(url_for("collab_project", project_id=project_id))


@app.route("/login", methods=["GET", "POST"])
def login():
    """Log user in"""

    session.clear()
    errors = {}

    # User reached route via POST (as by submitting a form via POST)
    if request.method == "POST":
        username  = request.form.get("username")
        # Ensure username was submitted
        if not username:
            errors["username"] = "Username is required"

        # Ensure password was submitted
        elif not request.form.get("password"):
             errors["password"] = "Password is required"

        # Query database for username
        rows = db.execute(
            "SELECT * FROM users WHERE username = ?", username
        )
        # Ensure username exists and password is correct
        if len(rows) != 1 or not check_password_hash(
            rows[0]["hash"], request.form.get("password")
        ):
            errors["message"] = "Invalid username or password"

        if errors:
            return render_template("login.html", errors=errors)
        # Remember which user has logged in
        session["user_id"] = rows[0]["id"]

        # Redirect user to home page
        return redirect("/")

    # User reached route via GET (as by clicking a link or via redirect)
    else:
        return render_template("login.html", errors=errors)


@app.route("/register", methods=["GET", "POST"])
def register():
    errors = {}

    if request.method == "POST":
        # Get values
        username = request.form.get("username")
        password = request.form.get("password")
        confirmation = request.form.get("confirmation")

        # Error handling
        if not username:
            errors["username"] = "Username is required"
        if not password:
            errors["password"] = "Password is required"
        elif len(password) < 8:
            errors["password"] = "Password must be at least 8 characters"
        if not confirmation:
            errors["confirmation"] = "Password must be confirmed"
        if password != confirmation:
            errors["confirmation"] = "Password do not match"

        rows = db.execute("SELECT 1 FROM users WHERE username = ? LIMIT 1", username)
        if rows:
            errors["username"] = "Username already exists"
            return render_template("register.html", errors=errors)

        # Hash the password
        hashed_password = generate_password_hash(password)

        # Try to insert the user into database
        try:
            db.execute("INSERT INTO users (username, hash) VALUES (?, ?)",
                       username,
                       hashed_password)
        except Exception as e:
            traceback.print_exc()  # helpful in dev mode

        if errors:
            return render_template("register.html", errors=errors)

        # Fetch new users id
        user = db.execute("SELECT id from users WHERE username = ?", username)
        session["user_id"] = user[0]["id"]

        return redirect("/")

    return render_template("register.html", errors={})


@app.route("/logout")
def logout():
    session.clear()

    return redirect("/")
