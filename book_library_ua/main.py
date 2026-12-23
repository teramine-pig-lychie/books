import hashlib
import os
import shutil
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session
from starlette.middleware.sessions import SessionMiddleware

import models
from database import SessionLocal, engine, get_db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
IMAGES_DIR = os.path.join(STATIC_DIR, "images")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

os.makedirs(IMAGES_DIR, exist_ok=True)
models.Base.metadata.create_all(bind=engine)

INITIAL_BOOKS = [
    ("Кобзар", "Тарас Шевченко", 1840, "kobzar.svg", "shevchenko.svg"),
    ("Тіні забутих предків", "Михайло Коцюбинський", 1911, "tini.svg", "kotsiubynsky.svg"),
    ("Лісова пісня", "Леся Українка", 1911, "lisova.svg", "ukrainka.svg"),
    ("Тигролови", "Іван Багряний", 1944, "tyhrolovy.svg", "bahrianyi.svg"),
    ("Місто", "Валер'ян Підмогильний", 1928, "misto.svg", "pidmohylnyi.svg"),
    ("Захар Беркут", "Іван Франко", 1883, "zakhar.svg", "franko.svg"),
    ("Кайдашева сім'я", "Іван Нечуй-Левицький", 1879, "kaidasheva.svg", "nechuy.svg"),
    ("Енеїда", "Іван Котляревський", 1798, "eneida.svg", "kotliarevsky.svg"),
    ("1984", "Джордж Орвелл", 1949, "1984.svg", "orwell.svg"),
    ("Маленький принц", "Антуан де Сент-Екзюпері", 1943, "prince.svg", "exupery.svg"),
]


def hash_password(password: str) -> str:
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    ).hex()
    return f"{salt}${digest}"


def verify_password(plain_password: str, stored_password: str) -> bool:
    try:
        salt, stored_digest = stored_password.split("$")
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        plain_password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    ).hex()
    return digest == stored_digest


def save_image(upload: UploadFile | None, default_name: str) -> str:
    if not upload or not upload.filename:
        return default_name
    ext = os.path.splitext(upload.filename)[1].lower()
    if ext not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}:
        ext = ".png"
    filename = f"{uuid.uuid4().hex}{ext}"
    target = os.path.join(IMAGES_DIR, filename)
    with open(target, "wb") as buffer:
        shutil.copyfileobj(upload.file, buffer)
    return filename


@asynccontextmanager
async def lifespan(app: FastAPI):
    db = SessionLocal()
    try:
        admin = db.query(models.User).filter(models.User.login == "admin").first()
        if not admin:
            admin = models.User(login="admin", password=hash_password("admin123"))
            db.add(admin)
            db.commit()
            db.refresh(admin)

        if db.query(models.Book).count() == 0:
            for title, author, year, b_img, a_img in INITIAL_BOOKS:
                db.add(
                    models.Book(
                        title=title,
                        author=author,
                        year=year,
                        book_image=b_img,
                        author_image=a_img,
                        owner_id=admin.id,
                    )
                )
            db.commit()
    finally:
        db.close()
    yield


app = FastAPI(title="Менеджер бібліотеки книг", lifespan=lifespan)
app.add_middleware(SessionMiddleware, secret_key="library-secret-key-change-me")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR)


def get_current_user(request: Request, db: Session = Depends(get_db)) -> models.User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.query(models.User).filter(models.User.id == user_id).first()


def require_auth(user: models.User | None = Depends(get_current_user)) -> models.User:
    if not user:
        raise HTTPException(status_code=401, detail="Потрібно увійти в обліковий запис")
    return user


@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    q: str = "",
    db: Session = Depends(get_db),
    user: models.User | None = Depends(get_current_user),
):
    query = db.query(models.Book)
    search = q.strip()
    if search:
        pattern = f"%{search}%"
        query = query.filter(
            (models.Book.title.ilike(pattern)) | (models.Book.author.ilike(pattern))
        )
    books = query.order_by(models.Book.id.desc()).all()
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"books": books, "user": user, "q": search},
    )


@app.get("/auth", response_class=HTMLResponse)
def auth_page(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="auth.html",
        context={"error": None},
    )


@app.post("/register", response_class=HTMLResponse)
def register(
    request: Request,
    login: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    login = login.strip()
    if db.query(models.User).filter(models.User.login == login).first():
        return templates.TemplateResponse(
            request=request,
            name="auth.html",
            context={"error": "Такий логін уже зайнятий"},
            status_code=400,
        )
    user = models.User(login=login, password=hash_password(password))
    db.add(user)
    db.commit()
    db.refresh(user)
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)


@app.post("/login", response_class=HTMLResponse)
def login(
    request: Request,
    login: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(models.User).filter(models.User.login == login.strip()).first()
    if not user or not verify_password(password, user.password):
        return templates.TemplateResponse(
            request=request,
            name="auth.html",
            context={"error": "Невірний логін або пароль"},
            status_code=401,
        )
    request.session["user_id"] = user.id
    return RedirectResponse(url="/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse(url="/", status_code=303)


@app.post("/books/add")
def add_book(
    title: str = Form(...),
    author: str = Form(...),
    year: int | None = Form(None),
    book_image: UploadFile | None = File(None),
    author_image: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_auth),
):
    book = models.Book(
        title=title.strip(),
        author=author.strip(),
        year=year,
        book_image=save_image(book_image, "default_book.svg"),
        author_image=save_image(author_image, "default_author.svg"),
        owner_id=current_user.id,
    )
    db.add(book)
    db.commit()
    return RedirectResponse(url="/", status_code=303)


@app.post("/books/{book_id}/update")
def update_book(
    book_id: int,
    title: str = Form(...),
    author: str = Form(...),
    year: int | None = Form(None),
    book_image: UploadFile | None = File(None),
    author_image: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_auth),
):
    book = db.query(models.Book).filter(models.Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Книгу не знайдено")
    book.title = title.strip()
    book.author = author.strip()
    book.year = year
    if book_image and book_image.filename:
        book.book_image = save_image(book_image, book.book_image)
    if author_image and author_image.filename:
        book.author_image = save_image(author_image, book.author_image)
    db.commit()
    return RedirectResponse(url="/", status_code=303)


@app.post("/books/{book_id}/delete")
def delete_book(
    book_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_auth),
):
    book = db.query(models.Book).filter(models.Book.id == book_id).first()
    if not book:
        raise HTTPException(status_code=404, detail="Книгу не знайдено")
    db.delete(book)
    db.commit()
    return RedirectResponse(url="/", status_code=303)
