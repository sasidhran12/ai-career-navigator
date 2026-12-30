from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
from werkzeug.security import generate_password_hash, check_password_hash 
import markdown
import re 

import os
import json
from werkzeug.utils import secure_filename
from pypdf import PdfReader
from docx import Document
from dotenv import load_dotenv
from gemini_config import client, MODEL_NAME

load_dotenv()

app = Flask(__name__)
app.secret_key = "career_navigator_secret"

# =====================================
# MYSQL DATABASE CONNECTION
# =====================================

def get_db():
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST"),
        port=int(os.getenv("MYSQL_PORT")),
        user=os.getenv("MYSQL_USER"),
        password=os.getenv("MYSQL_PASSWORD"),
        database=os.getenv("MYSQL_DATABASE"),
        ssl_disabled=False
    )


# =====================================
# HOME / INDEX
# =====================================

@app.route('/')
def home():
    return render_template('index.html')


# =====================================
# STUDENT REGISTRATION
# =====================================

@app.route('/register', methods=['GET', 'POST'])
def register():

    if request.method == 'POST':

        name = request.form.get('name') or request.form.get('student_name')
        email = request.form.get('email')
        phone = request.form.get('phone', '')
        course = request.form.get('course', '')
        password = request.form.get('password')
        confirm = request.form.get('confirm_password')

        if password != confirm:
            return "Password does not match!"

        hashed_password = generate_password_hash(password)

        conn = get_db()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT INTO students
                (student_name, email, phone, course, password)
                VALUES (%s,%s,%s,%s,%s)
            """, (name, email, phone, course, hashed_password))

            conn.commit()

            flash("Registration Successful!")
            return redirect(url_for('login'))

        except mysql.connector.Error as e:
            return "Registration Error: " + str(e)

        finally:
            cursor.close()
            conn.close()

    return render_template('register.html')


# =====================================
# STUDENT LOGIN
# =====================================

@app.route('/login', methods=['GET', 'POST'])
def login():

    if request.method == 'POST':

        email = request.form.get('email')
        password = request.form.get('password')

        conn = get_db()

        cursor = conn.cursor(
            dictionary=True,
            buffered=True
        )

        try:
            cursor.execute("""
                SELECT student_id, student_name, email, password
                FROM students
                WHERE email=%s
            """, (email,))

            student = cursor.fetchone()

            if student and check_password_hash(
                student['password'], password
            ):

                session['student_id'] = student['student_id']
                session['student_name'] = student['student_name']

                return redirect(url_for('home'))

            return "Invalid Email or Password!"

        finally:
            cursor.close()
            conn.close()

    return render_template('login.html')

# =====================================
# STUDENT LOGOUT
# =====================================

@app.route('/logout')
def logout():
    session.clear()
    flash("Logout Successful!")
    return redirect(url_for('home'))

# =====================================
# EDUCATION DETAILS
# =====================================

@app.route('/education', methods=['GET', 'POST'])
def education():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    if request.method == 'POST':

        conn = get_db()
        cursor = conn.cursor()

        try:
            cursor.execute("""
                INSERT INTO education
                (student_id, qualification, course, institution,
                 department, university, register_no,
                 joining_year, passing_year, backlogs,
                 location, year, percentage)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (
                session['student_id'],
                request.form.get('qualification'),
                request.form.get('course'),
                request.form.get('college') or request.form.get('institution'),
                request.form.get('department'),
                request.form.get('university'),
                request.form.get('register_no'),
                request.form.get('joining_year'),
                request.form.get('passing_year'),
                request.form.get('backlogs'),
                request.form.get('location'),
                request.form.get('year'),
                request.form.get('percentage')
            ))

            conn.commit()
            flash("Education Details Saved Successfully!")

            return redirect(url_for('education_details'))

        finally:
            cursor.close()
            conn.close()

    return render_template('education.html')


# =====================================
# EDUCATION DETAILS VIEW
# =====================================

@app.route('/education-details')
def education_details():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT *
            FROM education
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (session['student_id'],))

        education = cursor.fetchone()

        return render_template(
            'education_details.html',
            education=education
        )

    finally:
        cursor.close()
        conn.close()


# =====================================
# AI BASED SKILLS ASSESSMENT
# =====================================

@app.route('/skills', methods=['GET', 'POST'])
def skills():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    student_id = session['student_id']

    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    try:

        # Get student's education details
        cursor.execute("""
            SELECT course, department
            FROM education
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        education = cursor.fetchone()

        if not education:
            flash("Please enter your Education Details first.")
            return redirect(url_for('education'))

        course = education['course'] or ''
        department = education['department'] or ''

        # Personal skills remain common for all departments
        personal_skills = [
            ('Communication', 'communication'),
            ('Teamwork', 'teamwork'),
            ('Leadership', 'leadership'),
            ('Problem Solving', 'problem_solving'),
            ('Time Management', 'time_management'),
            ('Adaptability', 'adaptability'),
            ('Critical Thinking', 'critical_thinking')
        ]

        # =====================================
        # GENERATE TECHNICAL SKILLS USING GEMINI
        # =====================================

        def generate_technical_skills():

            prompt = f"""
            You are an expert academic and career skills assessment assistant.

            Student Course: {course}
            Student Department: {department}

            Generate 10 important technical skills suitable for this
            student's course and department.

            Requirements:
            1. Skills must be relevant to the student's department.
            2. Include beginner to advanced technical subject skills.
            3. Avoid unrelated computer skills.
            4. Do not include personal skills.
            5. Do not repeat skills.
            6. Return only a valid JSON array of skill names.

            Example format:
            ["Python Programming", "Database Management",
             "Web Development"]
            """

            response = client.models.generate_content(
                model=MODEL_NAME,
                contents=prompt
            )

            result = response.text.strip()

            # Remove markdown code formatting if present
            if result.startswith("```"):
                result = result.replace("```json", "")
                result = result.replace("```", "").strip()

            skills_list = json.loads(result)

            if isinstance(skills_list, dict):
                skills_list = skills_list.get('skills', [])

            # Keep only valid, unique skill names
            cleaned_skills = []

            for skill in skills_list:

                if isinstance(skill, str):

                    skill = skill.strip()

                    if skill and skill not in cleaned_skills:
                        cleaned_skills.append(skill)

            return cleaned_skills[:10]

        # =====================================
        # POST - SAVE SKILLS
        # =====================================

        if request.method == 'POST':

            technical_skills = session.get(
                'assessment_technical_skills'
            )

            if not technical_skills:
                technical_skills = generate_technical_skills()

            cursor.execute("""
                DELETE FROM skills
                WHERE student_id = %s
            """, (student_id,))

            # Save technical skills
            for index, skill_name in enumerate(technical_skills):

                level = request.form.get(
                    f'technical_skill_{index}'
                )

                if level:
                    cursor.execute("""
                        INSERT INTO skills
                        (student_id, skill_name, skill_level, category)
                        VALUES (%s, %s, %s, %s)
                    """, (
                        student_id,
                        skill_name,
                        level,
                        'Technical'
                    ))

            # Save personal skills
            for skill_name, field_name in personal_skills:

                level = request.form.get(field_name)

                if level:
                    cursor.execute("""
                        INSERT INTO skills
                        (student_id, skill_name, skill_level, category)
                        VALUES (%s, %s, %s, %s)
                    """, (
                        student_id,
                        skill_name,
                        level,
                        'Personal'
                    ))

            conn.commit()

            session.pop('assessment_technical_skills', None)

            flash("Skills Assessment Saved Successfully!")

            return redirect(url_for('skills_view'))

        # =====================================
        # GET - GENERATE SKILLS
        # =====================================

        try:

            technical_skills = generate_technical_skills()

            if not technical_skills:
                raise ValueError("No skills generated")

        except Exception as e:

            print("Gemini Skills Error:", e)

            technical_skills = [
                "Subject Knowledge",
                "Technical Analysis",
                "Research Skills",
                "Problem Analysis",
                "Practical Application",
                "Project Development",
                "Tools and Technology",
                "Data Analysis"
            ]

            flash("AI skills could not be generated. Default skills are displayed.")

        session['assessment_technical_skills'] = technical_skills

        return render_template(
            'skills.html',
            technical_skills=technical_skills,
            personal_skills=personal_skills,
            course=course,
            department=department
        )

    finally:

        cursor.close()
        conn.close()
# =====================================
# SKILLS VIEW
# =====================================
# SKILLS VIEW
@app.route('/skills-view')
def skills_view():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT skill_name, skill_level
            FROM skills
            WHERE student_id = %s
        """, (session['student_id'],))

        skills = cursor.fetchall()

        return render_template(
            'skills_view.html',
            skills=skills
        )

    finally:
        cursor.close()
        conn.close()

# =====================================
# AI CAREER INTERESTS
# =====================================

@app.route('/career-interests', methods=['GET', 'POST'])
def career_interests():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    student_id = session['student_id']

    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    try:

        # GET EDUCATION DETAILS
        cursor.execute("""
            SELECT course, department
            FROM education
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        education = cursor.fetchone()

        if not education:
            flash("Please complete Education Details first.")
            return redirect(url_for('education'))

        # GET STUDENT SKILLS
        cursor.execute("""
            SELECT skill_name, skill_level
            FROM skills
            WHERE student_id = %s
        """, (student_id,))

        skills_data = cursor.fetchall()

        if not skills_data:
            flash("Please complete Skills Assessment first.")
            return redirect(url_for('skills'))

        # GET SKILL GAP
        cursor.execute("""
            SELECT existing_skills, missing_skills
            FROM skill_gaps
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        gap_data = cursor.fetchone()

        existing_skills = (
            gap_data['existing_skills'] if gap_data else ''
        )

        missing_skills = (
            gap_data['missing_skills'] if gap_data else ''
        )

        # GENERATE CAREER SUGGESTIONS
        prompt = f"""
        You are an AI Career Guidance Expert.

        Student Course: {education['course']}
        Student Department: {education['department']}

        Student Skills:
        {skills_data}

        Existing Skills:
        {existing_skills}

        Missing Skills:
        {missing_skills}

        Suggest suitable career fields and job roles
        based on the student's education and skills.

        Return only a valid JSON object:

        {{
            "career_fields": [
                "Career Field 1",
                "Career Field 2",
                "Career Field 3"
            ],
            "job_roles": [
                "Job Role 1",
                "Job Role 2",
                "Job Role 3"
            ]
        }}
        """

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt
        )

        result = response.text.strip()

        if result.startswith("```"):
            result = result.replace("```json", "")
            result = result.replace("```", "").strip()

        ai_data = json.loads(result)

        career_fields = ai_data.get('career_fields', [])
        job_roles = ai_data.get('job_roles', [])

        if not career_fields or not job_roles:
            raise ValueError("AI career suggestions unavailable")

        # POST - SAVE CAREER INTERESTS
        if request.method == 'POST':

            cursor.execute("""
                DELETE FROM career_interests
                WHERE student_id = %s
            """, (student_id,))

            cursor.execute("""
                INSERT INTO career_interests
                (student_id, career_field, job_role,
                 work_preference, career_goal, expected_salary)
                VALUES (%s,%s,%s,%s,%s,%s)
            """, (
                student_id,
                request.form.get('career_field'),
                request.form.get('job_role'),
                request.form.get('work_preference'),
                request.form.get('career_goal'),
                request.form.get('expected_salary')
            ))

            conn.commit()

            flash("Career Interests Saved Successfully!")

            return redirect(url_for('career_interests_view'))

        return render_template(
            'career_interests.html',
            career_fields=career_fields,
            job_roles=job_roles,
            education=education
        )

    except Exception as e:

        conn.rollback()

        print("Career Interests Error:", e)

        flash("Unable to generate AI Career Suggestions. Please try again.")

        return redirect(url_for('skills_view'))

    finally:

        cursor.close()
        conn.close()
# =====================================
# CAREER INTERESTS VIEW
# =====================================

@app.route('/career-interests-view')
def career_interests_view():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT * FROM career_interests
            WHERE student_id=%s
        """, (session['student_id'],))

        data = cursor.fetchall()

        return render_template(
            'career_interests_view.html',
            data=data
        )

    finally:
        cursor.close()
        conn.close()

# =====================================
# AI CAREER RECOMMENDATION
# =====================================

@app.route('/recommendation')
def recommendation():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    try:

        student_id = session['student_id']

        # 1. EDUCATION DETAILS

        cursor.execute("""
            SELECT course, department
            FROM education
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        education = cursor.fetchone()

        if not education:
            return "Please complete Education Details first."

        course = education.get('course') or 'Not Specified'
        department = education.get('department') or 'Not Specified'

        # 2. SKILLS ASSESSMENT

        cursor.execute("""
            SELECT skill_name, skill_level
            FROM skills
            WHERE student_id = %s
        """, (student_id,))

        skills = cursor.fetchall()

        # 3. SKILL GAP ANALYSIS

        cursor.execute("""
            SELECT id, career_field, existing_skills, missing_skills
            FROM skill_gaps
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        skill_gap = cursor.fetchone()

        if skill_gap:

            existing = list(dict.fromkeys(
                x.strip()
                for x in (skill_gap.get('existing_skills') or '').split(',')
                if x.strip()
            ))

            missing = list(dict.fromkeys(
                x.strip()
                for x in (skill_gap.get('missing_skills') or '').split(',')
                if x.strip()
            ))

            skill_gap['existing_skills'] = ', '.join(existing)
            skill_gap['missing_skills'] = ', '.join(missing)

        # 4. CAREER INTERESTS

        cursor.execute("""
            SELECT career_field, job_role, work_preference,
                   career_goal, expected_salary
            FROM career_interests
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        interests = cursor.fetchone()

        # CHECK STUDENT DATA

        if not skills:
            return "Please complete Skills Assessment first."

        if not skill_gap:
            return "Please complete Skill Gap Analysis first."

        if not interests:
            return "Please complete Career Interests first."

        # SELECTED CAREER

        selected_career = interests['career_field']

        selected_job_role = (
            interests.get('job_role') or 'Not Specified'
        )

        # 5. LEARNING RESOURCES

        resource_map = {

            'python': 'https://docs.python.org/3/tutorial/',
            'java': 'https://dev.java/learn/',
            'c programming': 'https://www.learn-c.org/',
            'html': 'https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Structuring_content',
            'css': 'https://developer.mozilla.org/en-US/docs/Learn_web_development/Core/Styling_basics',
            'javascript': 'https://developer.mozilla.org/en-US/docs/Web/JavaScript/Guide',
            'sql': 'https://www.sqlbolt.com/',
            'mysql': 'https://dev.mysql.com/doc/',
            'flask': 'https://flask.palletsprojects.com/en/stable/tutorial/',
            'git': 'https://git-scm.com/doc/',
            'communication': 'https://www.coursera.org/search?query=communication%20skills',
            'teamwork': 'https://www.coursera.org/search?query=teamwork',
            'leadership': 'https://www.coursera.org/search?query=leadership',
            'problem solving': 'https://www.coursera.org/search?query=problem%20solving',
            'time management': 'https://www.coursera.org/search?query=time%20management',
            'adaptability': 'https://www.coursera.org/search?query=adaptability'
        }

        learning_links = []

        if skill_gap.get('missing_skills'):

            missing_skills = skill_gap['missing_skills'].split(',')

            for skill in missing_skills:

                skill_name = skill.strip()

                link = resource_map.get(skill_name.lower())

                if link:

                    learning_links.append({
                        'skill': skill_name,
                        'url': link
                    })

        # 6. GEMINI AI PROMPT

        prompt = f"""

You are an expert AI Career Recommendation Assistant.

STUDENT EDUCATION DETAILS:

Course: {course}
Department: {department}

STUDENT SELECTED CAREER FIELD:
{selected_career}

STUDENT SELECTED JOB ROLE:
{selected_job_role}

STUDENT SKILLS:
{skills}

SKILL GAP ANALYSIS:
{skill_gap}

CAREER INTERESTS:
{interests}

IMPORTANT RULES:

1. Consider the student's Course and Department.
2. Recommend careers only related to the selected Career Field.
3. Consider the selected Job Role.
4. Analyse existing and missing skills.
5. Evaluate career suitability.
6. Do not change the selected Career Field.
7. Recommend suitable job roles within the selected field.
8. Consider the student's education background.

FIRST LINE:

PRIMARY_CAREER: Job Role Name

Then include:

1. Best Suitable Careers
2. Career Match Percentage
3. Reasons for Recommendation
4. Existing Skills
5. Missing Skills
6. Skills to Improve
7. Recommended Courses
8. Improvement Suggestions

ADDITIONAL RULES:

- Analyse Education Details, Skills Assessment,
  Skill Gap Analysis and Career Interests.
- Do not repeat skills.
- Do not invent student information.
- Give realistic recommendations.
- Use simple English.
- Use clear headings.
- Do not generate a Learning Roadmap.
- Do not invent URLs.
- Do not recommend unrelated careers.

"""

        # 7. GEMINI AI

        ai_recommendation = ""
        ai_error = None

        try:

            response = client.models.generate_content(
                model=MODEL_NAME,
                contents=prompt
            )

            ai_recommendation = (
                response.text or ''
            ).strip()

            if not ai_recommendation:
                raise ValueError(
                    "Gemini returned an empty response."
                )

        except Exception as e:

            print("Gemini AI Error:", str(e))

            ai_error = str(e)

            ai_recommendation = f"""
PRIMARY_CAREER: {selected_job_role}

AI Recommendation Service is temporarily unavailable.

Selected Course: {course}
Selected Department: {department}
Selected Career Field: {selected_career}
Selected Job Role: {selected_job_role}

Please try again later.
"""

        # 8. RENDER RECOMMENDATION PAGE

        return render_template(
            'recommendation.html',
            education=education,
            ai_recommendation=ai_recommendation,
            skills=skills,
            skill_gap=skill_gap,
            interests=interests,
            learning_links=learning_links,
            ai_error=ai_error
        )

    except Exception as e:

        print("Recommendation Page Error:", str(e))

        return "Recommendation Error: " + str(e)

    finally:

        cursor.close()
        conn.close()
# =====================================
# AI SKILL GAP ANALYSIS
# =====================================

@app.route('/skill-gap')
def skill_gap():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    student_id = session['student_id']

    conn = get_db()
    cursor = conn.cursor(dictionary=True)

    try:

        # Get Education Details
        cursor.execute("""
            SELECT course, department
            FROM education
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        education = cursor.fetchone()

        if not education:
            flash("Please complete Education Details first.")
            return redirect(url_for('education'))

        course = education['course']
        department = education['department']

        # Get Student Skills
        cursor.execute("""
            SELECT skill_name, skill_level, category
            FROM skills
            WHERE student_id = %s
        """, (student_id,))

        student_skills = cursor.fetchall()

        if not student_skills:
            flash("Please complete Skills Assessment first.")
            return redirect(url_for('skills'))

        # Get Career Interest if available
        cursor.execute("""
            SELECT career_field, job_role
            FROM career_interests
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        interests = cursor.fetchone()

        career_field = interests['career_field'] if interests else "Not Selected"
        job_role = interests['job_role'] if interests else "Not Selected"

        # Prepare Skill Information
        skill_details = []

        for skill in student_skills:
            skill_details.append(
                f"{skill['skill_name']}: {skill['skill_level']} "
                f"({skill['category']})"
            )

        # Existing Skills
        existing_skills = [
            skill['skill_name']
            for skill in student_skills
            if skill['skill_level'] != 'No Knowledge'
        ]

        # =====================================
        # GEMINI AI SKILL GAP GENERATION
        # =====================================

        prompt = f"""
        You are an AI Career Skill Gap Analysis Expert.

        Student Course: {course}
        Student Department: {department}

        Career Field: {career_field}
        Desired Job Role: {job_role}

        Student Skills and Levels:
        {', '.join(skill_details)}

        Analyze the student's skills based on their
        course, department and career goal.

        Identify:
        1. Skills the student already knows.
        2. Important missing skills.
        3. Skills that need improvement.

        Return ONLY valid JSON in this format:

        {{
            "missing_skills": [
                "Skill 1",
                "Skill 2",
                "Skill 3"
            ]
        }}

        Recommend relevant skills only.
        Do not repeat existing skills unnecessarily.
        """

        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=prompt
        )

        result = response.text.strip()

        if result.startswith("```"):
            result = result.replace("```json", "")
            result = result.replace("```", "").strip()

        ai_data = json.loads(result)

        missing_skills = ai_data.get('missing_skills', [])

        if not isinstance(missing_skills, list):
            raise ValueError("Invalid AI skill gap response")

        missing_skills = list(dict.fromkeys(
            skill.strip()
            for skill in missing_skills
            if isinstance(skill, str) and skill.strip()
        ))

        existing_text = ', '.join(existing_skills)
        missing_text = ', '.join(missing_skills)

        # =====================================
        # SAVE SKILL GAP IN DATABASE
        # =====================================

        cursor.execute("""
            INSERT INTO skill_gaps
            (student_id, existing_skills, missing_skills)
            VALUES (%s, %s, %s)
        """, (
            student_id,
            existing_text,
            missing_text
        ))

        conn.commit()

        data = {
            'existing_skills': existing_text,
            'missing_skills': missing_text,
            'career_field': career_field
        }

        return render_template(
            'skill_gap.html',
            data=data
        )

    except Exception as e:

        conn.rollback()

        print("Skill Gap Error:", e)

        flash("Unable to generate Skill Gap. Please try again.")

        return redirect(url_for('skills_view'))

    finally:

        cursor.close()
        conn.close()
# =====================================
# AI LEARNING ROADMAP - GEMINI AI
# =====================================

@app.route('/learning-roadmap', methods=['GET', 'POST'])
def learning_roadmap():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    conn = None
    cursor = None

    try:
        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        student_id = session['student_id']

        roadmap_content = None
        roadmap_sections = []
        learning_resources = []

        # =====================================
        # 1. EDUCATION DETAILS
        # =====================================

        cursor.execute("""
            SELECT course, department
            FROM education
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        education = cursor.fetchone()

        if not education:
            flash("Please complete Education Details.")
            return redirect(url_for('home'))

        # =====================================
        # 2. SKILLS ASSESSMENT
        # =====================================

        cursor.execute("""
            SELECT skill_name, skill_level
            FROM skills
            WHERE student_id = %s
        """, (student_id,))

        skills = cursor.fetchall()

        # =====================================
        # 3. SKILL GAP ANALYSIS
        # =====================================

        cursor.execute("""
            SELECT career_field, existing_skills, missing_skills
            FROM skill_gaps
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        skill_gap = cursor.fetchone()

        # =====================================
        # 4. CAREER INTERESTS
        # =====================================

        cursor.execute("""
            SELECT career_field, job_role, career_goal,
                   work_preference, expected_salary
            FROM career_interests
            WHERE student_id = %s
            ORDER BY id DESC
            LIMIT 1
        """, (student_id,))

        interests = cursor.fetchone()

        # =====================================
        # 5. CHECK ALL MODULES
        # =====================================

        if not skills or not skill_gap or not interests:

            flash("Please complete all previous modules.")

            return redirect(url_for('home'))

        course = education.get('course') or 'Not Specified'
        department = education.get('department') or 'Not Specified'

        selected_career = interests.get('career_field') or 'Not Specified'

        selected_job_role = (
            interests.get('job_role') or 'Not Specified'
        )

        recommended_career = selected_career

        # =====================================
        # 6. GEMINI AI LEARNING ROADMAP
        # =====================================

        if request.method == 'POST':

            prompt = f"""

You are an expert AI Career Guidance Assistant.

Generate a personalized Learning Roadmap for the student.

MODULE 1 - EDUCATION DETAILS:

Course: {course}
Department: {department}

MODULE 2 - SKILLS ASSESSMENT:

Student Skills:
{skills}

MODULE 3 - SKILL GAP ANALYSIS:

Career Field:
{skill_gap.get('career_field')}

Existing Skills:
{skill_gap.get('existing_skills')}

Missing Skills:
{skill_gap.get('missing_skills')}

MODULE 4 - CAREER INTERESTS:

Selected Career Field:
{selected_career}

Selected Job Role:
{selected_job_role}

Career Goal:
{interests.get('career_goal')}

Work Preference:
{interests.get('work_preference')}

Expected Salary:
{interests.get('expected_salary')}

MODULE 5 - AI CAREER RECOMMENDATION:

Primary Career Field:
{selected_career}

Recommended Job Role:
{selected_job_role}

IMPORTANT RULES:

1. Consider the student's Course and Department.
2. Give priority to the selected Career Field.
3. Focus on the selected Job Role.
4. Analyse the student's existing skills.
5. Analyse missing skills.
6. Include skills that need improvement.
7. Generate a roadmap specifically for the selected job role.
8. Do not recommend unrelated careers.
9. Do not change the selected career field.
10. Use simple English.
11. Give practical learning guidance.
12. Do not invent student information.
13. Do not generate a generic roadmap.
14. Organize learning in a progressive order.

Use EXACTLY these five headings:

1. Career Goal
2. Skills to Learn
3. Step-by-Step Learning Plan
4. Personal Skills Improvement
5. Career Preparation

Use Markdown headings.

Do not include Practical Projects as a separate section.

"""

            response = client.models.generate_content(
                model=MODEL_NAME,
                contents=prompt
            )

            roadmap_content = (response.text or "").strip()

            if not roadmap_content:

                flash("Gemini AI could not generate the roadmap.")

                return redirect(url_for('learning_roadmap'))

            # =====================================
            # 7. SAVE NEW ROADMAP
            # =====================================

            cursor.execute("""
                INSERT INTO ai_learning_roadmaps
                (student_id, recommended_career, roadmap_content)
                VALUES (%s, %s, %s)
            """, (
                student_id,
                selected_career,
                roadmap_content
            ))

            conn.commit()

        # =====================================
        # 8. GET ROADMAP FOR CURRENT CAREER
        # =====================================

        cursor.execute("""
            SELECT recommended_career, roadmap_content, created_at
            FROM ai_learning_roadmaps
            WHERE student_id = %s
            AND recommended_career = %s
            ORDER BY id DESC
            LIMIT 1
        """, (
            student_id,
            selected_career
        ))

        roadmap = cursor.fetchone()

        if roadmap:

            roadmap_content = roadmap['roadmap_content']

            recommended_career = selected_career

        # =====================================
        # 9. DYNAMIC LEARNING RESOURCES
        # =====================================

        career = (
            selected_career + " " + selected_job_role
        ).lower()

        if "data" in career or "analyst" in career:

            topics = [
                ("Python Programming", "Python tutorial in Tamil", "Python full course"),
                ("SQL & Database", "SQL tutorial in Tamil", "SQL full course"),
                ("MS Excel", "Excel tutorial in Tamil", "Excel full course"),
                ("Power BI", "Power BI tutorial in Tamil", "Power BI full course"),
                ("Data Visualization", "Data visualization in Tamil", "Data visualization course")
            ]

        elif "cloud" in career:

            topics = [
                ("Cloud Computing", "Cloud computing in Tamil", "Cloud computing full course"),
                ("AWS", "AWS tutorial in Tamil", "AWS full course"),
                ("Microsoft Azure", "Azure tutorial in Tamil", "Azure full course"),
                ("Linux", "Linux tutorial in Tamil", "Linux full course"),
                ("Networking", "Networking tutorial in Tamil", "Networking full course"),
                ("Docker", "Docker tutorial in Tamil", "Docker full course")
            ]

        elif "python" in career:

            topics = [
                ("Python Programming", "Python tutorial in Tamil", "Python full course"),
                ("Advanced Python", "Advanced Python in Tamil", "Advanced Python course"),
                ("OOP Concepts", "Python OOP in Tamil", "Python OOP tutorial"),
                ("MySQL", "MySQL tutorial in Tamil", "MySQL full course"),
                ("Flask", "Flask tutorial in Tamil", "Flask full course"),
                ("Django", "Django tutorial in Tamil", "Django full course")
            ]

        elif "web" in career:

            topics = [
                ("HTML", "HTML tutorial in Tamil", "HTML full course"),
                ("CSS", "CSS tutorial in Tamil", "CSS full course"),
                ("JavaScript", "JavaScript tutorial in Tamil", "JavaScript full course"),
                ("Bootstrap", "Bootstrap tutorial in Tamil", "Bootstrap full course"),
                ("React JS", "React JS tutorial in Tamil", "React JS full course"),
                ("MySQL", "MySQL tutorial in Tamil", "MySQL full course")
            ]

        elif "ai" in career or "machine learning" in career:

            topics = [
                ("Python Programming", "Python tutorial in Tamil", "Python full course"),
                ("Mathematics for AI", "Maths for AI in Tamil", "Mathematics for AI"),
                ("Machine Learning", "Machine learning in Tamil", "Machine learning full course"),
                ("Deep Learning", "Deep learning in Tamil", "Deep learning full course"),
                ("Neural Networks", "Neural networks in Tamil", "Neural networks tutorial"),
                ("AI Projects", "AI projects in Tamil", "AI projects for beginners")
            ]

        else:

            topics = [
                ("Programming Basics", "Programming in Tamil", "Programming for beginners"),
                ("Python", "Python tutorial in Tamil", "Python full course"),
                ("Database", "Database tutorial in Tamil", "Database full course")
            ]

        for topic, tamil_query, english_query in topics:

            learning_resources.append({

                "topic": topic,

                "tamil_link":
                    "https://www.youtube.com/results?search_query="
                    + tamil_query.replace(" ", "+"),

                "english_link":
                    "https://www.youtube.com/results?search_query="
                    + english_query.replace(" ", "+")

            })

        # =====================================
        # 10. SPLIT INTO FIVE SECTIONS
        # =====================================

        section_titles = [
            "Career Goal",
            "Skills to Learn",
            "Step-by-Step Learning Plan",
            "Personal Skills Improvement",
            "Career Preparation"
        ]

        if roadmap_content:

            current_title = None
            current_content = []

            def save_section():

                if current_title:

                    content_text = "\n".join(current_content).strip()

                    roadmap_sections.append({

                        "title": current_title,

                        "content": markdown.markdown(
                            content_text,
                            extensions=['extra']
                        )

                    })

            for line in roadmap_content.splitlines():

                clean_line = line.strip()

                clean_line = re.sub(
                    r'[*_`]',
                    '',
                    clean_line
                )

                clean_line = clean_line.lstrip('#').strip()

                matched_title = None

                for title in section_titles:

                    pattern = (
                        r'^(?:\d+[\.\)]\s*)?'
                        + re.escape(title)
                        + r'\s*:?\s*$'
                    )

                    if re.match(
                        pattern,
                        clean_line,
                        re.IGNORECASE
                    ):

                        matched_title = title
                        break

                if matched_title:

                    save_section()

                    current_title = matched_title

                    current_content = []

                elif current_title:

                    current_content.append(line)

            save_section()

        # =====================================
        # 11. DISPLAY LEARNING ROADMAP
        # =====================================

        return render_template(
            'learning_roadmap.html',
            education=education,
            roadmap_content=roadmap_content,
            roadmap_sections=roadmap_sections,
            recommended_career=recommended_career,
            selected_job_role=selected_job_role,
            learning_resources=learning_resources
        )

    except Exception as e:

        if conn:
            conn.rollback()

        print("AI Learning Roadmap Error:", str(e))

        flash("Error generating Learning Roadmap: " + str(e))

        return redirect(url_for('home'))

    finally:

        if cursor:
            cursor.close()

        if conn:
            conn.close()
# =====================================
# RESUME ANALYSIS
# =====================================

UPLOAD_FOLDER = 'static/uploads/resumes'

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024

os.makedirs(UPLOAD_FOLDER, exist_ok=True)


@app.route('/resume-analysis', methods=['GET', 'POST'])
def resume_analysis():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    result = None

    if request.method == 'POST':

        file = request.files.get('resume')

        if not file or file.filename == '':
            flash("Please upload your resume!")
            return redirect(url_for('resume_analysis'))

        filename = secure_filename(file.filename)

        extension = filename.rsplit('.', 1)[-1].lower()

        if extension not in ['pdf', 'docx']:
            flash("Only PDF and DOCX files are allowed!")
            return redirect(url_for('resume_analysis'))

        filepath = os.path.join(
            app.config['UPLOAD_FOLDER'],
            filename
        )

        file.save(filepath)

        # Extract resume text
        resume_text = ""

        try:

            if extension == 'pdf':

                reader = PdfReader(filepath)

                for page in reader.pages:
                    resume_text += page.extract_text() or ""

            elif extension == 'docx':

                document = Document(filepath)

                for paragraph in document.paragraphs:
                    resume_text += paragraph.text + "\n"

        except Exception:
            flash("Unable to read this resume. Please upload another file.")
            return redirect(url_for('resume_analysis'))

        text_lower = resume_text.lower()

        if not resume_text.strip():
            flash("No readable text found in the resume.")
            return redirect(url_for('resume_analysis'))

        # Skills detection
        skill_list = [
            'Python',
            'Java',
            'C Programming',
            'HTML',
            'CSS',
            'JavaScript',
            'SQL',
            'React',
            'PHP',
            'Machine Learning',
            'Data Science',
            'Communication',
            'Teamwork',
            'Problem Solving',
            'Leadership',
            'MS Office'
        ]

        extracted_skills = []

        for skill in skill_list:

            if skill.lower() in text_lower:
                extracted_skills.append(skill)

        # Skills to develop
        suggested_skills = [
            skill for skill in skill_list
            if skill not in extracted_skills
        ]

        # Resume sections analysis
        education_found = any(
            word in text_lower
            for word in ['education', 'degree', 'college', 'university']
        )

        projects_found = 'project' in text_lower

        certifications_found = any(
            word in text_lower
            for word in ['certification', 'certificate', 'certified']
        )

        experience_found = any(
            word in text_lower
            for word in ['experience', 'internship', 'worked']
        )

        # Calculate percentage
        skill_score = min(
            len(extracted_skills) / 8 * 40, 40
        )

        education_score = 20 if education_found else 0

        project_score = 20 if projects_found else 0

        certification_score = 10 if certifications_found else 0

        experience_score = 10 if experience_found else 0

        resume_score = round(
            skill_score +
            education_score +
            project_score +
            certification_score +
            experience_score
        )

        # Analysis report
        analysis = f"""
Resume Analysis Report

Resume Score: {resume_score}%

Skills Found:
{', '.join(extracted_skills) if extracted_skills else 'No skills detected'}

Skills to Develop:
{', '.join(suggested_skills[:8])}

Education: {'Available' if education_found else 'Not Found'}

Projects: {'Available' if projects_found else 'Not Found'}

Certifications: {'Available' if certifications_found else 'Not Found'}

Experience: {'Available' if experience_found else 'Not Found'}
"""

        # Save to MySQL
        conn = get_db()
        cursor = conn.cursor()

        try:

            cursor.execute("""
                INSERT INTO resume_analysis
                (student_id, filename, extracted_skills,
                 resume_score, analysis)
                VALUES (%s,%s,%s,%s,%s)
            """, (
                session['student_id'],
                filename,
                ', '.join(extracted_skills),
                resume_score,
                analysis
            ))

            conn.commit()

        finally:
            cursor.close()
            conn.close()

        result = {
            'filename': filename,
            'resume_score': resume_score,
            'extracted_skills': extracted_skills,
            'suggested_skills': suggested_skills[:8],
            'education': education_found,
            'projects': projects_found,
            'certifications': certifications_found,
            'experience': experience_found
        }

    return render_template(
        'resume_analysis.html',
        result=result
    )
# ==========================================
# AI CHATBOT - GEMINI AI + CAREER NAVIGATOR
# ==========================================

@app.route('/ai-chatbot', methods=['GET', 'POST'])
def ai_chatbot():

    if 'student_id' not in session:
        return redirect(url_for('login'))

    answer = None
    question = None

    conn = None
    cursor = None

    try:

        student_id = session['student_id']

        conn = get_db()
        cursor = conn.cursor(dictionary=True)

        if request.method == 'POST':

            question = request.form.get('question', '').strip()

            if not question:

                answer = "Please enter your question."

            else:

                # =================================
                # 1. SKILL ASSESSMENT
                # =================================

                cursor.execute("""
                    SELECT *
                    FROM skills
                    WHERE student_id = %s
                """, (student_id,))

                skills_data = cursor.fetchall()

                # =================================
                # 2. SKILL GAP ANALYSIS
                # =================================

                cursor.execute("""
                    SELECT *
                    FROM skill_gaps
                    WHERE student_id = %s
                    ORDER BY id DESC
                    LIMIT 1
                """, (student_id,))

                skill_gap_data = cursor.fetchone()

                # =================================
                # 3. CAREER INTEREST
                # =================================

                cursor.execute("""
                    SELECT *
                    FROM career_interests
                    WHERE student_id = %s
                    ORDER BY id DESC
                    LIMIT 1
                """, (student_id,))

                interests_data = cursor.fetchone()

                # =================================
                # 4. LEARNING ROADMAP
                # =================================

                cursor.execute("""
                    SELECT *
                    FROM learning_roadmaps
                    WHERE student_id = %s
                """, (student_id,))

                roadmap_data = cursor.fetchall()

                # =================================
                # 5. AI PROMPT
                # =================================

                prompt = f"""

You are an intelligent AI assistant similar to ChatGPT.

You are part of an AI Career Navigator application.

Answer both general questions and career-related questions.

STUDENT SKILLS:
{skills_data}

SKILL GAP:
{skill_gap_data}

CAREER INTEREST:
{interests_data}

LEARNING ROADMAP:
{roadmap_data}

STUDENT QUESTION:
{question}

INSTRUCTIONS:

1. Answer exactly what the student asks.

2. Answer all types of general questions.

3. Answer programming questions.

4. Answer education questions.

5. Use student skills when relevant.

6. Use skill gap information when relevant.

7. Use career interest when relevant.

8. Use learning roadmap when relevant.

9. Do not force career information into general answers.

10. Answer in the same language as the student.

11. Give simple and clear explanations.

12. Never invent student information.

13. Answer follow-up questions naturally.

14. Avoid unrelated information.

15. Give accurate and helpful answers.

16. Use simple Tamil when the student asks in Tamil.

17. Provide examples whenever necessary.

"""

                # =================================
                # 6. GEMINI AI RESPONSE
                # =================================

                response = client.models.generate_content(
                    model=MODEL_NAME,
                    contents=prompt
                )

                answer = response.text

                if not answer:
                    answer = "Sorry! Please try asking again."

                # =================================
                # 7. SAVE CHAT HISTORY
                # =================================

                cursor.execute("""
                    INSERT INTO chatbot_history
                    (student_id, question, answer)
                    VALUES (%s, %s, %s)
                """, (student_id, question, answer))

                conn.commit()

    except Exception as e:

        print("AI CHATBOT ERROR:", e)

        answer = (
            "Sorry! Something went wrong. "
            "Please check your database and Gemini API configuration."
        )

    finally:

        if cursor is not None:
            cursor.close()

        if conn is not None:
            conn.close()

    # =================================
    # 8. DISPLAY CHATBOT PAGE
    # =================================

    return render_template(
        'ai_chatbot.html',
        question=question,
        answer=answer
    )


# ==========================================
# END OF AI CHATBOT
# ==========================================
# =====================================
# RUN APPLICATION
# =====================================

if __name__ == '__main__':
    app.run(debug=True)
