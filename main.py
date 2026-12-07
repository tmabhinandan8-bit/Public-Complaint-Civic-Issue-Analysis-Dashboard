import csv
import io
import math
import os
import re
import ssl
import uuid
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import bcrypt
import httpx
from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.security import OAuth2PasswordBearer
from fastapi.staticfiles import StaticFiles
from jose import JWTError, jwt
from pydantic import BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

load_dotenv()

# ---------------------------------------------------------------------------
# Database & Supabase Configuration
# ---------------------------------------------------------------------------
def _normalize_database_url(raw_url: str) -> tuple[str, dict]:
    url = raw_url.strip()
    if url.startswith("sqlite"):
        return url, {"check_same_thread": False}
    if url.startswith("postgres://"):
        url = "postgresql+pg8000://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+pg8000://" + url[len("postgresql://") :]

    parts = urlsplit(url)
    query_items = dict(parse_qsl(parts.query, keep_blank_values=True))
    sslmode = query_items.pop("sslmode", "").lower()
    clean_url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query_items), parts.fragment))

    extra_args: dict = {}
    is_local = parts.hostname in {"localhost", "127.0.0.1", None}
    if sslmode != "disable" and (sslmode in {"require", "verify-ca", "verify-full"} or not is_local):
        extra_args["ssl_context"] = ssl.create_default_context()
    return clean_url, extra_args


RAW_DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./civic_complaints.db")
DATABASE_URL, connect_args = _normalize_database_url(RAW_DATABASE_URL)

engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)

_raw_supabase_url = os.getenv("SUPABASE_URL", "").strip()
_raw_publishable = (
    os.getenv("SUPABASE_PUBLISHABLE_KEY")
    or os.getenv("SUPABASE_ANON_KEY")
    or ""
).strip()
if _raw_supabase_url.startswith("sb_publishable_") and not _raw_publishable:
    _raw_publishable = _raw_supabase_url
    _raw_supabase_url = ""

SUPABASE_URL = _raw_supabase_url.rstrip("/") if _raw_supabase_url.startswith(("http://", "https://")) else ""
SUPABASE_PUBLISHABLE_KEY = _raw_publishable
SUPABASE_SECRET_KEY = (os.getenv("SUPABASE_KEY") or os.getenv("SUPABASE_SERVICE_ROLE_KEY") or "").strip()
SUPABASE_AUTH_ENABLED = bool(SUPABASE_URL and (SUPABASE_PUBLISHABLE_KEY or SUPABASE_SECRET_KEY))


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Security & JWT Helpers
# ---------------------------------------------------------------------------
SECRET_KEY = os.getenv("SECRET_KEY", "development-only-change-me")
ALGORITHM = "HS256"
TOKEN_MINUTES = int(os.getenv("ACCESS_TOKEN_MINUTES", "60"))


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int) -> str:
    expires = datetime.now(timezone.utc) + timedelta(minutes=TOKEN_MINUTES)
    return jwt.encode({"sub": str(user_id), "exp": expires}, SECRET_KEY, algorithm=ALGORITHM)


def token_user_id(token: str) -> int:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return int(payload["sub"])
    except (JWTError, KeyError, ValueError):
        raise ValueError("Invalid or expired token")


# ---------------------------------------------------------------------------
# ORM Models
# ---------------------------------------------------------------------------
def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    phone: Mapped[str | None] = mapped_column(String(30), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="citizen")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Department(Base):
    __tablename__ = "departments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)


class Complaint(Base):
    __tablename__ = "complaints"
    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    complaint_code: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    citizen_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    assigned_officer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(180))
    description: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(60))
    priority: Mapped[str] = mapped_column(String(20), default="medium")
    status: Mapped[str] = mapped_column(String(40), default="submitted")
    address: Mapped[str] = mapped_column(String(255))
    ward: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    resolution_image_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    upvote_count: Mapped[int] = mapped_column(Integer, default=0)
    urgency_score: Mapped[float] = mapped_column(Float, default=25.0)
    sentiment: Mapped[str] = mapped_column(String(20), default="neutral")
    sla_hours: Mapped[int] = mapped_column(Integer, default=120)
    sla_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)
    feedback: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ComplaintUpdate(Base):
    __tablename__ = "complaint_updates"
    id: Mapped[int] = mapped_column(primary_key=True)
    complaint_id: Mapped[int] = mapped_column(ForeignKey("complaints.id"))
    updated_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    status: Mapped[str] = mapped_column(String(40))
    remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ComplaintUpvote(Base):
    __tablename__ = "complaint_upvotes"
    __table_args__ = (UniqueConstraint("complaint_id", "user_id", name="uq_complaint_user_upvote"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    complaint_id: Mapped[int] = mapped_column(ForeignKey("complaints.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    complaint_id: Mapped[int | None] = mapped_column(ForeignKey("complaints.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------------------
# Pydantic Schemas
# ---------------------------------------------------------------------------
class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    phone: str | None = None
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    full_name: str
    email: EmailStr
    phone: str | None
    role: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class ComplaintOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    complaint_code: str
    citizen_id: int
    assigned_officer_id: int | None
    department_id: int | None
    title: str
    description: str
    category: str
    priority: str
    status: str
    address: str
    ward: str | None
    latitude: float | None
    longitude: float | None
    image_path: str | None
    resolution_image_path: str | None
    upvote_count: int
    urgency_score: float
    sentiment: str
    sla_hours: int
    sla_due_at: datetime | None
    resolved_at: datetime | None
    closed_at: datetime | None
    rating: int | None
    feedback: str | None
    created_at: datetime
    updated_at: datetime


class PublicComplaintOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    complaint_code: str
    title: str
    description: str
    category: str
    priority: str
    status: str
    address: str
    ward: str | None
    latitude: float | None
    longitude: float | None
    image_path: str | None
    resolution_image_path: str | None
    upvote_count: int
    urgency_score: float
    created_at: datetime
    resolved_at: datetime | None


class AssignIn(BaseModel):
    officer_id: int
    department_id: int


class StatusIn(BaseModel):
    status: str
    remarks: str | None = None


class DepartmentIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)


class FeedbackIn(BaseModel):
    rating: int = Field(ge=1, le=5)
    feedback: str | None = Field(default=None, max_length=1000)


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    complaint_id: int | None
    title: str
    message: str
    is_read: bool
    created_at: datetime


# ---------------------------------------------------------------------------
# Auth Dependencies
# ---------------------------------------------------------------------------
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def _verify_supabase_token(token: str) -> dict | None:
    if not SUPABASE_AUTH_ENABLED:
        return None
    api_key = SUPABASE_PUBLISHABLE_KEY or SUPABASE_SECRET_KEY
    try:
        resp = httpx.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"Authorization": f"Bearer {token}", "apikey": api_key},
            timeout=8.0,
        )
        if resp.status_code == 200:
            return resp.json()
    except httpx.HTTPError:
        return None
    return None


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        user_id = token_user_id(token)
    except ValueError:
        user_id = None

    if user_id is not None:
        user = db.get(User, user_id)
        if not user or not user.is_active:
            raise HTTPException(status_code=401, detail="User account is unavailable")
        return user

    sb_user = _verify_supabase_token(token)
    if sb_user and sb_user.get("email"):
        email = sb_user["email"].strip().lower()
        user = db.query(User).filter(func.lower(User.email) == email).first()
        if not user:
            meta = sb_user.get("user_metadata") or {}
            full_name = (meta.get("full_name") or meta.get("name") or email.split("@")[0]).strip()[:120]
            user = User(
                full_name=full_name or "Citizen",
                email=email,
                phone=sb_user.get("phone") or None,
                password_hash=f"supabase:{uuid.uuid4()}",
                role="citizen",
            )
            db.add(user)
            db.commit()
            db.refresh(user)
        if not user.is_active:
            raise HTTPException(status_code=401, detail="User account is unavailable")
        return user

    raise HTTPException(status_code=401, detail="Invalid or expired access token")


def require_roles(*roles: str):
    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=403, detail="You do not have permission")
        return user

    return checker


# ---------------------------------------------------------------------------
# App Initialization & Constants
# ---------------------------------------------------------------------------
Base.metadata.create_all(bind=engine)


def seed_dummy_data() -> None:
    """Populate initial demo users, departments, and sample complaints if missing."""
    db = SessionLocal()
    try:
        demo_pw = hash_password("Password123!")

        def get_or_create_user(full_name: str, email: str, role: str) -> User:
            u = db.query(User).filter(func.lower(User.email) == email.lower()).first()
            if not u:
                u = User(full_name=full_name, email=email, password_hash=demo_pw, role=role)
                db.add(u)
                db.flush()
            return u

        citizen = get_or_create_user("Alex Rivera", "citizen@civicpulse.org", "citizen")
        officer = get_or_create_user("Jordan Lee", "officer@civicpulse.org", "officer")
        get_or_create_user("Sam Patel", "admin@civicpulse.org", "admin")

        if db.query(Complaint).count() > 0:
            db.commit()
            return

        dept_names = ["Public Works", "Water & Sanitation", "Electricity & Streetlights", "Traffic & Roads"]
        depts: dict[str, Department] = {}
        for name in dept_names:
            d = db.query(Department).filter(func.lower(Department.name) == name.lower()).first()
            if not d:
                d = Department(name=name)
                db.add(d)
                db.flush()
            depts[name] = d

        now = utcnow()
        samples = [
            {
                "code": "CMP-DEMO-001",
                "title": "Broken streetlight near Oak Avenue crosswalk",
                "description": "Two streetlights have been out for 4 nights, making the pedestrian crossing very dark.",
                "category": "electricity",
                "priority": "high",
                "status": "in_progress",
                "address": "240 Oak Avenue",
                "ward": "Ward 3",
                "lat": 28.6139,
                "lng": 77.2090,
                "image": "/uploads/demo_001.jpg",
                "dept": "Electricity & Streetlights",
                "upvotes": 14,
                "urgency": 78.5,
                "sentiment": "negative",
                "days_ago": 3,
                "resolved": False,
            },
            {
                "code": "CMP-DEMO-002",
                "title": "Large pothole causing traffic slowdown on Main St",
                "description": "Deep pothole in the right lane near the bus stop; vehicles are swerving to avoid it.",
                "category": "roads",
                "priority": "critical",
                "status": "assigned",
                "address": "815 Main Street",
                "ward": "Ward 1",
                "lat": 28.6215,
                "lng": 77.2165,
                "image": "/uploads/demo_002.jpg",
                "dept": "Traffic & Roads",
                "upvotes": 27,
                "urgency": 92.0,
                "sentiment": "negative",
                "days_ago": 1,
                "resolved": False,
            },
            {
                "code": "CMP-DEMO-003",
                "title": "Overflowing public waste bins at Central Park",
                "description": "Recycling and trash bins by the north entrance have not been emptied since the weekend.",
                "category": "sanitation",
                "priority": "medium",
                "status": "submitted",
                "address": "Central Park North Gate",
                "ward": "Ward 2",
                "lat": 28.6304,
                "lng": 77.2177,
                "image": "/uploads/demo_003.jpg",
                "dept": "Water & Sanitation",
                "upvotes": 9,
                "urgency": 51.0,
                "sentiment": "neutral",
                "days_ago": 2,
                "resolved": False,
            },
            {
                "code": "CMP-DEMO-004",
                "title": "Water main leak along Elm Street sidewalk",
                "description": "Steady stream of clean water pooling near the curb and flowing into the storm drain.",
                "category": "water",
                "priority": "high",
                "status": "resolved",
                "address": "112 Elm Street",
                "ward": "Ward 4",
                "lat": 28.6065,
                "lng": 77.2245,
                "image": "/uploads/demo_004.jpg",
                "dept": "Water & Sanitation",
                "upvotes": 19,
                "urgency": 80.0,
                "sentiment": "negative",
                "days_ago": 5,
                "resolved": True,
            },
            {
                "code": "CMP-DEMO-005",
                "title": "Blocked storm drain flooding intersection",
                "description": "Leaves and debris are blocking the grate, causing standing water after light rain.",
                "category": "drainage",
                "priority": "medium",
                "status": "under_verification",
                "address": "5th Ave & Pine St",
                "ward": "Ward 2",
                "lat": 28.6270,
                "lng": 77.2055,
                "image": "/uploads/demo_005.jpg",
                "dept": "Public Works",
                "upvotes": 6,
                "urgency": 48.0,
                "sentiment": "neutral",
                "days_ago": 4,
                "resolved": False,
            },
            {
                "code": "CMP-DEMO-006",
                "title": "Faded pedestrian zebra crossing near Elementary School",
                "description": "Paint is barely visible for morning school drop-off; needs repainting for safety.",
                "category": "public_safety",
                "priority": "high",
                "status": "resolved",
                "address": "45 Maple Lane",
                "ward": "Ward 3",
                "lat": 28.6180,
                "lng": 77.1980,
                "image": "/uploads/demo_006.jpg",
                "dept": "Traffic & Roads",
                "upvotes": 22,
                "urgency": 75.0,
                "sentiment": "neutral",
                "days_ago": 8,
                "resolved": True,
            },
        ]

        for s in samples:
            created = now - timedelta(days=s["days_ago"])
            sla_hours = SLA_HOURS_BY_PRIORITY.get(s["priority"], 120)
            resolved_at = created + timedelta(hours=18) if s["resolved"] else None
            item = Complaint(
                complaint_code=s["code"],
                citizen_id=citizen.id,
                assigned_officer_id=officer.id if s["status"] in {"assigned", "in_progress", "resolved"} else None,
                department_id=depts[s["dept"]].id,
                title=s["title"],
                description=s["description"],
                category=s["category"],
                priority=s["priority"],
                status=s["status"],
                address=s["address"],
                ward=s["ward"],
                latitude=s["lat"],
                longitude=s["lng"],
                image_path=s.get("image"),
                upvote_count=s["upvotes"],
                urgency_score=s["urgency"],
                sentiment=s["sentiment"],
                sla_hours=sla_hours,
                sla_due_at=created + timedelta(hours=sla_hours),
                resolved_at=resolved_at,
                created_at=created,
                updated_at=resolved_at or created,
            )
            db.add(item)
            db.flush()
            db.add(
                ComplaintUpdate(
                    complaint_id=item.id,
                    updated_by=citizen.id,
                    status=item.status,
                    remarks="Initial demo record",
                    created_at=created,
                )
            )

        db.commit()
    finally:
        db.close()

UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", "uploads"))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
FRONTEND_DIR = Path(__file__).parent / "static"
FRONTEND_DIR.mkdir(parents=True, exist_ok=True)

app = FastAPI(
    title="Public Complaint & Civic Issue Analysis API",
    version="2.0.0",
    description="Full-featured backend API for civic complaint management, workflows, public transparency, and analytics.",
)

origins = [
    x.strip()
    for x in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5500,http://127.0.0.1:8000,http://localhost:8000",
    ).split(",")
    if x.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")
app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

VALID_STATUSES = {
    "submitted",
    "under_verification",
    "approved",
    "assigned",
    "in_progress",
    "resolved",
    "closed",
    "rejected",
}
OPEN_STATUSES = {"submitted", "under_verification", "approved", "assigned", "in_progress"}
RESOLVED_STATUSES = {"resolved", "closed"}
SLA_HOURS_BY_PRIORITY = {"critical": 24, "high": 72, "medium": 120, "low": 168}
PRIORITY_BASE_URGENCY = {"low": 20.0, "medium": 45.0, "high": 70.0, "critical": 90.0}

seed_dummy_data()

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "has", "was", "were",
    "are", "been", "near", "road", "area", "street", "issue", "problem", "complaint",
    "please", "very", "here", "there", "since", "days", "week", "into", "onto", "also",
}

URGENCY_KEYWORDS = {
    "emergency": 20.0,
    "danger": 18.0,
    "dangerous": 18.0,
    "accident": 18.0,
    "injury": 20.0,
    "exposed": 15.0,
    "live wire": 25.0,
    "sparking": 20.0,
    "collapsed": 20.0,
    "flood": 15.0,
    "overflow": 12.0,
    "sewage": 10.0,
    "hospital": 15.0,
    "school": 15.0,
    "blocked": 10.0,
    "urgent": 15.0,
    "broken": 8.0,
}

NEGATIVE_KEYWORDS = {
    "bad", "worst", "horrible", "pathetic", "ignored", "smell", "stink",
    "unbearable", "dirty", "damaged", "delay", "delayed", "dark", "unsafe",
}


# ---------------------------------------------------------------------------
# Domain & Analysis Helpers
# ---------------------------------------------------------------------------
def analyze_complaint_text(title: str, description: str, priority: str) -> tuple[str, float, str]:
    """Infer category, urgency score (0-100), and sentiment from complaint text."""
    text = f"{title} {description}".lower()
    category_rules = {
        "Road": ["pothole", "road", "footpath", "pavement", "asphalt", "highway"],
        "Garbage": ["garbage", "waste", "dustbin", "litter", "trash", "dump"],
        "Water": ["water", "pipeline", "leakage", "supply", "tap", "contamination"],
        "Drainage": ["drain", "sewage", "manhole", "flood", "waterlogging", "gutter"],
        "Electricity": ["streetlight", "street light", "electricity", "power", "wire", "transformer"],
        "Traffic": ["traffic", "parking", "signal", "jam", "crossing"],
    }
    suggested_category = "Other"
    for category, words in category_rules.items():
        if any(word in text for word in words):
            suggested_category = category
            break

    score = PRIORITY_BASE_URGENCY.get(priority, 45.0)
    hazard_hits = 0
    for kw, boost in URGENCY_KEYWORDS.items():
        if kw in text:
            score += boost
            hazard_hits += 1
    urgency_score = min(100.0, round(score, 1))

    if hazard_hits >= 1 or priority == "critical":
        sentiment = "urgent"
    elif any(kw in text for kw in NEGATIVE_KEYWORDS):
        sentiment = "negative"
    else:
        sentiment = "neutral"

    return suggested_category, urgency_score, sentiment


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


async def _save_upload_image(image: UploadFile) -> str:
    allowed = {"image/jpeg", "image/png", "image/webp"}
    if image.content_type not in allowed:
        raise HTTPException(status_code=415, detail="Only JPG, PNG and WEBP images are accepted")
    content = await image.read()
    if len(content) > 5 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Image must be 5 MB or smaller")
    ext = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}[image.content_type]
    filename = f"{uuid.uuid4().hex}{ext}"
    (UPLOAD_DIR / filename).write_bytes(content)
    return f"/uploads/{filename}"


def _complaint_code() -> str:
    return f"CIVIC-{datetime.now(timezone.utc):%Y%m%d}-{uuid.uuid4().hex[:6].upper()}"


def _add_update(db: Session, complaint: Complaint, user: User, status: str, remarks: str | None = None) -> None:
    db.add(
        ComplaintUpdate(
            complaint_id=complaint.id,
            updated_by=user.id,
            status=status,
            remarks=remarks,
        )
    )


def _notify(db: Session, user_id: int, title: str, message: str, complaint_id: int | None = None) -> None:
    db.add(
        Notification(
            user_id=user_id,
            complaint_id=complaint_id,
            title=title,
            message=message,
        )
    )


def _ensure_complaint_access(item: Complaint, user: User) -> None:
    if user.role == "citizen" and item.citizen_id != user.id:
        raise HTTPException(status_code=403, detail="Not your complaint")
    if user.role == "officer" and item.assigned_officer_id != user.id:
        raise HTTPException(status_code=403, detail="Complaint is not assigned to you")


def _apply_complaint_filters(
    query,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    department_id: int | None = None,
    category: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    ward: str | None = None,
):
    if start_date:
        query = query.filter(Complaint.created_at >= start_date)
    if end_date:
        query = query.filter(Complaint.created_at <= end_date)
    if department_id is not None:
        query = query.filter(Complaint.department_id == department_id)
    if category:
        query = query.filter(func.lower(Complaint.category) == category.lower())
    if priority:
        query = query.filter(Complaint.priority == priority.lower())
    if status:
        query = query.filter(Complaint.status == status.lower())
    if ward:
        query = query.filter(func.lower(Complaint.ward) == ward.lower())
    return query


def _avg_resolution_hours(items: list[Complaint]) -> float | None:
    durations = [
        (ensure_utc(c.resolved_at) - ensure_utc(c.created_at)).total_seconds() / 3600.0
        for c in items
        if c.resolved_at is not None
    ]
    return round(sum(durations) / len(durations), 2) if durations else None


def _is_sla_breached(item: Complaint, now: datetime) -> bool:
    if item.status not in OPEN_STATUSES or item.sla_due_at is None:
        return False
    return now > ensure_utc(item.sla_due_at)


# ---------------------------------------------------------------------------
# Health & Auth Routes
# ---------------------------------------------------------------------------
@app.get("/")
def serve_frontend():
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return {"message": "Civic Complaint & Analysis API is running", "docs": "/docs"}


@app.get("/api/health")
def health():
    return {"message": "Civic Complaint & Analysis API is running", "docs": "/docs"}


@app.get("/api/config")
def public_config():
    return {
        "supabase_url": SUPABASE_URL,
        "supabase_publishable_key": SUPABASE_PUBLISHABLE_KEY,
        "supabase_auth_enabled": SUPABASE_AUTH_ENABLED,
        "database_backend": "postgresql" if not DATABASE_URL.startswith("sqlite") else "sqlite",
    }


@app.post("/api/auth/register", response_model=UserOut, status_code=201)
def register(data: RegisterIn, db: Session = Depends(get_db)):
    email = data.email.lower()
    if db.query(User).filter(func.lower(User.email) == email).first():
        raise HTTPException(status_code=409, detail="Email is already registered")
    user = User(
        full_name=data.full_name,
        email=email,
        phone=data.phone,
        password_hash=hash_password(data.password),
        role="citizen",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@app.post("/api/auth/login", response_model=TokenOut)
def login(data: LoginIn, db: Session = Depends(get_db)):
    user = db.query(User).filter(func.lower(User.email) == data.email.lower()).first()
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Incorrect email or password")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is disabled")
    return {"access_token": create_access_token(user.id), "user": user}


@app.get("/api/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


# ---------------------------------------------------------------------------
# Departments
# ---------------------------------------------------------------------------
@app.post("/api/departments", status_code=201)
def create_department(
    data: DepartmentIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("admin")),
):
    if db.query(Department).filter(func.lower(Department.name) == data.name.lower()).first():
        raise HTTPException(status_code=409, detail="Department already exists")
    item = Department(name=data.name)
    db.add(item)
    db.commit()
    db.refresh(item)
    return {"id": item.id, "name": item.name}


@app.get("/api/departments")
def list_departments(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return db.query(Department).order_by(Department.name).all()


# ---------------------------------------------------------------------------
# Complaint Workflows
# ---------------------------------------------------------------------------
@app.get("/api/complaints/nearby-duplicates", response_model=list[PublicComplaintOut])
def check_nearby_duplicates(
    category: str,
    latitude: float,
    longitude: float,
    radius_km: float = Query(default=0.5, ge=0.05, le=10.0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    candidates = (
        db.query(Complaint)
        .filter(
            func.lower(Complaint.category) == category.lower(),
            Complaint.status.in_(OPEN_STATUSES),
            Complaint.latitude.isnot(None),
            Complaint.longitude.isnot(None),
        )
        .all()
    )
    matches = [
        c
        for c in candidates
        if haversine_km(latitude, longitude, c.latitude, c.longitude) <= radius_km
    ]
    return sorted(matches, key=lambda c: c.upvote_count, reverse=True)


@app.post("/api/complaints", response_model=ComplaintOut, status_code=201)
async def create_complaint(
    title: str = Form(...),
    description: str = Form(...),
    address: str = Form(...),
    ward: str | None = Form(None),
    category: str | None = Form(None),
    priority: str = Form("medium"),
    latitude: float | None = Form(None),
    longitude: float | None = Form(None),
    image: UploadFile | None = File(None),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("citizen")),
):
    priority = priority.lower()
    if priority not in SLA_HOURS_BY_PRIORITY:
        raise HTTPException(status_code=422, detail="Invalid priority")

    suggested_cat, urgency_score, sentiment = analyze_complaint_text(title, description, priority)
    selected_category = category or suggested_cat
    image_path = await _save_upload_image(image) if image else None

    now = utcnow()
    sla_hours = SLA_HOURS_BY_PRIORITY[priority]
    item = Complaint(
        complaint_code=_complaint_code(),
        citizen_id=user.id,
        title=title,
        description=description,
        category=selected_category,
        priority=priority,
        address=address,
        ward=ward,
        latitude=latitude,
        longitude=longitude,
        image_path=image_path,
        urgency_score=urgency_score,
        sentiment=sentiment,
        sla_hours=sla_hours,
        sla_due_at=now + timedelta(hours=sla_hours),
        created_at=now,
        updated_at=now,
    )
    db.add(item)
    db.commit()
    db.refresh(item)

    _add_update(db, item, user, item.status, "Complaint submitted")
    _notify(
        db,
        user.id,
        "Complaint Submitted",
        f"Your complaint {item.complaint_code} has been submitted.",
        item.id,
    )
    db.commit()
    db.refresh(item)
    return item


@app.get("/api/complaints", response_model=list[ComplaintOut])
def list_complaints(
    status: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    ward: str | None = None,
    department_id: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(Complaint)
    if user.role == "citizen":
        query = query.filter(Complaint.citizen_id == user.id)
    elif user.role == "officer":
        query = query.filter(Complaint.assigned_officer_id == user.id)

    query = _apply_complaint_filters(
        query,
        department_id=department_id,
        category=category,
        priority=priority,
        status=status,
        ward=ward,
    )
    return query.order_by(Complaint.created_at.desc()).all()


@app.get("/api/complaints/{complaint_id}", response_model=ComplaintOut)
def get_complaint(complaint_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.get(Complaint, complaint_id)
    if not item:
        raise HTTPException(status_code=404, detail="Complaint not found")
    _ensure_complaint_access(item, user)
    return item


@app.post("/api/complaints/{complaint_id}/upvote")
def toggle_upvote(
    complaint_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    item = db.get(Complaint, complaint_id)
    if not item:
        raise HTTPException(status_code=404, detail="Complaint not found")

    existing = (
        db.query(ComplaintUpvote)
        .filter_by(complaint_id=complaint_id, user_id=user.id)
        .first()
    )
    if existing:
        db.delete(existing)
        item.upvote_count = max(0, item.upvote_count - 1)
        upvoted = False
    else:
        db.add(ComplaintUpvote(complaint_id=complaint_id, user_id=user.id))
        item.upvote_count += 1
        upvoted = True

    db.commit()
    return {"complaint_id": complaint_id, "upvoted": upvoted, "upvote_count": item.upvote_count}


@app.post("/api/complaints/{complaint_id}/assign", response_model=ComplaintOut)
def assign_complaint(
    complaint_id: int,
    data: AssignIn,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("admin")),
):
    item = db.get(Complaint, complaint_id)
    officer = db.get(User, data.officer_id)
    department = db.get(Department, data.department_id)
    if not item or not officer or officer.role != "officer" or not department:
        raise HTTPException(status_code=404, detail="Complaint, officer or department not found")

    item.assigned_officer_id = officer.id
    item.department_id = department.id
    item.status = "assigned"
    _add_update(db, item, admin, item.status, f"Assigned to {department.name}")
    _notify(
        db,
        officer.id,
        "New Complaint Assigned",
        f"Complaint {item.complaint_code} ({item.title}) was assigned to you.",
        item.id,
    )
    _notify(
        db,
        item.citizen_id,
        "Complaint Assigned",
        f"Your complaint {item.complaint_code} was assigned to {department.name}.",
        item.id,
    )
    db.commit()
    db.refresh(item)
    return item


@app.patch("/api/complaints/{complaint_id}/status", response_model=ComplaintOut)
def update_status(
    complaint_id: int,
    data: StatusIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    status_val = data.status.lower()
    if status_val not in VALID_STATUSES:
        raise HTTPException(
            status_code=422,
            detail=f"Status must be one of: {', '.join(sorted(VALID_STATUSES))}",
        )
    item = db.get(Complaint, complaint_id)
    if not item:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if user.role == "officer" and item.assigned_officer_id != user.id:
        raise HTTPException(status_code=403, detail="Complaint is not assigned to you")

    now = utcnow()
    item.status = status_val
    if status_val == "resolved" and item.resolved_at is None:
        item.resolved_at = now
    elif status_val == "closed":
        if item.resolved_at is None:
            item.resolved_at = now
        item.closed_at = now

    _add_update(db, item, user, status_val, data.remarks)
    _notify(
        db,
        item.citizen_id,
        "Complaint Status Updated",
        f"Complaint {item.complaint_code} is now '{status_val}'.",
        item.id,
    )
    db.commit()
    db.refresh(item)
    return item


@app.post("/api/complaints/{complaint_id}/resolve-proof", response_model=ComplaintOut)
async def upload_resolution_proof(
    complaint_id: int,
    remarks: str | None = Form(None),
    image: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    item = db.get(Complaint, complaint_id)
    if not item:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if user.role == "officer" and item.assigned_officer_id != user.id:
        raise HTTPException(status_code=403, detail="Complaint is not assigned to you")

    item.resolution_image_path = await _save_upload_image(image)
    item.status = "resolved"
    if item.resolved_at is None:
        item.resolved_at = utcnow()

    _add_update(db, item, user, "resolved", remarks or "Resolved with photo proof")
    _notify(
        db,
        item.citizen_id,
        "Complaint Resolved",
        f"Complaint {item.complaint_code} has been resolved with photo proof. Please leave feedback.",
        item.id,
    )
    db.commit()
    db.refresh(item)
    return item


@app.post("/api/complaints/{complaint_id}/feedback", response_model=ComplaintOut)
def submit_feedback(
    complaint_id: int,
    data: FeedbackIn,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("citizen")),
):
    item = db.get(Complaint, complaint_id)
    if not item:
        raise HTTPException(status_code=404, detail="Complaint not found")
    if item.citizen_id != user.id:
        raise HTTPException(status_code=403, detail="Not your complaint")
    if item.status not in RESOLVED_STATUSES:
        raise HTTPException(status_code=400, detail="Feedback can only be submitted after resolution")

    item.rating = data.rating
    item.feedback = data.feedback
    if item.status == "resolved":
        item.status = "closed"
        item.closed_at = utcnow()
        _add_update(db, item, user, "closed", f"Citizen rated {data.rating}/5")

    db.commit()
    db.refresh(item)
    return item


@app.get("/api/complaints/{complaint_id}/history")
def complaint_history(complaint_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    item = db.get(Complaint, complaint_id)
    if not item:
        raise HTTPException(status_code=404, detail="Complaint not found")
    _ensure_complaint_access(item, user)

    rows = (
        db.query(ComplaintUpdate)
        .filter_by(complaint_id=complaint_id)
        .order_by(ComplaintUpdate.created_at)
        .all()
    )
    return [
        {
            "status": r.status,
            "remarks": r.remarks,
            "updated_by": r.updated_by,
            "created_at": r.created_at,
        }
        for r in rows
    ]


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------
@app.get("/api/notifications", response_model=list[NotificationOut])
def list_notifications(
    unread_only: bool = False,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = db.query(Notification).filter(Notification.user_id == user.id)
    if unread_only:
        query = query.filter(Notification.is_read.is_(False))
    return query.order_by(Notification.created_at.desc()).limit(50).all()


@app.patch("/api/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    notif = db.get(Notification, notification_id)
    if not notif or notif.user_id != user.id:
        raise HTTPException(status_code=404, detail="Notification not found")
    notif.is_read = True
    db.commit()
    return {"id": notification_id, "is_read": True}


@app.post("/api/notifications/read-all")
def mark_all_notifications_read(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    db.query(Notification).filter(
        Notification.user_id == user.id, Notification.is_read.is_(False)
    ).update({"is_read": True})
    db.commit()
    return {"message": "All notifications marked as read"}


# ---------------------------------------------------------------------------
# Public Transparency Portal (No Auth Required)
# ---------------------------------------------------------------------------
@app.get("/api/public/complaints", response_model=list[PublicComplaintOut])
def public_complaints(
    category: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    ward: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
):
    query = _apply_complaint_filters(
        db.query(Complaint),
        category=category,
        priority=priority,
        status=status,
        ward=ward,
    )
    return query.order_by(Complaint.upvote_count.desc(), Complaint.created_at.desc()).limit(limit).all()


@app.get("/api/public/summary")
def public_summary(db: Session = Depends(get_db)):
    items = db.query(Complaint).all()
    total = len(items)
    resolved = sum(1 for c in items if c.status in RESOLVED_STATUSES)
    open_count = sum(1 for c in items if c.status in OPEN_STATUSES)
    by_category = dict(Counter(c.category for c in items))
    return {
        "total_complaints": total,
        "open_complaints": open_count,
        "resolved_complaints": resolved,
        "resolution_rate_pct": round((resolved / total) * 100, 2) if total else 0.0,
        "avg_resolution_hours": _avg_resolution_hours(items),
        "by_category": by_category,
    }


# ---------------------------------------------------------------------------
# Dashboard Analytics, Trends, Geospatial, SLA, Topics, Forecast & Export
# ---------------------------------------------------------------------------
@app.get("/api/admin/analytics")
@app.get("/api/analytics/overview")
def analytics_overview(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    department_id: int | None = None,
    category: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    ward: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    query = _apply_complaint_filters(
        db.query(Complaint),
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
        category=category,
        priority=priority,
        status=status,
        ward=ward,
    )
    items = query.all()
    now = utcnow()
    total = len(items)
    open_count = sum(1 for c in items if c.status in OPEN_STATUSES)
    resolved_count = sum(1 for c in items if c.status in RESOLVED_STATUSES)
    rejected_count = sum(1 for c in items if c.status == "rejected")
    sla_breached = sum(1 for c in items if _is_sla_breached(c, now))
    ratings = [c.rating for c in items if c.rating is not None]

    return {
        "total_complaints": total,
        "open_complaints": open_count,
        "resolved_complaints": resolved_count,
        "rejected_complaints": rejected_count,
        "resolution_rate_pct": round((resolved_count / total) * 100, 2) if total else 0.0,
        "avg_resolution_hours": _avg_resolution_hours(items),
        "sla_breached_count": sla_breached,
        "avg_citizen_rating": round(sum(ratings) / len(ratings), 2) if ratings else None,
        "by_status": dict(Counter(c.status for c in items)),
        "by_category": dict(Counter(c.category for c in items)),
        "by_priority": dict(Counter(c.priority for c in items)),
        "by_ward": dict(Counter(c.ward or "Unspecified" for c in items)),
    }


@app.get("/api/analytics/trends")
def analytics_trends(
    granularity: str = Query(default="day", pattern="^(day|week|month)$"),
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    department_id: int | None = None,
    category: str | None = None,
    priority: str | None = None,
    ward: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    items = _apply_complaint_filters(
        db.query(Complaint),
        start_date=start_date,
        end_date=end_date,
        department_id=department_id,
        category=category,
        priority=priority,
        ward=ward,
    ).all()

    def bucket_key(dt: datetime) -> str:
        d = ensure_utc(dt)
        if granularity == "month":
            return d.strftime("%Y-%m")
        if granularity == "week":
            iso = d.isocalendar()
            return f"{iso.year}-W{iso.week:02d}"
        return d.strftime("%Y-%m-%d")

    submitted_counts: dict[str, int] = defaultdict(int)
    resolved_counts: dict[str, int] = defaultdict(int)
    for c in items:
        submitted_counts[bucket_key(c.created_at)] += 1
        if c.resolved_at:
            resolved_counts[bucket_key(c.resolved_at)] += 1

    periods = sorted(set(submitted_counts.keys()) | set(resolved_counts.keys()))
    return [
        {
            "period": p,
            "submitted": submitted_counts[p],
            "resolved": resolved_counts[p],
        }
        for p in periods
    ]


@app.get("/api/analytics/geospatial")
def analytics_geospatial(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    department_id: int | None = None,
    category: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    ward: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    items = (
        _apply_complaint_filters(
            db.query(Complaint),
            start_date=start_date,
            end_date=end_date,
            department_id=department_id,
            category=category,
            priority=priority,
            status=status,
            ward=ward,
        )
        .filter(Complaint.latitude.isnot(None), Complaint.longitude.isnot(None))
        .all()
    )
    return [
        {
            "id": c.id,
            "complaint_code": c.complaint_code,
            "title": c.title,
            "category": c.category,
            "priority": c.priority,
            "status": c.status,
            "ward": c.ward,
            "latitude": c.latitude,
            "longitude": c.longitude,
            "upvote_count": c.upvote_count,
            "urgency_score": c.urgency_score,
        }
        for c in items
    ]


@app.get("/api/analytics/departments")
def analytics_departments(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    departments = db.query(Department).order_by(Department.name).all()
    complaints = db.query(Complaint).all()
    now = utcnow()

    by_dept: dict[int | None, list[Complaint]] = defaultdict(list)
    for c in complaints:
        by_dept[c.department_id].append(c)

    results = []
    for dept in departments:
        items = by_dept.get(dept.id, [])
        results.append(
            {
                "department_id": dept.id,
                "department_name": dept.name,
                "total_assigned": len(items),
                "open_count": sum(1 for c in items if c.status in OPEN_STATUSES),
                "resolved_count": sum(1 for c in items if c.status in RESOLVED_STATUSES),
                "avg_resolution_hours": _avg_resolution_hours(items),
                "sla_breached_count": sum(1 for c in items if _is_sla_breached(c, now)),
            }
        )
    return results


@app.get("/api/analytics/sla-breaches")
def analytics_sla_breaches(
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    now = utcnow()
    open_items = db.query(Complaint).filter(Complaint.status.in_(OPEN_STATUSES)).all()
    breached = []
    for c in open_items:
        if _is_sla_breached(c, now):
            overdue_hours = round((now - ensure_utc(c.sla_due_at)).total_seconds() / 3600.0, 2)
            breached.append(
                {
                    "id": c.id,
                    "complaint_code": c.complaint_code,
                    "title": c.title,
                    "category": c.category,
                    "priority": c.priority,
                    "status": c.status,
                    "department_id": c.department_id,
                    "assigned_officer_id": c.assigned_officer_id,
                    "sla_due_at": c.sla_due_at,
                    "overdue_hours": overdue_hours,
                }
            )
    return sorted(breached, key=lambda x: x["overdue_hours"], reverse=True)


@app.get("/api/analytics/topics")
def analytics_topics(
    top_n: int = Query(default=20, ge=5, le=100),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    items = db.query(Complaint).all()
    words: Counter[str] = Counter()
    for c in items:
        tokens = re.findall(r"[a-z]{3,}", f"{c.title} {c.description}".lower())
        words.update(t for t in tokens if t not in STOPWORDS)

    return {
        "top_keywords": [{"keyword": k, "count": v} for k, v in words.most_common(top_n)],
        "sentiment_distribution": dict(Counter(c.sentiment for c in items)),
        "avg_urgency_score": round(sum(c.urgency_score for c in items) / len(items), 2) if items else 0.0,
    }


@app.get("/api/analytics/forecast")
def analytics_forecast(
    lookback_days: int = Query(default=30, ge=7, le=180),
    horizon_days: int = Query(default=7, ge=1, le=30),
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    cutoff = utcnow() - timedelta(days=lookback_days)
    recent = db.query(Complaint).filter(Complaint.created_at >= cutoff).all()
    cat_counts = Counter(c.category for c in recent)
    scale = horizon_days / float(lookback_days)
    return {
        "lookback_days": lookback_days,
        "horizon_days": horizon_days,
        "predicted_total": round(len(recent) * scale, 1),
        "by_category": {cat: round(cnt * scale, 1) for cat, cnt in cat_counts.items()},
    }


@app.get("/api/analytics/export")
def export_complaints_csv(
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    department_id: int | None = None,
    category: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    ward: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(require_roles("admin", "officer")),
):
    items = (
        _apply_complaint_filters(
            db.query(Complaint),
            start_date=start_date,
            end_date=end_date,
            department_id=department_id,
            category=category,
            priority=priority,
            status=status,
            ward=ward,
        )
        .order_by(Complaint.created_at.desc())
        .all()
    )
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "id",
            "complaint_code",
            "title",
            "category",
            "priority",
            "status",
            "ward",
            "address",
            "latitude",
            "longitude",
            "department_id",
            "assigned_officer_id",
            "upvote_count",
            "urgency_score",
            "sentiment",
            "rating",
            "created_at",
            "resolved_at",
        ]
    )
    for c in items:
        writer.writerow(
            [
                c.id,
                c.complaint_code,
                c.title,
                c.category,
                c.priority,
                c.status,
                c.ward,
                c.address,
                c.latitude,
                c.longitude,
                c.department_id,
                c.assigned_officer_id,
                c.upvote_count,
                c.urgency_score,
                c.sentiment,
                c.rating,
                c.created_at.isoformat() if c.created_at else "",
                c.resolved_at.isoformat() if c.resolved_at else "",
            ]
        )
    buffer.seek(0)
    return StreamingResponse(
        iter([buffer.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=civic_complaints_export.csv"},
    )


# ---------------------------------------------------------------------------
# Admin User Management
# ---------------------------------------------------------------------------
@app.get("/api/admin/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), admin: User = Depends(require_roles("admin"))):
    return db.query(User).order_by(User.created_at.desc()).all()


@app.post("/api/admin/users/{user_id}/role")
def set_user_role(
    user_id: int,
    role: str,
    db: Session = Depends(get_db),
    admin: User = Depends(require_roles("admin")),
):
    if role not in {"citizen", "officer", "admin"}:
        raise HTTPException(status_code=422, detail="Role must be citizen, officer or admin")
    target = db.get(User, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    target.role = role
    db.commit()
    return {"message": "Role updated", "user_id": user_id, "role": role}