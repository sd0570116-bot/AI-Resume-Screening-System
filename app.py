
import os
import uuid
import secrets

from flask import (
    Flask, render_template, request,
    session, redirect, url_for,
    send_from_directory, abort
)

from werkzeug.utils import secure_filename
import pymupdf
import mysql.connector

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


app = Flask(__name__)

# Security Settings
app.secret_key = os.getenv("SECRET_KEY") or secrets.token_hex(32)

# Project Settings
BASE_DIR = os.path.abspath(os.path.dirname(__file__))
UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")

app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)

ALLOWED_EXTENSIONS = {"pdf"}

# Skills Database
SKILL_BANK = [
    "Python", "Java", "SQL", "MySQL", "Flask",
    "Django", "HTML", "CSS", "JavaScript",
    "AWS", "Azure", "Linux", "Networking",
    "Windows Server", "Machine Learning",
    "NLP", "Excel", "Power BI"
]


# MySQL Database Connection
def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "resume_screening"),
        port=int(os.getenv("DB_PORT", "3306"))
    )


# Check PDF Extension
def allowed_file(filename):
    return (
        "." in filename
        and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS
    )


# AI Resume Matching Function
def calculate_ai_score(resume_text, job_description):

    documents = [resume_text, job_description]

    vectorizer = TfidfVectorizer(stop_words="english")
    tfidf_matrix = vectorizer.fit_transform(documents)

    similarity = cosine_similarity(
        tfidf_matrix[0:1],
        tfidf_matrix[1:2]
    )

    return round(similarity[0][0] * 100)


# Home Page
@app.route("/")
def home():
    return render_template("index.html")


# Resume Upload Page
@app.route("/upload", methods=["GET", "POST"])
def upload_resume():

    if request.method == "POST":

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

        # Validate Form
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

        original_name = secure_filename(resume.filename)

        if not original_name:
            return render_template(
                "upload.html",
                error="Invalid file name."
            )

        # Generate Unique File Name
        filename = str(uuid.uuid4()) + ".pdf"

        filepath = os.path.join(
            app.config["UPLOAD_FOLDER"],
            filename
        )

        resume.save(filepath)

        # Extract PDF Text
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
                error="Unable to read this PDF. Please try another PDF."
            )

        if not resume_text.strip():

            if os.path.exists(filepath):
                os.remove(filepath)

            return render_template(
                "upload.html",
                error="No readable text found. Scanned PDFs need OCR."
            )

        # Find Required Skills
        required_skills = [
            skill for skill in SKILL_BANK
            if skill.lower() in job_description.lower()
        ]

        # Find Matched Skills
        matched_skills = [
            skill for skill in required_skills
            if skill.lower() in resume_text.lower()
        ]

        # Find Missing Skills
        missing_skills = [
            skill for skill in required_skills
            if skill not in matched_skills
        ]

        # Calculate AI Similarity Score
        try:
            score = calculate_ai_score(
                resume_text,
                job_description
            )
        except ValueError:
            score = 0

        # Save Candidate in MySQL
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

            print("Candidate saved successfully!")

        except mysql.connector.Error as e:

            if conn:
                conn.rollback()

            print("Database Error:", e)

            if os.path.exists(filepath):
                os.remove(filepath)

            return render_template(
                "upload.html",
                error="Database error. Please check database settings."
            )

        finally:

            if cursor:
                cursor.close()

            if conn:
                conn.close()

        # Display Results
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

    return render_template("upload.html")


# Admin Login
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
            )

        if secrets.compare_digest(password, admin_password):
            session["admin_logged_in"] = True
            return redirect(url_for("dashboard"))

        return render_template(
            "login.html",
            error="Incorrect admin password."
        )

    return render_template("login.html")


# Admin Dashboard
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


# Candidate Ranking - Admin Only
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


# Download Candidate Resume - Admin Only
@app.route("/download-resume/<filename>")
def download_resume(filename):

    if not session.get("admin_logged_in"):
        return redirect(url_for("admin_login"))

    # Validate filename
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

        # Check that the file belongs to a database candidate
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


# Admin Logout
@app.route("/admin-logout")
def admin_logout():
    session.clear()
    return redirect(url_for("admin_login"))


# File Size Error
@app.errorhandler(413)
def file_too_large(error):
    return render_template(
        "upload.html",
        error="File is too large. Maximum allowed size is 5 MB."
    ), 413


# Run Flask Application
if __name__ == "__main__":
    app.run(debug=True)
