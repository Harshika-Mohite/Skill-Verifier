# app.py — FINAL VERSION: EMAIL ON UPLOAD + AUTO REPORT SEND
import os
import json
import uuid
import threading
from datetime import datetime
from flask import Flask, request, render_template, redirect, url_for, send_from_directory, flash, session
from werkzeug.utils import secure_filename
from PIL import Image
import pytesseract
from pdf2image import convert_from_path
from flask_mail import Mail, Message
from dotenv import load_dotenv

# ReportLab
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import inch
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_CENTER
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from reportlab.lib import colors

load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("FLASK_SECRET", "ultra-secret-2025")
app.config["UPLOAD_FOLDER"] = "uploads"
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024

# Email config
app.config.update(
    MAIL_SERVER="smtp.gmail.com",
    MAIL_PORT=587,
    MAIL_USE_TLS=True,
    MAIL_USERNAME=os.getenv("MAIL_USERNAME"),
    MAIL_PASSWORD=os.getenv("MAIL_PASSWORD")
)
mail = Mail(app)

os.makedirs("uploads", exist_ok=True)

# Tesseract
pytesseract.pytesseract.tesseract_cmd = os.getenv(
    "TESSERACT_PATH", r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)

# OpenAI
try:
    from openai import OpenAI
    client = OpenAI(api_key=os.getenv("OPENAI_API_KEY")) if os.getenv("OPENAI_API_KEY") else None
except:
    client = None

ALLOWED_EXT = {"png", "jpg", "jpeg", "pdf"}

# ========================= PDF GENERATOR (unchanged) =========================
def generate_pdf_report(data):
    pdf_path = f"uploads/{data['session_id']}_report.pdf"
    doc = SimpleDocTemplate(pdf_path, pagesize=A4, topMargin=1*inch, bottomMargin=1*inch)
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle('CustomTitle', parent=styles['Title'], fontSize=28, spaceAfter=30, alignment=TA_CENTER,
                                textColor=colors.red if not data["passed"] else colors.HexColor("#00ff9d"))
    score_style = ParagraphStyle('Score', fontSize=60, alignment=TA_CENTER,
                                textColor=colors.red if not data["passed"] else colors.HexColor("#00ff9d"), spaceAfter=40)

    elements = []
    status = "CHEATING DETECTED" if data["cheated"] else ("PASSED!" if data["passed"] else "FAILED")
    elements.append(Paragraph(status, title_style))
    elements.append(Paragraph(f"{data['score']}%", score_style))
    elements.append(Spacer(1, 20))
    elements.append(Paragraph("Certificate Assessment Report", styles['Heading2']))
    elements.append(Spacer(1, 30))

    info_data = [
        ["Candidate", data['candidate_name']],
        ["Skill", f"{data['skill']} ({data['difficulty']})"],
        ["Score", f"{data['score']}% • {'PASS' if data['passed'] else 'FAIL'}"],
        ["Session ID", data['session_id']],
        ["Date", data['date']],
    ]
    if data["cheated"]:
        info_data.append(["CHEATING REASON", data['cheat_reason']])

    table = Table(info_data, colWidths=[2*inch, 4*inch])
    table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#12121f")),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,-1), 'Helvetica'),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
    ]))
    elements.append(table)
    elements.append(Spacer(1, 30))

    elements.append(Paragraph("Question Results", styles['Heading2']))
    result_data = [["#", "Question", "Score"]]
    for i, r in enumerate(data["results"], 1):
        q = r["question"][:90] + "..." if len(r["question"]) > 90 else r["question"]
        score_text = "Full" if r["score"] == 1 else f"{int(r['score']*100)}%"
        result_data.append([str(i), q, score_text])

    result_table = Table(result_data, colWidths=[0.5*inch, 4.5*inch, 1*inch])
    result_table.setStyle(TableStyle([
        ('BACKGROUND', (0,0), (-1,0), colors.HexColor("#12121f")),
        ('TEXTCOLOR', (0,0), (-1,0), colors.white),
        ('FONTNAME', (0,0), (-1,-1), 'Helvetica'),
        ('GRID', (0,0), (-1,-1), 0.5, colors.grey),
    ]))
    elements.append(result_table)

    doc.build(elements)
    return pdf_path

# ========================= UTILS =========================
def allowed_file(f): return "." in f and f.rsplit(".", 1)[1].lower() in ALLOWED_EXT

def extract_text(path):
    if path.lower().endswith(".pdf"):
        try:
            return "\n".join(pytesseract.image_to_string(img) for img in convert_from_path(path, dpi=300))
        except: return ""
    return pytesseract.image_to_string(Image.open(path))

def detect_skill(text):
    keywords = {
        "Python": ["python", "django", "flask", "pandas"],
        "JavaScript": ["javascript", "react", "node", "vue"],
        "Java": ["java", "spring", "hibernate"],
        "Data Science": ["machine learning", "tensorflow", "pytorch"],
        "DevOps": ["docker", "kubernetes", "aws", "terraform"]
    }
    t = text.lower()
    for skill, kws in keywords.items():
        if any(kw in t for kw in kws):
            return skill
    return "Unknown Skill"

def generate_questions(skill, difficulty, text):
    if not client: return []
    prompt = f"Generate exactly 5 {difficulty}-level {skill} practical knowledge industry level problems tasks like questions as JSON array with: question, type, keywords. Context: {text[:2000]}"
    try:
        resp = client.chat.completions.create(model="gpt-4o-mini", messages=[{"role": "user", "content": prompt}])
        content = resp.choices[0].message.content.strip()
        start = content.find("[")
        end = content.rfind("]") + 1
        return json.loads(content[start:end])
    except Exception as e:
        print("Question gen failed:", e)
        return []

def grade_answer(kws, ans):
    if not kws: return 0.0
    ans = ans.lower()
    return round(sum(1 for k in kws if k.lower() in ans) / len(kws), 2)

def generate_roadmap(skill, difficulty, score):
    if not client: return "<p>Keep practicing!</p>"
    prompt = f"Create a motivating 6-week learning roadmap in HTML for someone who scored {score}% in {difficulty} {skill} assessment."
    try:
        resp = client.chat.completions.create(model="gpt-4o-mini", messages=[{"role": "user", "content": prompt}], max_tokens=800)
        html = resp.choices[0].message.content.strip()
        if "```" in html:
            html = html.split("```")[1].strip()
            if html.lower().startswith("html"): html = html[4:]
        return html
    except:
        return "<p>Practice daily and come back stronger!</p>"

def send_email(email, pdf_path, data):
    if not email or not app.config["MAIL_USERNAME"]: return
    subject = f"Assessment Result: {data['skill']} — {data['score']}% ({'PASS' if data['passed'] else 'FAIL'})"
    msg = Message(subject, recipients=[email])
    msg.body = f"""
    Hello {data['candidate_name']},

    Your skill assessment is complete!

    Skill: {data['skill']}
    Difficulty: {data['difficulty']}
    Score: {data['score']}%
    Status: {'PASSED' if data['passed'] else 'FAILED'}
    Session: {data['session_id']}

    Download your official report attached.
    """
    with open(pdf_path, "rb") as f:
        msg.attach("Assessment_Report.pdf", "application/pdf", f.read())
    threading.Thread(target=mail.send, args=(msg,)).start()

# ========================= ROUTES =========================
@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        email = request.form.get("email", "").strip()
        if not email or "@" not in email:
            flash("Please enter a valid email address")
            return redirect(request.url)

        file = request.files["file"]
        difficulty = request.form.get("difficulty", "medium")
        if not file or not allowed_file(file.filename):
            flash("Invalid file")
            return redirect(request.url)

        filename = secure_filename(file.filename)
        path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
        file.save(path)

        text = extract_text(path)
        if not text.strip():
            flash("No text found in certificate")
            return redirect(request.url)

        skill = detect_skill(text)
        if skill == "Unknown Skill":
            flash("Skill not detected in certificate")
            return redirect(request.url)

        questions = generate_questions(skill, difficulty, text)
        if len(questions) < 5:
            flash("Failed to generate questions")
            return redirect(request.url)

        session_id = str(uuid.uuid4())[:8]
        session["user_email"] = email  # Store email securely in session

        qlist = []
        for i, q in enumerate(questions, 1):
            qlist.append({
                "id": i,
                "text": q.get("question", "Error"),
                "type": q.get("type", "explain"),
                "expected": ",".join(q.get("keywords", []))
            })

        return render_template("result.html",
            questions=qlist, skill=skill, difficulty=difficulty.title(),
            filename=filename, full_text=text, session_id=session_id
        )
    return render_template("upload.html")

@app.route("/submit_answers", methods=["POST"])
def submit_answers():
    session_id = request.form["session_id"]
    filename = request.form["filename"]
    skill = request.form["skill"]
    difficulty = request.form["difficulty"]
    full_text = request.form["full_text"]
    user_email = session.get("user_email", "")

    # Anti-cheat
    typing = json.loads(request.form.get("typing_data", "{}"))
    paste_count = typing.get("pasteCount", 0)
    blur_count = typing.get("suspicious", 0)
    cheated = (request.form.get("not_cheated") == "false") or paste_count >= 4 or blur_count >= 3
    cheat_reason = "Excessive pasting" if paste_count >= 4 else "Tab switching"

    # Scoring
    score = total = 0
    results = []
    for k, v in request.form.items():
        if k.startswith("answer_"):
            qid = k.split("_")[1]
            ans = v.strip()
            exp = request.form.get(f"expected_{qid}", "")
            kws = [x.strip() for x in exp.split(",") if x.strip()]
            partial = 0 if cheated else grade_answer(kws, ans)
            score += partial
            total += 1
            results.append({"question": request.form.get(f"question_{qid}", ""), "score": partial})

    final_score = 0 if cheated else round((score/total)*100, 1) if total else 0
    passed = final_score >= 60 and not cheated

    name = "Candidate"
    for line in full_text.splitlines():
        if any(x in line.lower() for x in ["name:", "candidate:", "student:"]):
            name = line.split(":", 1)[-1].strip()
            break

    pdf_data = {
        "session_id": session_id,
        "candidate_name": name,
        "skill": skill,
        "difficulty": difficulty,
        "score": final_score,
        "passed": passed,
        "cheated": cheated,
        "cheat_reason": cheat_reason,
        "results": results,
        "date": datetime.now().strftime("%B %d, %Y")
    }
    pdf_path = generate_pdf_report(pdf_data)
    pdf_url = f"/uploads/{os.path.basename(pdf_path)}"

    roadmap = generate_roadmap(skill, difficulty, final_score) if not passed and not cheated else ""

    # Send email with report
    if user_email:
        send_email(user_email, pdf_path, pdf_data)

    return render_template("final_report.html",
        score=int(final_score), passed=passed, cheated=cheated,
        cheat_reason=cheat_reason, skill=skill, difficulty=difficulty,
        filename=filename, session_id=session_id, pdf_url=pdf_url,
        roadmap=roadmap, email_sent=bool(user_email)
    )

@app.route("/uploads/<path:filename>")
def serve_file(filename):
    return send_from_directory("uploads", filename)

if __name__ == "__main__":
    print("UNCHEATABLE ASSESSMENT + EMAIL + PDF REPORT READY")
    print("http://127.0.0.1:5000")
    app.run(debug=True)