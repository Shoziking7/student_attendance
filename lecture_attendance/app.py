from flask import Flask, render_template, request, redirect, session, flash
import sqlite3
import pickle
import cv2
import numpy as np
from datetime import datetime
import os
import base64

app = Flask(__name__)
app.secret_key = "supersecretkey123"
app.config['UPLOAD_FOLDER'] = 'static/uploads'

DB_NAME = "attendance.db"

# Ensure upload directory exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# ---------- DATABASE SETUP ----------
def init_db():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS lecturers (
            staff_id TEXT PRIMARY KEY, 
            password TEXT,
            name TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS students (
            student_id TEXT PRIMARY KEY, 
            name TEXT, 
            mobile TEXT, 
            face_encoding BLOB
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS attendance (
            id INTEGER PRIMARY KEY AUTOINCREMENT, 
            student_id TEXT, 
            date TEXT, 
            time TEXT, 
            class TEXT
        )
    """)
    # Add default lecturer login
    cur.execute("INSERT OR IGNORE INTO lecturers VALUES (?, ?, ?)", 
                ("admin", "1234", "Administrator"))
    conn.commit()
    conn.close()

init_db()

# ---------- SIMPLE FACE RECOGNITION (Alternative approach) ----------
def extract_face_features(image_path):
    """Extract simple facial features using OpenCV"""
    try:
        # Read image
        img = cv2.imread(image_path)
        if img is None:
            return None
            
        # Convert to grayscale
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        
        # Resize to standard size
        gray = cv2.resize(gray, (100, 100))
        
        # Normalize
        gray = gray / 255.0
        
        # Flatten and return
        return gray.flatten()
    except Exception as e:
        print(f"Error in feature extraction: {e}")
        return None

def compare_faces(features1, features2, threshold=0.8):
    """Compare two feature vectors using cosine similarity"""
    if features1 is None or features2 is None:
        return False
        
    # Simple cosine similarity
    dot_product = np.dot(features1, features2)
    norm1 = np.linalg.norm(features1)
    norm2 = np.linalg.norm(features2)
    
    if norm1 == 0 or norm2 == 0:
        return False
        
    similarity = dot_product / (norm1 * norm2)
    return similarity > threshold

# ---------- ROUTES ----------
@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        staff_id = request.form["staff_id"]
        password = request.form["password"]
        conn = sqlite3.connect(DB_NAME)
        cur = conn.cursor()
        cur.execute("SELECT * FROM lecturers WHERE staff_id=? AND password=?", (staff_id, password))
        user = cur.fetchone()
        conn.close()
        
        if user:
            session["lecturer"] = staff_id
            session["lecturer_name"] = user[2]
            flash("Login successful!", "success")
            return redirect("/dashboard")
        else:
            flash("Invalid credentials. Please try again.", "danger")
    
    return render_template("login.html")

@app.route("/dashboard")
def dashboard():
    if "lecturer" not in session:
        flash("Please log in first", "warning")
        return redirect("/")
    
    # Get attendance statistics
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    
    # Count total students
    cur.execute("SELECT COUNT(*) FROM students")
    total_students = cur.fetchone()[0]
    
    # Count today's attendance
    today = datetime.now().strftime("%Y-%m-%d")
    cur.execute("SELECT COUNT(DISTINCT student_id) FROM attendance WHERE date=?", (today,))
    today_attendance = cur.fetchone()[0]
    
    # Get recent attendance
    cur.execute("""
        SELECT a.student_id, s.name, a.date, a.time, a.class 
        FROM attendance a 
        JOIN students s ON a.student_id = s.student_id 
        ORDER BY a.id DESC 
        LIMIT 5
    """)
    recent_attendance = cur.fetchall()
    
    conn.close()
    
    return render_template("dashboard.html", 
                           total_students=total_students,
                           today_attendance=today_attendance,
                           recent_attendance=recent_attendance)

@app.route("/logout")
def logout():
    session.clear()
    flash("You have been logged out", "info")
    return redirect("/")

@app.route("/register_student", methods=["GET", "POST"])
def register_student():
    if "lecturer" not in session:
        flash("Please log in first", "warning")
        return redirect("/")
        
    if request.method == "POST":
        student_id = request.form["student_id"]
        name = request.form["name"]
        mobile = request.form["mobile"]
        
        # Check if student ID already exists
        conn = sqlite3.connect(DB_NAME)
        cur = conn.cursor()
        cur.execute("SELECT * FROM students WHERE student_id=?", (student_id,))
        if cur.fetchone():
            flash("Student ID already exists", "danger")
            conn.close()
            return redirect("/register_student")
        
        # Process image
        if 'photo' not in request.files:
            flash("No photo uploaded", "danger")
            return redirect("/register_student")
            
        file = request.files['photo']
        if file.filename == '':
            flash("No selected file", "danger")
            return redirect("/register_student")
            
        # Save temporary file
        temp_path = os.path.join(app.config['UPLOAD_FOLDER'], f'temp_{student_id}.jpg')
        file.save(temp_path)
        
        # Extract features
        features = extract_face_features(temp_path)
        
        if features is None:
            flash("Error processing image. Please try again.", "danger")
            os.remove(temp_path)
            return redirect("/register_student")
        
        # Save to database
        cur.execute("INSERT INTO students VALUES (?, ?, ?, ?)", 
                    (student_id, name, mobile, pickle.dumps(features)))
        conn.commit()
        conn.close()
        
        # Remove temporary file
        os.remove(temp_path)
        
        flash(f"Student {name} registered successfully!", "success")
        return redirect("/dashboard")
    
    return render_template("register_student.html")

@app.route("/attendance", methods=["GET", "POST"])
def take_attendance():
    if "lecturer" not in session:
        flash("Please log in first", "warning")
        return redirect("/")
        
    if request.method == "POST":
        temp_path = os.path.join(app.config['UPLOAD_FOLDER'], 'live_attendance.jpg')

        # --- Case 1: Camera Image (Base64) ---
        if "camera_image" in request.form and request.form["camera_image"]:
            try:
                img_data = request.form["camera_image"].split(",")[1]  # remove "data:image/jpeg;base64,"
                img_bytes = base64.b64decode(img_data)

                with open(temp_path, "wb") as f:
                    f.write(img_bytes)
            except Exception as e:
                flash(f"Error decoding camera image: {e}", "danger")
                return redirect("/attendance")

        # --- Case 2: Uploaded File ---
        elif "photo" in request.files:
            file = request.files["photo"]
            if file.filename == "":
                flash("No selected file", "danger")
                return redirect("/attendance")
            file.save(temp_path)

        else:
            flash("No photo or camera image provided", "danger")
            return redirect("/attendance")

        # --- Extract Features ---
        live_features = extract_face_features(temp_path)
        if live_features is None:
            flash("Error processing image. Please try again.", "danger")
            os.remove(temp_path)
            return redirect("/attendance")

        # --- Compare with Database ---
        conn = sqlite3.connect(DB_NAME)
        cur = conn.cursor()
        cur.execute("SELECT student_id, name, face_encoding FROM students")
        students = cur.fetchall()

        recognized_students = []
        for sid, name, enc in students:
            db_features = pickle.loads(enc)
            if compare_faces(live_features, db_features):
                now = datetime.now()
                cur.execute("""
                    INSERT INTO attendance (student_id, date, time, class) 
                    VALUES (?, ?, ?, ?)
                """, (sid, now.strftime("%Y-%m-%d"), now.strftime("%H:%M:%S"), "ICT101"))
                recognized_students.append(name)
                break

        conn.commit()
        conn.close()
        os.remove(temp_path)

        if recognized_students:
            flash(f"Attendance recorded for: {', '.join(recognized_students)}", "success")
        else:
            flash("No matching students found", "warning")

        return redirect("/attendance")

    return render_template("attendance.html")


@app.route("/view_attendance")
def view_attendance():
    if "lecturer" not in session:
        flash("Please log in first", "warning")
        return redirect("/")
    
    date_filter = request.args.get('date', datetime.now().strftime("%Y-%m-%d"))
    
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    
    cur.execute("""
        SELECT s.student_id, s.name, a.time, a.class 
        FROM attendance a 
        JOIN students s ON a.student_id = s.student_id 
        WHERE a.date = ?
        ORDER BY a.time DESC
    """, (date_filter,))
    
    attendance_records = cur.fetchall()
    conn.close()
    
    return render_template("view_attendance.html", 
                           attendance_records=attendance_records,
                           selected_date=date_filter)

@app.route("/view_students")
def view_students():
    if "lecturer" not in session:
        flash("Please log in first", "warning")
        return redirect("/")
    
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()
    cur.execute("SELECT student_id, name, mobile FROM students ORDER BY name")
    students = cur.fetchall()
    conn.close()
    
    return render_template("view_students.html", students=students)


@app.route("/view_report")
def view_report():
    if "lecturer" not in session:
        flash("Please log in first", "warning")
        return redirect("/")
    
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()

    # total students
    cur.execute("SELECT COUNT(*) FROM students")
    total_students = cur.fetchone()[0] or 0

    # today's stats
    today = datetime.now().strftime("%Y-%m-%d")
    cur.execute("SELECT COUNT(DISTINCT student_id) FROM attendance WHERE date=?", (today,))
    present_today = cur.fetchone()[0] or 0
    absent_today = total_students - present_today if total_students > 0 else 0
    attendance_rate = round((present_today / total_students * 100), 2) if total_students > 0 else 0

    # total number of class days recorded
    cur.execute("SELECT COUNT(DISTINCT date) FROM attendance")
    total_days = cur.fetchone()[0] or 0

    # student-wise report
    cur.execute("""
        SELECT s.student_id, s.name, COUNT(a.student_id) as days_present
        FROM students s
        LEFT JOIN attendance a ON s.student_id = a.student_id
        GROUP BY s.student_id
        ORDER BY s.name
    """)
    raw_reports = cur.fetchall()

    student_reports = []
    for student_id, name, days_present in raw_reports:
        total_absent = (total_days - days_present) if total_days > 0 else 0
        attendance_pct = round((days_present / total_days * 100), 2) if total_days > 0 else 0
        student_reports.append((student_id, name, days_present, total_absent, attendance_pct))

    conn.close()

    return render_template("view_report.html",
                           total_students=total_students,
                           present_today=present_today,
                           absent_today=absent_today,
                           attendance_rate=attendance_rate,
                           student_reports=student_reports,
                           current_date=datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                           start_date=request.args.get("start_date", ""),
                           end_date=request.args.get("end_date", ""),
                           class_filter=request.args.get("class_filter", ""),
                           attendance_summary=[])

@app.route("/debug_routes")
def debug_routes():
    routes = []
    for rule in app.url_map.iter_rules():
        if "static" not in str(rule):
            routes.append(str(rule))
    return "<br>".join(routes)


# 🚨 Put this LAST
if __name__ == "__main__":
    app.run(debug=True)
