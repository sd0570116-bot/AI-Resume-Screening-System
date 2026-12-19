
import os
import uuid
import secrets

from flask import (
    Flask, render_template, request, session,
    redirect, url_for, send_from_directory, abort
)

from werkzeug.utils import secure_filename
import pymupdf
import mysql.connector

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


app = Flask(__name__)

app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"pdf"}

SKILL_BANK = [
    "Python", "Java", "SQL", "MySQL", "Flask",
    "Django", "HTML", "CSS", "JavaScript",
    "AWS", "Azure", "Linux", "Networking",
    "Windows Server", "Machine Learning",
    "NLP", "Excel", "Power BI"
]


# DATABASE CONNECTION
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "resume_screening"),
        port=int(os.getenv("DB_PORT", "3306"))
    )


# PDF VALIDATION
def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# AI MATCHING SCORE
def calculate_ai_score(resume_text, job_description):

    documents = [resume_text, job_description]

    vectorizer = TfidfVectorizer(stop_words="english")
    tfidf_matrix = vectorizer.fit_transform(documents)

    similarity = cosine_similarity(
        tfidf_matrix[0:1],
        tfidf_matrix[1:2]
    )

    return round(float(similarity[0][0]) * 100, 2)


# HOME PAGE
@app.route("/")
def home():
    return render_template("index.html")


# RESUME UPLOAD
@app.route("/upload", methods=["GET", "POST"])
def upload_resume():

    if request.method == "GET":
        return render_template("upload.html")

    candidate_name = request.form.get(
        "candidate_name", ""
    ).strip()

    email = request.form.get(
        "email", ""
    ).strip().lower()

    job_title = request.form.get(
        "job_title", ""
    ).strip()

    job_description = request.form.get(
        "job_description", ""
    ).strip()

    resume = request.files.get("resume")

    if not all([
        candidate_name,
        email,
        job_title,
        job_description
    ]):
        return render_template(
            "upload.html",
            error="Please fill in all required fields."
        )

    if len(candidate_name) > 100 or len(email) > 150:
        return render_template(
            "upload.html",
            error="Name or email is too long."
        )

    if "@" not in email or "." not in email.split("@")[-1]:
        return render_template(
            "upload.html",
            error="Please enter a valid email address."
        )

    if not resume or resume.filename == "":
        return render_template(
            "upload.html",
            error="Please select a PDF resume."
        )

    if not allowed_file(resume.filename):
        return render_template(
            "upload.html",
            error="Only PDF files are allowed."
        )

    if not secure_filename(resume.filename):
        return render_template(
            "upload.html",
            error="Invalid file name."
        )

    filename = str(uuid.uuid4()) + ".pdf"

    filepath = os.path.join(
        app.config["UPLOAD_FOLDER"],
        filename
    )

    resume.save(filepath)

    # EXTRACT PDF TEXT
    try:
        with pymupdf.open(filepath) as pdf:
            resume_text = "\n".join(
                page.get_text() for page in pdf
            )

    except Exception as e:
        print("PDF Error:", e)

        if os.path.exists(filepath):
            os.remove(filepath)

        return render_template(
            "upload.html",
            error="Unable to read this PDF."
        )

    if not resume_text.strip():

        if os.path.exists(filepath):
            os.remove(filepath)

        return render_template(
            "upload.html",
            error="No readable text found. Scanned PDFs need OCR."
        )

    # FIND REQUIRED SKILLS
    required_skills = [
        skill for skill in SKILL_BANK
        if skill.lower() in job_description.lower()
    ]

    # MATCHED SKILLS
    matched_skills = [
        skill for skill in required_skills
        if skill.lower() in resume_text.lower()
    ]

    # MISSING SKILLS
    missing_skills = [
        skill for skill in required_skills
        if skill not in matched_skills
    ]

    # CALCULATE SCORE
    try:
        score = calculate_ai_score(
            resume_text,
            job_description
        )
    except ValueError:
        score = 0.0

    # SAVE IN DATABASE
    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        sql = """
            INSERT INTO candidates
            (
                candidate_name,
                email,
                resume_file,
                extracted_text,
                match_score
            )
            VALUES (%s, %s, %s, %s, %s)
        """

        values = (
            candidate_name,
            email,
            filename,
            resume_text,
            score
        )

        cursor.execute(sql, values)
        conn.commit()

    except mysql.connector.Error as e:

        if conn:
            conn.rollback()

        print("Database Error:", e)

        if os.path.exists(filepath):
            os.remove(filepath)

        return render_template(
            "upload.html",
            error="Database error. Please check database settings."
        ), 500

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()

    # DISPLAY RESULTS
    return render_template(
        "results.html",
        candidate_name=candidate_name,
        email=email,
        job_title=job_title,
        score=score,
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        total_skills=len(required_skills),
        resume_length=len(resume_text)
    )


# ADMIN LOGIN
@app.route("/admin-login", methods=["GET", "POST"])
def admin_login():

    if session.get("admin_logged_in"):
        return redirect(url_for("dashboard"))

    if request.method == "POST":

        password = request.form.get("password", "")
        admin_password = os.getenv("ADMIN_PASSWORD", "")

        if not admin_password:
            return render_template(
                "login.html",
                error="Admin password is not configured."
            ), 500

        if secrets.compare_digest(password, admin_password):
            session["admin_logged_in"] = True
            return redirect(url_for("dashboard"))

        return render_template(
            "login.html",
            error="Incorrect admin password."
        )

    return render_template("login.html")


# ADMIN DASHBOARD
@app.route("/dashboard")
def dashboard():

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                COUNT(*) AS total_candidates,
                COALESCE(ROUND(AVG(match_score), 1), 0) AS average_score,
                COALESCE(MAX(match_score), 0) AS highest_score
            FROM candidates
        """)

        stats = cursor.fetchone()

        cursor.execute("""
            SELECT
                id,
                candidate_name,
                email,
                match_score
            FROM candidates
            ORDER BY id DESC
            LIMIT 5
        """)

        recent_candidates = cursor.fetchall()

        return render_template(
            "dashboard.html",
            total_candidates=stats["total_candidates"],
            average_score=stats["average_score"],
            highest_score=stats["highest_score"],
            recent_candidates=recent_candidates
        )

    except mysql.connector.Error as e:
        print("Dashboard Database Error:", e)
        return "Database error while loading dashboard.", 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# CANDIDATE RANKING
@app.route("/ranking")
def ranking():

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT
                id,
                candidate_name,
                email,
                resume_file,
                match_score,
                created_at
            FROM candidates
            ORDER BY match_score DESC, id DESC
        """)

        candidates = cursor.fetchall()

        return render_template(
            "ranking.html",
            candidates=candidates
        )

    except mysql.connector.Error as e:
        print("Ranking Database Error:", e)
        return "Database error while loading candidate ranking.", 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# CANDIDATE DETAILS
@app.route("/candidate/<int:candidate_id>")
def candidate_detail(candidate_id):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT * FROM candidates WHERE id = %s",
            (candidate_id,)
        )

        candidate = cursor.fetchone()

        if not candidate:
            return "Candidate not found.", 404

        return render_template(
            "candidate_detail.html",
            candidate=candidate
        )

    except mysql.connector.Error as e:
        print("Candidate Details Error:", e)
        return "Database error while loading candidate details.", 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# DOWNLOAD RESUME
@app.route("/download-resume/<filename>")
def download_resume(filename):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    safe_filename = os.path.basename(filename)

    if (
        safe_filename != filename
        or not safe_filename.lower().endswith(".pdf")
    ):
        abort(404)

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT id FROM candidates WHERE resume_file = %s",
            (safe_filename,)
        )

        candidate = cursor.fetchone()

        if not candidate:
            abort(404)

        filepath = os.path.join(
            app.config["UPLOAD_FOLDER"],
            safe_filename
        )

        if not os.path.isfile(filepath):
            abort(404)

        return send_from_directory(
            app.config["UPLOAD_FOLDER"],
            safe_filename,
            as_attachment=True
        )

    except mysql.connector.Error as e:
        print("Download Database Error:", e)
        return "Unable to download resume.", 500

    finally:
        if cursor:
            cursor.close()

        if conn:
            conn.close()


# DELETE CANDIDATE
@app.route("/delete-candidate/<int:candidate_id>", methods=["POST"])
def delete_candidate(candidate_id):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    conn = None
    cursor = None
    filename = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute(
            "SELECT resume_file FROM candidates WHERE id = %s",
            (candidate_id,)
        )

        candidate = cursor.fetchone()

        if not candidate:
            return "Candidate not found.", 404

        filename = candidate["resume_file"]

        cursor.execute(
            "DELETE FROM candidates WHERE id = %s",
            (candidate_id,)
        )

        conn.commit()

    except mysql.connector.Error as e:

        if conn:
            conn.rollback()

        print("Delete Candidate Error:", e)
        return "Unable to delete candidate.", 500

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()

    # REMOVE LOCAL PDF IF IT EXISTS
    if filename:

        safe_filename = os.path.basename(filename)

        if (
            safe_filename == filename
            and safe_filename.lower().endswith(".pdf")
        ):
            filepath = os.path.join(
                app.config["UPLOAD_FOLDER"],
                safe_filename
            )

            if os.path.isfile(filepath):
                try:
                    os.remove(filepath)
                except OSError as e:
                    print("PDF Delete Error:", e)

    return redirect(url_for("ranking"))


# ADMIN LOGOUT
@app.route("/admin-logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


# FILE SIZE ERROR
@app.errorhandler(413)
def file_too_large(error):
    return render_template(
        "upload.html",
        error="File is too large. Maximum allowed size is 5 MB."
    ), 413


# RUN APPLICATION
if __name__ == "__main__":
    app.run(debug=True)
