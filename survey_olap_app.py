
import os
import sqlite3
import csv
import io
from datetime import datetime

from flask import (
    Flask, g, render_template_string, request,
    redirect, url_for, flash, session, send_from_directory, Response
)
from jinja2 import DictLoader
from werkzeug.utils import secure_filename

# -------------------------------------------------
# CONFIG
# -------------------------------------------------

app = Flask(__name__)
BASE_DIR = os.path.dirname(__file__)
app.config["DATABASE"] = os.path.join(BASE_DIR, "survey_olap.db")
app.config["UPLOAD_FOLDER"] = os.path.join(BASE_DIR, "uploads")
app.secret_key = "change_this_secret_key_for_production"  # IMPORTANT: change for real use

ADMIN_PASSWORD = "admin123"  # !!! CHANGE THIS PASSWORD !!!
ALLOWED_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}


# -------------------------------------------------
# DB HELPERS
# -------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    cur = db.cursor()

    # Surveys
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS surveys (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            is_archived INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        )
        """
    )

    # Questions
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            survey_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            q_type TEXT NOT NULL,               -- 'choice', 'text', 'number'
            image_filename TEXT,
            FOREIGN KEY (survey_id) REFERENCES surveys(id) ON DELETE CASCADE
        )
        """
    )

    # Answer options
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS answer_options (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question_id INTEGER NOT NULL,
            text TEXT NOT NULL,
            FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
        )
        """
    )

    # Respondents
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS respondents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT,
            created_at TEXT NOT NULL
        )
        """
    )

    # Responses
    cur.execute(
        """
        CREATE TABLE IF NOT EXISTS responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            survey_id INTEGER NOT NULL,
            respondent_id INTEGER NOT NULL,
            question_id INTEGER NOT NULL,
            answer_option_id INTEGER,
            text_answer TEXT,
            numeric_answer REAL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (survey_id) REFERENCES surveys(id) ON DELETE CASCADE,
            FOREIGN KEY (respondent_id) REFERENCES respondents(id) ON DELETE CASCADE,
            FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE,
            FOREIGN KEY (answer_option_id) REFERENCES answer_options(id) ON DELETE CASCADE
        )
        """
    )

    db.commit()


# -------------------------------------------------
# HELPERS
# -------------------------------------------------

def allowed_image(filename: str) -> bool:
    if "." not in filename:
        return False
    ext = filename.rsplit(".", 1)[1].lower()
    return ext in ALLOWED_IMAGE_EXTENSIONS


# -------------------------------------------------
# TEMPLATES
# -------------------------------------------------

BASE_TEMPLATE = r"""
<!doctype html>
<html lang="uk">
<head>
    <meta charset="utf-8">
    <title>OLAP-опитування</title>
    <style>
        body {
            font-family: Arial, sans-serif;
            margin: 0;
            padding: 0;
            background: #f5f5f5;
        }
        header {
            background: #2c3e50;
            color: #ecf0f1;
            padding: 10px 20px;
        }
        header h1 {
            margin: 0;
            font-size: 20px;
        }
        nav a {
            color: #ecf0f1;
            margin-right: 15px;
            text-decoration: none;
        }
        .container {
            padding: 20px;
        }
        .card {
            background: #fff;
            padding: 15px 20px;
            margin-bottom: 20px;
            border-radius: 6px;
            box-shadow: 0 2px 4px rgba(0,0,0,0.05);
        }
        .btn {
            display: inline-block;
            padding: 6px 12px;
            border-radius: 4px;
            border: none;
            cursor: pointer;
            text-decoration: none;
            font-size: 14px;
        }
        .btn-primary { background: #3498db; color: #fff; }
        .btn-danger { background: #e74c3c; color: #fff; }
        .btn-secondary { background: #95a5a6; color: #fff; }
        .btn-warning { background: #f39c12; color: #fff; }
        .btn-success { background: #27ae60; color: #fff; }
        form.inline { display: inline; }
        input[type="text"], input[type="password"], input[type="number"], textarea, select {
            width: 100%;
            padding: 6px;
            margin: 4px 0 10px 0;
            box-sizing: border-box;
        }
        .flash {
            padding: 10px;
            margin-bottom: 15px;
            border-radius: 4px;
        }
        .flash-error { background: #e74c3c; color: #fff; }
        .flash-success { background: #27ae60; color: #fff; }
        .tabs { margin-bottom: 10px; }
        .tabs button { margin-right: 5px; }
        .hidden { display: none; }
        table {
            width: 100%;
            border-collapse: collapse;
            margin-top: 10px;
        }
        th, td {
            padding: 6px;
            border: 1px solid #ddd;
        }
        th { background: #ecf0f1; }
        .badge {
            display: inline-block;
            padding: 2px 6px;
            border-radius: 4px;
            font-size: 11px;
            background: #bdc3c7;
            color: #2c3e50;
        }
        .badge-archived {
            background: #e74c3c;
            color: #fff;
        }
        img.question-image {
            max-width: 200px;
            display: block;
            margin: 5px 0;
        }
        small.hint {
            color: #7f8c8d;
        }
        .bar-container {
            width: 100%;
            background: #ecf0f1;
            border-radius: 4px;
            overflow: hidden;
            height: 12px;
            margin-top: 3px;
        }
        .bar-inner {
            height: 12px;
            background: #3498db;
        }
    </style>
    <script>
        function showTab(tabId) {
            const tabs = document.querySelectorAll(".tab-content");
            tabs.forEach(t => t.classList.add("hidden"));
            document.getElementById(tabId).classList.remove("hidden");
        }
    </script>
</head>
<body>
<header>
    <h1>ІС соціологічних досліджень на основі OLAP</h1>
    <nav>
        <a href="{{ url_for('index') }}">Головна</a>
        <a href="{{ url_for('admin_login') }}">Вхід адміна / аналітика</a>
        {% if session.get('is_admin') %}
            <span class="badge">Адмін</span>
            <a href="{{ url_for('admin_logout') }}" style="margin-left:10px;">Вихід</a>
        {% endif %}
    </nav>
</header>
<div class="container">
    {% with messages = get_flashed_messages(with_categories=true) %}
      {% if messages %}
        {% for category, message in messages %}
          <div class="flash {% if category == 'error' %}flash-error{% elif category == 'success' %}flash-success{% endif %}">
              {{ message }}
          </div>
        {% endfor %}
      {% endif %}
    {% endwith %}
    {% block content %}{% endblock %}
</div>
</body>
</html>
"""

# Register base.html
app.jinja_loader = DictLoader({"base.html": BASE_TEMPLATE})

INDEX_TEMPLATE = r"""
{% extends "base.html" %}
{% block content %}
<div class="card">
    <h2>Доступні опитування</h2>
    {% if surveys %}
        <ul>
            {% for s in surveys %}
                <li>
                    <strong>{{ s['title'] }}</strong>
                    {% if s['description'] %}<br>{{ s['description'] }}{% endif %}
                    <br>
                    <a class="btn btn-primary" href="{{ url_for('take_survey', survey_id=s['id']) }}">Пройти опитування</a>
                    <br>
                    <small class="hint">Посилання: {{ request.host_url.rstrip('/') }}{{ url_for('take_survey', survey_id=s['id']) }}</small>
                </li>
                <hr>
            {% endfor %}
        </ul>
    {% else %}
        <p>Наразі немає активних опитувань.</p>
    {% endif %}
</div>
{% endblock %}
"""

ADMIN_LOGIN_TEMPLATE = r"""
{% extends "base.html" %}
{% block content %}
<div class="card">
    <h2>Вхід до панелі адміністратора / аналітика</h2>
    <form method="post">
        <label>Пароль адміністратора:</label>
        <input type="password" name="password" required>
        <button class="btn btn-primary" type="submit">Увійти</button>
    </form>
</div>
{% endblock %}
"""

NEW_SURVEY_TEMPLATE = r"""
{% extends "base.html" %}
{% block content %}
<div class="card">
    <h2>Створити нове опитування</h2>
    <form method="post">
        <label>Назва опитування *</label>
        <input type="text" name="title" required>
        <label>Опис</label>
        <textarea name="description"></textarea>
        <button class="btn btn-success" type="submit">Зберегти опитування</button>
    </form>
    <br>
    <a class="btn btn-secondary" href="{{ url_for('admin_dashboard') }}">← Назад до панелі</a>
</div>
{% endblock %}
"""

ADMIN_DASHBOARD_TEMPLATE = r"""
{% extends "base.html" %}
{% block content %}
<div class="card">
    <h2>Панель адміністратора та аналітики</h2>
    <div class="tabs">
        <button class="btn btn-secondary" onclick="showTab('tab-admin')">Управління опитуваннями</button>
        <button class="btn btn-secondary" onclick="showTab('tab-analytics')">Аналітика</button>
    </div>

    <!-- ADMIN TAB -->
    <div id="tab-admin" class="tab-content">
        <a class="btn btn-success" href="{{ url_for('new_survey') }}">+ Створити опитування</a>
        <h3>Список опитувань</h3>
        {% if surveys %}
            <table>
                <tr>
                    <th>ID</th>
                    <th>Назва</th>
                    <th>Статус</th>
                    <th>Посилання</th>
                    <th>Дії</th>
                </tr>
                {% for s in surveys %}
                <tr>
                    <td>{{ s['id'] }}</td>
                    <td>
                        {{ s['title'] }}<br>
                        <a href="{{ url_for('edit_survey', survey_id=s['id']) }}">[Редагувати питання]</a>
                    </td>
                    <td>
                        {% if s['is_archived'] %}
                            <span class="badge badge-archived">Архів</span>
                        {% else %}
                            <span class="badge">Активне</span>
                        {% endif %}
                    </td>
                    <td>
                        <small class="hint">{{ request.host_url.rstrip('/') }}{{ url_for('take_survey', survey_id=s['id']) }}</small>
                    </td>
                    <td>
                        {% if not s['is_archived'] %}
                            <form class="inline" method="post" action="{{ url_for('archive_survey', survey_id=s['id']) }}">
                                <button class="btn btn-warning" type="submit">Архівувати</button>
                            </form>
                        {% else %}
                            <form class="inline" method="post" action="{{ url_for('activate_survey', survey_id=s['id']) }}">
                                <button class="btn btn-success" type="submit">Активувати</button>
                            </form>
                        {% endif %}
                        <form class="inline" method="post" action="{{ url_for('clone_survey', survey_id=s['id']) }}">
                            <button class="btn btn-secondary" type="submit">Клонувати</button>
                        </form>
                        <form class="inline" method="post" action="{{ url_for('delete_survey', survey_id=s['id']) }}"
                              onsubmit="return confirm('Видалити опитування та всі відповіді?');">
                            <button class="btn btn-danger" type="submit">Видалити</button>
                        </form>
                    </td>
                </tr>
                {% endfor %}
            </table>
        {% else %}
            <p>Опитувань поки немає.</p>
        {% endif %}
    </div>

    <!-- ANALYTICS TAB -->
    <div id="tab-analytics" class="tab-content hidden">
        <h3>Аналітика по одному опитуванню</h3>
        <form method="get" action="{{ url_for('admin_dashboard') }}">
            <input type="hidden" name="tab" value="analytics">
            <label>Оберіть опитування:</label>
            <select name="survey_id">
                <option value="">-- не обрано --</option>
                {% for s in surveys %}
                    <option value="{{ s['id'] }}"
                        {% if selected_survey and selected_survey['id']==s['id'] %}selected{% endif %}>
                        {{ s['title'] }}
                    </option>
                {% endfor %}
            </select>
            <br>
            <label>Період відповідей (дата):</label>
            <div>
                З: <input type="date" name="date_from" value="{{ date_from or '' }}">
                До: <input type="date" name="date_to" value="{{ date_to or '' }}">
            </div>
            <button class="btn btn-primary" type="submit">Показати</button>
        </form>

        {% if selected_survey %}
            <h4>Опитування: {{ selected_survey['title'] }}</h4>
            <p>
                <a class="btn btn-secondary"
                   href="{{ url_for('export_survey_csv', survey_id=selected_survey['id']) }}">
                    Експорт відповідей у CSV
                </a>
            </p>
            {% if questions %}
                {% for q in questions %}
                    <div class="card">
                        <strong>Питання {{ loop.index }} ({{ q['q_type_label'] }}):</strong> {{ q['text'] }}<br>
                        {% if q['image_filename'] %}
                            <img class="question-image" src="{{ url_for('uploaded_file', filename=q['image_filename']) }}" alt="зображення питання">
                        {% endif %}
                        {% if q['q_type'] == 'choice' %}
                            {% if q['stats'] %}
                                <table>
                                    <tr>
                                        <th>Варіант відповіді</th>
                                        <th>Кількість відповідей</th>
                                        <th>Відсоток, %</th>
                                        <th>Респонденти</th>
                                    </tr>
                                    {% for row in q['stats'] %}
                                    <tr>
                                        <td>{{ row['answer_text'] }}</td>
                                        <td>{{ row['cnt'] }}</td>
                                        <td>
                                            {{ '%.1f'|format(row['percent']) }}
                                            <div class="bar-container">
                                                <div class="bar-inner" style="width: {{ row['percent'] }}%;"></div>
                                            </div>
                                        </td>
                                        <td>{{ row['names'] }}</td>
                                    </tr>
                                    {% endfor %}
                                </table>
                            {% else %}
                                <p>Немає відповідей на це питання.</p>
                            {% endif %}
                        {% elif q['q_type'] == 'text' %}
                            {% if q['text_answers'] %}
                                <table>
                                    <tr>
                                        <th>Респондент</th>
                                        <th>Відповідь</th>
                                    </tr>
                                    {% for row in q['text_answers'] %}
                                    <tr>
                                        <td>{{ row['name'] }}</td>
                                        <td>{{ row['text_answer'] }}</td>
                                    </tr>
                                    {% endfor %}
                                </table>
                            {% else %}
                                <p>Поки немає текстових відповідей.</p>
                            {% endif %}
                        {% elif q['q_type'] == 'number' %}
                            {% if q['numeric_answers'] %}
                                <p>
                                    <strong>Середнє значення:</strong>
                                    {{ '%.2f'|format(q['agg']['avg']) if q['agg']['avg'] is not none else '—' }}
                                    {% if q['agg']['min'] is not none and q['agg']['max'] is not none %}
                                        (мін: {{ q['agg']['min'] }}, макс: {{ q['agg']['max'] }})
                                    {% endif %}
                                </p>
                                <table>
                                    <tr>
                                        <th>Респондент</th>
                                        <th>Значення</th>
                                    </tr>
                                    {% for row in q['numeric_answers'] %}
                                    <tr>
                                        <td>{{ row['name'] }}</td>
                                        <td>{{ row['numeric_answer'] }}</td>
                                    </tr>
                                    {% endfor %}
                                </table>
                            {% else %}
                                <p>Поки немає числових відповідей.</p>
                            {% endif %}
                        {% endif %}
                    </div>
                {% endfor %}
            {% else %}
                <p>У цього опитування ще немає питань.</p>
            {% endif %}
        {% endif %}

        <hr>
        <h3>Загальна аналітика по вибраних опитуваннях</h3>
        <form method="get" action="{{ url_for('admin_dashboard') }}">
            <input type="hidden" name="tab" value="analytics">
            <label>Оберіть опитування (можна декілька):</label>
            <select name="survey_ids" multiple size="5">
                {% for s in surveys %}
                    <option value="{{ s['id'] }}"
                        {% if selected_ids and s['id'] in selected_ids %}selected{% endif %}>
                        {{ s['title'] }}
                    </option>
                {% endfor %}
            </select>
            <button class="btn btn-primary" type="submit">Порахувати загальну аналітику</button>
        </form>

        {% if global_stats %}
            <h4>Зведена інформація по опитуваннях</h4>
            <table>
                <tr>
                    <th>Опитування</th>
                    <th>Кількість питань</th>
                    <th>Кількість респондентів</th>
                    <th>Кількість відповідей</th>
                </tr>
                {% for row in global_stats %}
                <tr>
                    <td>{{ row['title'] }}</td>
                    <td>{{ row['question_count'] }}</td>
                    <td>{{ row['respondent_count'] }}</td>
                    <td>{{ row['response_count'] }}</td>
                </tr>
                {% endfor %}
            </table>
        {% endif %}

        <hr>
        <h3>Загальна аналітика по користувачах</h3>
        {% if user_stats %}
            <table>
                <tr>
                    <th>Респондент</th>
                    <th>Email</th>
                    <th>Опитувань пройдено</th>
                    <th>Усього відповідей</th>
                </tr>
                {% for row in user_stats %}
                <tr>
                    <td>{{ row['name'] }}</td>
                    <td>{{ row['email'] }}</td>
                    <td>{{ row['survey_count'] }}</td>
                    <td>{{ row['response_count'] }}</td>
                </tr>
                {% endfor %}
            </table>
        {% else %}
            <p>Ще немає жодного респондента.</p>
        {% endif %}
    </div>
</div>

<script>
    // Відкривати вкладку відповідно до параметра tab
    (function() {
        const urlParams = new URLSearchParams(window.location.search);
        const tab = urlParams.get("tab");
        if (tab === "analytics") {
            showTab("tab-analytics");
        } else {
            showTab("tab-admin");
        }
    })();
</script>
{% endblock %}
"""

EDIT_SURVEY_TEMPLATE = r"""
{% extends "base.html" %}
{% block content %}
<div class="card">
    <h2>Редагування опитування: {{ survey['title'] }}</h2>
    <p>{{ survey['description'] }}</p>
    <a href="{{ url_for('admin_dashboard') }}" class="btn btn-secondary">← Назад до панелі</a>
</div>

<div class="card">
    <h3>Додати питання</h3>
    <form method="post" action="{{ url_for('add_question', survey_id=survey['id']) }}" enctype="multipart/form-data">
        <label>Текст питання *</label>
        <input type="text" name="text" required>
        <label>Тип відповіді *</label>
        <select name="q_type" required>
            <option value="choice">Варіанти відповіді (один з багатьох)</option>
            <option value="text">Текстова відповідь</option>
            <option value="number">Числова відповідь</option>
        </select>
        <label>Зображення (необов'язково)</label>
        <input type="file" name="image">
        <small class="hint">Підтримуються: png, jpg, jpeg, gif</small><br><br>
        <button class="btn btn-primary" type="submit">Додати питання</button>
    </form>
</div>

{% for q in questions %}
<div class="card">
    <strong>Питання {{ loop.index }} ({{ q['q_type_label'] }}):</strong> {{ q['text'] }}
    {% if q['image_filename'] %}
        <br>
        <img class="question-image" src="{{ url_for('uploaded_file', filename=q['image_filename']) }}" alt="зображення питання">
    {% endif %}
    <br>
    <form class="inline" method="post" action="{{ url_for('delete_question', question_id=q['id'], survey_id=survey['id']) }}"
          onsubmit="return confirm('Видалити питання та відповіді?');">
        <button class="btn btn-danger" type="submit">Видалити питання</button>
    </form>

    {% if q['q_type'] == 'choice' %}
        <h4>Варіанти відповідей</h4>
        {% if q['options'] %}
            <ul>
            {% for opt in q['options'] %}
                <li>
                    {{ opt['text'] }}
                    <form class="inline" method="post" action="{{ url_for('delete_answer_option', option_id=opt['id'], survey_id=survey['id']) }}"
                          onsubmit="return confirm('Видалити варіант відповіді?');">
                        <button class="btn btn-danger" type="submit">X</button>
                    </form>
                </li>
            {% endfor %}
            </ul>
        {% else %}
            <p>Варіанти відповідей ще не створені.</p>
        {% endif %}

        <form method="post" action="{{ url_for('add_answer_option', question_id=q['id'], survey_id=survey['id']) }}">
            <label>Новий варіант відповіді *</label>
            <input type="text" name="text" required>
            <button class="btn btn-primary" type="submit">Додати варіант</button>
        </form>
    {% else %}
        <p><em>Для текстових/числових питань варіанти відповіді не потрібні.</em></p>
    {% endif %}
</div>
{% endfor %}

{% if not questions %}
<div class="card">
    <p>Поки що у цього опитування немає питань. Додайте перше питання вище.</p>
</div>
{% endif %}
{% endblock %}
"""

TAKE_SURVEY_TEMPLATE = r"""
{% extends "base.html" %}
{% block content %}
<div class="card">
    <h2>Опитування: {{ survey['title'] }}</h2>
    {% if survey['description'] %}<p>{{ survey['description'] }}</p>{% endif %}
</div>

{% if questions %}
<div class="card">
    <form method="post">
        <h3>Дані респондента</h3>
        <label>Ваше ім'я *</label>
        <input type="text" name="name" value="{{ form_data.get('name','') }}" required>
        <label>Email (за бажанням)</label>
        <input type="text" name="email" value="{{ form_data.get('email','') }}">

        <h3>Питання</h3>
        {% for q in questions %}
            <div style="margin-bottom: 15px;">
                <strong>{{ loop.index }}. {{ q['text'] }}</strong><br>
                {% if q['image_filename'] %}
                    <img class="question-image" src="{{ url_for('uploaded_file', filename=q['image_filename']) }}" alt="зображення питання">
                {% endif %}

                {% if q['q_type'] == 'choice' %}
                    {% if q['options'] %}
                        {% for opt in q['options'] %}
                            <label>
                                <input type="radio"
                                       name="question_{{ q['id'] }}"
                                       value="{{ opt['id'] }}"
                                       {% if form_data.get('question_' ~ q['id']) == (opt['id'] | string) %}checked{% endif %}>
                                {{ opt['text'] }}
                            </label><br>
                        {% endfor %}
                    {% else %}
                        <em>Для цього питання адмін ще не створив варіанти відповіді.</em>
                    {% endif %}
                {% elif q['q_type'] == 'text' %}
                    <input type="text" name="question_{{ q['id'] }}" value="{{ form_data.get('question_' ~ q['id'], '') }}">
                {% elif q['q_type'] == 'number' %}
                    <input type="number" step="any" name="question_{{ q['id'] }}" value="{{ form_data.get('question_' ~ q['id'], '') }}">
                {% endif %}
            </div>
        {% endfor %}

        <button class="btn btn-success" type="submit">Надіслати відповіді</button>
    </form>
</div>
{% else %}
<div class="card">
    <p>У цього опитування поки немає питань.</p>
</div>
{% endif %}
{% endblock %}
"""


# -------------------------------------------------
# ROUTES
# -------------------------------------------------

@app.before_request
def before_request():
    # Ensure DB is initialised
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    init_db()


@app.route("/uploads/<path:filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


@app.route("/")
def index():
    db = get_db()
    surveys = db.execute(
        "SELECT * FROM surveys WHERE is_archived = 0 ORDER BY created_at DESC"
    ).fetchall()
    return render_template_string(
        INDEX_TEMPLATE,
        surveys=surveys
    )


# ------------- Admin auth -------------

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        password = request.form.get("password", "").strip()
        if not password:
            flash("Введіть пароль.", "error")
            return redirect(url_for("admin_login"))
        if password == ADMIN_PASSWORD:
            session["is_admin"] = True
            flash("Успішний вхід до панелі адміністратора.", "success")
            return redirect(url_for("admin_dashboard"))
        else:
            flash("Невірний пароль адміністратора.", "error")
            return redirect(url_for("admin_login"))
    return render_template_string(ADMIN_LOGIN_TEMPLATE)


@app.route("/admin/logout")
def admin_logout():
    session.pop("is_admin", None)
    flash("Вихід виконано.", "success")
    return redirect(url_for("index"))


def admin_required():
    if not session.get("is_admin"):
        flash("Потрібен вхід як адміністратор.", "error")
        return False
    return True


# ------------- Admin dashboard (manage + analytics) -------------

@app.route("/admin", methods=["GET"])
def admin_dashboard():
    if not admin_required():
        return redirect(url_for("admin_login"))

    db = get_db()
    surveys = db.execute("SELECT * FROM surveys ORDER BY created_at DESC").fetchall()

    # Filters for per-survey analytics
    date_from = request.args.get("date_from") or None
    date_to = request.args.get("date_to") or None
    date_from_ts = f"{date_from}T00:00:00" if date_from else None
    date_to_ts = f"{date_to}T23:59:59" if date_to else None

    selected_survey = None
    questions_with_stats = []
    survey_id = request.args.get("survey_id")
    if survey_id:
        selected_survey = db.execute(
            "SELECT * FROM surveys WHERE id = ?", (survey_id,)
        ).fetchone()
        if selected_survey:
            questions = db.execute(
                "SELECT * FROM questions WHERE survey_id = ? ORDER BY id",
                (survey_id,)
            ).fetchall()
            for q in questions:
                q_dict = {
                    "id": q["id"],
                    "text": q["text"],
                    "q_type": q["q_type"],
                    "image_filename": q["image_filename"],
                    "q_type_label": {
                        "choice": "Варіанти відповіді",
                        "text": "Текстова",
                        "number": "Числова"
                    }.get(q["q_type"], q["q_type"]),
                }
                if q["q_type"] == "choice":
                    rows = db.execute(
                        """
                        SELECT ao.text AS answer_text,
                               COUNT(rsp.id) AS cnt,
                               GROUP_CONCAT(resp.name, ', ') AS names
                        FROM answer_options ao
                        LEFT JOIN responses rsp
                            ON rsp.answer_option_id = ao.id
                           AND rsp.question_id = ao.question_id
                           AND (? IS NULL OR rsp.created_at >= ?)
                           AND (? IS NULL OR rsp.created_at <= ?)
                        LEFT JOIN respondents resp
                            ON resp.id = rsp.respondent_id
                        WHERE ao.question_id = ?
                        GROUP BY ao.id
                        ORDER BY ao.id
                        """,
                        (date_from_ts, date_from_ts, date_to_ts, date_to_ts, q["id"])
                    ).fetchall()
                    total = sum(r["cnt"] for r in rows) or 1
                    stats = []
                    for r in rows:
                        percent = (r["cnt"] / total) * 100.0
                        stats.append({
                            "answer_text": r["answer_text"],
                            "cnt": r["cnt"],
                            "names": r["names"],
                            "percent": percent,
                        })
                    q_dict["stats"] = stats
                elif q["q_type"] == "text":
                    sql = """
                        SELECT resp.name, rsp.text_answer
                        FROM responses rsp
                        JOIN respondents resp ON resp.id = rsp.respondent_id
                        WHERE rsp.question_id = ? AND rsp.text_answer IS NOT NULL
                    """
                    params = [q["id"]]
                    if date_from_ts:
                        sql += " AND rsp.created_at >= ?"
                        params.append(date_from_ts)
                    if date_to_ts:
                        sql += " AND rsp.created_at <= ?"
                        params.append(date_to_ts)
                    sql += " ORDER BY rsp.created_at"
                    answers = db.execute(sql, params).fetchall()
                    q_dict["text_answers"] = answers
                elif q["q_type"] == "number":
                    sql = """
                        SELECT resp.name, rsp.numeric_answer
                        FROM responses rsp
                        JOIN respondents resp ON resp.id = rsp.respondent_id
                        WHERE rsp.question_id = ? AND rsp.numeric_answer IS NOT NULL
                    """
                    params = [q["id"]]
                    if date_from_ts:
                        sql += " AND rsp.created_at >= ?"
                        params.append(date_from_ts)
                    if date_to_ts:
                        sql += " AND rsp.created_at <= ?"
                        params.append(date_to_ts)
                    sql += " ORDER BY rsp.created_at"
                    answers = db.execute(sql, params).fetchall()

                    sql_agg = """
                        SELECT MIN(numeric_answer) AS min,
                               MAX(numeric_answer) AS max,
                               AVG(numeric_answer) AS avg
                        FROM responses
                        WHERE question_id = ? AND numeric_answer IS NOT NULL
                    """
                    params_agg = [q["id"]]
                    if date_from_ts:
                        sql_agg += " AND created_at >= ?"
                        params_agg.append(date_from_ts)
                    if date_to_ts:
                        sql_agg += " AND created_at <= ?"
                        params_agg.append(date_to_ts)
                    agg = db.execute(sql_agg, params_agg).fetchone()

                    q_dict["numeric_answers"] = answers
                    q_dict["agg"] = agg
                questions_with_stats.append(q_dict)

    # Global analytics for selected surveys
    selected_ids = None
    global_stats = []
    survey_ids_list = request.args.getlist("survey_ids")
    if survey_ids_list:
        selected_ids = [int(x) for x in survey_ids_list if x.isdigit()]
        for sid in selected_ids:
            row = db.execute(
                """
                SELECT s.id,
                       s.title,
                       (SELECT COUNT(*) FROM questions q WHERE q.survey_id = s.id) AS question_count,
                       (SELECT COUNT(DISTINCT rsp.respondent_id)
                        FROM responses rsp
                        WHERE rsp.survey_id = s.id) AS respondent_count,
                       (SELECT COUNT(*) FROM responses rsp WHERE rsp.survey_id = s.id) AS response_count
                FROM surveys s
                WHERE s.id = ?
                """,
                (sid,)
            ).fetchone()
            if row:
                global_stats.append(row)

    # User-level analytics
    user_stats = db.execute(
        """
        SELECT resp.id,
               resp.name,
               resp.email,
               COUNT(DISTINCT rsp.survey_id) AS survey_count,
               COUNT(rsp.id) AS response_count
        FROM respondents resp
        LEFT JOIN responses rsp ON rsp.respondent_id = resp.id
        GROUP BY resp.id
        ORDER BY resp.created_at DESC
        """
    ).fetchall()

    return render_template_string(
        ADMIN_DASHBOARD_TEMPLATE,
        surveys=surveys,
        selected_survey=selected_survey,
        questions=questions_with_stats,
        selected_ids=selected_ids,
        global_stats=global_stats,
        user_stats=user_stats,
        date_from=date_from,
        date_to=date_to
    )


# ------------- Admin: create / archive / activate / clone / delete survey -----

@app.route("/admin/surveys/new", methods=["GET", "POST"])
def new_survey():
    if not admin_required():
        return redirect(url_for("admin_login"))
    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        if not title:
            flash("Назва опитування не може бути порожньою.", "error")
            return redirect(url_for("new_survey"))
        db = get_db()
        cur = db.cursor()
        cur.execute(
            "INSERT INTO surveys (title, description, created_at) VALUES (?, ?, ?)",
            (title, description, datetime.utcnow().isoformat())
        )
        db.commit()
        survey_id = cur.lastrowid
        flash("Опитування створено. Тепер додайте питання.", "success")
        return redirect(url_for("edit_survey", survey_id=survey_id))
    return render_template_string(NEW_SURVEY_TEMPLATE)


@app.route("/admin/surveys/<int:survey_id>/archive", methods=["POST"])
def archive_survey(survey_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    db.execute("UPDATE surveys SET is_archived = 1 WHERE id = ?", (survey_id,))
    db.commit()
    flash("Опитування заархівовано (не буде відображатись для респондентів).", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/surveys/<int:survey_id>/activate", methods=["POST"])
def activate_survey(survey_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    db.execute("UPDATE surveys SET is_archived = 0 WHERE id = ?", (survey_id,))
    db.commit()
    flash("Опитування знову активоване.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/surveys/<int:survey_id>/clone", methods=["POST"])
def clone_survey(survey_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    orig = db.execute("SELECT * FROM surveys WHERE id = ?", (survey_id,)).fetchone()
    if not orig:
        flash("Опитування не знайдено.", "error")
        return redirect(url_for("admin_dashboard"))
    cur = db.cursor()
    new_title = f"{orig['title']} (копія)"
    cur.execute(
        "INSERT INTO surveys (title, description, is_archived, created_at) VALUES (?, ?, 0, ?)",
        (new_title, orig["description"], datetime.utcnow().isoformat())
    )
    new_id = cur.lastrowid

    # Copy questions
    questions = db.execute(
        "SELECT * FROM questions WHERE survey_id = ? ORDER BY id", (survey_id,)
    ).fetchall()
    q_map = {}
    for q in questions:
        cur.execute(
            "INSERT INTO questions (survey_id, text, q_type, image_filename) VALUES (?, ?, ?, ?)",
            (new_id, q["text"], q["q_type"], q["image_filename"])
        )
        new_q_id = cur.lastrowid
        q_map[q["id"]] = new_q_id

    # Copy answer options
    for old_q_id, new_q_id in q_map.items():
        options = db.execute(
            "SELECT * FROM answer_options WHERE question_id = ? ORDER BY id",
            (old_q_id,)
        ).fetchall()
        for opt in options:
            cur.execute(
                "INSERT INTO answer_options (question_id, text) VALUES (?, ?)",
                (new_q_id, opt["text"])
            )

    db.commit()
    flash("Опитування клоновано.", "success")
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/surveys/<int:survey_id>/delete", methods=["POST"])
def delete_survey(survey_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    db.execute("DELETE FROM surveys WHERE id = ?", (survey_id,))
    db.commit()
    flash("Опитування та пов’язані дані видалено.", "success")
    return redirect(url_for("admin_dashboard"))


# ------------- Admin: export survey results to CSV ----------------------------

@app.route("/admin/surveys/<int:survey_id>/export_csv")
def export_survey_csv(survey_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    survey = db.execute("SELECT * FROM surveys WHERE id = ?", (survey_id,)).fetchone()
    if not survey:
        flash("Опитування не знайдено.", "error")
        return redirect(url_for("admin_dashboard"))

    rows = db.execute(
        """
        SELECT rsp.created_at,
               resp.name AS respondent_name,
               resp.email AS respondent_email,
               q.text AS question_text,
               q.q_type AS question_type,
               ao.text AS option_text,
               rsp.text_answer,
               rsp.numeric_answer
        FROM responses rsp
        JOIN respondents resp ON resp.id = rsp.respondent_id
        JOIN questions q ON q.id = rsp.question_id
        LEFT JOIN answer_options ao ON ao.id = rsp.answer_option_id
        WHERE rsp.survey_id = ?
        ORDER BY rsp.created_at, resp.name, q.id
        """,
        (survey_id,)
    ).fetchall()

    output = io.StringIO()
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        "Дата/час відповіді",
        "Ім'я респондента",
        "Email",
        "Питання",
        "Тип питання",
        "Варіант відповіді (для тестових)",
        "Текстова відповідь",
        "Числове значення",
    ])
    for r in rows:
        writer.writerow([
            r["created_at"],
            r["respondent_name"],
            r["respondent_email"],
            r["question_text"],
            r["question_type"],
            r["option_text"] or "",
            r["text_answer"] or "",
            r["numeric_answer"] if r["numeric_answer"] is not None else "",
        ])

    csv_data = output.getvalue().encode("utf-8-sig")
    filename = f"survey_{survey_id}_responses.csv"
    return Response(
        csv_data,
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )


# ------------- Admin: questions & answer options ------------------------------

@app.route("/admin/surveys/<int:survey_id>/edit")
def edit_survey(survey_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    db = get_db()
    survey = db.execute("SELECT * FROM surveys WHERE id = ?", (survey_id,)).fetchone()
    if not survey:
        flash("Опитування не знайдено.", "error")
        return redirect(url_for("admin_dashboard"))

    questions = db.execute(
        "SELECT * FROM questions WHERE survey_id = ? ORDER BY id", (survey_id,)
    ).fetchall()
    q_list = []
    for q in questions:
        options = []
        if q["q_type"] == "choice":
            options = db.execute(
                "SELECT * FROM answer_options WHERE question_id = ? ORDER BY id",
                (q["id"],)
            ).fetchall()
        q_list.append({
            "id": q["id"],
            "text": q["text"],
            "q_type": q["q_type"],
            "image_filename": q["image_filename"],
            "q_type_label": {
                "choice": "Варіанти відповіді",
                "text": "Текстова",
                "number": "Числова"
            }.get(q["q_type"], q["q_type"]),
            "options": options
        })

    return render_template_string(
        EDIT_SURVEY_TEMPLATE,
        survey=survey,
        questions=q_list
    )


@app.route("/admin/surveys/<int:survey_id>/questions/add", methods=["POST"])
def add_question(survey_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    text = request.form.get("text", "").strip()
    q_type = request.form.get("q_type", "").strip()
    if not text:
        flash("Текст питання не може бути порожнім.", "error")
        return redirect(url_for("edit_survey", survey_id=survey_id))
    if q_type not in ("choice", "text", "number"):
        flash("Некоректний тип питання.", "error")
        return redirect(url_for("edit_survey", survey_id=survey_id))

    image_file = request.files.get("image")
    filename = None
    if image_file and image_file.filename:
        if allowed_image(image_file.filename):
            safe_name = secure_filename(image_file.filename)
            filename = f"q_{survey_id}_{int(datetime.utcnow().timestamp())}_{safe_name}"
            image_path = os.path.join(app.config["UPLOAD_FOLDER"], filename)
            image_file.save(image_path)
        else:
            flash("Неприпустимий формат зображення.", "error")

    db = get_db()
    db.execute(
        "INSERT INTO questions (survey_id, text, q_type, image_filename) VALUES (?, ?, ?, ?)",
        (survey_id, text, q_type, filename)
    )
    db.commit()
    flash("Питання додано.", "success")
    return redirect(url_for("edit_survey", survey_id=survey_id))


@app.route("/admin/questions/<int:question_id>/delete", methods=["POST"])
def delete_question(question_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    survey_id = request.args.get("survey_id", type=int)
    db = get_db()
    db.execute("DELETE FROM questions WHERE id = ?", (question_id,))
    db.commit()
    flash("Питання видалено.", "success")
    if survey_id:
        return redirect(url_for("edit_survey", survey_id=survey_id))
    return redirect(url_for("admin_dashboard"))


@app.route("/admin/questions/<int:question_id>/options/add", methods=["POST"])
def add_answer_option(question_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    survey_id = request.args.get("survey_id", type=int)
    text = request.form.get("text", "").strip()
    if not text:
        flash("Текст варіанту відповіді не може бути порожнім.", "error")
        return redirect(url_for("edit_survey", survey_id=survey_id))
    db = get_db()
    db.execute(
        "INSERT INTO answer_options (question_id, text) VALUES (?, ?)",
        (question_id, text)
    )
    db.commit()
    flash("Варіант відповіді додано.", "success")
    return redirect(url_for("edit_survey", survey_id=survey_id))


@app.route("/admin/options/<int:option_id>/delete", methods=["POST"])
def delete_answer_option(option_id):
    if not admin_required():
        return redirect(url_for("admin_login"))
    survey_id = request.args.get("survey_id", type=int)
    db = get_db()
    db.execute("DELETE FROM answer_options WHERE id = ?", (option_id,))
    db.commit()
    flash("Варіант відповіді видалено.", "success")
    if survey_id:
        return redirect(url_for("edit_survey", survey_id=survey_id))
    return redirect(url_for("admin_dashboard"))


# ------------- Respondent: take survey ---------------------------------------

@app.route("/survey/<int:survey_id>", methods=["GET", "POST"])
def take_survey(survey_id):
    db = get_db()
    survey = db.execute(
        "SELECT * FROM surveys WHERE id = ? AND is_archived = 0",
        (survey_id,)
    ).fetchone()
    if not survey:
        flash("Опитування не знайдено або воно в архіві.", "error")
        return redirect(url_for("index"))

    questions_raw = db.execute(
        "SELECT * FROM questions WHERE survey_id = ? ORDER BY id",
        (survey_id,)
    ).fetchall()
    questions = []
    for q in questions_raw:
        options = []
        if q["q_type"] == "choice":
            options = db.execute(
                "SELECT * FROM answer_options WHERE question_id = ? ORDER BY id",
                (q["id"],)
            ).fetchall()
        questions.append({
            "id": q["id"],
            "text": q["text"],
            "q_type": q["q_type"],
            "image_filename": q["image_filename"],
            "options": options
        })

    form_data = {}
    errors = []

    if request.method == "POST":
        form_data = request.form.to_dict()
        name = form_data.get("name", "").strip()
        email = form_data.get("email", "").strip()

        if not name:
            errors.append("Ім'я респондента є обов'язковим.")

        # Validate each question
        for q in questions:
            field_name = f"question_{q['id']}"
            value = form_data.get(field_name, "").strip()
            if q["q_type"] == "choice":
                if q["options"] and not value:
                    errors.append(f"Питання '{q['text']}' не має обраної відповіді.")
            elif q["q_type"] in ("text", "number"):
                if not value:
                    errors.append(f"Питання '{q['text']}' потрібно заповнити.")
                elif q["q_type"] == "number":
                    try:
                        float(value)
                    except ValueError:
                        errors.append(f"Питання '{q['text']}' має містити число.")

        if errors:
            for e in errors:
                flash(e, "error")
            return render_template_string(
                TAKE_SURVEY_TEMPLATE,
                survey=survey,
                questions=questions,
                form_data=form_data
            )

        # Insert respondent
        cur = db.cursor()
        cur.execute(
            "INSERT INTO respondents (name, email, created_at) VALUES (?, ?, ?)",
            (name, email, datetime.utcnow().isoformat())
        )
        respondent_id = cur.lastrowid

        # Insert responses
        for q in questions:
            field_name = f"question_{q['id']}"
            value = form_data.get(field_name, "").strip()
            ans_id = None
            text_answer = None
            numeric_answer = None
            if q["q_type"] == "choice":
                ans_id = int(value) if value else None
            elif q["q_type"] == "text":
                text_answer = value
            elif q["q_type"] == "number":
                numeric_answer = float(value)

            cur.execute(
                """
                INSERT INTO responses
                (survey_id, respondent_id, question_id, answer_option_id, text_answer, numeric_answer, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    survey_id,
                    respondent_id,
                    q["id"],
                    ans_id,
                    text_answer,
                    numeric_answer,
                    datetime.utcnow().isoformat()
                )
            )
        db.commit()
        flash("Дякуємо! Ваші відповіді збережено.", "success")
        return redirect(url_for("index"))

    return render_template_string(
        TAKE_SURVEY_TEMPLATE,
        survey=survey,
        questions=questions,
        form_data=form_data
    )


# ------------- Context processor ---------------------------------------------

@app.context_processor
def inject_base_template():
    return {
        "base_template": BASE_TEMPLATE
    }


# -------------------------------------------------
# MAIN
# -------------------------------------------------

if __name__ == "__main__":
    os.makedirs(os.path.dirname(app.config["DATABASE"]), exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    with app.app_context():
        init_db()
    app.run(debug=True, host="0.0.0.0")
