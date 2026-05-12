import os, qrcode, random, string, sqlite3
from flask import Flask, flash, redirect, url_for, render_template_string, render_template
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    logout_user,
    login_required,
    current_user
)
from flask_wtf import FlaskForm, CSRFProtect
from wtforms import StringField, PasswordField, SubmitField
from wtforms.validators import InputRequired
from werkzeug.security import generate_password_hash, check_password_hash

# --------------------
# Flask app
# --------------------
app = Flask(__name__)
app.secret_key = "dev-secret-key"  # v produkci dát do ENV

csrf = CSRFProtect(app)

# --------------------
# Login manager
# --------------------
login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.init_app(app)

# --------------------
# Database
# --------------------
DB_PATH = os.path.join(os.path.dirname(__file__), "app.db")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            rowid INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS library (
            qr_text TEXT NOT NULL,
            qr_image_path TEXT UNIQUE NOT NULL,
            user_rowid INTEGER
        )
    """)
    conn.commit()
    conn.close()

# --------------------
# User model
# --------------------
class User(UserMixin):
    def __init__(self, rowid, username, password_hash):
        self.id = rowid
        self.username = username
        self.password_hash = password_hash

# --------------------
# User loader
# --------------------
@login_manager.user_loader
def load_user(user_id):
    conn = get_db()
    row = conn.execute(
        "SELECT rowid, username, password_hash FROM users WHERE rowid = ?",
        (user_id,)
    ).fetchone()
    conn.close()

    if row:
        return User(row["rowid"], row["username"], row["password_hash"])
    return None

# --------------------
# Forms (Flask-WTF)
# --------------------
class RegisterForm(FlaskForm):
    username = StringField("Username", validators=[InputRequired()])
    password = PasswordField("Password", validators=[InputRequired()])
    submit = SubmitField("Register")

class LoginForm(FlaskForm):
    username = StringField("Username", validators=[InputRequired()])
    password = PasswordField("Password", validators=[InputRequired()])
    submit = SubmitField("Login")

class QrNewForm(FlaskForm):
    qr_text = StringField(validators=[InputRequired()])

# --------------------
# Routes
# --------------------
@app.route("/")
def index():
    if current_user.is_authenticated:
        con = sqlite3.connect("app.db")
        cur = con.cursor()
        res = cur.execute("SELECT qr_text, qr_image_path FROM library WHERE user_rowid = ?", (current_user.id,))
        user_library = res.fetchall()
        return render_template("index.html", user_library=user_library)
    return redirect(url_for("login"))


# --------------------
# Register
# --------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    form = RegisterForm()

    if form.validate_on_submit():
        password_hash = generate_password_hash(form.password.data)

        try:
            conn = get_db()
            conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (form.username.data, password_hash)
            )
            conn.commit()
            conn.close()
            return redirect(url_for("login"))
        except sqlite3.IntegrityError:
            flash("Uživatel s tímto jménem již existuje", "danger")
            return render_template("register.html", form=form)

    return render_template("register.html", form=form)

# --------------------
# Login
# --------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    form = LoginForm()

    if form.validate_on_submit():
        conn = get_db()
        row = conn.execute(
            "SELECT rowid, username, password_hash FROM users WHERE username = ?",
            (form.username.data,)
        ).fetchone()
        conn.close()

        if row and check_password_hash(row["password_hash"], form.password.data):
            login_user(User(row["rowid"], row["username"], row["password_hash"]))
            return redirect(url_for("index"))
        
        flash("Neplatné přihlašovací údaje", "danger")
        return render_template("login.html", form=form)
    return render_template("login.html", form=form)
# --------------------
# Protected
# --------------------
@app.route("/protected")
@login_required
def protected():
    return render_template("protected.html")

# --------------------
# Logout
# --------------------
@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("index"))


@app.route("/qr-new", methods = ['GET', 'POST'])
@login_required
def qr_new():
    form=QrNewForm()
    if form.validate_on_submit():
        qr_text = form.qr_text.data
        qr = qrcode.QRCode(
            version=1,
            error_correction=qrcode.constants.ERROR_CORRECT_L,
            box_size=10,
            border=4,
        )
        qr.add_data(qr_text)
        qr.make(fit=True)

        # file_name 50 znaků dlouhý

        def generate_safe_filename_string(length=50):
            allowed_chars = string.ascii_letters + string.digits + "_-"
            return ''.join(random.choice(allowed_chars) for _ in range(length))

        # příklad použití
        file_name = generate_safe_filename_string()

        # cesta k adresáři  ./static/qr_images/
        file_name = file_name + ".png"
        QR_STORAGE = "./static/qr_images/"

        img = qr.make_image(fill_color="black", back_color="white")
        img.save(QR_STORAGE + file_name)


        con = sqlite3.connect("app.db")
        cur = con.cursor()
        qr_image_path = file_name
        # qr_image_path aby bylo náhodné 50 znaků dlouhé jméno souboru 
        cur.execute('INSERT INTO library(qr_text, qr_image_path, user_rowid) VALUES(?, ?, ?)',
                    (qr_text, qr_image_path, current_user.id))
        con.commit()
        con.close()
        return redirect("/qr-new")
    return render_template("qr_new.html", form=form)

@app.route("/qr-delete/<path:qr_image_path>", methods=["POST"])
@login_required
def qr_delete(qr_image_path):
    conn = get_db()
    # Ověří, že záznam patří přihlášenému uživateli
    row = conn.execute(
        "SELECT qr_image_path FROM library WHERE qr_image_path = ? AND user_rowid = ?",
        (qr_image_path, current_user.id)
    ).fetchone()

    if row:
        # Smaže soubor z disku
        file_path = os.path.join("./static/qr_images/", qr_image_path)
        if os.path.exists(file_path):
            os.remove(file_path)
        # Smaže záznam z DB
        conn.execute(
            "DELETE FROM library WHERE qr_image_path = ? AND user_rowid = ?",
            (qr_image_path, current_user.id)
        )
        conn.commit()

    conn.close()
    return redirect(url_for("index"))


@app.route("/delete-account", methods=["POST"])
@login_required
def delete_account():
    user_id = current_user.id

    conn = get_db()
    # Načti všechny QR soubory uživatele a smaž je z disku
    rows = conn.execute(
        "SELECT qr_image_path FROM library WHERE user_rowid = ?",
        (user_id,)
    ).fetchall()
    for row in rows:
        file_path = os.path.join("./static/qr_images/", row["qr_image_path"])
        if os.path.exists(file_path):
            os.remove(file_path)

    # Smaž záznamy z DB
    conn.execute("DELETE FROM library WHERE user_rowid = ?", (user_id,))
    conn.execute("DELETE FROM users WHERE rowid = ?", (user_id,))
    conn.commit()
    conn.close()

    logout_user()
    return redirect(url_for("register"))


# --------------------
# Run
# --------------------
if __name__ == "__main__":
    if not os.path.exists(DB_PATH):
        init_db()
    app.run(debug=True)
